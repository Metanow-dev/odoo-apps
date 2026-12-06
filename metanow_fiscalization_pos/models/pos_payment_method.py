from odoo import api, fields, models
from odoo.addons.metanow_fiscalization.efis import profile as efis_profile

from . import mapping


class PosPaymentMethod(models.Model):
    _inherit = "pos.payment.method"

    # Whether this module's till settings apply: the paired efis's country profile says so
    # (sendBeforePrint), never a country set here. The forms show them only then.
    metanow_fiscal_receipts_first = fields.Boolean(
        string="Receipts registered before printing", compute="_compute_metanow_fiscal_receipts_first",
        help="The country profile of the efis this company is paired with sends a receipt to the authority before it is printed.")

    def _compute_metanow_fiscal_receipts_first(self):
        mapping.set_receipts_first(self)

    # One of the codes efis's country profile lists under paymentMethods.
    metanow_fiscal_xk_payment_type = fields.Char(
        string="Payment type",
        help="The payment type code from efis's Kosovo country profile.",
    )

    @api.constrains("metanow_fiscal_xk_payment_type")
    def _check_metanow_fiscal_xk_payment_type(self):
        mapping.check(self, "metanow_fiscal_xk_payment_type", efis_profile.PAYMENT_METHODS)
