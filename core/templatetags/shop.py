from django import template
from django.utils.html import format_html

from core.utils import format_money, whatsapp_link

register = template.Library()


@register.filter
def money(value):
    return format_money(value)


@register.filter
def money2(value):
    return format_money(value, always_decimals=True)


@register.filter
def trimmed(value):
    """12.50 becomes 12.5 and 10.00 becomes 10."""
    return f"{value.normalize():f}" if value is not None else ""


@register.filter
def wa(number, message=""):
    return whatsapp_link(number, message)


@register.filter
def may(user, permission):
    return user.is_authenticated and user.can(permission)


@register.filter
def get(mapping, key):
    return mapping.get(key)


@register.simple_tag(takes_context=True)
def query(context, **changes):
    """The current query string with some values replaced, for paging and sorting links."""
    params = context["request"].GET.copy()
    for key, value in changes.items():
        if value in (None, ""):
            params.pop(key, None)
        else:
            params[key] = value
    return "?" + params.urlencode()


STATUS_TONES = {
    "pending": "amber", "confirmed": "blue", "cancelled": "grey",
    "unpaid": "amber", "partial": "amber", "paid": "green", "failed": "red", "refunded": "grey",
}


@register.simple_tag
def badge(code, label):
    return format_html('<span class="tag tag-{}">{}</span>', STATUS_TONES.get(code, "grey"), label)


@register.inclusion_tag("includes/field.html")
def field(bound, label=None, prefix="", hide_label=False):
    return {"field": bound, "label": label or bound.label, "prefix": prefix, "hide_label": hide_label,
            "kind": getattr(bound.field.widget, "input_type", "")}


@register.inclusion_tag("includes/pagination.html", takes_context=True)
def paginate(context, page):
    return {"page": page, "request": context["request"],
            "numbers": page.paginator.get_elided_page_range(page.number, on_each_side=1, on_ends=1)}
