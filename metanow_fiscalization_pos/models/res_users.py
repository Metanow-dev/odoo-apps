from odoo import fields, models

from . import mapping


class ResUsers(models.Model):
    _inherit = "res.users"

    # Whether this module's till settings apply: the paired efis's country profile says so
    # (sendBeforePrint), never a country set here. The forms show them only then.
    metanow_fiscal_receipts_first = fields.Boolean(
        string="Receipts registered before printing", compute="_compute_metanow_fiscal_receipts_first",
        help="The country profile of the efis this company is paired with sends a receipt to the authority before it is printed.")

    def _compute_metanow_fiscal_receipts_first(self):
        mapping.set_receipts_first(self)

    # Who is at the till. The receipt names its operator, and a reprint names the operator who
    # asked for it; empty falls back to the point of sale's own code.
    metanow_fiscal_xk_operator_code = fields.Char(
        string="Operator code",
        help="Empty means the point of sale's own operator code.",
    )
