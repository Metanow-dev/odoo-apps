from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

from odoo.addons.metanow_fiscalization.efis import registry as efis_registry

from . import mapping


class PosConfig(models.Model):
    _inherit = "pos.config"

    # Whether this module's till settings apply: the paired efis's country profile says so
    # (sendBeforePrint), never a country set here. The forms show them only then.
    metanow_fiscal_receipts_first = fields.Boolean(
        string="Receipts registered before printing", compute="_compute_metanow_fiscal_receipts_first",
        help="The country profile of the efis this company is paired with sends a receipt to the authority before it is printed.")

    def _compute_metanow_fiscal_receipts_first(self):
        mapping.set_receipts_first(self)

    # DEV-2437: the fiscal device whose cash this point of sale moves, picked from the codes efis
    # confirmed. Empty: this point of sale declares no cash to efis.
    metanow_fiscal_device_code = fields.Selection(
        selection="_metanow_fiscal_device_choices",
        string="Kodi i pajisjes në efis / efis device code",
        help="Gjendja fillestare, futjet dhe tërheqjet e parave deklarohen te efis për këtë pajisje. Bosh: nuk deklarohet asgjë. "
             "/ The opening float and cash put in or taken out are declared to efis for this device. Empty: nothing is declared.")

    # A business with three tills loses one of them on its own, and each till is its own point
    # of sale in the authority's registry, so these are per till and not per company. The base
    # module's company-wide codes are an invoice's, not a receipt's.
    metanow_fiscal_xk_business_unit_code = fields.Char(
        string="Business unit code",
        help="The business unit in the authority's registry.",
    )
    metanow_fiscal_xk_device_code = fields.Char(
        string="Device code",
        help="The point of sale in the authority's registry.",
    )
    metanow_fiscal_xk_operator_code = fields.Char(
        string="Operator code",
        help="Used when the user has no code of their own.",
    )
    metanow_fiscal_xk_location = fields.Char(
        string="Sale location",
        help="The point of sale's location, which efis requires.",
    )
    metanow_fiscal_xk_business_unit_address = fields.Char(
        string="Business unit address",
        help="Printed on every receipt.",
    )

    @api.model
    def _metanow_fiscal_device_choices(self):
        return self.env["res.company"]._metanow_fiscal_choices(efis_registry.DEVICE)

    @api.constrains("metanow_fiscal_device_code", "company_id")
    def _check_metanow_fiscal_device_code(self):
        for config in self:
            code = config.metanow_fiscal_device_code
            registry = config.company_id._metanow_fiscal_registry() if code else None
            if registry is not None and not registry.confirms(efis_registry.DEVICE, code):
                raise ValidationError(
                    f"{efis_registry.LABELS[efis_registry.DEVICE]}: {code} nuk është konfirmuar në efis "
                    f"për {config.company_id.name}. / {code} is not confirmed in efis for {config.company_id.name}.")

    def _metanow_fiscal_declares(self):
        self.ensure_one()
        return bool(self.company_id.metanow_fiscal_enabled and self.metanow_fiscal_device_code)

    def open_ui(self):
        """eFis step 3: a fiscal till does not open while eFis cannot fiscalise its sales."""
        for config in self:
            refusal = config.company_id._metanow_fiscal_till_refusal()
            if refusal:
                raise UserError(f"{config.name}: {refusal}")
        return super().open_ui()
