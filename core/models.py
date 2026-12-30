from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models, transaction

from .files import public_image_path, validate_image
from .state import current_settings


class TimeStampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class BusinessSettings(models.Model):
    """One row holding everything the owner can change about the business."""

    name = models.CharField("business name", max_length=120, default="Alh. MOHD ALI ENTERPRISES")
    tagline = models.CharField(max_length=160, blank=True, default="Wholesale and retail bakery ingredients")
    logo = models.ImageField(upload_to=public_image_path, blank=True, validators=[validate_image])

    phone = models.CharField(max_length=30, blank=True)
    whatsapp = models.CharField(
        "WhatsApp number", max_length=30, blank=True, help_text="For example 08012345678 or +2348012345678."
    )
    email = models.EmailField(blank=True)
    address = models.TextField(blank=True, default="Minna, Niger State")
    currency_symbol = models.CharField(max_length=5, default="₦")
    tax_enabled = models.BooleanField("charge tax on sales", default=False)
    tax_name = models.CharField(max_length=20, default="VAT")
    tax_rate = models.DecimalField(
        "tax rate (%)",
        max_digits=5,
        decimal_places=2,
        default=0,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
    )

    bank_name = models.CharField(max_length=80, blank=True)
    bank_account_name = models.CharField("account name", max_length=120, blank=True)
    bank_account_number = models.CharField("account number", max_length=20, blank=True)
    opening_cash = models.DecimalField(
        "cash in hand when you started these books", max_digits=14, decimal_places=2, default=0)
    opening_bank = models.DecimalField(
        "money in the bank when you started these books", max_digits=14, decimal_places=2, default=0)
    invoice_note = models.CharField(max_length=255, blank=True, default="Thank you for your business.")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name_plural = "business settings"

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)
        current_settings.set(None)

    def delete(self, *args, **kwargs):
        raise ValidationError("Business settings cannot be deleted.")

    @classmethod
    def load(cls):
        """Return the settings row, remembering it for the rest of the request."""
        holder = current_settings.get()
        if holder and "value" in holder:
            return holder["value"]
        obj, _ = cls.objects.get_or_create(pk=1)
        if holder is not None:
            holder["value"] = obj
        return obj

    @property
    def bank_ready(self):
        return bool(self.bank_name and self.bank_account_number)

class ActivityLog(models.Model):
    """Who did what in the dashboard. Rows are only ever added."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    action = models.CharField(max_length=60, db_index=True)
    description = models.CharField(max_length=400)
    url = models.CharField(max_length=200, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return self.description


class NumberSequence(models.Model):
    """Counters for invoice, receipt and purchase numbers, so none is ever used twice."""

    key = models.CharField(max_length=40, unique=True)
    last_value = models.PositiveIntegerField(default=0)

    @classmethod
    def next(cls, key):
        with transaction.atomic():
            cls.objects.get_or_create(key=key)
            row = cls.objects.select_for_update().get(key=key)
            row.last_value += 1
            row.save(update_fields=["last_value"])
            return row.last_value
