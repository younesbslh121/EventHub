"""Stateless, bounded event function. Same input yields same private object key.
The runner is a local FaaS adapter; the function owns no persistent state.
"""

from io import BytesIO
import qrcode
from reportlab.pdfgen import canvas
from reportlab.lib.utils import ImageReader
from opentelemetry import trace


def render(ticket):
    b = BytesIO()
    c = canvas.Canvas(b, pagesize=(595, 420))
    c.setFillColorRGB(0.06, 0.12, 0.20)
    c.rect(0, 0, 595, 420, fill=1, stroke=0)
    c.setFillColorRGB(0.33, 0.91, 0.71)
    c.setFont("Helvetica-Bold", 28)
    c.drawString(36, 365, "EVENTHUB / BILLET")
    c.setFillColorRGB(1, 1, 1)
    c.setFont("Helvetica-Bold", 19)
    c.drawString(36, 315, ticket["title"][:42])
    c.setFont("Helvetica", 12)
    c.drawString(36, 285, ticket["date"][:16].replace("T", " à "))
    c.drawString(36, 260, ticket["ticket_type"])
    c.setFont("Helvetica", 9)
    c.drawString(36, 80, "Référence : " + ticket["id"])
    c.drawString(
        36,
        60,
        "Usage unique. La validité est vérifiée au contrôle, même après téléchargement.",
    )
    qr = qrcode.make(ticket["code"])
    im = BytesIO()
    qr.save(im, format="PNG")
    im.seek(0)
    c.drawImage(ImageReader(im), 365, 125, 170, 170)
    c.showPage()
    c.save()
    return b.getvalue()


def handle(event, storage):
    if event["type"] != "TicketIssued":
        raise ValueError("Unexpected event")
    with trace.get_tracer("ticket-function").start_as_current_span(
        "generate-ticket-pdf"
    ):
        t = event["data"]
        key = t["id"] + ".pdf"
        storage.put(key, render(t))
        return key
