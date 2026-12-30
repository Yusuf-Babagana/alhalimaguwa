"""Turn records made by the old online shop into bookkeeping records.

Runs before the shop-only fields are removed, so nothing needed is lost."""
from django.db import migrations
from django.utils import timezone

METHODS = {"cash_on_delivery": "cash", "cash_at_store": "cash", "online": "bank_transfer"}
FULFILMENT = ["processing", "ready", "shipped", "delivered"]


def convert(apps, schema_editor):
    db = schema_editor.connection.alias

    def rows(app, name):
        return apps.get_model(app, name).objects.using(db)

    orders, payments = rows("orders", "Order"), rows("payments", "Payment")

    # Online payments that were started but never completed are not money.
    payments.filter(status="started").delete()
    for old, new in METHODS.items():
        orders.filter(payment_method=old).update(payment_method=new)
        payments.filter(method=old).update(method=new)

    for payment in payments.filter(status="refunded", refunded_on__isnull=True):
        payment.refunded_on = timezone.localdate(payment.updated_at)
        payment.save(update_fields=["refunded_on"])

    # Delivery stages are not bookkeeping: every one of them is simply a recorded sale.
    orders.filter(status__in=FULFILMENT).update(status="confirmed")
    history = rows("orders", "OrderStatusHistory")
    history.filter(status__in=FULFILMENT, note="").delete()
    history.filter(status__in=FULFILMENT).update(status="confirmed")

    for order in orders.exclude(delivery_address=""):
        order.notes = f"{order.notes}\nDelivered to: {order.delivery_address}".strip()
        order.save(update_fields=["notes"])

    customers = rows("customers", "CustomerProfile")
    customers.filter(customer_type="wholesale").exclude(wholesale_status="approved").update(customer_type="retail")
    for address in rows("customers", "CustomerAddress").filter(is_default=True):
        customers.filter(pk=address.customer_id, address="").update(
            address=f"{address.address}, {address.city}, {address.state}"[:255])

    for profile in rows("accounts", "StaffProfile").all():
        if "manage_content" in profile.permissions:
            profile.permissions = [p for p in profile.permissions if p != "manage_content"]
            profile.save(update_fields=["permissions"])


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0002_books_fields"),
        ("accounts", "0001_initial"),
        ("customers", "0002_books_fields"),
        ("inventory", "0003_books_fields"),
        ("payments", "0002_books_fields"),
        ("orders", "0002_initial"),
    ]
    operations = [migrations.RunPython(convert, migrations.RunPython.noop)]
