from django.db import models
from django.utils import timezone

from core.models import NumberSequence


class Invoice(models.Model):
    """The numbered document for a confirmed order. Amounts are read from the order,
    which can no longer be edited once it is confirmed."""

    order = models.OneToOneField("orders.Order", on_delete=models.PROTECT, related_name="invoice")
    number = models.CharField(max_length=20, unique=True, editable=False)
    date = models.DateField(default=timezone.localdate)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-id"]

    def __str__(self):
        return self.number

    @classmethod
    def for_order(cls, order):
        existing = cls.objects.filter(order=order).first()
        if existing:
            return existing
        date = order.sale_date or timezone.localdate()
        number = f"INV-{date.year}-{NumberSequence.next(f'invoice-{date.year}'):05d}"
        return cls.objects.create(order=order, number=number, date=date)
