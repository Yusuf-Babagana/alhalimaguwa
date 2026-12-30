from datetime import timedelta

from django.db.models import F, Sum
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone

from accounts.permissions import staff_required
from core.models import BusinessSettings
from orders.models import Order
from products.models import Product, ProductVariant
from reports import books
from reports.queries import bucket_sales, inventory_value, outstanding_total, payable_total


def _setup_steps(user):
    """What a new business still has to fill in. The panel disappears once all is done."""
    if not user.can("manage_settings"):
        return []
    business = BusinessSettings.load()
    settings_url = reverse("dashboard:settings")
    steps = [
        ("Set your business name and address", business.name != "Bakery Ingredients Supply" and business.address, settings_url),
        ("Add your phone number", business.phone, settings_url),
        ("Add your bank account for invoices", business.bank_ready, settings_url),
        ("Add your first item", Product.objects.exists(), reverse("dashboard:product_add")),
    ]
    return [] if all(done for _, done, _ in steps) else steps


@staff_required()
def home(request):
    user, today = request.user, timezone.localdate()
    month = today.replace(day=1)
    symbol = BusinessSettings.load().currency_symbol
    context = {"steps": _setup_steps(user), "today": today, "month_start": month}
    if user.can("view_finance"):
        money_in, money_out = books.totals(month, today)
        sales = Order.objects.sales()
        days = bucket_sales(today - timedelta(days=29), today, "day")
        months = []
        first = month
        for _ in range(6):
            last = (first + timedelta(days=32)).replace(day=1) - timedelta(days=1)
            months.insert(0, (first, *books.totals(first, min(last, today))))
            first = (first - timedelta(days=1)).replace(day=1)
        context.update(
            money_in=money_in, money_out=money_out, balance=books.balance_on(today),
            cash_balance=books.balance_on(today, "cash"), bank_balance=books.balance_on(today, "bank"),
            sales_today=sales.filter(sale_date=today).aggregate(s=Sum("total"))["s"] or 0,
            sales_month=sales.filter(sale_date__range=(month, today)).aggregate(s=Sum("total"))["s"] or 0,
            receivables=outstanding_total(), payables=payable_total(), stock_value=inventory_value(),
            chart_days={"labels": [d["label"] for d in days], "values": [float(d["total"]) for d in days], "symbol": symbol},
            chart_flow={"labels": [f"{m:%b %Y}" for m, _, _ in months], "symbol": symbol,
                        "series": [{"name": "Money in", "values": [float(i) for _, i, _ in months]},
                                   {"name": "Money out", "values": [float(o) for _, _, o in months]}]},
        )
    if user.can("view_orders"):
        context.update(recent=Order.objects.order_by("-created_at")[:7],
                       drafts=Order.objects.filter(status="pending").count())
    if user.can("view_inventory"):
        low = ProductVariant.objects.filter(
            is_active=True, product__is_active=True, stock__lte=F("low_stock_level")
        ).select_related("product")
        context.update(low_total=low.count(), low_stock=low.order_by("stock")[:7])
    return render(request, "dashboard/home.html", context)
