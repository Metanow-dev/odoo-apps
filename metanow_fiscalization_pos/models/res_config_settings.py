from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    metanow_fiscal_xk_sef_identifier = fields.Char(
        related="company_id.metanow_fiscal_xk_sef_identifier", readonly=False)
    metanow_fiscal_receipts_first = fields.Boolean(related="company_id.metanow_fiscal_receipts_first")
    metanow_fiscal_xk_location = fields.Char(related="company_id.metanow_fiscal_xk_location", readonly=False)
    metanow_fiscal_xk_business_unit_address = fields.Char(
        related="company_id.metanow_fiscal_xk_business_unit_address", readonly=False)
