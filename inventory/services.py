"""All stock changes go through here. Each one runs in a transaction, locks the pack,
refuses to go below zero, and writes a StockMovement."""
from decimal import Decimal

from django.db import transaction
from django.db.models import F
from django.utils import timezone

from core.models import NumberSequence
from core.utils import to_money
from products.models import PriceAudit, ProductVariant

from .models import Purchase, PurchaseItem, StockMovement, SupplierPayment


class InsufficientStock(Exception):
    def __init__(self, variant, wanted):
        self.variant, self.wanted = variant, wanted
        super().__init__(f"Only {variant.stock} of {variant} left, but {wanted} needed.")


@transaction.atomic
def move_stock(variant_id, quantity, kind, *, user=None, order_item=None, purchase=None, note=""):
    """Add (positive) or remove (negative) packs and record why."""
    variant = ProductVariant.objects.select_for_update().select_related("product").get(pk=variant_id)
    if quantity < 0:
        updated = ProductVariant.objects.filter(pk=variant_id, stock__gte=-quantity).update(stock=F("stock") + quantity)
        if not updated:
            raise InsufficientStock(variant, -quantity)
    else:
        ProductVariant.objects.filter(pk=variant_id).update(stock=F("stock") + quantity)
    variant.refresh_from_db(fields=["stock"])
    StockMovement.objects.create(
        variant=variant, kind=kind, quantity=quantity, balance_after=variant.stock,
        order_item=order_item, purchase=purchase, note=note, user=user,
    )
    return variant


@transaction.atomic
def receive_purchase(purchase, lines, user):
    """Save a purchase and add its goods to stock.

    `lines` is a list of (variant_id, quantity, unit_cost). The pack's cost becomes the
    weighted average of what was on the shelf and what has just arrived.
    """
    purchase.number = f"PUR-{NumberSequence.next('purchase'):05d}"
    purchase.created_by = user
    purchase.total = sum((to_money(cost) * qty for _, qty, cost in lines), Decimal("0"))
    purchase.save()
    for variant_id, quantity, unit_cost in sorted(lines, key=lambda line: line[0]):
        unit_cost = to_money(unit_cost)
        variant = ProductVariant.objects.select_for_update().get(pk=variant_id)
        old_cost, old_stock = variant.purchase_price, variant.stock
        new_cost = to_money((old_cost * old_stock + unit_cost * quantity) / (old_stock + quantity))
        PurchaseItem.objects.create(purchase=purchase, variant=variant, quantity=quantity, unit_cost=unit_cost)
        move_stock(variant_id, quantity, StockMovement.Kind.PURCHASE, user=user, purchase=purchase, note=purchase.number)
        if new_cost != old_cost:
            ProductVariant.objects.filter(pk=variant_id).update(purchase_price=new_cost)
            PriceAudit.objects.create(
                variant=variant, field="Purchase price", old_value=old_cost, new_value=new_cost,
                reason=f"Average cost after {purchase.number}", user=user,
            )
    return purchase


class SupplierPaymentError(Exception):
    """A problem to show to the person using the page."""


@transaction.atomic
def pay_supplier(purchase, *, amount, method, user, date=None, reference="", note=""):
    """Record money paid to a supplier against one purchase."""
    purchase = Purchase.objects.select_for_update().get(pk=purchase.pk)
    amount = to_money(amount)
    if amount <= 0:
        raise SupplierPaymentError("The amount must be more than zero.")
    if amount > purchase.balance:
        raise SupplierPaymentError(f"The amount is more than the {purchase.balance:,.2f} still owed on {purchase.number}.")
    payment = SupplierPayment.objects.create(
        purchase=purchase, amount=amount, method=method, date=date or timezone.localdate(),
        reference=reference, note=note, recorded_by=user,
    )
    purchase.amount_paid += amount
    purchase.save(update_fields=["amount_paid", "updated_at"])
    return payment


@transaction.atomic
def delete_supplier_payment(payment):
    """Take out a payment that was entered by mistake."""
    purchase = Purchase.objects.select_for_update().get(pk=payment.purchase_id)
    payment = SupplierPayment.objects.select_for_update().get(pk=payment.pk)
    purchase.amount_paid -= payment.amount
    purchase.save(update_fields=["amount_paid", "updated_at"])
    payment.delete()
