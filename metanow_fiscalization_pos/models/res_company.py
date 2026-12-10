from odoo import api, models


class ResCompany(models.Model):
    _inherit = "res.company"

    @api.model
    def _load_pos_data_fields(self, *args, **kwargs):
        # The till prints the company's SEF identifier (base module, res_company) on its own
        # receipt (point_of_sale.pos_order_receipt), which reads the company from what the till
        # was given. An empty list would be Odoo's "every field", which already holds it
        # (pos.load.mixin). eFis step 1: the authority environment too, for the TEST notices.
        fields = super()._load_pos_data_fields(*args, **kwargs)
        return fields + ["metanow_fiscal_xk_sef_identifier", "metanow_fiscal_authority_environment"] if fields else fields
