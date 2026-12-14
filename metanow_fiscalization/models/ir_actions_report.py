"""The printed invoice is efis's own PDF (decided 3 Dec 2026).

Odoo prints an invoice, and keeps the PDF it sends, through one report rendering; the hook below
puts efis's PDF in the place of Odoo's layout for every invoice efis has numbered, and refuses to
print Odoo's layout for a fiscal invoice efis has not numbered yet or the authority refused. Any
other record, and any invoice of a company that does not fiscalise with efis, is printed by Odoo
as before. Nothing is computed here: the PDF is efis's bytes as efis served them.
"""

import io
from collections import OrderedDict

from odoo import models
from odoo.exceptions import UserError

# Odoo's invoice reports. Odoo 17+ marks them with is_invoice_report; the names are the fallback.
INVOICE_REPORTS = ("account.report_invoice", "account.report_invoice_with_payments")


class IrActionsReport(models.Model):
    _inherit = "ir.actions.report"

    def _metanow_fiscal_is_invoice_report(self, report):
        return report.model == "account.move" and (
            bool(getattr(report, "is_invoice_report", False)) or report.report_name in INVOICE_REPORTS)

    def _render_qweb_pdf_prepare_streams(self, report_ref, data, res_ids=None):
        report = self._get_report(report_ref)
        if not res_ids or not self._metanow_fiscal_is_invoice_report(report):
            return super()._render_qweb_pdf_prepare_streams(report_ref, data, res_ids=res_ids)
        moves = {move.id: move for move in self.env["account.move"].browse(res_ids)}
        refusals = [refusal for refusal in (move._metanow_fiscal_print_refusal() for move in moves.values()) if refusal]
        if refusals:
            raise UserError("\n".join(refusals))
        from_efis = [res_id for res_id in res_ids if moves[res_id]._metanow_fiscal_prints_with_efis()]
        if not from_efis:
            return super()._render_qweb_pdf_prepare_streams(report_ref, data, res_ids=res_ids)
        rest = [res_id for res_id in res_ids if res_id not in from_efis]
        rendered = super()._render_qweb_pdf_prepare_streams(report_ref, data, res_ids=rest) if rest else {}
        streams = OrderedDict()
        for res_id in res_ids:
            if res_id in from_efis:
                move = moves[res_id]
                stream = io.BytesIO(move._metanow_fiscal_efis_pdf())
                if move._metanow_fiscal_waiting_registration():
                    stream = self._metanow_fiscal_pending_stamp(stream, move)
                streams[res_id] = {"stream": stream, "attachment": None}
            else:
                streams[res_id] = rendered[res_id]
        return streams

    def _metanow_fiscal_pending_stamp(self, stream, move):
        """efis's PDF of an invoice the authority has not registered yet, with WAITING_MARK across
        the top of every page (walkthrough 14 Dec 2026, item 22). Nothing efis printed is changed or
        covered: the mark is drawn over the page's top margin. A PDF the mark cannot be drawn on is
        not printed, rather than printed without it."""
        try:
            return stamp_pdf(stream, WAITING_MARK)
        except Exception as error:  # noqa: BLE001 - any failure of the PDF libraries
            raise UserError(
                f"{move.name}: fatura pret regjistrimin dhe shënimi nuk u vendos në PDF; printojeni pasi të regjistrohet. "
                f"/ The invoice is waiting for registration and the mark could not be put on its PDF; "
                f"print it once it is registered. ({error})") from error


# Printed on efis's PDF while the authority has not registered the invoice (item 22).
WAITING_MARK = "NË PRITJE TË REGJISTRIMIT / WAITING FOR REGISTRATION"


def stamp_pdf(stream, text):
    """The PDF in stream with text in a box at the top of each page. Odoo's own PDF libraries."""
    from reportlab.lib import colors  # noqa: PLC0415
    from reportlab.pdfgen import canvas  # noqa: PLC0415
    from odoo.tools.pdf import PdfFileReader, PdfFileWriter  # noqa: PLC0415

    original = PdfFileReader(stream, strict=False, overwriteWarnings=False)
    packet = io.BytesIO()
    drawing = canvas.Canvas(packet)
    for number in range(original.getNumPages()):
        page = original.getPage(number)
        width = float(abs(page.mediaBox.getWidth()))
        height = float(abs(page.mediaBox.getHeight()))
        drawing.setPageSize((width, height))
        drawing.setFillColor(colors.Color(1, 1, 1, 0.9))
        drawing.setStrokeColor(colors.Color(0.77, 0.27, 0.30))
        drawing.setLineWidth(1.5)
        drawing.rect(width * 0.12, height - 30, width * 0.76, 22, fill=1, stroke=1)
        drawing.setFillColor(colors.Color(0.77, 0.27, 0.30))
        drawing.setFont("Helvetica-Bold", 11)
        drawing.drawCentredString(width / 2, height - 23, text)
        drawing.showPage()
    drawing.save()
    marks = PdfFileReader(packet, overwriteWarnings=False)
    output = PdfFileWriter()
    for number in range(original.getNumPages()):
        output.addPage(original.getPage(number))
        page = output.getPage(-1)
        page.mergePage(marks.getPage(number))
    result = io.BytesIO()
    output.write(result)
    result.seek(0)
    return result
