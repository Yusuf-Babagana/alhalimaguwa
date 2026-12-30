import tempfile
from decimal import Decimal

from django.core.cache import cache
from django.test import TestCase, override_settings

from accounts.models import StaffProfile, User
from accounts.permissions import ROLE_DEFAULTS
from core.models import BusinessSettings
from customers.models import CustomerProfile
from orders.models import Order
from orders.services import create_draft
from products.models import Brand, Category, Product, ProductVariant

PASSWORD = "Oven-warm-7731"


@override_settings(
    MEDIA_ROOT=tempfile.mkdtemp(), PRIVATE_MEDIA_ROOT=tempfile.mkdtemp(),
    PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"],
    STORAGES={"default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
              "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"}},
)
class BooksTestCase(TestCase):
    def setUp(self):
        cache.clear()
        business = BusinessSettings.load()
        business.save()
        self.flour = Category.objects.create(name="Flour")
        self.brand = Brand.objects.create(name="Mill One")
        self.product = Product.objects.create(name="Bread Flour", category=self.flour, brand=self.brand)
        self.small = ProductVariant.objects.create(
            product=self.product, size=1, unit="kg", retail_price=1500, wholesale_price=1400, min_wholesale_qty=10,
            purchase_price=1000, stock=50)
        self.big = ProductVariant.objects.create(
            product=self.product, size=50, unit="kg", retail_price=66000, wholesale_price=63000, purchase_price=58000, stock=8)
        self.owner = User.objects.create_superuser("owner@example.test", PASSWORD, first_name="Owner")

    def staff(self, role, email=None):
        user = User.objects.create_user(email or f"{role}@example.test", PASSWORD, first_name=role, is_staff=True)
        StaffProfile.objects.create(user=user, role=role, permissions=list(ROLE_DEFAULTS[role]))
        return user

    def customer(self, name="Buyer One", wholesale=False, **extra):
        return CustomerProfile.objects.create(
            full_name=name, phone="08011112222", customer_type="wholesale" if wholesale else "retail", **extra)

    def order(self, lines=None, customer=None, **extra):
        """A draft sale."""
        data = {"contact_name": "Buyer One", "contact_phone": "08011112222", "payment_method": "bank_transfer", **extra}
        order, _ = create_draft(Order(**data), lines or [(self.small.pk, 2)], customer=customer)
        return order

    def stock(self, variant):
        return ProductVariant.objects.get(pk=variant.pk).stock

    @staticmethod
    def money(value):
        return Decimal(value).quantize(Decimal("0.01"))
