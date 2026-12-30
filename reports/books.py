"""The cash book and account statements. Every figure is read from the records themselves.

Money in  : receipts from customers, on the day the money arrived.
Money out : refunds to customers, expenses, and payments to suppliers.
"""
from decimal import Decimal

from django.db.models import Sum
from django.urls import reverse

from core.choices import Method
from core.models import BusinessSettings
from inventory.models import SupplierPayment
from payments.models import Expense, Payment

ZERO = Decimal("0")
ACCOUNTS = [("", "Cash and bank"), ("cash", "Cash only"), ("bank", "Bank only")]
RECEIVED = [Payment.Status.PAID, Payment.Status.REFUNDED]  # a refunded receipt did arrive, then left again


def _by_account(queryset, account):
    if account == "cash":
        return queryset.filter(method=Method.CASH)
    if account == "bank":
        return queryset.exclude(method=Method.CASH)
    return queryset


def _sources(account):
    """(queryset, date field, direction) for each kind of money movement."""
    return {
        "receipt": (_by_account(Payment.objects.filter(status__in=RECEIVED), account), "paid_on", 1),
        "refund": (_by_account(Payment.objects.filter(status=Payment.Status.REFUNDED), account), "refunded_on", -1),
        "expense": (_by_account(Expense.objects.all(), account), "date", -1),
        "supplier": (_by_account(SupplierPayment.objects.all(), account), "date", -1),
    }


def opening_figure(account=""):
    business = BusinessSettings.load()
    return {"cash": business.opening_cash, "bank": business.opening_bank}.get(
        account, business.opening_cash + business.opening_bank)


def balance_before(day, account=""):
    total = opening_figure(account)
    for queryset, field, sign in _sources(account).values():
        total += sign * (queryset.filter(**{f"{field}__lt": day}).aggregate(s=Sum("amount"))["s"] or ZERO)
    return total


def balance_on(day, account=""):
    total = opening_figure(account)
    for queryset, field, sign in _sources(account).values():
        total += sign * (queryset.filter(**{f"{field}__lte": day}).aggregate(s=Sum("amount"))["s"] or ZERO)
    return total


def totals(start, end, account=""):
    """(money in, money out) between two dates."""
    money_in = money_out = ZERO
    for queryset, field, sign in _sources(account).values():
        value = queryset.filter(**{f"{field}__range": (start, end)}).aggregate(s=Sum("amount"))["s"] or ZERO
        if sign > 0:
            money_in += value
        else:
            money_out += value
    return money_in, money_out


def cash_book(start, end, account=""):
    """Entries oldest first, each with the balance after it."""
    sources = _sources(account)
    rows = []

    def take(kind, related=()):
        queryset, field, sign = sources[kind]
        for item in queryset.filter(**{f"{field}__range": (start, end)}).select_related(*related):
            yield item, getattr(item, field), sign

    def add(item, day, sign, kind, details, reference, url):
        rows.append({"date": day, "kind": kind, "details": details, "reference": reference, "url": url,
                     "method": item.get_method_display(), "in": item.amount if sign > 0 else ZERO,
                     "out": item.amount if sign < 0 else ZERO, "order": (day, item.created_at, sign < 0)})

    for p, day, sign in take("receipt", ["order"]):
        add(p, day, sign, "Receipt", p.order.contact_name, p.receipt_number or p.order.reference, p.order.get_absolute_url())
    for p, day, sign in take("refund", ["order"]):
        add(p, day, sign, "Refund", p.order.contact_name, p.receipt_number or p.order.reference, p.order.get_absolute_url())
    for e, day, sign in take("expense"):
        add(e, day, sign, "Expense", f"{e.get_category_display()}: {e.description}", "", "")
    for p, day, sign in take("supplier", ["purchase__supplier"]):
        add(p, day, sign, "Supplier", p.purchase.supplier.name, p.purchase.number,
            reverse("dashboard:purchase_detail", args=[p.purchase_id]))

    rows.sort(key=lambda row: row["order"])
    balance = balance_before(start, account)
    for row in rows:
        balance += row["in"] - row["out"]
        row["balance"] = balance
    return rows


def _statement(entries, start, end):
    """`entries` is [(date, sort, description, reference, charge, paid)] over all time."""
    opening = sum((charge - paid for day, _, _, _, charge, paid in entries if day < start), ZERO)
    rows, balance = [], opening
    for day, _, description, reference, charge, paid in sorted(
            (e for e in entries if start <= e[0] <= end), key=lambda e: (e[0], e[1])):
        balance += charge - paid
        rows.append({"date": day, "description": description, "reference": reference,
                     "charge": charge, "paid": paid, "balance": balance})
    return {"opening": opening, "rows": rows, "closing": balance,
            "charged": sum((r["charge"] for r in rows), ZERO), "settled": sum((r["paid"] for r in rows), ZERO)}


def customer_statement(customer, start, end):
    entries = []
    for order in customer.orders.sales().select_related("invoice"):
        number = order.invoice.number if hasattr(order, "invoice") else order.reference
        entries.append((order.sale_date, 0, "Sale", number, order.total, ZERO))
    for p in Payment.objects.filter(order__customer=customer, status__in=RECEIVED).select_related("order"):
        entries.append((p.paid_on, 1, f"Payment, {p.get_method_display().lower()}", p.receipt_number or "", ZERO, p.amount))
        if p.status == Payment.Status.REFUNDED and p.refunded_on:
            entries.append((p.refunded_on, 2, "Refund", p.receipt_number or "", p.amount, ZERO))
    return _statement(entries, start, end)


def supplier_statement(supplier, start, end):
    entries = [(p.date, 0, "Purchase", p.number, p.total, ZERO) for p in supplier.purchases.all()]
    for p in SupplierPayment.objects.filter(purchase__supplier=supplier).select_related("purchase"):
        entries.append((p.date, 1, f"Payment, {p.get_method_display().lower()}",
                        p.reference or p.purchase.number, ZERO, p.amount))
    return _statement(entries, start, end)
