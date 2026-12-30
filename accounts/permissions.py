"""What each member of staff may do. A role fills in the usual set; an administrator
can then tick or untick single permissions for one person."""
from functools import wraps

from django.core.exceptions import PermissionDenied

PERMISSIONS = [
    ("view_orders", "View sales", "See sales and print invoices and receipts"),
    ("manage_orders", "Record sales", "Record sales, edit drafts and void sales"),
    ("override_prices", "Override prices", "Change a price on a sale, with a reason"),
    ("view_customers", "View customers", "See customer details and statements"),
    ("manage_customers", "Manage customers", "Add and edit customers and set special prices"),
    ("manage_products", "Manage items", "Items, categories, brands, pack sizes and selling prices"),
    ("view_inventory", "View stock", "See stock levels and stock movements"),
    ("manage_inventory", "Manage purchases and stock", "Adjust stock, record purchases and suppliers"),
    ("record_payments", "Record payments", "Enter money received from customers"),
    ("verify_payments", "Verify payments", "Approve or reject non-cash receipts and record refunds"),
    ("view_finance", "View accounts", "Cash book, totals, costs, profit, balances and reports"),
    ("manage_expenses", "Manage money paid out", "Record expenses and payments to suppliers"),
    ("manage_staff", "Manage staff", "Create staff accounts and see the activity log"),
    ("manage_settings", "Manage settings", "Business details, tax, bank and opening balances"),
]
ALL_PERMISSIONS = [code for code, _, _ in PERMISSIONS]

ROLE_CHOICES = [
    ("admin", "Administrator"),
    ("manager", "Manager"),
    ("sales", "Sales officer"),
    ("store", "Store keeper"),
    ("accounts", "Accountant"),
]
ROLE_DEFAULTS = {
    "admin": ALL_PERMISSIONS,
    "manager": [p for p in ALL_PERMISSIONS if p not in ("manage_staff", "manage_settings")],
    "sales": ["view_orders", "manage_orders", "view_customers", "view_inventory", "record_payments"],
    "store": ["view_orders", "view_inventory", "manage_inventory"],
    "accounts": [
        "view_orders", "view_customers", "view_inventory", "record_payments",
        "verify_payments", "view_finance", "manage_expenses",
    ],
}


def staff_required(*permissions, any_of=()):
    """Allow active staff holding every listed permission (and at least one of `any_of`, if given).
    With none listed, any staff."""

    def decorator(view):
        @wraps(view)
        def wrapped(request, *args, **kwargs):
            if not request.user.is_authenticated:
                from django.contrib.auth.views import redirect_to_login  # needs the User model loaded

                return redirect_to_login(request.get_full_path())
            allowed = request.user.is_staff and all(request.user.can(p) for p in permissions)
            if not allowed or (any_of and not any(request.user.can(p) for p in any_of)):
                raise PermissionDenied
            return view(request, *args, **kwargs)

        return wrapped

    return decorator
