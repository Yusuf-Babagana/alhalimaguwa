"""Sales, stock, payments, invoices, staff permissions and reports."""
import io
import uuid
from datetime import timedelta
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from PIL import Image

from accounts.models import User
from core.models import ActivityLog
from inventory.models import Purchase, StockMovement, Supplier
from inventory.services import receive_purchase
from invoicing.models import Invoice
from orders.models import Order
from orders.services import OrderError, change_status
from payments.models import Expense, Payment
from payments.services import PaymentError, record_payment, refund_payment, review_payment
from products.models import PriceAudit, Product, ProductVariant

from .base import PASSWORD, BooksTestCase


def picture(name="receipt.png"):
    data = io.BytesIO()
    Image.new("RGB", (40, 40), "#345").save(data, "PNG")
    return SimpleUploadedFile(name, data.getvalue(), content_type="image/png")


class StockTests(BooksTestCase):
    def test_confirming_takes_stock_once(self):
        order = self.order([(self.small.pk, 5), (self.big.pk, 1)])
        change_status(order, "confirmed", user=self.owner)
        change_status(order, "confirmed", user=self.owner)  # a second click changes nothing
        self.assertEqual((self.stock(self.small), self.stock(self.big)), (45, 7))
        self.assertEqual(StockMovement.objects.filter(kind="sale").count(), 2)

    def test_not_enough_stock_changes_nothing(self):
        order = self.order([(self.small.pk, 5), (self.big.pk, 8)])
        ProductVariant.objects.filter(pk=self.big.pk).update(stock=7)
        with self.assertRaises(OrderError):
            change_status(order, "confirmed", user=self.owner)
        order.refresh_from_db()
        self.assertEqual((order.status, order.stock_deducted), ("pending", False))
        self.assertEqual((self.stock(self.small), self.stock(self.big)), (50, 7))
        self.assertFalse(StockMovement.objects.exists() or Invoice.objects.exists())

    def test_cancel_returns_stock_once_and_is_final(self):
        order = self.order([(self.small.pk, 5)])
        change_status(order, "confirmed", user=self.owner)
        change_status(order, "cancelled", user=self.owner)
        self.assertEqual(self.stock(self.small), 50)
        with self.assertRaises(OrderError):
            change_status(order, "confirmed", user=self.owner)
        self.assertEqual(self.stock(self.small), 50)

    def test_cancelling_a_pending_order_adds_no_stock(self):
        change_status(self.order(), "cancelled", user=self.owner)
        self.assertEqual(self.stock(self.small), 50)

    def test_a_recorded_sale_cannot_return_to_draft(self):
        order = change_status(self.order(), "confirmed", user=self.owner)
        with self.assertRaises(OrderError):
            change_status(order, "pending", user=self.owner)

    def test_purchase_adds_stock_and_averages_cost(self):
        supplier = Supplier.objects.create(name="Mill")
        purchase = receive_purchase(Purchase(supplier=supplier), [(self.small.pk, 50, Decimal("1200"))], self.owner)
        self.small.refresh_from_db()
        self.assertEqual((self.small.stock, self.small.purchase_price), (100, 1100))
        self.assertEqual((purchase.total, purchase.number), (60000, "PUR-00001"))
        self.assertTrue(PriceAudit.objects.filter(field="Purchase price").exists())

    def test_purchase_page(self):
        supplier = Supplier.objects.create(name="Mill")
        self.client.force_login(self.owner)
        response = self.client.post("/dashboard/purchases/add/", {
            "supplier": supplier.pk, "date": "2026-01-05", "variant": [self.small.pk, self.big.pk], "quantity": ["10", "2"],
            "cost": ["1,000", "58000"]})
        self.assertEqual(response.status_code, 302)
        self.assertEqual((self.stock(self.small), self.stock(self.big)), (60, 10))

    def test_adjustment_cannot_go_below_zero(self):
        self.client.force_login(self.owner)
        url = f"/dashboard/stock/{self.big.pk}/adjust/"
        self.assertContains(self.client.post(url, {"kind": "damage", "quantity": 9, "note": "Wet"}), "only 8 in stock")
        self.client.post(url, {"kind": "damage", "quantity": 3, "note": "Wet"})
        self.assertEqual(self.stock(self.big), 5)
        self.assertEqual(StockMovement.objects.get().balance_after, 5)


class PaymentTests(BooksTestCase):
    def test_transfer_waits_for_a_person(self):
        order, seller = self.order(), self.staff("sales")
        self.client.force_login(seller)
        self.client.post(f"/dashboard/sales/{order.reference}/payment/", {
            "amount": "3000", "method": "bank_transfer", "date": "2026-01-05", "reference": "T1", "evidence": picture()})
        order.refresh_from_db()
        self.assertEqual((order.payment_status, order.amount_paid), ("pending", 0))
        payment = Payment.objects.get()
        url = f"/dashboard/receipts/{payment.pk}/review/"
        self.assertEqual(self.client.post(url, {"action": "approve"}).status_code, 403)
        self.client.force_login(self.owner)
        self.client.post(url, {"action": "approve"})
        order.refresh_from_db()
        payment.refresh_from_db()
        self.assertEqual((order.payment_status, order.amount_paid), ("paid", 3000))
        self.assertEqual((payment.receipt_number, str(payment.paid_on)), ("RCP-00001", "2026-01-05"))
        with self.assertRaises(PaymentError):
            review_payment(payment, approve=True, user=self.owner)

    def test_proof_files_are_private_and_checked(self):
        order = self.order()
        self.client.force_login(self.owner)
        url = f"/dashboard/sales/{order.reference}/payment/"
        data = {"amount": "3000", "method": "bank_transfer", "date": "2026-01-05"}
        for bad in (SimpleUploadedFile("a.png", b"<script>alert(1)</script>"), picture("page.html"),
                    SimpleUploadedFile("a.html", b"%PDF-1.4 fake")):
            self.client.post(url, {**data, "evidence": bad})
        self.assertFalse(Payment.objects.exists())
        self.client.post(url, {**data, "evidence": picture()})
        payment = Payment.objects.get()
        with self.assertRaises(ValueError):
            payment.evidence.url  # noqa: B018 - there must be no public address
        page = f"/payments/evidence/{payment.pk}/"
        self.assertEqual(self.client.get(page).status_code, 200)
        self.client.logout()
        self.assertEqual(self.client.get(page).status_code, 302)

    def test_part_payment_balance_and_limits(self):
        order = change_status(self.order(), "confirmed", user=self.owner)
        record_payment(order, amount=1000, method="cash", user=self.owner)
        order.refresh_from_db()
        self.assertEqual((order.payment_status, order.balance), ("partial", 2000))
        with self.assertRaises(PaymentError):
            record_payment(order, amount=2001, method="cash", user=self.owner)

    def test_sales_officer_transfer_needs_approval_but_cash_does_not(self):
        seller, order = self.staff("sales"), self.order()
        self.assertEqual(record_payment(order, amount=1000, method="bank_transfer", user=seller).status, "pending")
        self.assertEqual(record_payment(order, amount=1000, method="cash", user=seller).status, "paid")

    def test_refund(self):
        order = self.order()
        payment = record_payment(order, amount=3000, method="cash", user=self.owner)
        order = change_status(order, "cancelled", user=self.owner)
        self.assertEqual(order.refund_due, 3000)
        refund_payment(payment, user=self.owner, note="Returned")
        order.refresh_from_db()
        self.assertEqual((order.payment_status, order.refund_due), ("refunded", 0))


class InvoiceTests(BooksTestCase):
    def test_numbers_pdf_and_receipt(self):
        first, second = self.order(), self.order()
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(f"/invoices/{first.reference}/").status_code, 404)
        for order in (first, second):
            change_status(order, "confirmed", user=self.owner)
        year = timezone.localdate().year
        self.assertEqual([i.number for i in Invoice.objects.order_by("id")], [f"INV-{year}-00001", f"INV-{year}-00002"])
        self.assertContains(self.client.get(f"/invoices/{first.reference}/"), "₦3,000.00")
        pdf = self.client.get(f"/invoices/{first.reference}/pdf/")
        self.assertTrue(pdf.content.startswith(b"%PDF"))
        payment = record_payment(first, amount=3000, method="cash", user=self.owner)
        self.assertContains(self.client.get(f"/payments/receipt/{payment.receipt_number}/"), payment.receipt_number)
        self.client.logout()
        self.assertEqual(self.client.get(f"/invoices/{first.reference}/pdf/").status_code, 302)

    def test_invoice_does_not_change_with_the_product(self):
        order = change_status(self.order(), "confirmed", user=self.owner)
        Product.objects.update(name="Renamed")
        ProductVariant.objects.update(retail_price=9999)
        self.client.force_login(self.owner)
        response = self.client.get(f"/invoices/{order.reference}/")
        self.assertContains(response, "Bread Flour")
        self.assertContains(response, "₦1,500.00")


class DashboardTests(BooksTestCase):
    def setUp(self):
        super().setUp()
        self.client.force_login(self.owner)

    def product_data(self, **changes):
        return {"name": "Cocoa Powder", "category": self.flour.pk, "is_active": "on", "variants-TOTAL_FORMS": 2,
                "variants-INITIAL_FORMS": 0, "variants-MIN_NUM_FORMS": 1, "variants-MAX_NUM_FORMS": 1000,
                **{f"variants-{n}-{k}": v for n, size in enumerate((1, 5)) for k, v in {
                    "size": size, "unit": "kg", "retail_price": 1000 * size, "min_wholesale_qty": 1, "purchase_price": 700 * size,
                    "low_stock_level": 5, "is_active": "on", "opening_stock": 10}.items()}, **changes}

    def test_create_edit_and_delete_product(self):
        self.client.post("/dashboard/items/add/", self.product_data())
        product = Product.objects.get(name="Cocoa Powder")
        self.assertEqual(product.variants.count(), 2)
        self.assertEqual(StockMovement.objects.filter(kind="opening").count(), 2)
        packs = list(product.variants.order_by("size"))
        data = self.product_data(**{"variants-INITIAL_FORMS": 2, "variants-0-id": packs[0].pk, "variants-1-id": packs[1].pk,
                                    "variants-0-retail_price": 1250, "variants-1-DELETE": "on"})
        self.client.post(f"/dashboard/items/{product.pk}/", data)
        self.assertEqual([v.retail_price for v in product.variants.all()], [1250])
        change = PriceAudit.objects.get(field="Retail price")
        self.assertEqual((change.old_value, change.new_value, change.user), (1000, 1250, self.owner))
        self.client.post(f"/dashboard/items/{product.pk}/delete/")
        self.assertFalse(Product.objects.filter(pk=product.pk).exists())

    def test_product_on_an_order_is_hidden_not_deleted(self):
        self.order()
        self.client.post(f"/dashboard/items/{self.product.pk}/delete/")
        self.product.refresh_from_db()
        self.assertFalse(self.product.is_active)

    def test_product_needs_a_price(self):
        response = self.client.post("/dashboard/items/add/", self.product_data(**{"variants-0-retail_price": ""}))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Product.objects.filter(name="Cocoa Powder").exists())

    def test_wholesale_customer_gets_wholesale_price(self):
        self.sale(customer=self.customer(wholesale=True).pk, quantity=["10"], price=[""], amount_received="0")
        order = Order.objects.get()
        self.assertEqual((order.total, order.customer_type, order.items.get().price_rule), (14000, "wholesale", "Wholesale price"))

    def sale(self, user=None, **changes):
        self.client.force_login(user or self.owner)
        return self.client.post("/dashboard/sales/new/", {
            "token": uuid.uuid4(), "date": str(timezone.localdate()), "payment_method": "cash", "variant": [self.small.pk],
            "quantity": ["2"], "price": ["1500"], "delivery_fee": "0", "discount": "0", "amount_received": "3000",
            "reason": "", **changes})

    def test_record_sale(self):
        self.sale()
        order = Order.objects.get()
        self.assertEqual((order.status, order.payment_status), ("confirmed", "paid"))
        self.assertEqual(self.stock(self.small), 48)

    def test_price_override_needs_reason_permission_and_is_kept(self):
        self.sale(price=["1200"], amount_received="0")
        self.assertFalse(Order.objects.exists())
        self.sale(self.staff("sales"), price=["1200"], reason="Friend", amount_received="0")
        self.assertFalse(Order.objects.exists())
        self.assertEqual(self.stock(self.small), 50)
        self.sale(price=["1200"], reason="Old customer", amount_received="0")
        audit = PriceAudit.objects.get(field="Sale price")
        self.assertEqual((audit.old_value, audit.new_value, audit.reason), (1500, 1200, "Old customer"))
        self.assertEqual(Order.objects.get().total, 2400)

    def test_edit_pending_order(self):
        order = self.order()
        item = order.items.get()
        url = f"/dashboard/sales/{order.reference}/edit/"
        self.client.post(url, {f"quantity_{item.pk}": 4, f"price_{item.pk}": "1500.00", "delivery_fee": "500", "discount": "100", "reason": "Damp bag"})
        order.refresh_from_db()
        self.assertEqual((order.subtotal, order.total), (6000, 6400))
        change_status(order, "confirmed", user=self.owner)
        self.client.post(url, {f"quantity_{item.pk}": 1, "delivery_fee": "0"})
        order.refresh_from_db()
        self.assertEqual(order.total, 6400)

    def test_back_dated_sale_and_draft(self):
        day = timezone.localdate() - timedelta(days=40)
        self.sale(date=str(day))
        order = Order.objects.get()
        self.assertEqual((order.sale_date, order.invoice.date, order.payments.get().paid_on), (day, day, day))
        self.sale(date=str(timezone.localdate() + timedelta(days=1)))
        self.assertEqual(Order.objects.count(), 1)  # no sales dated in the future
        self.sale(save_as_draft="on", amount_received="0")
        draft = Order.objects.exclude(pk=order.pk).get()
        self.assertEqual((draft.status, self.stock(self.small), draft.payments.count()), ("pending", 48, 0))
        self.client.post(f"/dashboard/sales/{draft.reference}/status/", {"status": "confirmed", "date": str(day)})
        draft.refresh_from_db()
        self.assertEqual((draft.sale_date, draft.invoice.date, self.stock(self.small)), (day, day, 46))


class PermissionTests(BooksTestCase):
    PAGES = {"sales/": "view_orders", "sales/new/": "manage_orders", "customers/": "view_customers", "items/": "manage_products",
             "stock/": "view_inventory", "receipts/": "record_payments", "expenses/": "manage_expenses",
             "reports/": "view_finance", "reports/profit/": "view_finance", "reports/cash-book/": "view_finance",
             "reports/payables/": "view_finance", "staff/": "manage_staff", "activity/": "manage_staff",
             "settings/": "manage_settings"}

    def test_each_role_opens_only_its_pages(self):
        for role in ("manager", "sales", "store", "accounts"):
            user = self.staff(role)
            self.client.force_login(user)
            self.assertEqual(self.client.get("/dashboard/").status_code, 200)
            for page, permission in self.PAGES.items():
                with self.subTest(role=role, page=page):
                    self.assertEqual(self.client.get("/dashboard/" + page).status_code, 200 if user.can(permission) else 403)

    def test_visitors_and_non_staff_are_kept_out(self):
        self.assertRedirects(self.client.get("/dashboard/"), "/accounts/login/?next=/dashboard/")
        User.objects.create_user("outsider@example.test", PASSWORD, first_name="Out")
        self.assertContains(self.client.post("/accounts/login/", {"username": "outsider@example.test", "password": PASSWORD}),
                            "for staff only")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_purchases_are_open_to_buyers_and_accountants_only(self):
        for role, code in (("store", 200), ("accounts", 200), ("sales", 403)):
            self.client.force_login(self.staff(role))
            for page in ("purchases/", "suppliers/"):
                self.assertEqual(self.client.get("/dashboard/" + page).status_code, code, (role, page))

    def test_money_is_hidden_without_permission(self):
        change_status(self.order(), "confirmed", user=self.owner)
        self.client.force_login(self.staff("store"))
        page = self.client.get("/dashboard/")
        self.assertNotIn("balance", page.context)
        self.assertNotContains(self.client.get("/dashboard/stock/"), "Average cost")

    def test_staff_account_and_password_link(self):
        self.client.force_login(self.owner)
        self.client.post("/dashboard/staff/add/", {"first_name": "Sani", "email": "sani@example.test", "role": "sales",
                                                   "is_active": "on", "permissions": ["view_orders"]})
        user = User.objects.get(email="sani@example.test")
        self.assertEqual((user.is_staff, user.is_superuser, user.granted), (True, False, {"view_orders"}))
        link = self.client.get("/dashboard/staff/").context["invite"]["link"]
        self.client.logout()
        page = self.client.get(link, follow=True)
        self.client.post(page.redirect_chain[-1][0], {"new_password1": PASSWORD, "new_password2": PASSWORD})
        self.assertTrue(self.client.login(username=user.email, password=PASSWORD))

    def test_nobody_can_give_themselves_or_others_more(self):
        boss = self.staff("sales", "lead@example.test")
        boss.staff_profile.permissions = ["manage_staff", "view_orders"]
        boss.staff_profile.save()
        target, accountant = self.staff("store"), self.staff("accounts")
        self.client.force_login(boss)
        data = {"first_name": "X", "email": target.email, "role": "admin", "is_active": "on"}
        self.client.post(f"/dashboard/staff/{target.pk}/", {**data, "permissions": ["view_finance", *target.staff_profile.permissions]})
        target.staff_profile.refresh_from_db()
        self.assertNotIn("view_finance", target.staff_profile.permissions)
        self.assertEqual(self.client.post(f"/dashboard/staff/{accountant.pk}/link/").status_code, 403)
        self.assertEqual(self.client.post(f"/dashboard/staff/{self.owner.pk}/link/").status_code, 403)
        self.client.post(f"/dashboard/staff/{boss.pk}/", {**data, "email": boss.email, "permissions": ["manage_settings"]})
        boss.staff_profile.refresh_from_db()
        self.assertNotIn("manage_settings", boss.staff_profile.permissions)

    def test_switched_off_staff_cannot_log_in(self):
        user = self.staff("sales")
        self.client.force_login(user)
        User.objects.filter(pk=user.pk).update(is_active=False)
        self.assertEqual(self.client.get("/dashboard/").status_code, 302)


class ReportTests(BooksTestCase):
    def setUp(self):
        super().setUp()
        self.today = timezone.localdate()
        change_status(self.order([(self.small.pk, 2)]), "confirmed", user=self.owner)
        buyer = self.customer(wholesale=True)
        self.old = change_status(self.order([(self.small.pk, 10)], customer=buyer), "confirmed", user=self.owner)
        Order.objects.filter(pk=self.old.pk).update(sale_date=self.today - timedelta(days=400))
        self.order([(self.small.pk, 30)])  # pending: must not count
        cancelled = change_status(self.order([(self.big.pk, 1)]), "confirmed", user=self.owner)
        change_status(cancelled, "cancelled", user=self.owner)
        Expense.objects.create(category="rent", description="Rent", amount=400, date=self.today)
        self.client.force_login(self.owner)

    def test_only_confirmed_sales_in_the_period_count(self):
        summary = self.client.get("/dashboard/reports/?period=month").context["summary"]
        self.assertEqual((summary["orders"], summary["total"], summary["cost"], summary["gross"]), (1, 3000, 2000, 1000))
        wide = f"?period=custom&from={self.today - timedelta(days=500)}&to={self.today}"
        for step in ("day", "week", "month", "year"):
            context = self.client.get(f"/dashboard/reports/{wide}&step={step}").context
            self.assertEqual(sum(r["total"] for r in context["rows"]), 17000)
        self.assertEqual(self.client.get(f"/dashboard/reports/{wide}&type=wholesale").context["summary"]["total"], 14000)

    def test_profit_outstanding_and_dashboard(self):
        self.assertEqual(self.client.get("/dashboard/reports/profit/?period=today").context["net"], 600)
        self.assertEqual(self.client.get("/dashboard/reports/outstanding/").context["total"], 17000)
        home = self.client.get("/dashboard/").context
        self.assertEqual((home["sales_today"], home["receivables"], home["drafts"]), (3000, 17000, 1))
        self.assertEqual(home["stock_value"], 38 * 1000 + 8 * 58000)

    def test_csv_blocks_spreadsheet_formulas(self):
        Order.objects.filter(pk=self.old.pk).update(contact_name="=HYPERLINK(1)")
        text = self.client.get("/dashboard/reports/outstanding/?export=1").content.decode("utf-8-sig")
        self.assertIn("'=HYPERLINK(1)", text)

    def test_best_and_slow(self):
        best = self.client.get("/dashboard/reports/products/?period=today").context["page"]
        self.assertEqual([(r["sold"], r["profit"]) for r in best], [(2, 1000)])
        slow = self.client.get("/dashboard/reports/products/?view=slow&period=today").context["page"]
        self.assertEqual([(v.pk, v.sold) for v in slow], [(self.big.pk, 0), (self.small.pk, 2)])


class SettingsTests(BooksTestCase):
    def test_settings_show_on_documents(self):
        self.client.force_login(self.owner)
        form = self.client.get("/dashboard/settings/").context["form"]
        data = {k: v for k, v in form.initial.items() if v is not None and v is not False and k != "logo"}
        self.client.post("/dashboard/settings/", {**data, "name": "Dutse Baking Store", "logo": picture("logo.png")})
        order = change_status(self.order(), "confirmed", user=self.owner)
        page = self.client.get(f"/invoices/{order.reference}/")
        self.assertContains(page, "Dutse Baking Store")
        self.assertContains(page, "/media/images/")


class ConfigurationTests(BooksTestCase):
    def test_production_refuses_unsafe_settings(self):
        import os
        import subprocess
        import sys

        def start(**env):
            keep = {k: v for k, v in os.environ.items() if k in ("PATH", "PYTHONPATH", "HOME", "SYSTEMROOT", "VIRTUAL_ENV")}
            return subprocess.run(
                [sys.executable, "-c", "import django; django.setup(); from django.conf import settings; print(settings.DEBUG)"],
                env={**keep, "DJANGO_SETTINGS_MODULE": "config.settings.production", "SECRET_KEY": "", "ALLOWED_HOSTS": "", **env},
                capture_output=True, text=True, timeout=60)

        self.assertIn("SECRET_KEY", start().stderr)
        self.assertIn("ALLOWED_HOSTS", start(SECRET_KEY="x" * 60, ALLOWED_HOSTS="*").stderr)
        self.assertEqual(start(SECRET_KEY="x" * 60, ALLOWED_HOSTS="shop.example").stdout.strip(), "False")
