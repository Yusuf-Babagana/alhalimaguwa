"""Figures for the dashboard and reports. Every number comes from the database.

A sale is an order that has been recorded and not voided, dated on its sale date.
Grouping by week, month and year is done here in Python on plain dates, so it works the same on
SQLite and on MySQL servers without time zone tables.
"""
from datetime import date, timedelta
from decimal import Decimal

from django.db.models import Count, DecimalField, F, Max, Q, Sum
from django.db.models.functions import Coalesce

from inventory.models import Purchase
from orders.models import Order, OrderItem
from payments.models import Expense
from products.models import ProductVariant

ZERO = Decimal("0")
MONEY = DecimalField(max_digits=20, decimal_places=2)


def sales_between(start, end, customer_type=""):
    orders = Order.objects.sales().filter(sale_date__range=(start, end))
    return orders.filter(customer_type=customer_type) if customer_type else orders


def goods_cost(start, end, customer_type=""):
    items = OrderItem.objects.filter(order__in=sales_between(start, end, customer_type).order_by())
    return items.aggregate(s=Sum(F("quantity") * F("cost_price"), output_field=MONEY))["s"] or ZERO


def sales_summary(start, end, customer_type=""):
    data = sales_between(start, end, customer_type).aggregate(
        orders=Count("id"), total=Coalesce(Sum("total"), ZERO, output_field=MONEY),
        paid=Coalesce(Sum("amount_paid"), ZERO, output_field=MONEY),
        tax=Coalesce(Sum("tax_amount"), ZERO, output_field=MONEY),
        discount=Coalesce(Sum("discount"), ZERO, output_field=MONEY),
        delivery=Coalesce(Sum("delivery_fee"), ZERO, output_field=MONEY),
    )
    data["cost"] = goods_cost(start, end, customer_type)
    data["gross"] = data["total"] - data["tax"] - data["cost"]
    data["average"] = data["total"] / data["orders"] if data["orders"] else ZERO
    return data


def _bucket(day, step):
    if step == "week":
        return day - timedelta(days=day.weekday())
    if step == "month":
        return day.replace(day=1)
    if step == "year":
        return date(day.year, 1, 1)
    return day


def _next(day, step):
    if step == "week":
        return day + timedelta(days=7)
    if step == "month":
        return date(day.year + day.month // 12, day.month % 12 + 1, 1)
    if step == "year":
        return date(day.year + 1, 1, 1)
    return day + timedelta(days=1)


def _label(day, step):
    return {"day": f"{day.day} {day:%b}", "week": f"Week of {day.day} {day:%b}", "month": f"{day:%b %Y}",
            "year": f"{day.year}"}[step]


def bucket_sales(start, end, step, customer_type=""):
    """One row per day, week, month or year, including the empty ones."""
    rows, day = {}, _bucket(start, step)
    while day <= end:
        rows[day] = {"date": day, "label": _label(day, step), "orders": 0, "total": ZERO, "paid": ZERO}
        day = _next(day, step)
    daily = (sales_between(start, end, customer_type).order_by().values("sale_date")
             .annotate(n=Count("id"), t=Sum("total"), p=Sum("amount_paid")))
    for entry in daily:
        row = rows[_bucket(entry["sale_date"], step)]
        row["orders"] += entry["n"]
        row["total"] += entry["t"]
        row["paid"] += entry["p"]
    return list(rows.values())


def product_sales(start, end, customer_type=""):
    """Best sellers first, by value."""
    return (
        OrderItem.objects.filter(order__in=sales_between(start, end, customer_type).order_by()).order_by()
        .values("variant_id", "product_name", "pack_label")
        .annotate(sold=Sum("quantity"), revenue=Sum("line_total", output_field=MONEY),
                  cost=Sum(F("quantity") * F("cost_price"), output_field=MONEY))
        .order_by("-revenue", "product_name")
    )


def slow_products(start, end):
    """Packs still in stock, those that sold least in the period first."""
    when = Q(order_items__order__stock_deducted=True)
    return (
        ProductVariant.objects.filter(is_active=True, stock__gt=0).select_related("product")
        .annotate(
            sold=Coalesce(Sum("order_items__quantity", filter=when & Q(order_items__order__sale_date__range=(start, end))), 0),
            last_sold=Max("order_items__order__sale_date", filter=when),
        ).order_by("sold", "-stock", "product__name")
    )


def customer_sales(start, end, customer_type=""):
    return (
        sales_between(start, end, customer_type).filter(customer__isnull=False).order_by()
        .values("customer_id", "customer__full_name", "customer__business_name", "customer__customer_type")
        .annotate(orders=Count("id"), total=Sum("total"), paid=Sum("amount_paid"), last=Max("sale_date"))
        .order_by("-total")
    )


def inventory_value():
    return ProductVariant.objects.aggregate(s=Sum(F("stock") * F("purchase_price"), output_field=MONEY))["s"] or ZERO


def outstanding_orders():
    return Order.objects.owing().select_related("customer").order_by("sale_date", "id")


def outstanding_total():
    return Order.objects.owing().aggregate(s=Sum(F("total") - F("amount_paid"), output_field=MONEY))["s"] or ZERO


def expenses_by_category(start, end):
    names = dict(Expense.Category.choices)
    rows = (Expense.objects.filter(date__range=(start, end)).order_by().values("category")
            .annotate(total=Sum("amount"), n=Count("id")).order_by("-total"))
    return [{"name": names[r["category"]], "total": r["total"], "count": r["n"]} for r in rows]


def unpaid_purchases():
    return Purchase.objects.filter(total__gt=F("amount_paid")).select_related("supplier").order_by("date", "id")


def payable_total():
    return Purchase.objects.filter(total__gt=F("amount_paid")).aggregate(
        s=Sum(F("total") - F("amount_paid"), output_field=MONEY))["s"] or ZERO
