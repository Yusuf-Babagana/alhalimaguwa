"""Sale rules. (A sale is stored as an `Order`.)

STOCK POLICY
  * A draft takes nothing from stock.
  * Stock is taken once, when the sale is recorded. If any item is short, nothing changes.
  * Voiding puts the stock back, once. A void sale cannot be brought back.
  * `Order.stock_deducted` is changed only while the order row is locked, and the database
    has a unique rule on (order line, movement kind), so stock cannot be taken twice.
"""
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.utils import timezone

from core.models import BusinessSettings
from core.utils import to_money
from inventory.models import StockMovement
from inventory.services import InsufficientStock, move_stock
from invoicing.models import Invoice
from products.models import PriceAudit, ProductVariant
from products.pricing import get_price

from .models import Order, OrderItem, OrderStatusHistory


class OrderError(Exception):
    """A problem to show to the person using the page."""


def tax_on(amount):
    business = BusinessSettings.load()
    if not business.tax_enabled:
        return "", Decimal("0"), Decimal("0")
    return business.tax_name, business.tax_rate, to_money(amount * business.tax_rate / 100)


def recalculate(order):
    """Work out every total again from the order's own lines."""
    order.subtotal = sum((item.unit_price * item.quantity for item in order.items.all()), Decimal("0"))
    order.discount = min(order.discount, order.subtotal)
    goods = order.subtotal - order.discount
    order.tax_name, order.tax_rate, order.tax_amount = tax_on(goods)
    order.total = goods + order.tax_amount + order.delivery_fee
    order.save()
    return order


def _add_items(order, lines, customer, check_stock=True):
    """`lines` is [(variant_id, quantity)]. Prices are worked out here, on the server."""
    wanted = {}
    for variant_id, quantity in lines:
        if quantity < 1:
            raise OrderError("Every quantity must be at least 1.")
        wanted[variant_id] = wanted.get(variant_id, 0) + quantity
    variants = {
        v.pk: v
        for v in ProductVariant.objects.filter(pk__in=wanted, is_active=True)
        .select_related("product").prefetch_related("bulk_discounts")
    }
    if not wanted or len(variants) != len(wanted):
        raise OrderError("One of the items is no longer in use. Please check the list and try again.")
    for variant_id, quantity in wanted.items():
        variant = variants[variant_id]
        if check_stock and quantity > variant.stock:
            raise OrderError(f"Only {variant.stock} of {variant} left in stock.")
        price = get_price(variant, quantity, customer)
        OrderItem.objects.create(
            order=order, variant=variant, product_name=variant.product.name, pack_label=variant.pack_label,
            quantity=quantity, list_price=price.list_price, unit_price=price.unit,
            cost_price=variant.purchase_price, price_rule=price.rule,
        )


def create_draft(order, lines, *, customer=None, user=None, token=None):
    """Save a draft sale. Sending the same form twice returns the first one."""
    if token:
        existing = Order.objects.filter(checkout_token=token).first()
        if existing:
            return existing, False
        order.checkout_token = token
    try:
        with transaction.atomic():
            order.customer = customer
            order.customer_type = "wholesale" if customer and customer.is_wholesale else "retail"
            order.created_by = user
            order.save()
            _add_items(order, lines, customer)
            recalculate(order)
            OrderStatusHistory.objects.create(order=order, status=Order.Status.PENDING, user=user)
    except IntegrityError:
        existing = Order.objects.filter(checkout_token=token).first() if token else None
        if existing:
            return existing, False
        raise
    return order, True


def _lock(order):
    return Order.objects.select_for_update().get(pk=order.pk)


def _take_stock(order, user):
    if order.stock_deducted:
        return
    items = list(order.items.select_related("variant__product").order_by("variant_id"))
    if not items:
        raise OrderError("This sale has no items.")
    for item in items:
        try:
            variant = move_stock(
                item.variant_id, -item.quantity, StockMovement.Kind.SALE, user=user, order_item=item, note=order.reference
            )
        except InsufficientStock as exc:
            raise OrderError(f"{exc} Record the purchase or change the sale first.") from exc
        item.cost_price = variant.purchase_price
        item.save(update_fields=["cost_price"])
    order.stock_deducted = True
    order.sale_date = order.sale_date or timezone.localdate()


def _return_stock(order, user):
    if not order.stock_deducted:
        return
    for item in order.items.order_by("variant_id"):
        move_stock(item.variant_id, item.quantity, StockMovement.Kind.RETURN, user=user, order_item=item, note=order.reference)
    order.stock_deducted = False


@transaction.atomic
def change_status(order, new_status, *, user=None, note="", sale_date=None):
    """Record or void a sale, taking or returning stock. `sale_date` dates a draft when it is recorded."""
    order = _lock(order)
    if new_status == order.status:
        return order
    if new_status not in order.next_statuses:
        raise OrderError(f"A sale that is {order.get_status_display().lower()} cannot be changed like that.")
    if new_status == Order.Status.CANCELLED:
        _return_stock(order, user)
    else:
        order.sale_date = sale_date or order.sale_date
        _take_stock(order, user)
    order.status = new_status
    order.save()
    if new_status != Order.Status.CANCELLED:
        Invoice.for_order(order)
    OrderStatusHistory.objects.create(order=order, status=new_status, note=note[:255], user=user)
    return order


@transaction.atomic
def edit_pending_order(order, changes, *, discount, delivery_fee, reason, user, may_override):
    """Update a draft. `changes` is {item_id: (quantity, unit_price or None)}.

    A changed quantity is priced again by the normal rules. A typed price needs the
    'Override prices' permission and a reason, and is written to the price history."""
    order = _lock(order)
    if not order.is_pending:
        raise OrderError("Only drafts can be edited. Void this sale and record a new one instead.")
    customer = order.customer
    for item in order.items.select_related("variant__product"):
        quantity, typed_price = changes.get(item.pk, (item.quantity, None))
        if quantity == 0:
            item.delete()
            continue
        if quantity > item.variant.stock:
            raise OrderError(f"Only {item.variant.stock} of {item.variant} left in stock.")
        if quantity != item.quantity and item.price_rule != "Price set by staff":
            price = get_price(item.variant, quantity, customer)
            if typed_price == item.unit_price:
                typed_price = None
            item.unit_price, item.price_rule = price.unit, price.rule
        item.quantity = quantity
        if typed_price is not None and to_money(typed_price) != item.unit_price:
            apply_override(item, typed_price, reason, user, may_override)
        item.save()
    if not order.items.exists():
        raise OrderError("A sale needs at least one item. Void the draft instead.")
    if to_money(discount) != order.discount:
        if not may_override:
            raise OrderError("You do not have permission to give a discount.")
        if discount and not reason:
            raise OrderError("Give a reason for the discount.")
    order.discount, order.delivery_fee = to_money(discount), to_money(delivery_fee)
    return recalculate(order)


def apply_override(item, new_price, reason, user, may_override):
    new_price = to_money(new_price)
    if not may_override:
        raise OrderError("You do not have permission to change prices.")
    if new_price <= 0:
        raise OrderError("A price must be more than zero.")
    if not (reason or "").strip():
        raise OrderError("Give a reason for changing the price.")
    PriceAudit.objects.create(
        variant=item.variant, order=item.order, customer=item.order.customer, field="Sale price",
        old_value=item.unit_price, new_value=new_price, reason=reason.strip()[:200], user=user,
    )
    item.unit_price, item.price_rule = new_price, "Price set by staff"


@transaction.atomic
def record_sale(order, lines, *, customer, user, token, overrides, reason, may_override, confirm=True):
    """A sale entered by staff. `overrides` is {variant_id: price}. `order.sale_date` may be in the past."""
    discount, delivery_fee = order.discount, order.delivery_fee
    if discount and not may_override:
        raise OrderError("You do not have permission to give a discount.")
    if discount and not reason:
        raise OrderError("Give a reason for the discount.")
    order, created = create_draft(order, lines, customer=customer, user=user, token=token)
    if not created:
        return order, False
    for item in order.items.select_related("variant"):
        price = overrides.get(item.variant_id)
        if price is not None and to_money(price) != item.unit_price:
            apply_override(item, price, reason, user, may_override)
            item.save()
    order.discount, order.delivery_fee = to_money(discount), to_money(delivery_fee)
    recalculate(order)
    if confirm:
        order = change_status(order, Order.Status.CONFIRMED, user=user)
    return order, True
