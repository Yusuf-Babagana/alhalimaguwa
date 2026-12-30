from django import forms

from .files import clean_image
from .models import BusinessSettings


class StyledFormMixin:
    """Adds Bootstrap classes and phone-friendly inputs to every field."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            widget = field.widget
            if isinstance(widget, (forms.CheckboxInput, forms.CheckboxSelectMultiple, forms.RadioSelect)):
                css = "form-check-input"
            elif isinstance(widget, (forms.Select, forms.SelectMultiple)):
                css = "form-select"
            else:
                css = "form-control"
            widget.attrs["class"] = f"{widget.attrs.get('class', '')} {css}".strip()
            if isinstance(widget, forms.Textarea) and str(widget.attrs.get("rows")) == "10":  # Django's default
                widget.attrs["rows"] = 3
            if isinstance(field, forms.ModelChoiceField) and field.empty_label == "---------":
                field.empty_label = "Choose one" if field.required else "None"
            if isinstance(field, forms.DateField):
                field.widget = forms.DateInput(format="%Y-%m-%d", attrs={**widget.attrs, "type": "date"})
            if isinstance(field, forms.DecimalField):
                widget.attrs.setdefault("inputmode", "decimal")


class BusinessSettingsForm(StyledFormMixin, forms.ModelForm):
    SECTIONS = [
        ("Business details", ["name", "tagline", "logo"]),
        ("Contact", ["phone", "whatsapp", "email", "address"]),
        ("Currency and tax", ["currency_symbol", "tax_enabled", "tax_name", "tax_rate"]),
        ("Opening balances", ["opening_cash", "opening_bank"]),
        ("Invoices and receipts", ["bank_name", "bank_account_name", "bank_account_number", "invoice_note"]),
    ]

    class Meta:
        model = BusinessSettings
        exclude = ["updated_at"]
        widgets = {"tax_rate": forms.NumberInput()}

    def sections(self):
        return [(title, [self[name] for name in names]) for title, names in self.SECTIONS]

    def clean_logo(self):
        logo = self.cleaned_data.get("logo")
        return clean_image(logo, 600) if logo and "logo" in self.changed_data else logo
