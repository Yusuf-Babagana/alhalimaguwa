from django.contrib import messages
from django.db import transaction
from django.db.models import DecimalField, F, Q, Sum
from django.db.models.functions import Coalesce
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from accounts.permissions import staff_required
from core.choices import Method
from core.utils import format_money, log_activity
from inventory.models import Purchase, StockMovement, Supplier, SupplierPayment
from inventory.services import (
    InsufficientStock, SupplierPaymentError, delete_supplier_payment, move_stock, pay_supplier, receive_purchase,
)
from orders.services import OrderError
from products.models import ProductVariant
from reports import books

from ..forms import AdjustStockForm, PurchaseForm, SupplierForm, SupplierPaymentForm
from .common import page_of, parse_date, simple_form, statement_period
from .orders import _decimal, _whole, day_range, posted_lines


@staff_required("view_inventory")
def stock_list(request):
    packs = ProductVariant.objects.filter(is_active=True).select_related("product__category")
    search, level = request.GET.get("q", "").strip(), request.GET.get("level", "")
    if search:
        packs = packs.filter(Q(product__name__icontains=search) | Q(sku__icontains=search))
    if level == "low":
        packs = packs.filter(stock__lte=F("low_stock_level"))
    elif level == "out":
        packs = packs.filter(stock=0)
    return render(request, "dashboard/stock.html", {"page": page_of(request, packs, 40), "search": search, "level": level})


@staff_required("manage_inventory")
def stock_adjust(request, pk):
    variant = get_object_or_404(ProductVariant.objects.select_related("product"), pk=pk)
    form = AdjustStockForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        amount = data["quantity"] if data["kind"] == StockMovement.Kind.ADJUST_IN else -data["quantity"]
        try:
            variant = move_stock(pk, amount, data["kind"], user=request.user, note=data["note"])
        except InsufficientStock:
            form.add_error("quantity", f"There are only {variant.stock} in stock.")
        else:
            log_activity(request, "stock", f"Adjusted {variant} by {amount:+d}: {data['note']}")
            messages.success(request, f"{variant} now has {variant.stock} in stock.")
            return redirect("dashboard:stock")
    return render(request, "dashboard/stock_adjust.html", {
        "form": form, "variant": variant, "movements": variant.movements.select_related("user")[:10]})


@staff_required("view_inventory")
def movement_list(request):
    get = request.GET
    moves = StockMovement.objects.select_related("variant__product", "user", "order_item__order", "purchase")
    search, kind = get.get("q", "").strip(), get.get("kind", "")
    start, end = parse_date(get.get("from")), parse_date(get.get("to"))
    if search:
        moves = moves.filter(Q(variant__product__name__icontains=search) | Q(variant__sku__icontains=search)
                             | Q(note__icontains=search))
    if kind in StockMovement.Kind.values:
        moves = moves.filter(kind=kind)
    low, high = day_range(start, end)
    if low:
        moves = moves.filter(created_at__gte=low)
    if high:
        moves = moves.filter(created_at__lt=high)
    return render(request, "dashboard/movements.html", {
        "page": page_of(request, moves, 40), "search": search, "kind": kind, "kinds": StockMovement.Kind.choices,
        "start": start, "end": end})


BUYING = ("manage_inventory", "manage_expenses")  # who may see purchases and suppliers
OWED = Coalesce(Sum(F("purchases__total") - F("purchases__amount_paid")), 0, output_field=DecimalField())


@staff_required(any_of=BUYING)
def purchase_list(request):
    purchases = Purchase.objects.select_related("supplier", "created_by")
    supplier, state = request.GET.get("supplier", ""), request.GET.get("state", "")
    if supplier.isdigit():
        purchases = purchases.filter(supplier_id=supplier)
    if state == "owing":
        purchases = purchases.filter(total__gt=F("amount_paid"))
    return render(request, "dashboard/purchases.html", {
        "page": page_of(request, purchases), "suppliers": Supplier.objects.all(), "supplier": supplier, "state": state})


@staff_required("manage_inventory")
def purchase_add(request):
    may_pay = request.user.can("manage_expenses")
    form, rows = PurchaseForm(request.POST or None, may_pay=may_pay), []
    if request.method == "POST":
        try:
            raw = posted_lines(request.POST, "variant", "quantity", "cost")
            lines = {}
            for variant_id, quantity, cost in raw:
                pk, count = _whole(variant_id), _whole(quantity)
                if not count:
                    raise OrderError("Every quantity must be at least 1.")
                if pk in lines:
                    raise OrderError("The same pack is listed twice. Put it on one line.")
                lines[pk] = (pk, count, _decimal(cost))
            found = ProductVariant.objects.select_related("product").in_bulk(list(lines))
            rows = [{"id": pk, "name": str(found[pk]), "stock": found[pk].stock, "quantity": count, "price": cost}
                    for pk, count, cost in lines.values() if pk in found]
            if not lines or len(found) != len(lines):
                raise OrderError("Add at least one item.")
            if form.is_valid():
                with transaction.atomic():
                    purchase = receive_purchase(form.save(commit=False), list(lines.values()), request.user)
                    paid = form.cleaned_data.get("amount_paid_now")
                    if paid:
                        pay_supplier(purchase, amount=paid, method=form.cleaned_data["method"] or Method.CASH,
                                     date=purchase.date, user=request.user)
                log_activity(request, "purchase", f"Recorded purchase {purchase} from {purchase.supplier}")
                messages.success(request, f"Purchase {purchase.number} saved and stock updated.")
                return redirect(purchase)
            messages.error(request, "Some details need fixing. Look for the messages in red below.")
        except (OrderError, SupplierPaymentError) as exc:
            messages.error(request, str(exc))
    return render(request, "dashboard/purchase_form.html", {
        "form": form, "rows": rows, "has_suppliers": Supplier.objects.filter(is_active=True).exists()})


@staff_required(any_of=BUYING)
def purchase_detail(request, pk):
    purchase = get_object_or_404(
        Purchase.objects.select_related("supplier", "created_by")
        .prefetch_related("items__variant__product", "payments__recorded_by"), pk=pk)
    return render(request, "dashboard/purchase_detail.html", {
        "purchase": purchase, "payment_form": SupplierPaymentForm(initial={"amount": purchase.balance})})


@require_POST
@staff_required("manage_expenses")
def purchase_pay(request, pk):
    purchase = get_object_or_404(Purchase, pk=pk)
    form = SupplierPaymentForm(request.POST)
    if form.is_valid():
        try:
            payment = pay_supplier(purchase, user=request.user, **form.cleaned_data)
        except SupplierPaymentError as exc:
            messages.error(request, str(exc))
        else:
            log_activity(request, "payment", f"Paid {format_money(payment.amount)} on {purchase}")
            messages.success(request, "Payment to supplier recorded.")
    else:
        messages.error(request, " ".join(e for errors in form.errors.values() for e in errors))
    return redirect(purchase)


@require_POST
@staff_required("manage_expenses")
def supplier_payment_delete(request, pk):
    payment = get_object_or_404(SupplierPayment.objects.select_related("purchase"), pk=pk)
    purchase = payment.purchase
    delete_supplier_payment(payment)
    log_activity(request, "payment", f"Deleted payment of {format_money(payment.amount)} on {purchase}")
    messages.success(request, "Payment deleted.")
    return redirect(purchase)


@staff_required(any_of=BUYING)
def supplier_list(request):
    suppliers = Supplier.objects.annotate(owed=OWED).order_by("name")
    return render(request, "dashboard/suppliers.html", {"page": page_of(request, suppliers)})


@staff_required("manage_inventory")
def supplier_form(request, pk=None):
    supplier = get_object_or_404(Supplier, pk=pk) if pk else None
    return simple_form(request, SupplierForm(request.POST or None, instance=supplier),
                       title=f"Edit {supplier}" if supplier else "Add a supplier",
                       back="dashboard:suppliers", noun="supplier", action="purchase")


@staff_required(any_of=BUYING)
def supplier_statement(request, pk):
    supplier = get_object_or_404(Supplier, pk=pk)
    start, end = statement_period(request)
    return render(request, "dashboard/statement.html", {
        "statement": books.supplier_statement(supplier, start, end), "start": start, "end": end,
        "party": supplier.name, "party_lines": [supplier.contact_person, supplier.address, supplier.phone],
        "charge_label": "Purchased", "paid_label": "Paid", "closing_label": "Balance we owe",
        "back": reverse("dashboard:suppliers"),
    })
