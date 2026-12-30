import secrets

from django import forms
from django.db import transaction
from django.forms import inlineformset_factory
from django.utils import timezone

from accounts.models import StaffProfile, User
from accounts.permissions import PERMISSIONS, ROLE_CHOICES
from core.choices import Method
from core.forms import StyledFormMixin
from inventory.models import Purchase, StockMovement, Supplier, SupplierPayment
from orders.models import Order
from payments.forms import DatedFormMixin
from products.models import Brand, BulkDiscount, Category, Product, ProductVariant


class ProductForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = Product
        fields = ["name", "category", "brand", "is_active"]
        labels = {"name": "Item name"}


class VariantForm(StyledFormMixin, forms.ModelForm):
    opening_stock = forms.IntegerField(min_value=0, required=False, label="Opening stock")

    class Meta:
        model = ProductVariant
        fields = [
            "size", "unit", "pack_note", "sku", "retail_price", "wholesale_price", "min_wholesale_qty",
            "purchase_price", "promo_price", "promo_start", "promo_end", "low_stock_level", "is_active",
        ]

    def __init__(self, *args, show_cost=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["size"].widget.attrs["step"] = "any"
        self.fields["purchase_price"].required = False
        if self.instance.pk:
            del self.fields["opening_stock"]
            self.initial["size"] = self.instance.size_text
        if not show_cost:
            del self.fields["purchase_price"]

    def clean_purchase_price(self):
        return self.cleaned_data.get("purchase_price") or 0


class BaseVariantFormSet(forms.BaseInlineFormSet):
    def clean(self):
        super().clean()
        if any(self.errors):
            return
        if not any(f.cleaned_data and not f.cleaned_data.get("DELETE") for f in self.forms):
            raise forms.ValidationError("Add at least one pack size with a price.")


VariantFormSet = inlineformset_factory(
    Product, ProductVariant, form=VariantForm, formset=BaseVariantFormSet, extra=0, min_num=1, can_delete=True
)


class CategoryForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = Category
        fields = ["name", "description", "sort_order", "is_active"]


class BrandForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = Brand
        fields = ["name", "is_active"]


class BulkDiscountForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = BulkDiscount
        fields = ["variant", "min_quantity", "percent", "applies_to"]
        labels = {"variant": "Pack size", "min_quantity": "Buying at least"}

    def __init__(self, *args, product, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["variant"].queryset = product.variants.all()
        self.fields["variant"].label_from_instance = lambda v: v.pack_label


class SupplierForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = Supplier
        fields = ["name", "contact_person", "phone", "email", "address", "notes", "is_active"]


class PurchaseForm(StyledFormMixin, DatedFormMixin, forms.ModelForm):
    amount_paid_now = forms.DecimalField(
        min_value=0, max_digits=14, decimal_places=2, required=False, label="Amount paid now",
        help_text="Leave empty if you bought on credit.")
    method = forms.ChoiceField(label="Paid by", choices=Method.choices, required=False)

    class Meta:
        model = Purchase
        fields = ["supplier", "date", "supplier_invoice", "note"]

    def __init__(self, *args, may_pay, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["supplier"].queryset = Supplier.objects.filter(is_active=True)
        if not may_pay:
            del self.fields["amount_paid_now"], self.fields["method"]


class SupplierPaymentForm(StyledFormMixin, DatedFormMixin, forms.ModelForm):
    class Meta:
        model = SupplierPayment
        fields = ["amount", "method", "date", "reference", "note"]


class AdjustStockForm(StyledFormMixin, forms.Form):
    KINDS = [
        (StockMovement.Kind.ADJUST_IN, "Add stock (found or returned)"),
        (StockMovement.Kind.ADJUST_OUT, "Remove stock (count was wrong)"),
        (StockMovement.Kind.DAMAGE, "Remove damaged or expired stock"),
    ]
    kind = forms.ChoiceField(label="What happened", choices=KINDS)
    quantity = forms.IntegerField(min_value=1, max_value=1_000_000, label="Number of packs")
    note = forms.CharField(max_length=200, label="Reason")


class SaleForm(StyledFormMixin, DatedFormMixin, forms.ModelForm):
    token = forms.UUIDField(widget=forms.HiddenInput)
    date = forms.DateField(label="Sale date", initial=timezone.localdate)

    class Meta:
        model = Order
        fields = ["customer", "contact_name", "contact_phone", "contact_email", "payment_method", "delivery_fee",
                  "discount", "notes"]
        help_texts = {"customer": "Leave empty for a walk-in customer."}

    amount_received = forms.DecimalField(
        min_value=0, max_digits=14, decimal_places=2, required=False, initial=0,
        help_text="Leave at 0 for a credit sale.",
    )
    save_as_draft = forms.BooleanField(
        required=False, label="Save as draft", help_text="Keeps the sale out of stock and accounts until you record it.")
    reason = forms.CharField(max_length=200, required=False, label="Reason for special price or discount")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["contact_name"].required = False
        self.fields["delivery_fee"].required = self.fields["discount"].required = False
        self.fields["customer"].empty_label = "Walk-in customer"
        self.fields["payment_method"].label = "Paid by"

    def clean(self):
        data = super().clean()
        customer = data.get("customer")
        data["contact_name"] = data.get("contact_name") or (customer.full_name if customer else "Walk-in customer")
        data["contact_phone"] = data.get("contact_phone") or (customer.phone if customer else "")
        data["contact_email"] = data.get("contact_email") or (customer.email if customer else "")
        for name in ("delivery_fee", "discount", "amount_received"):
            data[name] = data.get(name) or 0
        if data.get("discount") and not data.get("reason"):
            self.add_error("reason", "Give a reason for the discount.")
        return data


class StaffForm(StyledFormMixin, forms.ModelForm):
    phone = forms.CharField(max_length=30, required=False)
    role = forms.ChoiceField(choices=ROLE_CHOICES)
    permissions = forms.MultipleChoiceField(
        required=False, widget=forms.CheckboxSelectMultiple,
        choices=[(code, label) for code, label, _ in PERMISSIONS],
    )

    class Meta:
        model = User
        fields = ["first_name", "last_name", "email", "phone", "role", "is_active", "permissions"]
        labels = {"is_active": "Can log in"}
        help_texts = {"is_active": "Untick this when someone leaves. Their past work stays in the records."}

    def __init__(self, *args, editor, **kwargs):
        super().__init__(*args, **kwargs)
        self.editor = editor
        self.fields["first_name"].required = True
        profile = getattr(self.instance, "staff_profile", None) if self.instance.pk else None
        if profile:
            self.initial.update(phone=profile.phone, role=profile.role, permissions=profile.permissions)
        self.permission_rows = [
            {"code": code, "label": label, "hint": hint, "allowed": editor.can(code)} for code, label, hint in PERMISSIONS
        ]

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email=email).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("Another account already uses this email.")
        return email

    def clean_permissions(self):
        """Nobody can hand out, or take away, a permission they do not hold themselves."""
        chosen = set(self.cleaned_data["permissions"])
        profile = getattr(self.instance, "staff_profile", None) if self.instance.pk else None
        current = set(profile.permissions) if profile else set()
        beyond = {p for p in chosen ^ current if not self.editor.can(p)}
        if beyond:
            raise forms.ValidationError("You can only change permissions that you have yourself.")
        return sorted(chosen)

    @transaction.atomic
    def save(self, commit=True):
        user = super().save(commit=False)
        user.is_staff = True
        if not user.pk:
            user.set_password(secrets.token_urlsafe(32))  # replaced through the set-password link
        user.save()
        StaffProfile.objects.update_or_create(user=user, defaults={
            "role": self.cleaned_data["role"], "phone": self.cleaned_data["phone"],
            "permissions": self.cleaned_data["permissions"],
        })
        return user
