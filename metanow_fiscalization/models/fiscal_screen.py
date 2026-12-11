"""The eFis screens inside Odoo (eFis step 3, 10 Dec 2026, coordinator recommendation under
Gleni's autopilot): what the eFis console shows a business, read and written from Odoo with the
company's own paired credential, so the client does not leave Odoo for its daily fiscal work.

One transient model serves every screen; `kind` says which. Reading never changes anything in
efis. Each write names the signed-in Odoo user to efis (X-Acting-*), as efis requires for a
statement a person makes (an offline notice, a stopped till, the archive, the books check), and
is refused here, in words, before anything is sent when something it needs is missing.

The Kosovo till certificates are not read here: the module calls no certificate route at all
(tests/test_client.py). They stay in the eFis console.
"""

import base64

from odoo import fields, models
from odoo.exceptions import UserError

from ..efis import client as efis_client
from ..efis import screens

KINDS = [
    ("books", "Librat e shitjeve dhe blerjeve / Sales and purchase books"),
    ("self_invoices", "Vetëfaturat / Self-invoices"),
    ("purchase_book", "Libri i blerjeve (CSV) / Purchase book (CSV)"),
    ("period_close", "Mbyllja e periudhës / Period close"),
    ("archive", "Arkivi dhe eksporti / Archive and export"),
    ("failed", "Dokumentet që duan veprim / Documents to act on"),
    ("registry", "Regjistri i kodeve / Registry of codes"),
    ("devices", "Pajisjet (TCR) / Devices (TCR)"),
    ("incidents", "Arka e ndalur / Stopped till"),
    ("notices", "Njoftimet pa lidhje / Offline notices"),
    ("lookup", "Kërko tatimpaguesin / Taxpayer lookup"),
    ("authority", "Gjendja e autoritetit / Authority status"),
    ("usage", "Përdorimi i muajit / This month's use"),
]
# The screens that read a period.
PERIOD_KINDS = ("books", "self_invoices", "purchase_book", "period_close", "archive")


class MetanowFiscalScreen(models.TransientModel):
    _name = "metanow.fiscal.screen"
    _description = "efis: ekranet / screens"

    company_id = fields.Many2one("res.company", required=True, default=lambda self: self.env.company)
    kind = fields.Selection(KINDS, required=True, default="books", string="Ekrani / Screen")
    date_from = fields.Date("Nga / From", default=lambda self: fields.Date.context_today(self).replace(day=1))
    date_to = fields.Date("Deri / To", default=lambda self: fields.Date.context_today(self))
    result_html = fields.Html("Përgjigja e efis / What efis answered", sanitize=True, readonly=True)
    file_data = fields.Binary("Skedari / File", readonly=True, attachment=False)
    file_name = fields.Char(readonly=True)
    # Taxpayer lookup (Albania).
    lookup_tax_id = fields.Char("Numri tatimor / Tax id")
    lookup_name = fields.Char("Emri / Name")
    # Offline notice (Shtojca 4) and its reconnection.
    notice_unit = fields.Char("Njësia e njoftimit / Notice business unit")
    notice_disconnected_at = fields.Datetime("Lidhja ra / Disconnected at")
    notice_filed_on = fields.Date("Njoftuar më / Filed on")
    notice_filed_by = fields.Char("Njoftuar nga / Filed by")
    notice_id = fields.Char("Njoftimi / Notice id")
    notice_reconnected_at = fields.Datetime("Lidhja u kthye / Reconnected at")
    # Device (TCR) registration.
    device_unit = fields.Char("Njësia e pajisjes / Device business unit")
    device_internal_id = fields.Char("ID e brendshme / Internal id")
    device_software = fields.Char("Kodi i softuerit / Software code")
    device_maintainer = fields.Char("Kodi i mirëmbajtësit / Maintainer code")
    device_valid_from = fields.Date("Vlen nga / Valid from")
    device_valid_to = fields.Date("Vlen deri / Valid to")
    device_kind = fields.Selection([(k, k) for k in efis_client.DEVICE_KINDS], default="REGULAR",
                                   string="Lloji / Kind")
    # A till that stopped working completely.
    incident_unit = fields.Char("Njësia e arkës / Till business unit")
    incident_device = fields.Char("Kodi i pajisjes / Device code")
    incident_stopped_at = fields.Datetime("U ndal më / Stopped at")
    incident_cause = fields.Char("Shkaku / Cause")

    # ------------------------------------------------------------------ helpers
    def _client(self):
        self.ensure_one()
        if not self.company_id.metanow_fiscal_tenant:
            raise UserError("Kjo kompani nuk është e çiftuar me efis. / This company is not paired with efis.")
        return self.company_id._metanow_fiscal_client()

    def _person(self):
        return {"id": self.env.user.id, "name": self.env.user.name}

    def _tz(self):
        return self.env.user.tz or self.env.context.get("tz") or "UTC"

    def _period(self):
        try:
            return screens.period(self.date_from, self.date_to, self._tz())
        except ValueError as error:
            raise UserError(str(error)) from error

    def _ask(self, call, *args, **kwargs):
        try:
            response = call(*args, **kwargs)
        except efis_client.EfisUnavailable as error:
            raise UserError(f"efis nuk u përgjigj. / efis did not answer. ({error})") from error
        except ValueError as error:
            raise UserError(str(error)) from error
        if response.status not in (200, 201, 202):
            body = response.body if isinstance(response.body, dict) else {}
            words = body.get("detail") or body.get("title") or body.get("code") or ""
            raise UserError(f"efis tha jo ({response.status}): {words} / efis said no ({response.status}): {words}")
        return response

    def _show(self, html_text, data=None, name=None):
        self.write({"result_html": html_text,
                    "file_data": base64.b64encode(data) if data else False,
                    "file_name": name or False})
        return {"type": "ir.actions.act_window", "res_model": self._name, "res_id": self.id,
                "view_mode": "form", "target": "current"}

    # ------------------------------------------------------------------ reading
    def action_load(self):
        self.ensure_one()
        if self.kind == "authority":
            client = efis_client.EfisClient(self.company_id.metanow_fiscal_api_url)
            return self._show(screens.page(self._ask(client.get_authority_status).body))
        client = self._client()
        if self.kind == "usage":
            # The month of "From": documents by kind, failed, tills, users and the quota.
            month = (self.date_from or fields.Date.context_today(self)).strftime("%Y-%m")
            return self._show(screens.page(self._ask(client.get_monthly_usage, month).body))
        if self.kind in PERIOD_KINDS:
            start, end = self._period()
            if self.kind == "books":
                return self._show(screens.page(self._ask(client.get_books, start, end).body))
            if self.kind == "self_invoices":
                # The books' self-invoices section (BooksResponse.selfInvoices): rows, by rate, totals.
                body = self._ask(client.get_books, start, end).body
                return self._show(screens.page((body or {}).get("selfInvoices") if isinstance(body, dict) else body))
            if self.kind == "period_close":
                return self._show(screens.page(self._ask(client.get_period_close, start, end).body))
            if self.kind == "purchase_book":
                answer = self._ask(client.get_purchase_book, start, end)
                return self._show("<p>Libri i blerjeve është gati për shkarkim. / The purchase book is ready to download.</p>",
                                  answer.raw, f"libri-blerjeve-{self.date_from}-{self.date_to}.csv")
            answer = self._ask(client.get_archive, start, end, self._person())
            return self._show("<p>Arkivi është gati për shkarkim. / The archive is ready to download.</p>",
                              answer.raw, f"arkivi-efis-{self.date_from}-{self.date_to}.zip")
        reads = {
            "failed": client.list_documents_to_act_on,
            "registry": client.get_registry,
            "devices": client.list_devices,
            "incidents": client.list_device_incidents,
            "notices": client.list_offline_notices,
        }
        if self.kind in reads:
            return self._show(screens.page(self._ask(reads[self.kind]).body))
        raise UserError("Ky ekran ka butonin e vet. / This screen has its own button.")

    # ------------------------------------------------------------------ writing
    def action_books_check(self):
        self.ensure_one()
        start, end = self._period()
        answer = self._ask(self._client().request_books_check, start, end, self._person())
        return self._show("<p>efis do t'i krahasojë librat me autoritetin. / efis will compare the books with the authority.</p>"
                          + screens.page(answer.body))

    def action_lookup(self):
        self.ensure_one()
        if not self.lookup_tax_id or not self.lookup_name:
            raise UserError("Shkruani numrin tatimor dhe emrin. / Enter the tax id and the name.")
        answer = self._ask(self._client().ask_taxpayer_lookup, self.lookup_tax_id.strip(), self.lookup_name.strip())
        if answer.status == 202:
            return self._show("<p>efis po e kërkon; provoni përsëri pas pak. / efis is looking it up; try again shortly.</p>"
                              + screens.page(answer.body))
        return self._show(screens.page(answer.body))

    def action_record_notice(self):
        self.ensure_one()
        if not self.notice_unit or not self.notice_disconnected_at or not self.notice_filed_on:
            raise UserError(("Njësia, kur ra lidhja dhe kur u njoftua janë të nevojshme. "
                              "/ The business unit, when the link dropped and when it was filed are needed."))
        notice = {
            "businessUnitCode": self.notice_unit.strip(),
            "disconnectedAt": screens.instant(self.notice_disconnected_at, self._tz()),
            "filedOn": self.notice_filed_on.isoformat(),
            "filedBy": (self.notice_filed_by or self.env.user.name).strip(),
        }
        answer = self._ask(self._client().record_offline_notice, notice, self._person())
        return self._show("<p>Njoftimi u regjistrua. / The notice is recorded.</p>" + screens.page(answer.body))

    def action_record_reconnection(self):
        self.ensure_one()
        if not self.notice_id or not self.notice_reconnected_at:
            raise UserError("Njoftimi dhe kur u kthye lidhja janë të nevojshme. / The notice and when the link came back are needed.")
        answer = self._ask(self._client().record_reconnection, self.notice_id.strip(),
                           screens.instant(self.notice_reconnected_at, self._tz()), self._person())
        return self._show("<p>Rikthimi u regjistrua. / The reconnection is recorded.</p>" + screens.page(answer.body))

    def action_register_device(self):
        self.ensure_one()
        needed = (self.device_unit, self.device_internal_id, self.device_software, self.device_maintainer,
                  self.device_valid_from, self.device_valid_to, self.device_kind)
        if not all(needed):
            raise UserError("Plotësoni të gjitha fushat e pajisjes. / Fill in every field of the device.")
        device = {
            "businessUnitCode": self.device_unit.strip(),
            "internalId": self.device_internal_id.strip(),
            "softwareCode": self.device_software.strip(),
            "maintainerCode": self.device_maintainer.strip(),
            "validFrom": self.device_valid_from.isoformat(),
            "validTo": self.device_valid_to.isoformat(),
            "kind": self.device_kind,
        }
        # One key per registration asked: pressing again on the same screen asks the same thing.
        key = f"odoo-device-{self.company_id.id}-{self.device_unit.strip()}-{self.device_internal_id.strip()}"
        answer = self._ask(self._client().register_device, device, key)
        return self._show("<p>Pajisja u dërgua për regjistrim. / The device was sent for registration.</p>"
                          + screens.page(answer.body))

    def action_open_incident(self):
        self.ensure_one()
        if not self.incident_unit or not self.incident_device or not self.incident_stopped_at:
            raise UserError("Njësia, pajisja dhe kur u ndal janë të nevojshme. / The business unit, the device and when it stopped are needed.")
        incident = {
            "businessUnitCode": self.incident_unit.strip(),
            "deviceCode": self.incident_device.strip(),
            "stoppedAt": screens.instant(self.incident_stopped_at, self._tz()),
            "cause": (self.incident_cause or "").strip() or None,
        }
        answer = self._ask(self._client().open_device_incident, incident, self._person())
        return self._show("<p>Ndalimi u regjistrua; afatet janë më poshtë. / The stop is recorded; its deadlines are below.</p>"
                          + screens.page(answer.body))
