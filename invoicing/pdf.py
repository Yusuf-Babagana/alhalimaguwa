"""The downloadable invoice, drawn with ReportLab (pure Python, so it runs on PythonAnywhere)."""
import io
from pathlib import Path
from xml.sax.saxutils import escape

from django.utils.formats import date_format
from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Image, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from core.models import BusinessSettings
from core.utils import format_money

FONTS = Path(__file__).resolve().parent / "fonts"  # DejaVu Sans includes the naira sign
pdfmetrics.registerFont(TTFont("Body", FONTS / "DejaVuSans.ttf"))
pdfmetrics.registerFont(TTFont("Body-Bold", FONTS / "DejaVuSans-Bold.ttf"))

NAVY = colors.HexColor("#0B2A4A")
RULE = colors.HexColor("#D5DCE4")
MUTED = colors.HexColor("#52616F")

base = ParagraphStyle("base", fontName="Body", fontSize=8.5, leading=12.5, textColor=NAVY)
right = ParagraphStyle("right", parent=base, alignment=TA_RIGHT)
bold = ParagraphStyle("bold", parent=base, fontName="Body-Bold")
bold_right = ParagraphStyle("bold_right", parent=bold, alignment=TA_RIGHT)
head = ParagraphStyle("head", parent=bold, textColor=colors.white)
head_right = ParagraphStyle("head_right", parent=head, alignment=TA_RIGHT)
muted = ParagraphStyle("muted", parent=base, textColor=MUTED)
business_name = ParagraphStyle("business", parent=bold, fontSize=14, leading=18)
title = ParagraphStyle("title", parent=bold_right, fontSize=20, leading=25)


def _text(value):
    return escape(str(value or "")).replace("\n", "<br/>")


def _logo(business):
    if not business.logo:
        return None
    try:
        image = Image(business.logo.path)
        scale = min(45 * mm / image.imageWidth, 20 * mm / image.imageHeight)
        image.drawWidth, image.drawHeight = image.imageWidth * scale, image.imageHeight * scale
        image.hAlign = "LEFT"
        return image
    except (OSError, ValueError):
        return None


def build_invoice(order):
    business, invoice = BusinessSettings.load(), order.invoice
    amount = lambda value: format_money(value, always_decimals=True)  # noqa: E731
    out = io.BytesIO()
    doc = SimpleDocTemplate(
        out, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm, bottomMargin=18 * mm,
        title=f"Invoice {invoice.number}", author=business.name,
    )
    width = doc.width

    contact = [business.address, business.phone, business.email]
    seller = [_logo(business), Paragraph(_text(business.name), business_name),
              Paragraph("<br/>".join(_text(c) for c in contact if c), muted)]
    status = "Void" if order.status == "cancelled" else order.get_payment_status_display()
    facts = Paragraph(
        f"<b>{_text(invoice.number)}</b><br/>Date: {date_format(invoice.date, 'j M Y')}<br/>"
        f"Sale: {_text(order.reference)}<br/>Payment status: {_text(status)}", right)
    top = Table([[[s for s in seller if s], [Paragraph("Invoice", title), facts]]], colWidths=[width * 0.55, width * 0.45])
    top.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (0, 0), 0),
                             ("RIGHTPADDING", (-1, 0), (-1, 0), 0)]))

    buyer = [order.contact_name]
    if order.customer and order.customer.business_name:
        buyer.append(order.customer.business_name)
    if order.customer:
        buyer.append(order.customer.address)
    buyer += [order.contact_phone, order.contact_email]
    people = Table([[[Paragraph("Bill to", bold), Paragraph("<br/>".join(_text(b) for b in buyer if b), base)]]],
                   colWidths=[width])
    people.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (0, 0), 0),
        ("LINEABOVE", (0, 0), (-1, 0), 0.6, RULE), ("TOPPADDING", (0, 0), (-1, -1), 8),
    ]))

    rows = [[Paragraph("Product", head), Paragraph("Quantity", head_right), Paragraph("Unit price", head_right),
             Paragraph("Amount", head_right)]]
    for item in order.items.all():
        rows.append([
            Paragraph(f"{_text(item.product_name)}<br/><font color='#52616F'>{_text(item.pack_label)}</font>", base),
            Paragraph(str(item.quantity), right), Paragraph(amount(item.unit_price), right),
            Paragraph(amount(item.line_total), right),
        ])
    items = Table(rows, colWidths=[width * 0.46, width * 0.12, width * 0.2, width * 0.22], repeatRows=1)
    items.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), NAVY), ("LINEBELOW", (0, 1), (-1, -1), 0.5, RULE),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))

    sums = [("Subtotal", order.subtotal), ("Discount", -order.discount)]
    if order.tax_amount:
        sums.append((f"{order.tax_name} ({order.tax_rate.normalize():f}%)", order.tax_amount))
    sums += [("Transport", order.delivery_fee), ("Total", order.total), ("Amount paid", order.amount_paid),
             ("Balance to pay", order.balance)]
    strong = {"Total", "Balance to pay"}
    totals = Table(
        [[Paragraph(_text(label), bold if label in strong else base),
          Paragraph(amount(value), bold_right if label in strong else right)] for label, value in sums],
        colWidths=[width * 0.24, width * 0.22], hAlign="RIGHT",
    )
    total_row = [label for label, _ in sums].index("Total")
    totals.setStyle(TableStyle([
        ("LINEABOVE", (0, total_row), (-1, total_row), 0.8, NAVY), ("LINEABOVE", (0, -1), (-1, -1), 0.8, NAVY),
        ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))

    closing = []
    if order.balance > 0 and business.bank_ready:
        closing += [Paragraph("Pay to", bold), Paragraph(
            f"{_text(business.bank_name)}<br/>{_text(business.bank_account_name)}<br/>{_text(business.bank_account_number)}", base),
            Spacer(1, 4 * mm)]
    if business.invoice_note:
        closing.append(Paragraph(_text(business.invoice_note), muted))

    doc.build([top, Spacer(1, 8 * mm), people, Spacer(1, 7 * mm), items, Spacer(1, 4 * mm), KeepTogether(totals),
               Spacer(1, 8 * mm), KeepTogether(closing)])
    return out.getvalue()
