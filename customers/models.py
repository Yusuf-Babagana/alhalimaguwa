from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import F, Sum
from django.urls import reverse

from core.models import TimeStampedModel


class CustomerProfile(TimeStampedModel):
    """A customer the business sells to. Customers do not log in."""

    class Type(models.TextChoices):
        RETAIL = "retail", "Retail"
        WHOLESALE = "wholesale", "Wholesale"

    full_name = models.CharField(max_length=120, db_index=True)
    business_name = models.CharField(max_length=140, blank=True)
    phone = models.CharField(max_length=30, db_index=True)
    email = models.EmailField(blank=True)
    customer_type = models.CharField(max_length=10, choices=Type.choices, default=Type.RETAIL, db_index=True)
    discount_percent = models.DecimalField(
        "special discount (%)",
        max_digits=5,
        decimal_places=2,
        default=0,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
        help_text="Taken off this customer's normal price on every product.",
    )
    address = models.CharField(max_length=255, blank=True)
    notes = models.TextField(blank=True, help_text="For your own records. Not printed on invoices.")

    class Meta:
        ordering = ["full_name"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(discount_percent__gte=0, discount_percent__lte=100),
                name="customer_discount_0_100",
            )
        ]

    def __str__(self):
        return f"{self.full_name} ({self.business_name})" if self.business_name else self.full_name

    def get_absolute_url(self):
        return reverse("dashboard:customer_detail", args=[self.pk])

    @property
    def is_wholesale(self):
        return self.customer_type == self.Type.WHOLESALE

    @property
    def outstanding_balance(self):
        total = self.orders.owing().aggregate(owed=Sum(F("total") - F("amount_paid")))["owed"]
        return total or 0
