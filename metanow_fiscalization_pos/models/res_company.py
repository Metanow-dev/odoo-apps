from odoo import api, fields, models

from . import mapping


class ResCompany(models.Model):
    _inherit = "res.company"

    # Whether this module's till settings apply: the paired efis's country profile says so
    # (sendBeforePrint), never a country set here. The forms show them only then.
    metanow_fiscal_receipts_first = fields.Boolean(
        string="Receipts registered before printing", compute="_compute_metanow_fiscal_receipts_first",
        help="The country profile of the efis this company is paired with sends a receipt to the authority before it is printed.")

    def _compute_metanow_fiscal_receipts_first(self):
        mapping.set_receipts_first(self)

    # The certified SEF identifier, <SEF code>-<developer NUI>-<version>, which AI MF 01/2026
    # Art. 39 requires on every printed receipt. It is efis's own, assigned by its certification
    # record, and a till never states it on the wire: this module only prints it, and it is
    # configuration here because no efis route returns it to a client. Until it is filled in,
    # exactly as efis shows it, a Kosovo sale is refused before it is issued rather than printed
    # on a receipt that would fail certification.
    metanow_fiscal_xk_sef_identifier = fields.Char(
        string="SEF identifier",
        help="Enter it exactly as efis shows it.",
    )

    # Where an invoice is issued as a receipt (efis/kosovo.py): the sale location and the business
    # unit's address every receipt states. A till states its own (pos.config); an invoice, issued
    # from no till, states the company's.
    metanow_fiscal_xk_location = fields.Char(
        string="Invoice sale location",
        help="The location an invoice issued as a receipt states, which efis requires.")
    metanow_fiscal_xk_business_unit_address = fields.Char(
        string="Invoice business unit address",
        help="The business unit address printed on an invoice issued as a receipt.")

    @api.model
    def _load_pos_data_fields(self, *args, **kwargs):
        # The till prints it on its own receipt (point_of_sale.pos_order_receipt), which reads the
        # company from what the till was given.
        # An empty list would be Odoo's "every field", which already holds it (pos.load.mixin).
        fields = super()._load_pos_data_fields(*args, **kwargs)
        return fields + ["metanow_fiscal_xk_sef_identifier"] if fields else fields
