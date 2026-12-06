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
                streams[res_id] = {"stream": io.BytesIO(moves[res_id]._metanow_fiscal_efis_pdf()), "attachment": None}
            else:
                streams[res_id] = rendered[res_id]
        return streams
