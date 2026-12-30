from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone

from core.choices import Method
from core.files import PrivateStorage, evidence_path, validate_evidence
from core.models import TimeStampedModel
from orders.models import Order


class Payment(TimeStampedModel):
    class Status(models.TextChoices):
        PENDING = "pending", "Awaiting verification"
        PAID = "paid", "Received"
        FAILED = "failed", "Rejected"
        REFUNDED = "refunded", "Refunded"

    order = models.ForeignKey(Order, on_delete=models.PROTECT, related_name="payments")
    method = models.CharField("paid by", max_length=20, choices=Method.choices)
    amount = models.DecimalField(max_digits=14, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING, db_index=True)
    reference = models.CharField("transaction reference", max_length=100, blank=True)
    evidence = models.FileField(
        "proof of payment", upload_to=evidence_path, storage=PrivateStorage(), blank=True,
        validators=[validate_evidence],
    )
    receipt_number = models.CharField(max_length=20, unique=True, null=True, blank=True, editable=False)
    paid_on = models.DateField("date received", null=True, blank=True, db_index=True)
    refunded_on = models.DateField(null=True, blank=True, editable=False)
    note = models.CharField(max_length=255, blank=True)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="payments_recorded"
    )
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="payments_reviewed"
    )

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return f"{self.get_method_display()} for {self.order}"


class Expense(TimeStampedModel):
    class Category(models.TextChoices):
        TRANSPORT = "transport", "Transport and delivery"
        RENT = "rent", "Rent"
        SALARY = "salary", "Salaries and wages"
        POWER = "power", "Electricity and fuel"
        PACKAGING = "packaging", "Packaging"
        REPAIRS = "repairs", "Repairs and maintenance"
        MARKETING = "marketing", "Marketing"
        LEVIES = "levies", "Fees, levies and taxes"
        OTHER = "other", "Other"

    date = models.DateField(default=timezone.localdate, db_index=True)
    category = models.CharField(max_length=12, choices=Category.choices)
    description = models.CharField(max_length=200)
    amount = models.DecimalField(max_digits=14, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
    method = models.CharField("paid by", max_length=20, choices=Method.choices, default=Method.CASH)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)

    class Meta:
        ordering = ["-date", "-id"]

    def __str__(self):
        return f"{self.description} ({self.amount})"
