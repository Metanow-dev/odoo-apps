"""The form a person registers a paper receipt from the special block with (DEV-2586).

The receipt's lines and payments are the order's own, entered as for any other order. This form
asks only for what the paper adds: which of the till's device incidents it was written under (the
list is efis's, read when the form opens), the serial printed on it and the time written on it.
Nothing here talks to efis or writes an answer from efis: the order does both, in its one write
per answer. A refusal is shown here in plain words, in the reader's language, and the form stays
open to correct it.
"""

from odoo import api, fields, models
from odoo.exceptions import UserError

from .. import paper


class SpecialBlock(models.TransientModel):
    _name = "metanow.fiscal.xk.special.block"
    _description = "Paper receipt from the special block"

    order_id = fields.Many2one("pos.order", string="Order", required=True, readonly=True, ondelete="cascade")
    incident_ids = fields.One2many(
        "metanow.fiscal.xk.special.block.incident", "wizard_id", string="Device incidents")
    incident_id = fields.Many2one(
        "metanow.fiscal.xk.special.block.incident",
        string="Device incident",
        domain="[('wizard_id', '=', id)]",
        help="The stop of the point of sale during which the receipt was written, as efis holds it.")
    serial = fields.Char(
        string="Paper receipt serial",
        help="The number printed on the special block's receipt.")
    paper_time = fields.Datetime(
        string="Time written on the paper",
        help="The date and time the paper receipt states.")
    # The serials efis already lists under this point of sale's incidents, one per line, so a
    # serial used before is named before anything is sent.
    taken_serials = fields.Text(string="Serials already registered", readonly=True)
    message = fields.Text(string="efis's answer", readonly=True)
    can_register = fields.Boolean(string="Can be registered", compute="_compute_can_register")

    @api.depends("order_id")
    def _compute_can_register(self):
        for wizard in self:
            order = wizard.order_id
            wizard.can_register = bool(order) and not order.metanow_fiscal_xk_document_id and (
                order.metanow_fiscal_xk_state in (False, None, "refused"))

    def _metanow_fiscal_xk_choose(self, incident=None):
        """Preselect the incident already used for this receipt, else the open one, else the latest."""
        self.ensure_one()
        options = list(self.incident_ids)
        chosen = next((option for option in options if incident and option.incident == incident), None)
        chosen = chosen or next((option for option in options if option.is_open), None)
        chosen = chosen or (options[0] if options else None)
        if chosen:
            self.incident_id = chosen

    def _metanow_fiscal_xk_reopen(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Paper receipt from the special block"),
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "target": "new",
        }

    def action_metanow_fiscal_xk_register(self):
        """Send the paper receipt to efis. On a refusal, keep the form open with efis's answer."""
        self.ensure_one()
        if not self.incident_id:
            raise UserError(self.env._(paper.NO_INCIDENT))
        try:
            issued_at = paper.issued_at(self.paper_time)
        except ValueError as error:
            raise UserError(self.env._("The time written on the paper cannot be read.")) from error
        taken = [line for line in (self.taken_serials or "").splitlines() if line.strip()]
        registered, message = self.order_id._metanow_fiscal_xk_register_paper(
            self.incident_id.incident, self.serial, issued_at, taken=taken)
        self.message = message
        if registered:
            return {
                "type": "ir.actions.client",
                "tag": "display_notification",
                "params": {
                    "message": message,
                    "type": "success",
                    "sticky": False,
                    "next": {"type": "ir.actions.act_window_close"},
                },
            }
        return self._metanow_fiscal_xk_reopen()


class SpecialBlockIncident(models.TransientModel):
    """One of the till's device incidents, as efis listed it when the form opened."""

    _name = "metanow.fiscal.xk.special.block.incident"
    _description = "Device incident in efis"

    wizard_id = fields.Many2one(
        "metanow.fiscal.xk.special.block", string="Paper receipt form", required=True, ondelete="cascade")
    incident = fields.Char(string="efis id", required=True, readonly=True)
    name = fields.Char(string="Incident", readonly=True)
    is_open = fields.Boolean(string="Open", readonly=True)
