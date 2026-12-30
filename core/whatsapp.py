"""Text for WhatsApp messages. Links open WhatsApp with the message ready to send."""
from .models import BusinessSettings
from .utils import format_money


def sale_message(order):
    """A plain summary of a sale, to send to the customer."""
    lines = [f"{BusinessSettings.load().name}: sale {order.reference}"]
    lines += [
        f"{n}. {i.product_name}, {i.pack_label}: {i.quantity} x {format_money(i.unit_price)} = {format_money(i.line_total)}"
        for n, i in enumerate(order.items.all(), 1)
    ]
    if order.discount:
        lines.append(f"Discount: -{format_money(order.discount)}")
    if order.tax_amount:
        lines.append(f"{order.tax_name}: {format_money(order.tax_amount)}")
    if order.delivery_fee:
        lines.append(f"Transport: {format_money(order.delivery_fee)}")
    lines += [f"Total: {format_money(order.total)}", f"Paid: {format_money(order.amount_paid)}",
              f"Balance: {format_money(order.balance)}"]
    return "\n".join(lines)
