from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.urls import reverse
from django.utils import timezone

from core.choices import Method
from core.models import TimeStampedModel


class Supplier(TimeStampedModel):
    name = models.CharField(max_length=140, unique=True)
    contact_person = models.CharField(max_length=120, blank=True)
    phone = models.CharField(max_length=30, blank=True)
    email = models.EmailField(blank=True)
    address = models.CharField(max_length=255, blank=True)
    notes = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Purchase(TimeStampedModel):
    """Goods bought in. Saving one adds the packs to stock."""

    number = models.CharField(max_length=20, unique=True, editable=False)
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, related_name="purchases")
    supplier_invoice = models.CharField("supplier invoice number", max_length=60, blank=True)
    date = models.DateField(default=timezone.localdate, db_index=True)
    total = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    amount_paid = models.DecimalField(max_digits=14, decimal_places=2, default=0, editable=False)
    note = models.CharField(max_length=255, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)

    class Meta:
        ordering = ["-date", "-id"]

    def __str__(self):
        return self.number

    def get_absolute_url(self):
        return reverse("dashboard:purchase_detail", args=[self.pk])

    @property
    def balance(self):
        return max(self.total - self.amount_paid, Decimal("0"))

    @property
    def payment_state(self):
        if self.balance <= 0:
            return ("paid", "Paid")
        return ("partial", "Partly paid") if self.amount_paid else ("unpaid", "Unpaid")


class SupplierPayment(TimeStampedModel):
    """Money paid to a supplier against one purchase."""

    purchase = models.ForeignKey(Purchase, on_delete=models.PROTECT, related_name="payments")
    date = models.DateField(default=timezone.localdate, db_index=True)
    amount = models.DecimalField(max_digits=14, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
    method = models.CharField("paid by", max_length=20, choices=Method.choices, default=Method.CASH)
    reference = models.CharField(max_length=100, blank=True)
    note = models.CharField(max_length=255, blank=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)

    class Meta:
        ordering = ["-date", "-id"]

    def __str__(self):
        return f"{self.amount} for {self.purchase}"


class PurchaseItem(models.Model):
    purchase = models.ForeignKey(Purchase, on_delete=models.CASCADE, related_name="items")
    variant = models.ForeignKey("products.ProductVariant", on_delete=models.PROTECT, related_name="purchase_items")
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    unit_cost = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal("0"))])

    @property
    def line_total(self):
        return self.quantity * self.unit_cost


class StockMovement(models.Model):
    """The full history behind every stock figure. Rows are never edited or removed."""

    class Kind(models.TextChoices):
        OPENING = "opening", "Opening stock"
        PURCHASE = "purchase", "Purchase"
        SALE = "sale", "Sale"
        RETURN = "return", "Sale voided"
        ADJUST_IN = "adjust_in", "Added by adjustment"
        ADJUST_OUT = "adjust_out", "Removed by adjustment"
        DAMAGE = "damage", "Damaged or expired"

    variant = models.ForeignKey("products.ProductVariant", on_delete=models.CASCADE, related_name="movements")
    kind = models.CharField(max_length=12, choices=Kind.choices, db_index=True)
    quantity = models.IntegerField(help_text="Positive adds stock, negative removes it.")
    balance_after = models.PositiveIntegerField()
    order_item = models.ForeignKey(
        "orders.OrderItem", null=True, blank=True, on_delete=models.PROTECT, related_name="movements"
    )
    purchase = models.ForeignKey(Purchase, null=True, blank=True, on_delete=models.PROTECT, related_name="movements")
    note = models.CharField(max_length=200, blank=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            # Second line of defence: the database itself refuses to deduct (or return)
            # the same order line twice.
            models.UniqueConstraint(fields=["order_item", "kind"], name="one_movement_per_order_line")
        ]

    def __str__(self):
        return f"{self.quantity:+d} {self.variant}"
