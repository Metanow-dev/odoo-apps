"""eFis step 3: the company activates eFis from Settings (efis/activation.py)."""

import json
import logging

from odoo import api, fields, models
from odoo.exceptions import UserError

from ..efis import activation

_logger = logging.getLogger(__name__)


class ResCompany(models.Model):
    _inherit = "res.company"

    metanow_fiscal_activation_country = fields.Many2one(
        "res.country", copy=False, readonly=True, string="eFis i kërkuar për / eFis asked for")
    metanow_fiscal_activation_state = fields.Selection(
        [(state, state) for state in activation.STATES], copy=False, readonly=True,
        string="Aktivizimi i eFis / eFis activation")
    metanow_fiscal_activation_message = fields.Char(copy=False, readonly=True,
                                                    string="Mesazhi i aktivizimit / Activation message")

    @api.model
    def _metanow_fiscal_activation_door(self):
        """(url, token, database) when Metanow hosts this database, else None."""
        params = self.env["ir.config_parameter"].sudo()
        url = params.get_param(activation.PARAM_URL)
        token = params.get_param(activation.PARAM_TOKEN)
        name = params.get_param(activation.PARAM_NAME) or getattr(self.env.cr, "dbname", "")
        return (url, token, name) if url and token else None

    @api.model
    def _metanow_fiscal_activation_options(self, refresh=False):
        """The countries Metanow activates eFis for, each with its numbering models (cached)."""
        params = self.env["ir.config_parameter"].sudo()
        cached = params.get_param(activation.PARAM_OPTIONS)
        if cached and not refresh:
            try:
                return {code: tuple(models) for code, models in json.loads(cached).items()}
            except ValueError:
                pass
        door = self._metanow_fiscal_activation_door()
        if not door:
            return {}
        url, token, database = door
        try:
            status, body = activation.ask(url, {"database": database, "token": token, "action": "options"})
        except (activation.Unreachable, ValueError) as error:
            _logger.info("efis activation options not read: %s", error)
            return {}
        found = activation.options(body) if status == 200 else {}
        if found:
            params.set_param(activation.PARAM_OPTIONS, json.dumps({k: list(v) for k, v in found.items()}))
        return found

    def _metanow_fiscal_activation_models(self):
        """The numbering models offered for this company's country; () where none is offered."""
        self.ensure_one()
        code = (self.country_id.code or "").upper()
        return self._metanow_fiscal_activation_options().get(code, ())

    def _metanow_fiscal_activate(self, numbering_model=None, email=None):
        """Ask Metanow for this company's eFis business, in the company's own country."""
        self.ensure_one()
        if self.metanow_fiscal_tenant:
            raise UserError("Kjo kompani është tashmë e çiftuar me efis. / This company is already paired with efis.")
        allowed = self._metanow_fiscal_activation_models()
        if not allowed:
            raise UserError("Metanow nuk aktivizon eFis për shtetin e kësaj kompanie; kontrolloni shtetin te kompania. "
                            "/ Metanow does not activate eFis for this company's country; check the company's country.")
        numbering = allowed[0] if len(allowed) == 1 else numbering_model
        if numbering not in allowed:
            raise UserError("Zgjidhni si numërohen faturat; efis e ngrin këtë zgjedhje. "
                            "/ Choose how invoices are numbered; efis freezes this choice.")
        email = (email or self.env.user.email or self.email or "").strip()
        if "@" not in email:
            raise UserError("Vendosni e-mailin e personit që do të zotërojë eFis. "
                            "/ Set the e-mail of the person who will own eFis.")
        self.sudo().write({"metanow_fiscal_activation_country": self.country_id.id,
                           "metanow_fiscal_activation_state": "requested",
                           "metanow_fiscal_activation_message": False})
        return self._metanow_fiscal_activation_step("request", {
            "country": (self.country_id.code or "").upper(), "numberingModel": numbering, "email": email, "name": self.name, "taxId": self.vat or ""})

    def _metanow_fiscal_activation_step(self, action="status", extra=None):
        """One exchange with Metanow's door, and what its answer means for this company."""
        self.ensure_one()
        door = self._metanow_fiscal_activation_door()
        if not door:
            raise UserError("Kjo bazë të dhënash nuk aktivizon eFis nga Metanow; çiftoni me kod. "
                            "/ This database does not activate eFis through Metanow; pair with a code.")
        url, token, database = door
        country = self.metanow_fiscal_activation_country
        payload = dict({"country": (getattr(country, "code", "") or "").upper()}, **(extra or {}),
                       database=database, token=token, action=action)
        try:
            status, body = activation.ask(url, payload)
        except activation.Unreachable as error:
            _logger.info("efis activation for company %s: Metanow did not answer: %s", self.id, error)
            self.sudo().metanow_fiscal_activation_message = (
                "Metanow nuk u përgjigj; provohet përsëri vetë. / Metanow did not answer; it is asked again by itself.")
            return False
        except ValueError as error:
            raise UserError(str(error)) from error
        message = str(body.get("message") or "")[:250]
        state = body.get("state")
        if status >= 400 or state in ("refused", "none"):
            # A client fault is final: shown, never asked again.
            self.sudo().write({"metanow_fiscal_activation_state": "refused",
                               "metanow_fiscal_activation_message": message or f"HTTP {status}"})
            return False
        if state == "ready" and body.get("pairingCode") and body.get("efisUrl") and action != "paired":
            return self._metanow_fiscal_activation_pair(body, message)
        values = {"metanow_fiscal_activation_message": message}
        if state in activation.STATES:
            values["metanow_fiscal_activation_state"] = state
        self.sudo().write(values)
        return state == "paired"

    def _metanow_fiscal_activation_pair(self, body, message):
        efis_url = str(body["efisUrl"])
        if not efis_url.startswith("https://"):
            self.sudo().metanow_fiscal_activation_message = "efis address is not https"
            return False
        self.sudo().metanow_fiscal_api_url = efis_url
        try:
            self._metanow_fiscal_pair(str(body["pairingCode"]))
        except UserError as error:
            # The code is single-use; the next status call is given a new one.
            self.sudo().metanow_fiscal_activation_message = str(error)[:250]
            return False
        self.sudo().write({"metanow_fiscal_activation_state": "paired",
                           "metanow_fiscal_activation_message": message,
                           "metanow_fiscal_enabled": True})
        self._metanow_fiscal_activation_step("paired")
        return True

    @api.model
    def _cron_metanow_fiscal_activation(self):
        """Ask again for each company whose activation is under way."""
        if not self._metanow_fiscal_activation_door():
            return
        for company in self.sudo().search([("metanow_fiscal_activation_state", "in", ("requested", "ready")),
                                           ("metanow_fiscal_tenant", "=", False)]):
            try:
                company._metanow_fiscal_activation_step("status")
            except UserError as error:
                _logger.warning("efis activation for company %s: %s", company.id, error)
