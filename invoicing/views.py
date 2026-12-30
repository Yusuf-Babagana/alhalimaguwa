from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, render

from accounts.permissions import staff_required
from orders.models import Order

from .pdf import build_invoice


def _order_with_invoice(reference):
    order = get_object_or_404(Order.objects.select_related("customer", "invoice").prefetch_related("items"),
                              reference=reference)
    if not hasattr(order, "invoice"):
        raise Http404("The invoice is made when the sale is recorded.")
    return order


@staff_required("view_orders")
def invoice(request, reference):
    order = _order_with_invoice(reference)
    return render(request, "invoicing/invoice.html", {"order": order, "invoice": order.invoice})


@staff_required("view_orders")
def invoice_pdf(request, reference):
    order = _order_with_invoice(reference)
    response = HttpResponse(build_invoice(order), content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="{order.invoice.number}.pdf"'
    return response
