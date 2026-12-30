"""Optional starting price list, so the books are not empty on day one.

    python manage.py load_sample_data                  items and categories
    python manage.py load_sample_data --with-records   also pretend customers, sales and expenses, for trying it out

PRICES ARE PLACEHOLDERS. Change them in the dashboard before you use them.
Do not use --with-records on your real books.
"""
import random
from datetime import timedelta
from decimal import Decimal

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from core.models import BusinessSettings
from core.utils import to_money
from customers.models import CustomerProfile
from inventory.models import Purchase, StockMovement, Supplier
from inventory.services import move_stock, pay_supplier, receive_purchase
from orders.models import Order
from orders.services import record_sale
from payments.models import Expense
from payments.services import record_payment
from products.models import BulkDiscount, Category, Product, ProductVariant

CATEGORIES = [
    ("Flour", "Bread, cake and all-purpose flour, and corn flour"),
    ("Sugar", "Granulated, icing and brown sugar"),
    ("Yeast and raising agents", "Yeast, baking powder, baking soda and bread improver"),
    ("Milk, butter and fats", "Milk powder, butter and margarine"),
    ("Cocoa and chocolate", "Cocoa powder, chocolate and chips"),
    ("Flavours and colours", "Vanilla, other flavours and food colours"),
    ("Custard and decorations", "Custard powder, sprinkles and toppings"),
]
# name, category, [(size, unit, retail, wholesale, stock)]
PRODUCTS = [
    ("Bread Flour", 0,
     [(1, "kg", 1500, 1420, 80), (5, "kg", 7200, 6900, 45), (25, "kg", 34000, 32500, 60), (50, "kg", 66000, 63000, 42)]),
    ("Cake Flour", 0,
     [(1, "kg", 1700, 1600, 60), (10, "kg", 16000, 15200, 25), (25, "kg", 38000, 36200, 18)]),
    ("Corn Flour", 0, [(500, "g", 1200, 1100, 50), (1, "kg", 2200, 2050, 4)]),
    ("Granulated Sugar", 1,
     [(1, "kg", 1900, 1800, 90), (5, "kg", 9200, 8800, 35), (25, "kg", 44000, 42000, 22), (50, "kg", 86000, 82500, 30)]),
    ("Icing Sugar", 1, [(500, "g", 1400, 1300, 48), (1, "kg", 2600, 2450, 30)]),
    ("Brown Sugar", 1, [(1, "kg", 2800, 2650, 0)]),
    ("Instant Dry Yeast", 2,
     [(11, "g", 250, 220, 400), (500, "g", 4200, 3900, 70), (1, "carton", 78000, 74000, 12)]),
    ("Baking Powder", 2, [(100, "g", 700, 640, 85), (1, "kg", 4800, 4500, 26)]),
    ("Baking Soda", 2, [(100, "g", 450, 400, 70), (1, "kg", 2900, 2700, 3)]),
    ("Bread Improver", 2, [(500, "g", 3600, 3350, 32), (10, "kg", 62000, 59000, 6)]),
    ("Full Cream Milk Powder", 3,
     [(400, "g", 4300, 4050, 40), (1, "kg", 9800, 9300, 24), (25, "kg", 228000, 219000, 5)]),
    ("Baking Margarine", 3, [(1, "kg", 3400, 3200, 40), (15, "kg", 47000, 44800, 14)]),
    ("Unsalted Butter", 3, [(250, "g", 3900, 3700, 28), (1, "carton", 74000, 70500, 5)]),
    ("Cocoa Powder", 4, [(250, "g", 3500, 3300, 36), (1, "kg", 13200, 12600, 15)]),
    ("Dark Chocolate Chips", 4, [(500, "g", 6800, 6450, 20)]),
    ("Vanilla Flavour", 5, [(100, "ml", 900, 820, 95), (1, "l", 5600, 5200, 22), (4, "l", 21000, 19800, 7)]),
    ("Butterscotch Flavour", 5, [(100, "ml", 950, 870, 40), (1, "l", 5900, 5500, 9)]),
    ("Gel Food Colours", 5, [(12, "piece", 7800, 7300, 16)]),
    ("Custard Powder", 6, [(500, "g", 2100, 1950, 44), (10, "bucket", 36500, 34800, 2)]),
    ("Rainbow Sprinkles", 6, [(100, "g", 850, 780, 60), (1, "kg", 6400, 6000, 11)]),
]
PEOPLE = [
    ("Sample Bakery A", "Bakery Customer", "wholesale"), ("Sample Supermarket B", "Supermarket Customer", "wholesale"),
    ("Sample Cake Studio C", "Cake Customer", "wholesale"), ("", "Home Baker One", "retail"), ("", "Home Baker Two", "retail"),
    ("", "Home Baker Three", "retail"),
]


class Command(BaseCommand):
    help = "Load a starting price list with placeholder prices. Runs only when there are no items."

    def add_arguments(self, parser):
        parser.add_argument("--with-records", action="store_true", help="Also add pretend customers, sales and expenses.")

    @transaction.atomic
    def handle(self, *args, **options):
        if Product.objects.exists():
            raise CommandError("There are items already. This command only runs on an empty price list.")
        BusinessSettings.load()
        groups = [Category.objects.get_or_create(name=name, defaults={"description": text, "sort_order": n})[0]
                  for n, (name, text) in enumerate(CATEGORIES)]
        for name, group, packs in PRODUCTS:
            product = Product.objects.create(name=name, category=groups[group])
            for size, unit, retail, wholesale, stock in packs:
                note = "20 x 500 G" if unit == "carton" else ""
                if unit == "bucket":
                    size, note = 1, "10 KG"
                variant = ProductVariant.objects.create(
                    product=product, size=size, unit=unit, pack_note=note, retail_price=retail, wholesale_price=wholesale,
                    min_wholesale_qty=5 if retail < 10000 else 2, purchase_price=Decimal(wholesale) * Decimal("0.9"),
                )
                if stock:
                    move_stock(variant.pk, stock, StockMovement.Kind.OPENING, note="Sample stock")
                if retail >= 30000 and stock:
                    BulkDiscount.objects.create(variant=variant, min_quantity=10, percent=5)
        self.stdout.write(self.style.SUCCESS(f"Added {len(PRODUCTS)} items. Prices are placeholders: change them in the dashboard."))
        if options["with_records"]:
            self._records()

    def _records(self):
        pick = random.Random(7)
        today = timezone.localdate()
        people = [CustomerProfile.objects.create(
            full_name=name, business_name=business, phone=f"0800000000{n}", customer_type=kind, notes="Sample customer",
        ) for n, (business, name, kind) in enumerate(PEOPLE)]
        business = BusinessSettings.load()
        business.opening_cash, business.opening_bank = Decimal("500000"), Decimal("20000000")
        business.save()
        supplier = Supplier.objects.create(name="Sample Mills", phone="08000000010")
        packs = list(ProductVariant.objects.filter(stock__gt=10))
        bought = receive_purchase(Purchase(supplier=supplier, date=today - timedelta(days=40), note="Sample purchase"),
                                  [(v.pk, 60, v.purchase_price) for v in packs], None)
        pay_supplier(bought, amount=to_money(bought.total * Decimal("0.6")), method="bank_transfer", date=bought.date, user=None)
        for age in range(45, -1, -1):
            for _ in range(pick.choice([0, 1, 1, 2, 3]) if age > 1 else 2):
                customer = pick.choice(people)
                lines = [(v.pk, pick.choice([1, 2, 3] if v.retail_price > 20000 else [2, 4, 6]))
                         for v in pick.sample(packs, pick.choice([1, 2, 3]))]
                if any(ProductVariant.objects.get(pk=pk).stock < quantity for pk, quantity in lines):
                    continue
                day = today - timedelta(days=age)
                order = Order(contact_name=customer.full_name, contact_phone=customer.phone, sale_date=day, notes="Sample sale")
                order, _ = record_sale(order, lines, customer=customer, user=None, token=None, overrides={}, reason="",
                                       may_override=False)
                paid = pick.random()
                if paid < 0.85:
                    record_payment(order, amount=order.total if paid < 0.75 else to_money(order.total / 2),
                                   method="cash", date=day, user=None)
        for days, category, text, amount in [(28, "rent", "Shop rent", 120000), (20, "transport", "Delivery van fuel", 38000),
                                             (12, "power", "Generator diesel", 45000), (5, "salary", "Shop assistant", 60000)]:
            Expense.objects.create(date=today - timedelta(days=days), category=category, description=text, amount=amount)
        self.stdout.write(self.style.SUCCESS("Added sample customers, sales, purchases and expenses."))
