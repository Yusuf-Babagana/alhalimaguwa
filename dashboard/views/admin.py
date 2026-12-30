from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from accounts.models import User
from accounts.permissions import ROLE_DEFAULTS, staff_required
from core.forms import BusinessSettingsForm
from core.models import ActivityLog, BusinessSettings
from core.utils import log_activity, whatsapp_link

from ..forms import StaffForm
from .common import page_of, set_password_link


@staff_required("manage_staff")
def staff_list(request):
    return render(request, "dashboard/staff.html", {
        "people": User.objects.filter(is_staff=True).select_related("staff_profile").order_by("first_name", "email"),
        "invite": request.session.pop("staff_invite", None)})


@staff_required("manage_staff")
def staff_form(request, pk=None):
    person = get_object_or_404(User, pk=pk, is_staff=True) if pk else None
    if person and (person.is_superuser or person == request.user):
        messages.info(request, "Owner accounts, and your own account, cannot be changed here.")
        return redirect("dashboard:staff")
    form = StaffForm(request.POST or None, instance=person, editor=request.user)
    if request.method == "POST" and form.is_valid():
        saved = form.save()
        log_activity(request, "staff", f"{'Edited' if pk else 'Added'} staff account {saved} "
                                       f"({saved.staff_profile.get_role_display()})")
        if not pk:
            _keep_invite(request, saved)
        messages.success(request, "Staff account saved.")
        return redirect("dashboard:staff")
    return render(request, "dashboard/staff_form.html", {
        "form": form, "person": person, "role_defaults": ROLE_DEFAULTS,
        "chosen": form["permissions"].value() or []})


def _keep_invite(request, person):
    link = set_password_link(request, person)
    phone = person.staff_profile.phone
    request.session["staff_invite"] = {"name": person.display_name, "link": link, "whatsapp": whatsapp_link(
        phone, f"Hello {person.first_name}, open this link to set your password: {link}")}


@require_POST
@staff_required("manage_staff")
def staff_link(request, pk):
    person = get_object_or_404(User, pk=pk, is_staff=True)
    # A set-password link gives full use of the account, so it needs at least the same permissions.
    if person.is_superuser or not hasattr(person, "staff_profile") or not person.granted <= request.user.granted:
        raise PermissionDenied
    _keep_invite(request, person)
    log_activity(request, "staff", f"Made a set-password link for {person}")
    return redirect("dashboard:staff")


@staff_required("manage_staff")
def activity(request):
    logs = ActivityLog.objects.select_related("user")
    person, action = request.GET.get("user", ""), request.GET.get("action", "")
    if person.isdigit():
        logs = logs.filter(user_id=person)
    if action:
        logs = logs.filter(action=action)
    return render(request, "dashboard/activity.html", {
        "page": page_of(request, logs, 50), "people": User.objects.filter(is_staff=True), "person": person,
        "action": action, "actions": ActivityLog.objects.order_by("action").values_list("action", flat=True).distinct()})


@staff_required("manage_settings")
def business_settings(request):
    business = BusinessSettings.objects.get_or_create(pk=1)[0]
    form = BusinessSettingsForm(request.POST or None, request.FILES or None, instance=business)
    if request.method == "POST":
        if form.is_valid():
            form.save()
            log_activity(request, "settings", f"Changed settings: {', '.join(form.changed_data) or 'nothing'}")
            messages.success(request, "Settings saved.")
            return redirect("dashboard:settings")
        messages.error(request, "Some details need fixing. Look for the messages in red below.")
    return render(request, "dashboard/settings.html", {"form": form})
