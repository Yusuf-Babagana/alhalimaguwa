from django.contrib import messages
from django.db.models import Count, DecimalField, F, Q, Sum
from django.db.models.functions import Coalesce
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.permissions import staff_required
from core.utils import log_activity
from customers.forms import CustomerForm, CustomerPriceForm
from customers.models import CustomerProfile
from products.models import CustomerPrice, PriceAudit
from reports import books

from .common import page_of, statement_period

SALE = Q(orders__stock_deducted=True)


@staff_required("view_customers")
def customer_list(request):
    search, kind = request.GET.get("q", "").strip(), request.GET.get("type", "")
    customers = CustomerProfile.objects.annotate(
        sale_total=Count("orders", filter=SALE),
        owed=Coalesce(Sum(F("orders__total") - F("orders__amount_paid"),
                          filter=SALE & Q(orders__total__gt=F("orders__amount_paid"))), 0, output_field=DecimalField()),
    )
    if search:
        customers = customers.filter(Q(full_name__icontains=search) | Q(business_name__icontains=search)
                                     | Q(phone__icontains=search) | Q(email__icontains=search))
    if kind in ("retail", "wholesale"):
        customers = customers.filter(customer_type=kind)
    elif kind == "owing":
        customers = customers.filter(owed__gt=0)
    return render(request, "dashboard/customers.html", {
        "page": page_of(request, customers.order_by("full_name", "id")), "search": search, "type": kind})


@staff_required("view_customers")
def customer_detail(request, pk):
    customer = get_object_or_404(CustomerProfile, pk=pk)
    sales = customer.orders.sales().aggregate(n=Count("id"), total=Sum("total"))
    return render(request, "dashboard/customer_detail.html", {
        "customer": customer, "page": page_of(request, customer.orders.all(), 15),
        "sales_count": sales["n"], "sales_total": sales["total"] or 0,
        "prices": customer.custom_prices.select_related("variant__product"), "price_form": CustomerPriceForm(),
    })


@staff_required("view_customers")
def customer_statement(request, pk):
    customer = get_object_or_404(CustomerProfile, pk=pk)
    start, end = statement_period(request)
    return render(request, "dashboard/statement.html", {
        "statement": books.customer_statement(customer, start, end), "start": start, "end": end,
        "party": customer.full_name, "party_lines": [customer.business_name, customer.address, customer.phone],
        "charge_label": "Charged", "paid_label": "Paid", "closing_label": "Balance owed to us",
        "back": customer.get_absolute_url(),
    })


@staff_required("manage_customers")
def customer_form(request, pk=None):
    customer = get_object_or_404(CustomerProfile, pk=pk) if pk else None
    form = CustomerForm(request.POST or None, instance=customer)
    if request.method == "POST" and form.is_valid():
        changed = ", ".join(form.changed_data)
        saved = form.save()
        log_activity(request, "customer", f"Edited customer {saved}: {changed}" if pk else f"Added customer {saved}")
        messages.success(request, "Customer saved.")
        return redirect("dashboard:customer_detail", pk=saved.pk)
    return render(request, "dashboard/form.html", {
        "form": form, "title": f"Edit {customer}" if customer else "Add a customer",
        "back": customer.get_absolute_url() if customer else "/dashboard/customers/"})


@require_POST
@staff_required("manage_customers")
def price_save(request, pk):
    customer = get_object_or_404(CustomerProfile, pk=pk)
    variant = request.POST.get("variant", "")
    existing = customer.custom_prices.filter(variant_id=variant if variant.isdigit() else 0).first()
    old = existing.price if existing else None
    form = CustomerPriceForm(request.POST, instance=existing)
    if form.is_valid():
        form.instance.customer = customer
        saved = form.save()
        PriceAudit.objects.create(variant=saved.variant, customer=customer, field="Agreed price", old_value=old,
                                  new_value=saved.price, reason=saved.note, user=request.user)
        log_activity(request, "price", f"Agreed price for {customer}: {saved.variant} at {saved.price}")
        messages.success(request, "Agreed price saved.")
    else:
        messages.error(request, " ".join(e for errors in form.errors.values() for e in errors))
    return redirect(customer)


@require_POST
@staff_required("manage_customers")
def price_delete(request, pk):
    price = get_object_or_404(CustomerPrice.objects.select_related("customer", "variant__product"), pk=pk)
    PriceAudit.objects.create(variant=price.variant, customer=price.customer, field="Agreed price",
                              old_value=price.price, new_value=None, reason="Removed", user=request.user)
    log_activity(request, "price", f"Removed agreed price for {price}")
    price.delete()
    messages.success(request, "Agreed price removed.")
    return redirect(price.customer)
