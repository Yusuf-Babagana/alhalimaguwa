from django.db.models import F
from django.urls import reverse
from django.utils import timezone
from django.utils.functional import SimpleLazyObject

from .models import BusinessSettings


def site(request):
    context = {"business": SimpleLazyObject(BusinessSettings.load)}
    if request.path.startswith("/dashboard") and request.user.is_authenticated and request.user.is_staff:
        context["counts"] = _dashboard_counts(request.user)
        context["alert_total"] = sum(context["counts"].values())
        context["today"] = timezone.localdate()
        context["crumb"] = _crumb(request)
    return context


def _dashboard_counts(user):
    """The small numbers beside menu items, only for modules this person can open."""
    from orders.models import Order
    from payments.models import Payment
    from products.models import ProductVariant

    counts = {}
    if user.can("view_orders"):
        counts["orders"] = Order.objects.filter(status="pending").count()
    if user.can("verify_payments"):
        counts["payments"] = Payment.objects.filter(status="pending").count()
    if user.can("view_inventory"):
        low = ProductVariant.objects.filter(is_active=True, product__is_active=True, stock__lte=F("low_stock_level")).count()
        counts["low_stock"] = low
    return counts


# url name prefix -> (section shown in the header, url name of its list page)
SECTIONS = (
    ("dashboard:sale", "Sales", "dashboard:orders"), ("dashboard:order", "Sales", "dashboard:orders"),
    ("dashboard:customer", "Customers", "dashboard:customers"), ("dashboard:payment", "Receipts", "dashboard:payments"),
    ("dashboard:product", "Items and prices", "dashboard:products"), ("dashboard:categor", "Categories", "dashboard:categories"),
    ("dashboard:brand", "Brands", "dashboard:brands"), ("dashboard:stock", "Stock", "dashboard:stock"),
    ("dashboard:movements", "Stock movements", "dashboard:movements"), ("dashboard:purchase", "Purchases", "dashboard:purchases"),
    ("dashboard:supplier", "Suppliers", "dashboard:suppliers"), ("dashboard:expense", "Expenses", "dashboard:expenses"),
    ("dashboard:staff", "Staff", "dashboard:staff"), ("dashboard:activity", "Audit trail", "dashboard:activity"),
    ("dashboard:settings", "Settings", "dashboard:settings"), ("reports:cash_book", "Cash book", "reports:cash_book"),
    ("reports:", "Reports", "reports:sales"),
)


def _crumb(request):
    match = request.resolver_match
    name = match.view_name if match else ""
    for prefix, label, list_name in SECTIONS:
        if name.startswith(prefix):
            url = reverse(list_name)
            return {"label": label, "url": url, "deeper": request.path != url}
    return None
