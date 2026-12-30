import csv
import re
from decimal import ROUND_HALF_UP, Decimal
from urllib.parse import quote

from django.conf import settings
from django.core.cache import cache
from django.http import HttpResponse

CENT = Decimal("0.01")


def to_money(value):
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def format_money(value, always_decimals=False):
    from .models import BusinessSettings

    value = to_money(value or 0)
    sign = "-" if value < 0 else ""
    value = abs(value)
    text = f"{value:,.2f}" if always_decimals or value % 1 else f"{value:,.0f}"
    return f"{sign}{BusinessSettings.load().currency_symbol}{text}"


def client_ip(request):
    if getattr(settings, "TRUST_PROXY_IP", False):
        ip = request.META.get("HTTP_X_REAL_IP", "").strip()
        if ip:
            return ip
    return request.META.get("REMOTE_ADDR") or None


def too_many(key, limit, seconds):
    """Count one attempt. True when this key has been used more than `limit` times."""
    key = "limit:" + re.sub(r"[^\w.@:-]", "_", str(key))[:180]
    if cache.add(key, 1, seconds):
        return False
    try:
        return cache.incr(key) > limit
    except ValueError:
        cache.set(key, 1, seconds)
        return False


def whatsapp_number(raw):
    """Turn 0803 123 4567 or +234 803... into the digits wa.me expects."""
    digits = re.sub(r"\D", "", raw or "")
    if digits.startswith("00"):
        digits = digits[2:]
    if digits.startswith("0"):
        digits = "234" + digits[1:]
    elif len(digits) == 10:
        digits = "234" + digits
    return digits


def whatsapp_link(raw, message=""):
    number = whatsapp_number(raw)
    if not number:
        return ""
    return f"https://wa.me/{number}" + (f"?text={quote(message)}" if message else "")


def log_activity(request_or_user, action, description, url=""):
    from .models import ActivityLog

    user, ip = request_or_user, None
    if hasattr(request_or_user, "META"):
        user, ip = request_or_user.user, client_ip(request_or_user)
    if user is not None and not user.is_authenticated:
        user = None
    return ActivityLog.objects.create(
        user=user, action=action, description=description[:400], url=url[:200], ip_address=ip
    )


def _safe_cell(value):
    """Stop spreadsheet programs from running text such as =HYPERLINK(...) as a formula."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


def csv_response(filename, headers, rows):
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{filename}.csv"'
    response.write("\ufeff")  # lets Excel show the naira sign correctly
    writer = csv.writer(response)
    writer.writerow(headers)
    for row in rows:
        writer.writerow([_safe_cell(cell) for cell in row])
    return response
