from django import forms
from django.utils import timezone

from core.forms import StyledFormMixin

from .models import Expense, Payment


class DatedFormMixin:
    """Money can be entered after the day it moved, but never ahead of it."""

    def clean_date(self):
        date = self.cleaned_data["date"]
        if date > timezone.localdate():
            raise forms.ValidationError("The date cannot be in the future.")
        return date


class RecordPaymentForm(StyledFormMixin, DatedFormMixin, forms.ModelForm):
    date = forms.DateField(label="Date received", initial=timezone.localdate)

    class Meta:
        model = Payment
        fields = ["amount", "method", "date", "reference", "evidence", "note"]
        help_texts = {"evidence": "Optional teller or screenshot: JPG, PNG, WEBP or PDF, up to 5 MB."}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["evidence"].widget.attrs["accept"] = "image/jpeg,image/png,image/webp,application/pdf"


class ExpenseForm(StyledFormMixin, DatedFormMixin, forms.ModelForm):
    class Meta:
        model = Expense
        fields = ["date", "category", "description", "amount", "method"]
