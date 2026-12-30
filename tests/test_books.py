"""Cash book, supplier balances, statements, pricing, signing in and every page."""
from datetime import timedelta
from decimal import Decimal

from django.core import mail
from django.utils import timezone

from accounts.models import User
from core.models import BusinessSettings
from inventory.models import Purchase, Supplier, SupplierPayment
from inventory.services import SupplierPaymentError, pay_supplier, receive_purchase
from orders.services import change_status
from payments.models import Expense
from payments.services import record_payment, refund_payment
from products.models import BulkDiscount, CustomerPrice
from products.pricing import get_price
from reports import books

from .base import PASSWORD, BooksTestCase


class MoneyTestCase(BooksTestCase):
    def setUp(self):
        super().setUp()
        self.today = timezone.localdate()
        self.week_ago = self.today - timedelta(days=7)
        self.supplier = Supplier.objects.create(name="Mill")
        self.buyer = self.customer()

    def bought(self, total=10000, day=None):
        return receive_purchase(Purchase(supplier=self.supplier, date=day or self.today),
                                [(self.small.pk, 10, Decimal(total) / 10)], self.owner)


class CashBookTests(MoneyTestCase):
    def setUp(self):
        super().setUp()
        business = BusinessSettings.load()
        business.opening_cash, business.opening_bank = 5000, 20000
        business.save()
        sale = change_status(self.order(customer=self.buyer), "confirmed", user=self.owner)  # 3,000
        record_payment(sale, amount=1000, method="cash", date=self.week_ago, user=self.owner)
        self.transfer = record_payment(sale, amount=2000, method="bank_transfer", user=self.owner)
        Expense.objects.create(category="rent", description="Rent", amount=400, date=self.today, method="cash")
        pay_supplier(self.bought(), amount=6000, method="bank_transfer", user=self.owner)

    def test_balances_run_from_the_opening_figures(self):
        rows = books.cash_book(self.today, self.today)
        self.assertEqual(books.balance_before(self.today), 26000)
        self.assertEqual((sum(r["in"] for r in rows), sum(r["out"] for r in rows), rows[-1]["balance"]), (2000, 6400, 21600))
        self.assertEqual((books.balance_on(self.today, "cash"), books.balance_on(self.today, "bank")), (5600, 16000))

    def test_refund_leaves_on_the_day_it_is_given_back(self):
        refund_payment(self.transfer, user=self.owner, note="Returned")
        rows = books.cash_book(self.today, self.today)
        self.assertEqual([(r["kind"], r["in"], r["out"]) for r in rows if r["kind"] in ("Receipt", "Refund")],
                         [("Receipt", 2000, 0), ("Refund", 0, 2000)])
        self.assertEqual(books.balance_on(self.today), 19600)

    def test_page_and_csv(self):
        self.client.force_login(self.owner)
        page = self.client.get("/dashboard/reports/cash-book/?period=today")
        self.assertEqual((page.context["opening"], page.context["closing"]), (26000, 21600))
        text = self.client.get("/dashboard/reports/cash-book/?period=today&export=1").content.decode("utf-8-sig")
        self.assertIn("Closing balance", text)


class SupplierTests(MoneyTestCase):
    def test_part_payment_limits_and_reversal(self):
        purchase = self.bought()
        pay_supplier(purchase, amount=4000, method="cash", user=self.owner)
        purchase.refresh_from_db()
        self.assertEqual((purchase.balance, purchase.payment_state[0]), (6000, "partial"))
        with self.assertRaises(SupplierPaymentError):
            pay_supplier(purchase, amount=6001, method="cash", user=self.owner)
        self.client.force_login(self.owner)
        self.client.post(f"/dashboard/supplier-payments/{SupplierPayment.objects.get().pk}/delete/")
        purchase.refresh_from_db()
        self.assertEqual(purchase.balance, 10000)

    def test_pay_while_recording_a_purchase(self):
        self.client.force_login(self.owner)
        data = {"supplier": self.supplier.pk, "date": str(self.today), "variant": [self.small.pk], "quantity": ["10"],
                "cost": ["100"], "amount_paid_now": "700", "method": "cash"}
        self.client.post("/dashboard/purchases/add/", data)
        self.assertEqual(Purchase.objects.get().balance, 300)
        self.client.post("/dashboard/purchases/add/", {**data, "amount_paid_now": "2000"})
        self.assertEqual((Purchase.objects.count(), self.stock(self.small)), (1, 60))  # too much paid: nothing saved

    def test_store_keeper_cannot_record_money_paid(self):
        purchase = self.bought()
        self.client.force_login(self.staff("store"))
        response = self.client.post(f"/dashboard/purchases/{purchase.pk}/pay/", {"amount": "5", "method": "cash"})
        self.assertEqual(response.status_code, 403)


class StatementTests(MoneyTestCase):
    def test_customer_statement(self):
        old = self.order(customer=self.buyer)
        old.sale_date = self.week_ago
        old.save()
        change_status(old, "confirmed", user=self.owner)
        new = change_status(self.order(customer=self.buyer), "confirmed", user=self.owner)
        record_payment(new, amount=1000, method="cash", user=self.owner)
        statement = books.customer_statement(self.buyer, self.today, self.today)
        self.assertEqual((statement["opening"], statement["charged"], statement["settled"], statement["closing"]),
                         (3000, 3000, 1000, 5000))
        self.assertEqual(statement["closing"], self.buyer.outstanding_balance)

    def test_supplier_statement_and_pages(self):
        pay_supplier(self.bought(day=self.week_ago), amount=2500, method="cash", user=self.owner)
        statement = books.supplier_statement(self.supplier, self.today, self.today)
        self.assertEqual((statement["opening"], statement["charged"], statement["closing"]), (10000, 0, 7500))
        self.client.force_login(self.owner)
        for url in (f"/dashboard/suppliers/{self.supplier.pk}/statement/", f"/dashboard/customers/{self.buyer.pk}/statement/"):
            self.assertContains(self.client.get(url), "Statement of account")


class PricingTests(BooksTestCase):
    def test_wholesale_needs_the_minimum_quantity(self):
        customer = self.customer(wholesale=True)
        self.assertEqual(get_price(self.small, 9, customer).unit, 1500)
        self.assertEqual(get_price(self.small, 10, customer).unit, 1400)

    def test_discounts_do_not_add_up_and_agreed_price_wins(self):
        customer = self.customer(discount_percent=Decimal("10"))
        BulkDiscount.objects.create(variant=self.small, min_quantity=5, percent=5)
        self.assertEqual(get_price(self.small, 5, customer).unit, 1350)
        CustomerPrice.objects.create(customer=customer, variant=self.small, price=1200)
        self.assertEqual(get_price(self.small, 5, customer).unit, 1200)


class SignInTests(BooksTestCase):
    def test_front_page_goes_to_the_books(self):
        self.assertRedirects(self.client.get("/"), "/dashboard/", fetch_redirect_response=False)
        for gone in ("/cart/", "/checkout/", "/products/", "/accounts/register/", "/account/", "/track/"):
            self.assertEqual(self.client.get(gone).status_code, 404, gone)

    def test_password_reset_by_email(self):
        self.client.post("/accounts/password/reset/", {"email": self.owner.email})
        link = next(word for word in mail.outbox[0].body.split() if "/password/set/" in word)
        page = self.client.get(link, follow=True)
        self.client.post(page.redirect_chain[-1][0], {"new_password1": "Fresh-loaf-88", "new_password2": "Fresh-loaf-88"})
        self.assertTrue(self.client.login(username=self.owner.email, password="Fresh-loaf-88"))

    def test_attempts_are_limited_and_stay_on_this_site(self):
        data = {"username": self.owner.email, "password": PASSWORD, "next": "https://evil.example/"}
        self.assertEqual(self.client.post("/accounts/login/", data).url, "/accounts/welcome/")
        self.client.logout()
        for _ in range(11):
            response = self.client.post("/accounts/login/", {"username": self.owner.email, "password": "wrong"})
        self.assertRedirects(response, "/accounts/login/")
        self.assertTrue(User.objects.filter(email=self.owner.email).exists())


class EveryPageTests(MoneyTestCase):
    def test_every_staff_page_opens(self):
        draft = self.order(customer=self.buyer)
        sale = change_status(self.order(customer=self.buyer), "confirmed", user=self.owner)
        payment = record_payment(sale, amount=1000, method="cash", user=self.owner)
        purchase = self.bought()
        pay_supplier(purchase, amount=100, method="cash", user=self.owner)
        expense = Expense.objects.create(category="rent", description="Rent", amount=400, date=self.today)
        self.client.force_login(self.owner)
        pages = [
            "", "sales/", "sales/new/", f"sales/{draft.reference}/", f"sales/{draft.reference}/edit/",
            f"sales/{draft.reference}/print/", f"sales/{sale.reference}/", "receipts/", "customers/", "customers/add/",
            f"customers/{self.buyer.pk}/", f"customers/{self.buyer.pk}/edit/", "items/", "items/add/",
            f"items/{self.product.pk}/", "categories/", "categories/add/", "brands/", "brands/add/", "stock/",
            f"stock/{self.small.pk}/adjust/", "stock/movements/", "purchases/", "purchases/add/",
            f"purchases/{purchase.pk}/", "suppliers/", "suppliers/add/", f"suppliers/{self.supplier.pk}/", "expenses/",
            "expenses/add/", f"expenses/{expense.pk}/", "staff/", "staff/add/", "activity/", "settings/",
            "reports/", "reports/profit/", "reports/outstanding/", "reports/payables/", "reports/customers/",
            "reports/products/", "reports/products/?view=slow", "reports/stock/", "reports/cash-book/",
        ]
        urls = ["/dashboard/" + page for page in pages]
        urls += [f"/invoices/{sale.reference}/", f"/invoices/{sale.reference}/pdf/",
                 f"/payments/receipt/{payment.receipt_number}/", "/accounts/password/change/"]
        for url in urls:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)
