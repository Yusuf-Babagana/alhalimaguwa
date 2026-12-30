from django.utils.functional import SimpleLazyObject

from .models import BusinessSettings


def site(request):
    context = {"business": SimpleLazyObject(BusinessSettings.load)}
    if request.path.startswith("/dashboard") and request.user.is_authenticated and request.user.is_staff:
        context["counts"] = _dashboard_counts(request.user)
    return context


def _dashboard_counts(user):
    """The small numbers beside menu items, only for modules this person can open."""
    from orders.models import Order
    from payments.models import Payment

    counts = {}
    if user.can("view_orders"):
        counts["orders"] = Order.objects.filter(status="pending").count()
    if user.can("verify_payments"):
        counts["payments"] = Payment.objects.filter(status="pending").count()
    return counts
