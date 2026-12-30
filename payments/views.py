import mimetypes

from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, render

from accounts.permissions import staff_required

from .models import Payment


@staff_required("view_orders")
def evidence(request, pk):
    payment = get_object_or_404(Payment, pk=pk)
    if not payment.evidence:
        raise Http404
    kind = mimetypes.guess_type(payment.evidence.name)[0] or "application/octet-stream"
    try:
        response = FileResponse(payment.evidence.open("rb"), content_type=kind)
    except FileNotFoundError as exc:
        raise Http404 from exc
    response["Cache-Control"] = "private, no-store"
    response["Content-Security-Policy"] = "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'"
    return response


@staff_required("view_orders")
def receipt(request, number):
    payment = get_object_or_404(Payment.objects.select_related("order"), receipt_number=number)
    return render(request, "invoicing/receipt.html", {"payment": payment, "order": payment.order})
