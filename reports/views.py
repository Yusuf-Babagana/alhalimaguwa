from datetime import timedelta

from django.db.models import F
from django.shortcuts import render
from django.utils import timezone

from accounts.permissions import staff_required
from core.models import BusinessSettings
from core.utils import csv_response
from dashboard.views.common import page_of, parse_date
from products.models import ProductVariant

from . import books, queries

PERIODS = [("today", "Today"), ("week", "This week"), ("month", "This month"), ("last30", "Last 30 days"),
           ("year", "This year"), ("custom", "Choose dates")]
STEPS = [("day", "Daily"), ("week", "Weekly"), ("month", "Monthly"), ("year", "Annual")]


def read_period(request, default="last30"):
    """Work out the date range, and pass back what the filter bar needs to show it."""
    today = timezone.localdate()
    period = request.GET.get("period", default)
    start, end = parse_date(request.GET.get("from")), parse_date(request.GET.get("to"))
    if period == "custom" and (start or end):
        end = min(end or today, today + timedelta(days=366))
        start = start or end
        start, end = min(start, end), max(start, end)
        start = max(start, end - timedelta(days=3660))
    else:
        start, end = {
            "today": today,
            "week": today - timedelta(days=today.weekday()),
            "month": today.replace(day=1),
            "year": today.replace(month=1, day=1),
        }.get(period, today - timedelta(days=29)), today
        if period not in dict(PERIODS) or period == "custom":
            period = "last30"
    kind = request.GET.get("type", "")
    return {"start": start, "end": end, "period": period, "periods": PERIODS,
            "type": kind if kind in ("retail", "wholesale") else "", "uses_period": True, "uses_type": True}


def _name(prefix, ctx):
    return f"{prefix}-{ctx['start']}-to-{ctx['end']}"


@staff_required("view_finance")
def sales(request):
    ctx = read_period(request)
    span = (ctx["end"] - ctx["start"]).days
    step = request.GET.get("step")
    if step not in dict(STEPS):
        step = "day" if span <= 62 else "month"
    if step == "day" and span > 400:
        step = "month"
    rows = queries.bucket_sales(ctx["start"], ctx["end"], step, ctx["type"])
    if request.GET.get("export"):
        return csv_response(_name("sales", ctx), ["Period starting", "Number of sales", "Sales", "Paid", "Outstanding"],
                            [(r["date"], r["orders"], r["total"], r["paid"], r["total"] - r["paid"]) for r in rows])
    ctx.update(
        title="Sales", rows=rows[::-1], summary=queries.sales_summary(ctx["start"], ctx["end"], ctx["type"]),
        retail=queries.sales_summary(ctx["start"], ctx["end"], "retail"),
        wholesale=queries.sales_summary(ctx["start"], ctx["end"], "wholesale"), step=step, steps=STEPS,
        chart={"labels": [r["label"] for r in rows], "values": [float(r["total"]) for r in rows],
               "symbol": BusinessSettings.load().currency_symbol},
    )
    return render(request, "dashboard/reports/sales.html", ctx)


@staff_required("view_finance")
def products(request):
    ctx = read_period(request)
    view = "slow" if request.GET.get("view") == "slow" else "best"
    if view == "best":
        rows = list(queries.product_sales(ctx["start"], ctx["end"], ctx["type"]))
        for row in rows:
            row["profit"] = row["revenue"] - row["cost"]
        if request.GET.get("export"):
            return csv_response(_name("best-selling", ctx), ["Product", "Pack", "Quantity sold", "Sales", "Cost", "Profit"],
                                [(r["product_name"], r["pack_label"], r["sold"], r["revenue"], r["cost"], r["profit"]) for r in rows])
    else:
        ctx["uses_type"] = False
        rows = queries.slow_products(ctx["start"], ctx["end"])
        if request.GET.get("export"):
            return csv_response(_name("slow-moving", ctx), ["Product", "Pack", "In stock", "Sold in period", "Last sold", "Stock value"],
                                [(v.product.name, v.pack_label, v.stock, v.sold, v.last_sold or "Never", v.stock_value) for v in rows])
    ctx.update(title="Items", view=view, page=page_of(request, rows, 40))
    return render(request, "dashboard/reports/products.html", ctx)


@staff_required("view_finance")
def stock(request):
    low = request.GET.get("view") == "low"
    packs = ProductVariant.objects.filter(is_active=True).select_related("product__category")
    if low:
        packs = packs.filter(stock__lte=F("low_stock_level")).order_by("stock", "product__name")
    if request.GET.get("export"):
        return csv_response(f"{'low-stock' if low else 'stock'}-{timezone.localdate()}",
                            ["Product", "Pack", "Stock code", "Category", "In stock", "Alert level", "Average cost", "Value"],
                            [(v.product.name, v.pack_label, v.sku, v.product.category.name, v.stock, v.low_stock_level,
                              v.purchase_price, v.stock_value) for v in packs])
    return render(request, "dashboard/reports/stock.html", {
        "title": "Stock", "view": "low" if low else "all", "page": page_of(request, packs, 40),
        "value": queries.inventory_value()})


@staff_required("view_finance")
def customers(request):
    ctx = read_period(request)
    rows = queries.customer_sales(ctx["start"], ctx["end"], ctx["type"])
    if request.GET.get("export"):
        return csv_response(_name("customers", ctx), ["Customer", "Business", "Type", "Sales", "Total", "Paid", "Last sale"],
                            [(r["customer__full_name"], r["customer__business_name"], r["customer__customer_type"],
                              r["orders"], r["total"], r["paid"], r["last"]) for r in rows])
    ctx.update(title="Customers", page=page_of(request, rows, 40))
    return render(request, "dashboard/reports/customers.html", ctx)


@staff_required("view_finance")
def outstanding(request):
    rows = queries.outstanding_orders()
    today = timezone.localdate()
    if request.GET.get("export"):
        return csv_response(f"outstanding-{today}", ["Sale", "Date", "Customer", "Phone", "Total", "Paid", "Balance", "Days"],
                            [(o.reference, o.sale_date, o.contact_name, o.contact_phone, o.total, o.amount_paid, o.balance,
                              (today - o.sale_date).days) for o in rows])
    page = page_of(request, rows, 40)
    for order in page:
        order.age = (today - order.sale_date).days
    return render(request, "dashboard/reports/outstanding.html", {
        "title": "Receivables", "page": page, "total": queries.outstanding_total()})


@staff_required("view_finance")
def profit(request):
    ctx = read_period(request)
    ctx["type"], ctx["uses_type"] = "", False
    summary = queries.sales_summary(ctx["start"], ctx["end"])
    expenses = queries.expenses_by_category(ctx["start"], ctx["end"])
    spent = sum((e["total"] for e in expenses), queries.ZERO)
    net = summary["gross"] - spent
    if request.GET.get("export"):
        return csv_response(_name("profit", ctx), ["Item", "Amount"], [
            ("Sales", summary["total"]), ("Less tax collected", -summary["tax"]), ("Less cost of goods sold", -summary["cost"]),
            ("Gross profit", summary["gross"]), *[(f"Expense: {e['name']}", -e["total"]) for e in expenses],
            ("Net profit", net)])
    ctx.update(title="Profit and loss", summary=summary, expenses=expenses, spent=spent, net=net)
    return render(request, "dashboard/reports/profit.html", ctx)


@staff_required("view_finance")
def payables(request):
    rows = queries.unpaid_purchases()
    today = timezone.localdate()
    if request.GET.get("export"):
        return csv_response(f"payables-{today}", ["Purchase", "Date", "Supplier", "Total", "Paid", "Balance", "Days"],
                            [(p.number, p.date, p.supplier.name, p.total, p.amount_paid, p.balance, (today - p.date).days)
                             for p in rows])
    page = page_of(request, rows, 40)
    for purchase in page:
        purchase.age = (today - purchase.date).days
    return render(request, "dashboard/reports/payables.html", {
        "title": "Payables", "page": page, "total": queries.payable_total()})


@staff_required("view_finance")
def cash_book(request):
    ctx = read_period(request, default="month")
    account = request.GET.get("account", "")
    if account not in dict(books.ACCOUNTS):
        account = ""
    start, end = ctx["start"], ctx["end"]
    rows = books.cash_book(start, end, account)
    opening = books.balance_before(start, account)
    money_in, money_out = sum((r["in"] for r in rows), queries.ZERO), sum((r["out"] for r in rows), queries.ZERO)
    closing = opening + money_in - money_out
    if request.GET.get("export"):
        return csv_response(_name("cash-book", ctx), ["Date", "Type", "Details", "Reference", "Method", "In", "Out", "Balance"], [
            (start, "Opening balance", "", "", "", "", "", opening),
            *[(r["date"], r["kind"], r["details"], r["reference"], r["method"], r["in"], r["out"], r["balance"]) for r in rows],
            (end, "Closing balance", "", "", "", money_in, money_out, closing),
        ])
    ctx.update(rows=rows, opening=opening, closing=closing, money_in=money_in, money_out=money_out,
               account=account, accounts=books.ACCOUNTS)
    return render(request, "dashboard/reports/cash_book.html", ctx)
