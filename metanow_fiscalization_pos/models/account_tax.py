from odoo import api, fields, models
from odoo.addons.metanow_fiscalization.efis import profile as efis_profile

from . import mapping


class AccountTax(models.Model):
    _inherit = "account.tax"

    # Whether this module's till settings apply: the paired efis's country profile says so
    # (sendBeforePrint), never a country set here. The forms show them only then.
    metanow_fiscal_receipts_first = fields.Boolean(
        string="Receipts registered before printing", compute="_compute_metanow_fiscal_receipts_first",
        help="The country profile of the efis this company is paired with sends a receipt to the authority before it is printed.")

    def _compute_metanow_fiscal_receipts_first(self):
        mapping.set_receipts_first(self)

    # One of the codes efis's country profile lists under lines.taxRate. The rate is what the
    # receipt sends; the letter the receipt prints is efis's answer to it, published per line on
    # the print decision and stored on the order's line, so the authority's letter-to-rate table
    # stays in efis's country profile and this module keeps no copy of it (DEV-2813).
    # A 0% line that is exempt rather than zero-rated carries the exemption reason the base
    # module's field already holds.
    metanow_fiscal_xk_rate = fields.Char(
        string="Kosovo VAT rate",
        help="The rate code from efis's Kosovo country profile, such as 0, 8 or 18 from the list efis publishes.",
    )

    @api.constrains("metanow_fiscal_xk_rate")
    def _check_metanow_fiscal_xk_rate(self):
        mapping.check(self, "metanow_fiscal_xk_rate", efis_profile.TAX_RATES)
