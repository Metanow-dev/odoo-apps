import logging

from odoo import api, models

from odoo.addons.metanow_fiscalization.efis import client as efis_client

from . import mapping

_logger = logging.getLogger(__name__)

# eFis step 3: what stops a fiscal till from opening. efis's own words (its health attention
# codes and its refusal code), never a country: a business whose certificate is missing or
# expired cannot have a receipt signed, and a suspended one has every write refused.
NO_SIGNING = ("certificate_missing", "certificate_expired")
SUSPENDED = "business_suspended"
# efis's quota state past the hard limit: every new document is refused (quota_exceeded).
QUOTA_BLOCKED = "blocked"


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

    def _metanow_fiscal_till_refusal(self):
        """Why a fiscal till of this company may not open now, in words; None when it may.

        Read live from efis at the moment the till opens. A business efis refuses (suspended, or
        a credential it no longer knows) or one that cannot sign is refused everywhere. When efis
        does not answer, the till is refused only where receipts must reach the authority before
        they are printed (the profile's sendBeforePrint): elsewhere sales are queued for efis.
        """
        self.ensure_one()
        if not self.metanow_fiscal_enabled or not self.metanow_fiscal_tenant:
            return None
        try:
            response = self._metanow_fiscal_client().get_health()
        except efis_client.EfisUnavailable as error:
            _logger.warning("efis did not answer the till check for company %s: %s", self.id, error)
            if mapping.receipts_first(self):
                return ("eFis nuk përgjigjet, ndaj kupat fiskale nuk mund të lëshohen. Provoni përsëri pas pak. "
                        "/ eFis is not answering, so fiscal receipts cannot be issued. Try again shortly.")
            return None
        body = response.body if isinstance(response.body, dict) else {}
        if response.status == 403 and body.get("code") == SUSPENDED:
            return ("Biznesi është pezulluar në eFis; shitjet fiskale janë ndalur. Kontaktoni Metanow. "
                    "/ The business is suspended in eFis; fiscal sales are stopped. Contact Metanow.")
        if response.status == 200 and body.get("suspended") is True:
            # efis's health says so before a sale is refused (eFis step 1, 10 Dec 2026).
            return ("Biznesi është pezulluar në eFis; shitjet fiskale janë ndalur. Kontaktoni Metanow. "
                    "/ The business is suspended in eFis; fiscal sales are stopped. Contact Metanow.")
        quota = body.get("quota") if isinstance(body.get("quota"), dict) else {}
        if response.status == 200 and quota.get("state") == QUOTA_BLOCKED:
            upgrade = quota.get("upgradeUrl") or ""
            return ("Kuota mujore e dokumenteve në eFis është tejkaluar; shitjet fiskale janë ndalur. "
                    "/ The monthly eFis document quota is exceeded; fiscal sales are stopped."
                    + (f" {upgrade}" if upgrade else ""))
        if response.status in (401, 403):
            return ("eFis nuk e njeh më këtë Odoo; çiftojeni përsëri te Cilësimet. "
                    "/ eFis no longer knows this Odoo; pair it again in Settings.")
        if response.status != 200:
            return None if not mapping.receipts_first(self) else (
                f"eFis nuk dha gjendjen ({response.status}); kupat fiskale nuk mund të lëshohen. "
                f"/ eFis did not give its state ({response.status}); fiscal receipts cannot be issued.")
        blocking = [code for code in body.get("attention") or [] if code in NO_SIGNING]
        if blocking:
            return ("Certifikata fiskale mungon ose ka skaduar; ngarkoni një të re në eFis. "
                    "/ The fiscal certificate is missing or has expired; upload a new one in eFis. "
                    f"({', '.join(blocking)})")
        return None
