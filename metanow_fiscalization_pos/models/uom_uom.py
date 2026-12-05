from odoo import api, fields, models
from odoo.addons.metanow_fiscalization.efis import profile as efis_profile

from . import mapping


class UomUom(models.Model):
    _inherit = "uom.uom"

    # Whether this module's till settings apply: the paired efis's country profile says so
    # (sendBeforePrint), never a country set here. The forms show them only then.
    metanow_fiscal_receipts_first = fields.Boolean(
        string="Receipts registered before printing", compute="_compute_metanow_fiscal_receipts_first",
        help="The country profile of the efis this company is paired with sends a receipt to the authority before it is printed.")

    def _compute_metanow_fiscal_receipts_first(self):
        mapping.set_receipts_first(self)

    # One of the codes efis's country profile lists under lines.unit: the authority's units of
    # measure. Which Odoo unit is which of them is the taxpayer's decision; empty refuses a
    # sale of this unit before it is issued.
    metanow_fiscal_xk_unit = fields.Char(
        string="ATK unit",
        help="The unit of measure code from efis's Kosovo country profile.",
    )

    @api.constrains("metanow_fiscal_xk_unit")
    def _check_metanow_fiscal_xk_unit(self):
        mapping.check(self, "metanow_fiscal_xk_unit", efis_profile.UNITS)
