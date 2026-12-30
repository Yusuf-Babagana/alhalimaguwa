from datetime import date

from django.contrib import messages
from django.contrib.auth.tokens import default_token_generator
from django.core.paginator import Paginator
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from core.utils import log_activity


def page_of(request, queryset, size=25):
    return Paginator(queryset, size).get_page(request.GET.get("page"))


def statement_period(request):
    """The dates a statement covers: this year so far, unless other dates are chosen."""
    today = timezone.localdate()
    end = parse_date(request.GET.get("to")) or today
    start = parse_date(request.GET.get("from")) or end.replace(month=1, day=1)
    return min(start, end), max(start, end)


def parse_date(text):
    try:
        return date.fromisoformat(text or "")
    except ValueError:
        return None


def simple_form(request, form, *, title, back, noun, action):
    """Show a one-form page, save it, log it and go back."""
    if request.method == "POST" and form.is_valid():
        new = form.instance.pk is None
        obj = form.save()
        log_activity(request, action, f"{'Added' if new else 'Edited'} {noun} {obj}")
        messages.success(request, f"{noun.capitalize()} saved.")
        return redirect(back)
    return render(request, "dashboard/form.html", {"form": form, "title": title, "back": reverse(back)})


def set_password_link(request, user):
    """A one-time link the person opens to choose their own password."""
    return request.build_absolute_uri(reverse("accounts:password_reset_confirm", kwargs={
        "uidb64": urlsafe_base64_encode(force_bytes(user.pk)), "token": default_token_generator.make_token(user),
    }))
