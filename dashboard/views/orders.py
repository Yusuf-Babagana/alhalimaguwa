import uuid
from datetime import datetime, time, timedelta
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.db import transaction
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.timezone import make_aware
from django.views.decorators.http import require_POST

from accounts.permissions import staff_required
from core.utils import format_money, log_activity, whatsapp_link
from core.whatsapp import sale_message
from customers.models import CustomerProfile
from orders.models import Order
from orders.services import OrderError, change_status, edit_pending_order, record_sale
from payments.forms import RecordPaymentForm
from payments.services import PaymentError, record_payment
from products.models import ProductVariant
from products.pricing import get_price

from ..forms import SaleForm
from .common import page_of, parse_date


def day_range(start, end):
    """Turn two dates into exact times, so filtering does not depend on database time zones."""
    low = make_aware(datetime.combine(start, time.min)) if start else None
    high = make_aware(datetime.combine(end + timedelta(days=1), time.min)) if end else None
    return low, high


@staff_required("view_orders")
def order_list(request):
    get = request.GET
    orders = Order.objects.select_related("customer")
    search, status, payment = get.get("q", "").strip(), get.get("status", ""), get.get("payment", "")
    kind, customer = get.get("type", ""), get.get("customer", "")
    start, end = parse_date(get.get("from")), parse_date(get.get("to"))
    if search:
        orders = orders.filter(Q(reference__icontains=search) | Q(contact_name__icontains=search)
                               | Q(contact_phone__icontains=search) | Q(customer__business_name__icontains=search)
                               | Q(invoice__number__icontains=search))
    if status in Order.Status.values:
        orders = orders.filter(status=status)
    if payment in Order.PaymentStatus.values:
        orders = orders.filter(payment_status=payment)
    if kind in ("retail", "wholesale"):
        orders = orders.filter(customer_type=kind)
    if customer.isdigit():
        orders = orders.filter(customer_id=customer)
    if start:
        orders = orders.filter(sale_date__gte=start)
    if end:
        orders = orders.filter(sale_date__lte=end)
    return render(request, "dashboard/orders.html", {
        "page": page_of(request, orders), "search": search, "status": status, "payment": payment, "type": kind,
        "customer": customer, "start": start, "end": end, "statuses": Order.Status.choices,
        "payment_statuses": Order.PaymentStatus.choices,
        "customers": CustomerProfile.objects.filter(orders__isnull=False).distinct(),
    })


@staff_required("view_orders")
def order_detail(request, reference):
    order = get_object_or_404(
        Order.objects.select_related("customer", "created_by").prefetch_related(
            "items__variant__product", "payments__recorded_by", "history__user", "price_overrides__variant__product",
            "price_overrides__user"),
        reference=reference,
    )
    return render(request, "dashboard/order_detail.html", {
        "order": order, "payments": order.payments.all(), "today": timezone.localdate(),
        "payment_form": RecordPaymentForm(initial={"amount": order.balance, "method": order.payment_method}),
        "whatsapp_url": whatsapp_link(order.contact_phone, sale_message(order)),
        "short": [i for i in order.items.all() if order.is_pending and i.quantity > i.variant.stock],
    })


@require_POST
@staff_required("manage_orders")
def order_status(request, reference):
    order = get_object_or_404(Order, reference=reference)
    sale_date = parse_date(request.POST.get("date"))
    try:
        if sale_date and sale_date > timezone.localdate():
            raise OrderError("The date cannot be in the future.")
        order = change_status(order, request.POST.get("status", ""), user=request.user,
                              note=request.POST.get("note", ""), sale_date=sale_date)
    except OrderError as exc:
        messages.error(request, str(exc))
    else:
        done = "voided" if order.status == Order.Status.CANCELLED else "recorded"
        log_activity(request, "sale", f"Sale {order} {done}")
        messages.success(request, f"Sale {done}.")
        if order.refund_due:
            messages.warning(request, f"{format_money(order.refund_due)} was already paid and needs to be refunded.")
    return redirect("dashboard:order_detail", reference=reference)


def _decimal(text):
    try:
        value = Decimal((text or "").replace(",", "").strip())
    except InvalidOperation:
        raise OrderError("Enter prices as numbers, for example 1500 or 1500.50.") from None
    if not value.is_finite() or value < 0 or value >= 10**10:
        raise OrderError("One of the amounts is not valid.")
    return value


def _whole(text):
    if not (text or "").strip().isdigit() or int(text) > 1_000_000:
        raise OrderError("Quantities must be whole numbers.")
    return int(text)


@staff_required("manage_orders")
def order_edit(request, reference):
    order = get_object_or_404(Order.objects.prefetch_related("items__variant__product"), reference=reference)
    if not order.is_pending:
        messages.error(request, "Only drafts can be edited.")
        return redirect("dashboard:order_detail", reference=reference)
    may_override = request.user.can("override_prices")
    if request.method == "POST":
        post = request.POST
        try:
            changes = {}
            for item in order.items.all():
                price = post.get(f"price_{item.pk}")
                changes[item.pk] = (_whole(post.get(f"quantity_{item.pk}", str(item.quantity))),
                                    _decimal(price) if price else None)
            edit_pending_order(
                order, changes, discount=_decimal(post.get("discount") or "0") if may_override else order.discount,
                delivery_fee=_decimal(post.get("delivery_fee") or "0"), reason=post.get("reason", ""),
                user=request.user, may_override=may_override,
            )
        except OrderError as exc:
            messages.error(request, str(exc))
        else:
            reason = post.get("reason", "").strip()
            log_activity(request, "sale", f"Edited draft {order}" + (f": {reason}" if reason else ""))
            messages.success(request, "Draft updated.")
            return redirect("dashboard:order_detail", reference=reference)
    return render(request, "dashboard/order_edit.html", {"order": order, "may_override": may_override})


@staff_required("view_orders")
def order_print(request, reference):
    order = get_object_or_404(Order.objects.prefetch_related("items"), reference=reference)
    return render(request, "invoicing/order_print.html", {"order": order})


def posted_lines(post, *names):
    """Read repeated row inputs, e.g. variant=1&quantity=2&variant=5&quantity=1."""
    columns = [post.getlist(name) for name in names]
    if len({len(c) for c in columns}) > 1:
        raise OrderError("The list of items was incomplete. Please try again.")
    return list(zip(*columns, strict=True))


@staff_required("manage_orders")
def sale_add(request):
    may_override = request.user.can("override_prices")
    form = SaleForm(request.POST or None, initial={"token": uuid.uuid4(), "customer": request.GET.get("customer")})
    rows = []
    if request.method == "POST":
        try:
            raw = posted_lines(request.POST, "variant", "quantity", "price")
            lines, overrides = [], {}
            for variant_id, quantity, price in raw:
                pk = _whole(variant_id)
                lines.append((pk, _whole(quantity)))
                if price.strip():
                    overrides[pk] = _decimal(price)
            rows = _rows_for(raw)
            if not lines:
                raise OrderError("Add at least one product.")
            if form.is_valid():
                data = form.cleaned_data
                with transaction.atomic():
                    sale = form.save(commit=False)
                    sale.sale_date = data["date"]
                    order, created = record_sale(
                        sale, lines, customer=data["customer"], user=request.user, token=data["token"],
                        overrides=overrides, reason=data["reason"], may_override=may_override,
                        confirm=not data["save_as_draft"],
                    )
                    if created and data["amount_received"]:
                        if not request.user.can("record_payments"):
                            raise OrderError("You do not have permission to record payments.")
                        record_payment(order, amount=data["amount_received"], method=data["payment_method"],
                                       date=data["date"], user=request.user)
                if created:
                    extra = f" ({data['reason']})" if data["reason"] else ""
                    if order.is_pending:
                        log_activity(request, "sale", f"Saved draft {order} for {format_money(order.total)}{extra}")
                        messages.success(request, f"Draft {order.reference} saved.")
                    else:
                        log_activity(request, "sale", f"Recorded sale {order} for {format_money(order.total)}{extra}")
                        messages.success(request, f"Sale {order.reference} recorded and stock updated.")
                return redirect("dashboard:order_detail", reference=order.reference)
            messages.error(request, "Some details need fixing. Look for the messages in red below.")
        except (OrderError, PaymentError) as exc:
            messages.error(request, str(exc))
    return render(request, "dashboard/sale_form.html", {"form": form, "rows": rows, "may_override": may_override})


def _rows_for(raw):
    variants = ProductVariant.objects.select_related("product").in_bulk([int(r[0]) for r in raw])
    return [{"id": pk, "name": str(variants[pk]), "stock": variants[pk].stock, "quantity": quantity, "price": price}
            for pk, quantity, price in ((int(a), b, c) for a, b, c in raw) if pk in variants]


@staff_required()
def pack_lookup(request):
    """Product search for the sale and purchase forms."""
    if not (request.user.can("manage_orders") or request.user.can("manage_inventory")):
        return JsonResponse({"results": []}, status=403)
    packs = ProductVariant.objects.filter(is_active=True, product__is_active=True).select_related("product")
    for word in request.GET.get("q", "").split()[:5]:
        packs = packs.filter(Q(product__name__icontains=word) | Q(sku__icontains=word) | Q(size__startswith=word)
                             | Q(unit__icontains=word) | Q(pack_note__icontains=word))
    show_cost = request.user.can("manage_inventory")
    return JsonResponse({"results": [
        {"id": v.pk, "name": str(v), "stock": v.stock, "price": format_money(v.current_price),
         **({"cost": str(v.purchase_price)} if show_cost else {})} for v in packs[:12]
    ]})


@staff_required("manage_orders")
def price_lookup(request):
    """The price this customer gets for this quantity, by the same rules the order will use."""
    get = request.GET
    variant = get_object_or_404(ProductVariant, pk=get.get("variant") if get.get("variant", "").isdigit() else 0)
    customer = CustomerProfile.objects.filter(pk=get["customer"]).first() if get.get("customer", "").isdigit() else None
    quantity = int(get["quantity"]) if get.get("quantity", "").isdigit() else 1
    price = get_price(variant, max(quantity, 1), customer)
    return JsonResponse({"price": str(price.unit), "rule": price.rule, "stock": variant.stock})
