"""Two people pressing Confirm at the same moment."""
import threading

from django.db import connection
from django.test import TransactionTestCase

from inventory.models import StockMovement
from orders.models import Order
from orders.services import OrderError, change_status, create_draft
from products.models import Category, Product, ProductVariant


class SimultaneousConfirmTests(TransactionTestCase):
    def setUp(self):
        product = Product.objects.create(name="Yeast", category=Category.objects.create(name="Yeast"))
        self.pack = ProductVariant.objects.create(product=product, size=1, retail_price=100, stock=5)

    def order(self, quantity):
        return create_draft(Order(contact_name="A"), [(self.pack.pk, quantity)])[0]

    def run_together(self, orders):
        gate, results = threading.Barrier(len(orders)), []

        def work(order):
            try:
                gate.wait()
                change_status(order, "confirmed")
                results.append("ok")
            except OrderError:
                results.append("refused")
            finally:
                connection.close()

        threads = [threading.Thread(target=work, args=(o,)) for o in orders]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.pack.refresh_from_db()
        return sorted(results)

    def test_same_order_takes_stock_once(self):
        order = self.order(2)
        self.run_together([order] * 4)
        self.assertEqual(self.pack.stock, 3)
        self.assertEqual(StockMovement.objects.count(), 1)

    def test_two_orders_cannot_oversell(self):
        self.assertEqual(self.run_together([self.order(4), self.order(4)]), ["ok", "refused"])
        self.assertEqual(self.pack.stock, 1)
