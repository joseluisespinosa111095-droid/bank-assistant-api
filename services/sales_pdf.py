"""Customer documents. Explicit fields only, never CRM notes or follow-up content."""
from base64 import b64decode
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from core.utils import get_crm_timezone
from services.commerce import _as_utc

METHODS = {"cash":"Efectivo", "card":"Tarjeta", "transfer":"Transferencia", "other":"Otro"}
INK = "#10213D"
BLUE = "#006BC9"


def money(cents):
    return f"${cents//100:,}.{cents%100:02d} MXN"


def para(value, size=10, bold=False, color=INK):
    style = ParagraphStyle("body", fontName="Helvetica-Bold" if bold else "Helvetica",
                           fontSize=size, leading=size*1.4, textColor=colors.HexColor(color))
    return Paragraph(escape(str(value)).replace("\n", "<br/>"), style)


def document(tenant, title, number, at, name, rows, widths, total, extra):
    buf = BytesIO()
    pdf = SimpleDocTemplate(buf, pagesize=letter, leftMargin=42, rightMargin=42,
        topMargin=42, bottomMargin=55, title=f"{title} {number}", author=tenant.name)
    parts = []
    if tenant.logo_data_url:
        try:
            logo = Image(BytesIO(b64decode(tenant.logo_data_url.split(",", 1)[1], validate=True)))
            logo._restrictSize(108, 50)
            logo.hAlign = "LEFT"
            parts.extend([logo, Spacer(1, 9)])
        except (IndexError, ValueError, OSError):
            pass
    parts.extend([para(tenant.name, 18, True),
                  para("  ·  ".join(filter(None, [tenant.business_phone, tenant.business_address])), 9),
                  Spacer(1, 22), para(title.upper(), 12, True, BLUE),
                  para(number + "   /   " + at.astimezone(get_crm_timezone()).strftime("%d/%m/%Y  %H:%M")),
                  Spacer(1, 14), para("Para " + name, 13, True), Spacer(1, 20)])
    table = Table(rows, colWidths=widths, repeatRows=1, hAlign="LEFT")
    table.setStyle(TableStyle([
        ("BACKGROUND",(0,0),(-1,0),colors.HexColor(INK)), ("TEXTCOLOR",(0,0),(-1,0),colors.white),
        ("FONTNAME",(0,0),(-1,0),"Helvetica-Bold"), ("FONTSIZE",(0,0),(-1,-1),9),
        ("ROWBACKGROUNDS",(0,1),(-1,-1),[colors.HexColor("#EFF6FF"), colors.white]),
        ("VALIGN",(0,0),(-1,-1),"TOP"), ("ALIGN",(1,0),(-1,-1),"RIGHT"),
        ("TOPPADDING",(0,0),(-1,-1),9), ("BOTTOMPADDING",(0,0),(-1,-1),9)]))
    parts.extend([table, Spacer(1, 18), para(total, 15, True, BLUE), Spacer(1, 16)])
    parts.extend(extra)

    def footer(canvas, doc):
        canvas.setFillColor(colors.HexColor("#536886"))
        canvas.setFont("Helvetica", 9)
        canvas.drawString(42, 29, "NURA   /   " + number)
        canvas.drawRightString(570, 29, "Página " + str(doc.page))
    pdf.build(parts, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()


def quote_pdf(tenant, q):
    from datetime import datetime
    rows = [["Concepto", "Cantidad", "Precio unitario", "Importe"]]
    for line in q["items"]:
        rows.append([para(line["description"], 9), f"{line['quantity']:g}",
                     f"${line['unit_price']:,.2f}", f"${line['subtotal']:,.2f}"])
    extra = []
    if q.get("valid_until"):
        extra.append(para("Vigencia hasta " + q["valid_until"]))
    if q["customer_terms"]:
        extra.extend([para("Condiciones", 11, True), para(q["customer_terms"]), Spacer(1, 14)])
    extra.append(para("Cotización informativa. Importes en pesos mexicanos.", 9))
    return document(tenant, "Cotización", q["quote_number"], datetime.fromisoformat(q["created_at"]),
                    q["contact_name"], rows, [230,76,108,110], f"Total   ${q['total_amount']:,.2f} MXN", extra)


def receipt_pdf(tenant, sale, payment, quote_number):
    rows = [["Movimiento", "Importe"],
            ["Total de la venta", money(sale.total)],
            ["Saldo anterior", money(payment.balance + payment.amount)],
            ["Pago recibido", money(payment.amount)],
            ["Saldo después de este pago", money(payment.balance)]]
    return document(tenant, "Recibo de pago", payment.number, _as_utc(payment.created_at),
        payment.customer_name, rows, [310,214], "Recibimos   " + money(payment.amount),
        [para(f"{sale.number}   /   {quote_number}   /   {METHODS[payment.method]}"),
         *[para(f"{x['description']} · {x['quantity100']/100:g} × {money(x['price'])}"
                + (f" · Descuento {money(x['discount'])}" if x['discount'] else "")
                + f" · {money(x['subtotal'])}", 9) for x in (sale.lines or [])],
         Spacer(1,12), para("Comprobante de pago. No sustituye una factura fiscal.", 9)])
