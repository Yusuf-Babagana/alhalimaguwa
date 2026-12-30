import secrets
import uuid
from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import F, Q
from django.urls import reverse
from django.utils import timezone

from core.choices import Method
from core.models import TimeStampedModel

REFERENCE_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"  # no 0/O or 1/I to misread


def new_reference():
    code = "".join(secrets.choice(REFERENCE_ALPHABET) for _ in range(6))
    return f"SAL-{timezone.localdate():%y%m%d}-{code}"


class OrderQuerySet(models.QuerySet):
    def sales(self):
        """Orders that count as sales: confirmed and not cancelled."""
        return self.filter(stock_deducted=True)

    def owing(self):
        return self.sales().filter(total__gt=F("amount_paid"))


class Order(TimeStampedModel):
    class Status(models.TextChoices):
        PENDING = "pending", "Draft"
        CONFIRMED = "confirmed", "Recorded"
        CANCELLED = "cancelled", "Void"

    class PaymentStatus(models.TextChoices):
        UNPAID = "unpaid", "Unpaid"
        PENDING = "pending", "Awaiting verification"
        PARTIAL = "partial", "Partly paid"
        PAID = "paid", "Paid"
        FAILED = "failed", "Payment rejected"
        REFUNDED = "refunded", "Refunded"

    PaymentMethod = Method

    reference = models.CharField(max_length=24, unique=True, default=new_reference, editable=False)
    checkout_token = models.UUIDField(unique=True, default=uuid.uuid4, editable=False)
    customer = models.ForeignKey(
        "customers.CustomerProfile", null=True, blank=True, on_delete=models.PROTECT, related_name="orders"
    )
    customer_type = models.CharField(
        max_length=10, choices=[("retail", "Retail"), ("wholesale", "Wholesale")], default="retail", db_index=True
    )

    contact_name = models.CharField("customer name", max_length=120)
    contact_phone = models.CharField("phone number", max_length=30, blank=True)
    contact_email = models.EmailField("email", blank=True)
    notes = models.TextField(max_length=1000, blank=True)

    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING, db_index=True)
    payment_method = models.CharField(max_length=20, choices=Method.choices, default=Method.CASH)
    payment_status = models.CharField(
        max_length=10, choices=PaymentStatus.choices, default=PaymentStatus.UNPAID, db_index=True
    )

    subtotal = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    discount = models.DecimalField(max_digits=14, decimal_places=2, default=0, validators=[MinValueValidator(0)])
    delivery_fee = models.DecimalField("transport charge", max_digits=12, decimal_places=2, default=0, validators=[MinValueValidator(0)])
    tax_name = models.CharField(max_length=20, blank=True)
    tax_rate = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    tax_amount = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    total = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    amount_paid = models.DecimalField(max_digits=14, decimal_places=2, default=0)

    # True while this order's goods are out of stock. Changed only inside a locked transaction.
    stock_deducted = models.BooleanField(default=False, db_index=True, editable=False)
    sale_date = models.DateField(null=True, blank=True, db_index=True, editable=False)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="orders_recorded"
    )

    objects = OrderQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["created_at"]), models.Index(fields=["stock_deducted", "sale_date"])]
        constraints = [
            models.CheckConstraint(
                condition=Q(discount__gte=0, delivery_fee__gte=0, total__gte=0, amount_paid__gte=0),
                name="order_amounts_not_negative",
            )
        ]

    def __str__(self):
        return self.reference

    def get_absolute_url(self):
        return reverse("dashboard:order_detail", args=[self.reference])

    @property
    def balance(self):
        if self.status == self.Status.CANCELLED:
            return Decimal("0")
        return max(self.total - self.amount_paid, Decimal("0"))

    @property
    def refund_due(self):
        return self.amount_paid if self.status == self.Status.CANCELLED else Decimal("0")

    @property
    def is_pending(self):
        return self.status == self.Status.PENDING

    @property
    def next_statuses(self):
        """A draft can be recorded or voided. A recorded sale can only be voided."""
        return {
            self.Status.PENDING: [self.Status.CONFIRMED, self.Status.CANCELLED],
            self.Status.CONFIRMED: [self.Status.CANCELLED],
        }.get(self.status, [])


class OrderItem(models.Model):
    """Names and prices are copied in, so later product changes never alter an old order."""

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="items")
    variant = models.ForeignKey("products.ProductVariant", on_delete=models.PROTECT, related_name="order_items")
    product_name = models.CharField(max_length=140)
    pack_label = models.CharField(max_length=100)
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    list_price = models.DecimalField(max_digits=12, decimal_places=2)
    unit_price = models.DecimalField(max_digits=12, decimal_places=2)
    cost_price = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    price_rule = models.CharField(max_length=80, blank=True)
    line_total = models.DecimalField(max_digits=14, decimal_places=2, default=0)

    class Meta:
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(fields=["order", "variant"], name="one_line_per_pack"),
            models.CheckConstraint(condition=Q(quantity__gte=1), name="order_quantity_positive"),
        ]

    def __str__(self):
        return f"{self.quantity} x {self.product_name}, {self.pack_label}"

    def save(self, *args, **kwargs):
        self.line_total = self.unit_price * self.quantity
        super().save(*args, **kwargs)


class OrderStatusHistory(models.Model):
    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="history")
    status = models.CharField(max_length=12, choices=Order.Status.choices)
    note = models.CharField(max_length=255, blank=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]
