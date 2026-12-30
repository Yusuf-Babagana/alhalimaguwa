"""Money received from customers. A sale counts as paid only from payments that are Received,
and anything other than cash waits for a person who may verify it."""
from decimal import Decimal

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from core.models import NumberSequence
from core.utils import to_money
from orders.models import Order

from .models import Payment


class PaymentError(Exception):
    """A problem to show to the person using the page."""


def _lock_order(order_id):
    return Order.objects.select_for_update().get(pk=order_id)


def sync_order(order):
    """Set the sale's amount paid and payment status from its payments."""
    paid = order.payments.filter(status=Payment.Status.PAID).aggregate(s=Sum("amount"))["s"] or Decimal("0")
    states = set(order.payments.values_list("status", flat=True))
    status = Order.PaymentStatus
    if paid and paid >= order.total:
        new = status.PAID
    elif Payment.Status.PENDING in states:
        new = status.PENDING
    elif paid:
        new = status.PARTIAL
    elif Payment.Status.REFUNDED in states:
        new = status.REFUNDED
    elif Payment.Status.FAILED in states:
        new = status.FAILED
    else:
        new = status.UNPAID
    order.amount_paid, order.payment_status = paid, new
    order.save(update_fields=["amount_paid", "payment_status", "updated_at"])
    return order


def _mark_paid(payment, user=None):
    payment.status = Payment.Status.PAID
    payment.paid_on = payment.paid_on or timezone.localdate()
    payment.reviewed_by = user
    if not payment.receipt_number:
        payment.receipt_number = f"RCP-{NumberSequence.next('receipt'):05d}"
    payment.save()


@transaction.atomic
def record_payment(order, *, amount, method, reference="", note="", evidence=None, date=None, user):
    """Enter money received. `date` is the day it arrived."""
    order = _lock_order(order.pk)
    if order.status == Order.Status.CANCELLED:
        raise PaymentError("This sale is void.")
    amount = to_money(amount)
    if amount <= 0:
        raise PaymentError("The amount must be more than zero.")
    waiting = order.payments.filter(status=Payment.Status.PENDING).aggregate(s=Sum("amount"))["s"] or Decimal("0")
    left = order.balance - waiting
    if amount > left:
        extra = f" ({waiting:,.2f} is still awaiting verification)" if waiting else ""
        raise PaymentError(f"The amount is more than the balance of {max(left, Decimal('0')):,.2f}{extra}.")
    payment = Payment(order=order, method=method, amount=amount, reference=reference, note=note,
                      evidence=evidence or "", paid_on=date or timezone.localdate(), recorded_by=user)
    if method == Order.PaymentMethod.CASH or (user and user.can("verify_payments")):
        _mark_paid(payment, user)
    else:
        payment.status = Payment.Status.PENDING
        payment.save()
    sync_order(order)
    return payment


@transaction.atomic
def review_payment(payment, *, approve, user, note=""):
    order = _lock_order(payment.order_id)
    payment = Payment.objects.select_for_update().get(pk=payment.pk)
    if payment.status != Payment.Status.PENDING:
        raise PaymentError("This payment has already been checked.")
    if approve:
        if order.status == Order.Status.CANCELLED or payment.amount > order.total - order.amount_paid:
            raise PaymentError("Approving this would take the sale above what is owed. Reject it and record the right amount.")
        _mark_paid(payment, user)
    else:
        payment.status, payment.reviewed_by, payment.note = Payment.Status.FAILED, user, note[:255] or payment.note
        payment.save()
    sync_order(order)
    return payment


@transaction.atomic
def refund_payment(payment, *, user, note):
    """Record that money was given back today."""
    order = _lock_order(payment.order_id)
    payment = Payment.objects.select_for_update().get(pk=payment.pk)
    if payment.status != Payment.Status.PAID:
        raise PaymentError("Only money that was received can be refunded.")
    payment.status, payment.reviewed_by = Payment.Status.REFUNDED, user
    payment.note, payment.refunded_on = note[:255] or payment.note, timezone.localdate()
    payment.save()
    sync_order(order)
    return payment
