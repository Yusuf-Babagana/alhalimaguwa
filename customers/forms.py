from django import forms

from core.forms import StyledFormMixin
from products.models import CustomerPrice

from .models import CustomerProfile


class CustomerForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = CustomerProfile
        fields = ["full_name", "business_name", "phone", "email", "address", "customer_type", "discount_percent", "notes"]
        labels = {"full_name": "Customer name"}


class CustomerPriceForm(StyledFormMixin, forms.ModelForm):
    class Meta:
        model = CustomerPrice
        fields = ["variant", "price", "valid_until", "note"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["variant"].label = "Item and pack"
        self.fields["variant"].queryset = self.fields["variant"].queryset.filter(is_active=True).select_related("product")
