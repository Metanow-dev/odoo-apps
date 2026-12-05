from odoo import api, models

# The template the fiscal block is written in, which point_of_sale.pos_order_receipt calls.
FISCAL_VALUES_TEMPLATE = "metanow_fiscalization_pos.pos_receipt_fiscal_values_metanow_fiscal_xk"


class IrUiView(models.Model):
    _inherit = "ir.ui.view"

    @api.model
    def _get_xml_ids_to_load(self):
        """The receipt templates the till loads, and the one the fiscal block is written in.

        The till renders point_of_sale.pos_order_receipt itself, from the templates in this list,
        so a template the receipt calls is loaded with them or the till cannot print the receipt.
        """
        return super()._get_xml_ids_to_load() + [FISCAL_VALUES_TEMPLATE]
