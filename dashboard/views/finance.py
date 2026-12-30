from django.contrib import messages
from django.db.models import Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.permissions import staff_required
from core.utils import format_money, log_activity
from orders.models import Order
from payments.forms import ExpenseForm, RecordPaymentForm
from payments.models import Expense, Payment
from payments.services import PaymentError, record_payment, refund_payment, review_payment

from .common import page_of, parse_date, simple_form


@staff_required("view_orders", "record_payments")
def payment_list(request):
    get = request.GET
    payments = Payment.objects.select_related("order", "recorded_by", "reviewed_by")
    status, method, search = get.get("status", ""), get.get("method", ""), get.get("q", "").strip()
    if status in Payment.Status.values:
        payments = payments.filter(status=status)
    if method in Order.PaymentMethod.values:
        payments = payments.filter(method=method)
    if search:
        payments = payments.filter(Q(order__reference__icontains=search) | Q(reference__icontains=search)
                                   | Q(order__contact_name__icontains=search) | Q(receipt_number__icontains=search))
    return render(request, "dashboard/payments.html", {
        "page": page_of(request, payments), "status": status, "method": method, "search": search,
        "statuses": Payment.Status.choices, "methods": Order.PaymentMethod.choices})


@require_POST
@staff_required("view_orders", "record_payments")
def payment_add(request, reference):
    order = get_object_or_404(Order, reference=reference)
    form = RecordPaymentForm(request.POST, request.FILES)
    if form.is_valid():
        try:
            payment = record_payment(order, user=request.user, **form.cleaned_data)
        except PaymentError as exc:
            messages.error(request, str(exc))
        else:
            log_activity(request, "payment", f"Recorded {format_money(payment.amount)} for {order}")
            if payment.status == Payment.Status.PENDING:
                messages.info(request, "Payment recorded. It counts once someone who can verify payments approves it.")
            else:
                messages.success(request, "Payment recorded.")
    else:
        messages.error(request, " ".join(e for errors in form.errors.values() for e in errors))
    return redirect("dashboard:order_detail", reference=reference)


@require_POST
@staff_required("view_orders", "verify_payments")
def payment_review(request, pk):
    payment = get_object_or_404(Payment.objects.select_related("order"), pk=pk)
    action, note = request.POST.get("action"), request.POST.get("note", "")
    try:
        if action == "refund":
            refund_payment(payment, user=request.user, note=note)
            done = "marked as refunded"
        elif action in ("approve", "reject"):
            review_payment(payment, approve=action == "approve", user=request.user, note=note)
            done = "approved" if action == "approve" else "rejected"
        else:
            raise PaymentError("Choose what to do with this payment.")
    except PaymentError as exc:
        messages.error(request, str(exc))
    else:
        log_activity(request, "payment", f"Payment of {format_money(payment.amount)} for {payment.order} {done}")
        messages.success(request, f"Payment {done}.")
    return redirect("dashboard:order_detail", reference=payment.order.reference)


@staff_required("manage_expenses")
def expense_list(request):
    expenses = Expense.objects.select_related("recorded_by")
    category = request.GET.get("category", "")
    start, end = parse_date(request.GET.get("from")), parse_date(request.GET.get("to"))
    if category in Expense.Category.values:
        expenses = expenses.filter(category=category)
    if start:
        expenses = expenses.filter(date__gte=start)
    if end:
        expenses = expenses.filter(date__lte=end)
    return render(request, "dashboard/expenses.html", {
        "page": page_of(request, expenses), "total": expenses.aggregate(s=Sum("amount"))["s"] or 0,
        "categories": Expense.Category.choices, "category": category, "start": start, "end": end})


@staff_required("manage_expenses")
def expense_form(request, pk=None):
    expense = get_object_or_404(Expense, pk=pk) if pk else Expense(recorded_by=request.user)
    return simple_form(request, ExpenseForm(request.POST or None, instance=expense),
                       title="Edit expense" if pk else "Add an expense",
                       back="dashboard:expenses", noun="expense", action="expense")


@require_POST
@staff_required("manage_expenses")
def expense_delete(request, pk):
    expense = get_object_or_404(Expense, pk=pk)
    log_activity(request, "expense", f"Deleted expense {expense}")
    expense.delete()
    messages.success(request, "Expense deleted.")
    return redirect("dashboard:expenses")
