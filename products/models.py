from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone
from django.utils.text import slugify

from core.models import TimeStampedModel


def unique_slug(instance, text):
    base = slugify(text)[:120] or "item"
    slug, n = base, 2
    while type(instance).objects.filter(slug=slug).exclude(pk=instance.pk).exists():
        slug, n = f"{base}-{n}", n + 1
    return slug


class Category(TimeStampedModel):
    name = models.CharField(max_length=80, unique=True)
    slug = models.SlugField(max_length=140, unique=True, blank=True)
    description = models.CharField(max_length=200, blank=True)
    sort_order = models.PositiveSmallIntegerField(default=0, help_text="Lower numbers come first.")
    is_active = models.BooleanField("in use", default=True)

    class Meta:
        ordering = ["sort_order", "name"]
        verbose_name_plural = "categories"

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        self.slug = self.slug or unique_slug(self, self.name)
        super().save(*args, **kwargs)


class Brand(TimeStampedModel):
    name = models.CharField(max_length=80, unique=True)
    slug = models.SlugField(max_length=140, unique=True, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        self.slug = self.slug or unique_slug(self, self.name)
        super().save(*args, **kwargs)


class Product(TimeStampedModel):
    name = models.CharField(max_length=140, db_index=True)
    slug = models.SlugField(max_length=140, unique=True, blank=True)
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name="products")
    brand = models.ForeignKey(Brand, null=True, blank=True, on_delete=models.PROTECT, related_name="products")
    is_active = models.BooleanField("in use", default=True, db_index=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        self.slug = self.slug or unique_slug(self, self.name)
        super().save(*args, **kwargs)

    @property
    def active_variants(self):
        """Packs in use, smallest first. Weights and volumes come before cartons and bags."""
        return sorted((v for v in self.variants.all() if v.is_active), key=lambda v: v.sort_key)

    @property
    def sorted_variants(self):
        return sorted(self.variants.all(), key=lambda v: v.sort_key)

class ProductVariant(TimeStampedModel):
    """One pack size of a product. Prices and stock belong here, so a 1 KG pack and a
    50 KG bag of the same flour are priced and counted separately."""

    class Unit(models.TextChoices):
        KG = "kg", "Kilograms (KG)"
        G = "g", "Grams (G)"
        L = "l", "Litres (L)"
        ML = "ml", "Millilitres (ML)"
        BAG = "bag", "Bags"
        CARTON = "carton", "Cartons"
        SACHET = "sachet", "Sachets"
        PIECE = "piece", "Pieces"
        BUCKET = "bucket", "Buckets"

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="variants")
    size = models.DecimalField(max_digits=9, decimal_places=3, default=1, validators=[MinValueValidator(Decimal("0.001"))])
    unit = models.CharField(max_length=10, choices=Unit.choices, default=Unit.KG)
    pack_note = models.CharField(max_length=60, blank=True, help_text="Optional, e.g. 12 x 500 G.")
    sku = models.CharField("stock code", max_length=40, unique=True, null=True, blank=True, help_text="Made for you if left empty.")
    retail_price = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
    wholesale_price = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True, validators=[MinValueValidator(Decimal("0.01"))]
    )
    min_wholesale_qty = models.PositiveIntegerField(
        "wholesale from (packs)", default=1, validators=[MinValueValidator(1)]
    )
    promo_price = models.DecimalField(
        "special offer price", max_digits=12, decimal_places=2, null=True, blank=True,
        validators=[MinValueValidator(Decimal("0.01"))],
    )
    promo_start = models.DateField("offer starts", null=True, blank=True)
    promo_end = models.DateField("offer ends", null=True, blank=True)
    purchase_price = models.DecimalField(
        max_digits=12, decimal_places=2, default=0, validators=[MinValueValidator(0)],
        help_text="Average cost of one pack. Recalculated when you record a purchase.",
    )
    stock = models.PositiveIntegerField(default=0)
    low_stock_level = models.PositiveIntegerField("low stock alert at", default=5)
    is_active = models.BooleanField("in use", default=True)

    class Meta:
        ordering = ["product__name", "unit", "size"]
        constraints = [
            models.UniqueConstraint(fields=["product", "size", "unit", "pack_note"], name="unique_pack_per_product"),
            models.CheckConstraint(condition=Q(stock__gte=0), name="stock_not_negative"),
            models.CheckConstraint(condition=Q(retail_price__gt=0), name="retail_price_positive"),
        ]
        indexes = [models.Index(fields=["is_active", "stock"])]

    def __str__(self):
        return f"{self.product.name}, {self.pack_label}"

    def clean(self):
        if self.wholesale_price and self.retail_price and self.wholesale_price > self.retail_price:
            raise ValidationError({"wholesale_price": "The wholesale price is higher than the retail price."})
        if self.promo_start and self.promo_end and self.promo_end < self.promo_start:
            raise ValidationError({"promo_end": "The offer ends before it starts."})

    def save(self, *args, **kwargs):
        if not self.sku:
            stem = slugify(self.product.name).replace("-", "")[:8].upper() or "ITEM"
            base = f"{stem}-{self.size_text}{self.unit}".upper()
            sku, n = base, 2
            while ProductVariant.objects.filter(sku=sku).exclude(pk=self.pk).exists():
                sku, n = f"{base}-{n}", n + 1
            self.sku = sku
        super().save(*args, **kwargs)

    @property
    def sort_key(self):
        factor = {"g": 1, "ml": 1, "kg": 1000, "l": 1000}.get(self.unit)
        return (0, self.size * factor) if factor else (1, self.retail_price)

    @property
    def size_text(self):
        return f"{Decimal(self.size).normalize():f}"

    @property
    def pack_label(self):
        if self.unit in ("kg", "g", "l", "ml"):
            text = f"{self.size_text} {self.unit.upper()}"
        else:
            text = f"{self.size_text} {self.unit}" + ("" if Decimal(self.size) == 1 else "s")
        return f"{text} ({self.pack_note})" if self.pack_note else text

    @property
    def is_low(self):
        return self.stock <= self.low_stock_level

    @property
    def promo_active(self):
        today = timezone.localdate()
        return bool(
            self.promo_price
            and (not self.promo_start or self.promo_start <= today)
            and (not self.promo_end or self.promo_end >= today)
        )

    @property
    def current_price(self):
        """The normal selling price today, for one pack."""
        return min(self.retail_price, self.promo_price) if self.promo_active else self.retail_price

    @property
    def stock_value(self):
        return self.stock * self.purchase_price


class BulkDiscount(models.Model):
    """Percentage off when a customer buys at least `min_quantity` of one pack size."""

    class AppliesTo(models.TextChoices):
        ALL = "all", "Everyone"
        RETAIL = "retail", "Retail customers"
        WHOLESALE = "wholesale", "Wholesale customers"

    variant = models.ForeignKey(ProductVariant, on_delete=models.CASCADE, related_name="bulk_discounts")
    min_quantity = models.PositiveIntegerField(validators=[MinValueValidator(2)])
    percent = models.DecimalField(
        "discount (%)", max_digits=5, decimal_places=2,
        validators=[MinValueValidator(Decimal("0.01")), MaxValueValidator(99)],
    )
    applies_to = models.CharField(max_length=10, choices=AppliesTo.choices, default=AppliesTo.ALL)

    class Meta:
        ordering = ["variant", "min_quantity"]
        constraints = [
            models.UniqueConstraint(fields=["variant", "min_quantity", "applies_to"], name="unique_bulk_tier")
        ]

    def __str__(self):
        return f"{self.percent}% off {self.min_quantity}+ of {self.variant}"


class CustomerPrice(TimeStampedModel):
    """A price agreed with one customer for one pack size."""

    customer = models.ForeignKey("customers.CustomerProfile", on_delete=models.CASCADE, related_name="custom_prices")
    variant = models.ForeignKey(ProductVariant, on_delete=models.CASCADE, related_name="custom_prices")
    price = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
    valid_until = models.DateField(null=True, blank=True, help_text="Leave empty if there is no end date.")
    note = models.CharField(max_length=140, blank=True)

    class Meta:
        ordering = ["variant__product__name"]
        constraints = [models.UniqueConstraint(fields=["customer", "variant"], name="one_price_per_customer_pack")]

    def __str__(self):
        return f"{self.customer}: {self.variant}"

    @property
    def is_current(self):
        return not self.valid_until or self.valid_until >= timezone.localdate()


class PriceAudit(models.Model):
    """Every change to a price, and every price overridden on an order."""

    variant = models.ForeignKey(ProductVariant, on_delete=models.CASCADE, related_name="price_history")
    order = models.ForeignKey("orders.Order", null=True, blank=True, on_delete=models.CASCADE, related_name="price_overrides")
    customer = models.ForeignKey("customers.CustomerProfile", null=True, blank=True, on_delete=models.SET_NULL)
    field = models.CharField(max_length=40)
    old_value = models.DecimalField(max_digits=12, decimal_places=2, null=True)
    new_value = models.DecimalField(max_digits=12, decimal_places=2, null=True)
    reason = models.CharField(max_length=200, blank=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return f"{self.variant} {self.field}: {self.old_value} to {self.new_value}"
