import json
import logging

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

from ..efis import client as efis_client
from ..efis import kosovo as efis_kosovo
from ..efis import registry as efis_registry
from ..efis import webhooks as efis_webhooks
from ..efis.profile import SEND_BEFORE_PRINT, Profile
from ..efis.restore import CONFLICT, REASONS
from . import mapping

_logger = logging.getLogger(__name__)

# The company's efis connection. The credential is what pairing returned for this one tenant:
# revocable in efis, readable only by Settings administrators here, and never a certificate
# or a key. The module holds neither.
PAIRING_FIELDS = (
    "metanow_fiscal_credential",
    "metanow_fiscal_tenant",
    "metanow_fiscal_channel",
)

# DEV-1704: the certificate states that need a person, as efis's health read names them, and
# the To-Do the company's Settings administrators get for them (decided 12 Nov 2026). A missing
# certificate is shown in Settings but sets no To-Do: it is the state of every new business.
CERTIFICATE_ATTENTION = ("expiring", "expired")
# eFis step 1, item 3: the environments efis names on its health read (authorityEnvironment).
TEST_MARK_ENVIRONMENTS = ("test", "production")
CERTIFICATE_ACTIVITY = "efis: certifikata e nënshkrimit / signing certificate"

# DEV-2436: the company's codes, each of the kind efis's registry confirms it under.
COMPANY_CODES = (
    ("metanow_fiscal_business_unit_code", efis_registry.BUSINESS_UNIT),
    ("metanow_fiscal_operator_code", efis_registry.OPERATOR),
    ("metanow_fiscal_software_code", efis_registry.SOFTWARE),
    ("metanow_fiscal_device_code", efis_registry.DEVICE),
)

# The codes the authority identifies by a positive whole number where documents reach it before
# they are printed (efis/kosovo.py, whole_number). The operator is not one of them.
WHOLE_NUMBER_CODES = (
    "metanow_fiscal_business_unit_code",
    "metanow_fiscal_software_code",
    "metanow_fiscal_device_code",
)


class ResCompany(models.Model):
    _inherit = "res.company"

    metanow_fiscal_enabled = fields.Boolean(
        string="Fiskalizimi me efis / Fiscalisation with efis",
        help="Faturat e klientëve fiskalizohen nga efis kur postohen. "
             "/ Customer invoices are fiscalised by efis when they are posted.",
    )
    metanow_fiscal_api_url = fields.Char(
        string="Adresa e efis / efis address",
        help="Adresa bazë e API-së së efis, p.sh. https://efis.metanow.com "
             "/ The base address of efis's API.",
    )
    metanow_fiscal_credential = fields.Char(
        string="Kredenciali i efis / efis credential",
        groups="base.group_system",
        copy=False,
        readonly=True,
    )
    metanow_fiscal_tenant = fields.Char(
        string="Biznesi në efis / Business in efis",
        copy=False,
        readonly=True,
    )
    metanow_fiscal_channel = fields.Char(
        string="Sistemi klient në efis / Client system in efis",
        copy=False,
        readonly=True,
    )
    metanow_fiscal_business_unit_code = fields.Char(string="Kodi i njësisë së biznesit / Business unit code")
    metanow_fiscal_operator_code = fields.Char(string="Kodi i operatorit / Operator code")
    metanow_fiscal_software_code = fields.Char(string="Kodi i programit / Software code")
    metanow_fiscal_device_code = fields.Char(
        string="Kodi i pajisjes / Device code",
        help="Vetëm për faturat me para në dorë. / Only for cash invoices.",
    )
    metanow_fiscal_vat_status = fields.Selection(
        [
            ("in_vat", "Në TVSH / Registered for VAT"),
            ("not_in_vat", "Jo në TVSH / Not registered for VAT"),
        ],
        string="Statusi i TVSH / VAT status",
    )
    metanow_fiscal_einvoice = fields.Boolean(
        string="Fatura elektronike për bizneset / E-invoices to businesses",
        default=True,
        help="Një faturë pa para në dorë për një blerës me numër tatimor dërgohet si faturë elektronike. "
             "/ A non-cash invoice to a buyer with a tax number is sent as an e-invoice.",
    )
    # DEV-2451: "on" or "off", as efis's health read says it. efis builds an e-invoice only where
    # its platform has the e-invoice service, and refuses an invoice marked electronic where it
    # does not. The setting above stays the person's own: while this says "off" the module sends
    # plain fiscal invoices and Settings says why. Empty means an efis that does not say, which
    # is read as on, as before this field existed.
    metanow_fiscal_einvoice_platform = fields.Char(copy=False, readonly=True)
    metanow_fiscal_profile = fields.Text(
        string="Profili i vendit nga efis / efis country profile",
        copy=False,
        readonly=True,
    )
    # DEV-2433: received e-invoices become draft vendor bills, from the day this is turned on.
    metanow_fiscal_inbound_enabled = fields.Boolean(
        string="E-faturat e marra si fatura furnitori / Received e-invoices as vendor bills",
        help="Çdo e-faturë që një furnitor i dërgon biznesit bëhet një faturë furnitori në draft. "
             "/ Each e-invoice a supplier sends the business becomes a draft vendor bill.")
    metanow_fiscal_inbound_since = fields.Date(
        string="Nga data / From",
        help="Vetëm e-faturat e marra nga kjo ditë. / Only e-invoices received from this day.")
    metanow_fiscal_inbound_ignored = fields.Text(copy=False, readonly=True)
    metanow_fiscal_registry = fields.Text(
        string="Kodet e konfirmuara në efis / Codes confirmed in efis",
        copy=False,
        readonly=True,
    )
    # DEV-2443: fiscal values read back from efis into invoices an uninstall emptied.
    metanow_fiscal_restore_pending = fields.Boolean(copy=False, readonly=True)
    metanow_fiscal_restore_summary = fields.Text(
        string="Rikthimi i fundit nga efis / Last restore from efis", copy=False, readonly=True)
    # DEV-1704: the endpoint efis posts events to. The secret checks each post's signature; like
    # the credential, it is readable only by Settings administrators and never signs anything.
    metanow_fiscal_webhook_id = fields.Char(copy=False, readonly=True)
    metanow_fiscal_webhook_secret = fields.Char(copy=False, readonly=True, groups="base.group_system")
    metanow_fiscal_webhook_status = fields.Text(
        string="Njoftimet nga efis / Events from efis", copy=False, readonly=True)
    # DEV-1704: the signing certificate in efis, as its health read says.
    metanow_fiscal_certificate_status = fields.Char(copy=False, readonly=True)
    metanow_fiscal_certificate_until = fields.Date(
        string="Certifikata skadon më / The certificate expires on", copy=False, readonly=True)
    metanow_fiscal_profile_stale = fields.Boolean(copy=False, readonly=True)
    # eFis step 1, item 3: "test" or "production", as efis's health read says (authorityEnvironment).
    # "test" means efis verifies this business's documents against the authority's test
    # environment (a sandbox business, or a deployment pointed at the test endpoints, certification
    # runs included): nothing it issues is a fiscal document, and every print here says so, as
    # efis's own prints do. Empty means an efis that does not say, which marks nothing.
    metanow_fiscal_authority_environment = fields.Char(copy=False, readonly=True)

    # ---- Where documents reach the authority before they are printed (Kosovo) ----
    # Whether the Kosovo settings apply: the paired efis's country profile says so
    # (sendBeforePrint), never a country set here. The forms show them only then.
    metanow_fiscal_receipts_first = fields.Boolean(
        string="Receipts registered before printing", compute="_compute_metanow_fiscal_receipts_first",
        help="The country profile of the efis this company is paired with sends a receipt to the authority before it is printed.")
    # The certified SEF identifier, <SEF code>-<developer NUI>-<version>, which AI MF 01/2026
    # Art. 39 requires on every printed receipt. It is efis's own, assigned with its certification,
    # and a client never states it on the wire: this module only prints it. Since efis MR !76 the
    # business profile carries it (GET /v1/business/profile, sefIdentifier), and reading the
    # registry (pairing, Check the configuration) and the health job fill it in from there;
    # Settings then shows it read-only. Only where efis names none is it typed, exactly as efis
    # shows it. Until it is set, a Kosovo sale or invoice is refused before it is issued rather
    # than printed on a receipt that would fail certification.
    metanow_fiscal_xk_sef_identifier = fields.Char(
        string="SEF identifier",
        help="Filled in from efis. Typed only where efis names none, exactly as efis shows it.",
    )
    metanow_fiscal_xk_sef_from_efis = fields.Boolean(
        string="SEF identifier from efis", copy=False, readonly=True,
        help="efis named the SEF identifier the last time its business profile was read.")
    # Where an invoice is issued as a receipt (efis/kosovo.py): the sale location and the business
    # unit's address every receipt states. A till states its own (pos.config); an invoice, issued
    # from no till, states the company's.
    metanow_fiscal_xk_location = fields.Char(
        string="Invoice sale location",
        help="The location an invoice issued as a receipt states, which efis requires.")
    metanow_fiscal_xk_business_unit_address = fields.Char(
        string="Invoice business unit address",
        help="The business unit address printed on an invoice issued as a receipt.")

    def _compute_metanow_fiscal_receipts_first(self):
        mapping.set_receipts_first(self)

    def _check_metanow_fiscal_codes(self, names=None):
        # Only a code efis has confirmed may be chosen. Before the company has read its registry
        # from efis there is nothing to check against; posting checks again (account_move).
        # Walkthrough 14 Dec 2026, item 23: only the codes being written are checked (write and
        # create call this, not @api.constrains, which would check all four on any one), so an
        # old code nobody touched never blocks saving the others. Posting still refuses it.
        checked = [(name, kind) for name, kind in COMPANY_CODES if names is None or name in names]
        for company in self:
            # Where documents reach the authority before they are printed (the profile's
            # sendBeforePrint), the authority identifies the branch, the point of sale and the
            # software by a positive whole number, and efis would spend a number before refusing
            # anything else. The receipt builder refuses it too; this says so when it is typed.
            profile = company._metanow_fiscal_profile()
            if profile is not None and profile.has_flag(SEND_BEFORE_PRINT):
                wrong = [
                    f"{efis_registry.LABELS[kind]}: {company[name]}"
                    for name, kind in checked
                    if name in WHOLE_NUMBER_CODES and company[name] and not efis_kosovo.whole_number(company[name])
                ]
                if wrong:
                    raise ValidationError(
                        "Këto kode duhet të jenë numra të plotë pozitivë. / These codes must be positive whole numbers.\n"
                        + "\n".join(wrong))
            registry = company._metanow_fiscal_registry()
            if registry is None:
                continue
            problems = [
                f"{efis_registry.LABELS[kind]}: {company[name]}"
                for name, kind in checked
                if company[name] and not registry.confirms(kind, company[name])
            ]
            if problems:
                raise ValidationError(
                    "Këto kode nuk janë konfirmuar në efis. / These codes are not confirmed in efis.\n"
                    + "\n".join(problems))

    def _metanow_fiscal_client(self, authenticated=True):
        self.ensure_one()
        if not self.metanow_fiscal_api_url:
            raise UserError("Vendosni adresën e efis. / Set the efis address.")
        try:
            if not authenticated:
                return efis_client.EfisClient(self.metanow_fiscal_api_url)
            company = self.sudo()
            return efis_client.EfisClient(
                self.metanow_fiscal_api_url,
                credential=company.metanow_fiscal_credential,
                tenant=company.metanow_fiscal_tenant,
            )
        except ValueError as error:
            raise UserError(str(error)) from error

    def _metanow_fiscal_pair(self, code):
        """Exchange a single-use pairing code from efis for this company's credential."""
        self.ensure_one()
        code = (code or "").strip()
        if not code:
            raise UserError("Shkruani kodin e çiftimit nga efis. / Enter the pairing code from efis.")
        try:
            response = self._metanow_fiscal_client(authenticated=False).pair(code)
        except efis_client.EfisUnavailable as error:
            raise UserError(f"efis nuk u përgjigj. / efis did not answer. ({error})") from error
        body = response.body if isinstance(response.body, dict) else {}
        if response.status != 200 or not body.get("credential") or not body.get("tenantId"):
            raise UserError(
                "Kodi i çiftimit nuk u pranua; kërkoni një kod të ri në efis. "
                "/ The pairing code was not accepted; ask efis for a new one.")
        previous = self.sudo().metanow_fiscal_tenant
        # Walkthrough 14 Dec 2026, item 23: paired to another business, the codes and the
        # registry of the one before are not this business's, so none of them is kept.
        if previous and previous != body["tenantId"]:
            self._metanow_fiscal_forget_codes()
        # Item 16: pairing is the step that makes fiscalisation work, so it turns it on.
        self.sudo().write({
            "metanow_fiscal_credential": body["credential"],
            "metanow_fiscal_tenant": body["tenantId"],
            "metanow_fiscal_channel": body.get("channel") or False,
            "metanow_fiscal_enabled": True,
        })
        self._metanow_fiscal_refresh_profile()
        # The codes are read too, so they can be chosen at once. Pairing has succeeded by now,
        # so a failed read does not undo it: "Check the configuration" reads them again.
        try:
            registry = self._metanow_fiscal_refresh_registry()
        except UserError as error:
            _logger.warning("efis registry not read after pairing company %s: %s", self.id, error)
        else:
            # Item 23: a stored code the business just paired with does not confirm is from an
            # earlier pairing; it is cleared so it is chosen again, never left to block a save.
            self._metanow_fiscal_forget_unconfirmed_codes(registry)
        # Kosovo: efis's SEF identifier, from the business profile. A failed read changes nothing.
        self._metanow_fiscal_refresh_sef_identifier()
        # DEV-2451: whether this platform builds e-invoices, before the first invoice is sent. A
        # failed read leaves the field empty, which is read as on, and the health job reads it again.
        self._metanow_fiscal_refresh_einvoice_platform()
        # DEV-2443: invoices that lost their fiscal values in an uninstall get them back from efis.
        # On a company with none, the run finds nothing and only says so.
        self._metanow_fiscal_restore_request()
        # DEV-1704: events instead of waiting for the poll, where efis can reach this Odoo. A
        # failure here never undoes the pairing: the module polls as before, and says why.
        self._metanow_fiscal_register_webhook()
        return True

    def _metanow_fiscal_restore_request(self):
        """Queue a restore from efis. It runs in the restore job, so a long history never holds
        up the page that asked for it."""
        self.sudo().write({
            "metanow_fiscal_restore_pending": True,
            "metanow_fiscal_restore_summary": "Në radhë... / Queued...",
        })
        cron = self.env.ref("metanow_fiscalization.ir_cron_metanow_fiscal_restore", raise_if_not_found=False)
        if cron:
            cron._trigger()

    def _metanow_fiscal_restore_finished(self, failure=None):
        """Say what the restore found, counted from the invoices themselves, so running it again
        gives the same numbers."""
        self.ensure_one()
        if failure:
            summary = f"Rikthimi nuk u krye. / The restore did not run.\n{failure}"
        else:
            Move = self.env["account.move"].sudo()
            mine = [("company_id", "=", self.id)]
            restored = Move.search_count(mine + [("metanow_fiscal_restored", "=", True)])
            conflicts = Move.search_count(mine + [("metanow_fiscal_restore_note", "=", REASONS[CONFLICT])])
            skipped = Move.search_count(mine + [("metanow_fiscal_restore_note", "!=", False)]) - conflicts
            review = Move.search_count(mine + [("metanow_fiscal_payments_review", "=", True)])
            summary = (f"Rikthyer: {restored} · Lënë mënjanë: {skipped} · Në konflikt: {conflicts} "
                       f"/ Restored: {restored} · Left alone: {skipped} · In conflict: {conflicts}")
            if review:
                summary += (f"\nPagesat e {review} faturave nuk janë dërguar; kontrollojini dhe dërgojini. "
                            f"/ The payments of {review} invoices have not been sent; check them, then send them.")
        self.sudo().write({"metanow_fiscal_restore_pending": False, "metanow_fiscal_restore_summary": summary})

    # ------------------------------------------------------------------ events (DEV-1704)

    def _metanow_fiscal_webhook_address(self):
        self.ensure_one()
        base = self.env["ir.config_parameter"].sudo().get_param("web.base.url")
        return efis_webhooks.address(base, self.id), base

    def _metanow_fiscal_register_webhook(self):
        """Subscribe this company's URL to efis's events. Returns True when efis will post.

        An endpoint efis already has for this URL is disabled first: its secret was lost with a
        reinstall or a new pairing, so its posts could not be checked, and efis keeps at most ten.
        """
        self.ensure_one()
        url, base = self._metanow_fiscal_webhook_address()
        if not url:
            self._metanow_fiscal_webhook_store(False, False, (
                f"efis nuk mund ta arrijë këtë Odoo ({base or '-'}): duhet një adresë publike https. "
                f"Gjendjet lexohen sipas orarit. / efis cannot reach this Odoo ({base or '-'}): it needs a "
                "public https address. States are read on a schedule instead."))
            return False
        try:
            client = self._metanow_fiscal_client()
            listing = client.list_webhooks()
            endpoints = (listing.body or {}).get("endpoints") or [] if listing.status == 200 else []
            for endpoint in endpoints:
                if endpoint.get("url") == url and not endpoint.get("disabledAt"):
                    client.disable_webhook(endpoint["id"])
            answer = client.create_webhook(url, efis_webhooks.TOPICS)
        except (efis_client.EfisUnavailable, UserError) as error:
            self._metanow_fiscal_webhook_store(False, False, (
                f"efis nuk u përgjigj; gjendjet lexohen sipas orarit. / efis did not answer; states are read on a "
                f"schedule instead. ({error})"))
            return False
        body = answer.body if isinstance(answer.body, dict) else {}
        if answer.status != 201 or not body.get("id") or not body.get("secret"):
            code = body.get("code") or answer.status
            self._metanow_fiscal_webhook_store(False, False, (
                f"efis nuk e regjistroi adresën ({code}); gjendjet lexohen sipas orarit. "
                f"/ efis did not register the address ({code}); states are read on a schedule instead."))
            return False
        self._metanow_fiscal_webhook_store(body["id"], body["secret"], (
            f"efis i dërgon njoftimet te {url}. / efis sends its events to {url}."))
        return True

    def _metanow_fiscal_webhook_store(self, endpoint, secret, status):
        self.sudo().write({
            "metanow_fiscal_webhook_id": endpoint,
            "metanow_fiscal_webhook_secret": secret,
            "metanow_fiscal_webhook_status": status,
        })

    def _metanow_fiscal_webhook_received(self, message):
        """Act on one checked event. Nothing in it is stored: each is a reason to read efis again,
        and the reading happens in the jobs, never in efis's request."""
        self.ensure_one()
        kind, object_id = message["type"], message.get("object_id")
        Move = self.env["account.move"].sudo()
        if kind in efis_webhooks.DOCUMENT_TOPICS and object_id:
            moves = Move.search([("company_id", "=", self.id), ("metanow_fiscal_document_id", "=", object_id)])
            if moves:
                moves.write({"metanow_fiscal_refresh": True})
                Move._metanow_fiscal_trigger("metanow_fiscalization.ir_cron_metanow_fiscal_poll")
        elif kind in efis_webhooks.INBOUND_TOPICS:
            Move._metanow_fiscal_trigger("metanow_fiscalization.ir_cron_metanow_fiscal_inbound")
        elif kind == efis_webhooks.CERTIFICATE_EXPIRING:
            Move._metanow_fiscal_trigger("metanow_fiscalization.ir_cron_metanow_fiscal_health")
        elif kind == efis_webhooks.PROFILE_UPDATED:
            self.sudo().write({"metanow_fiscal_profile_stale": True})
            Move._metanow_fiscal_trigger("metanow_fiscalization.ir_cron_metanow_fiscal_health")

    def _metanow_fiscal_refresh_health(self):
        """Read the certificate's state from efis, and say so to the people who can fix it."""
        self.ensure_one()
        if self.metanow_fiscal_profile_stale:
            try:
                self._metanow_fiscal_refresh_profile()
                self.sudo().write({"metanow_fiscal_profile_stale": False})
            except UserError as error:
                _logger.info("efis profile not read for company %s: %s", self.id, error)
        # Kosovo: efis's SEF identifier, so a module upgraded beside an efis that names it fills it
        # in without anyone pressing Check the configuration. A failed read changes nothing.
        self._metanow_fiscal_refresh_sef_identifier()
        try:
            response = self._metanow_fiscal_client().get_health()
        except (efis_client.EfisUnavailable, UserError) as error:
            _logger.info("efis health not read for company %s: %s", self.id, error)
            return
        if response.status != 200 or not isinstance(response.body, dict):
            return
        self._metanow_fiscal_einvoice_platform_read(response.body)
        certificate = response.body.get("certificate") or {}
        status = str(certificate.get("status") or "") or False
        until = str(certificate.get("notAfter") or "")[:10] or False
        if (status, until) != (self.metanow_fiscal_certificate_status or False,
                               str(self.metanow_fiscal_certificate_until or "") or False):
            self.sudo().write({"metanow_fiscal_certificate_status": status, "metanow_fiscal_certificate_until": until})
        self._metanow_fiscal_certificate_activities(status in CERTIFICATE_ATTENTION)

    def _metanow_fiscal_refresh_einvoice_platform(self):
        """Read whether efis builds e-invoices, from the same health read, without touching the
        certificate's To-Dos (DEV-2451). Called at pairing, so the first invoice already knows."""
        self.ensure_one()
        try:
            response = self._metanow_fiscal_client().get_health()
        except (efis_client.EfisUnavailable, UserError) as error:
            _logger.info("efis health not read for company %s: %s", self.id, error)
            return
        if response.status == 200 and isinstance(response.body, dict):
            self._metanow_fiscal_einvoice_platform_read(response.body)

    def _metanow_fiscal_einvoice_platform_read(self, body):
        """Keep what efis's health said about e-invoices. A word efis does not send leaves the
        field as it is, so an efis that does not say is read as before this field existed: on."""
        self.ensure_one()
        said = str(body.get("einvoicing") or "")
        if said in ("on", "off") and said != (self.metanow_fiscal_einvoice_platform or ""):
            self.sudo().write({"metanow_fiscal_einvoice_platform": said})
        # eFis step 1, item 3: the same read says whether this business is on the test environment.
        environment = str(body.get("authorityEnvironment") or "")
        if environment in TEST_MARK_ENVIRONMENTS and environment != (self.metanow_fiscal_authority_environment or ""):
            self.sudo().write({"metanow_fiscal_authority_environment": environment})

    def _metanow_fiscal_is_test(self):
        """Whether every print of this company carries the TEST mark (eFis step 1, item 3)."""
        self.ensure_one()
        return self.metanow_fiscal_authority_environment == "test"

    def _metanow_fiscal_disconnect(self):
        """eFis step 1: this Odoo disconnects itself from efis.

        efis revokes the credential this company sends; documents already numbered are still
        sent by efis. Here the credential, the business and the channel are forgotten, so the next
        invoice asks for a new pairing instead of being refused. An efis that no longer knows the
        credential (401) has disconnected it already, which is read as done. Any other answer
        changes nothing here and says why.
        """
        self.ensure_one()
        company = self.sudo()
        if not company.metanow_fiscal_credential:
            raise UserError("Kjo kompani nuk është e çiftuar me efis. / This company is not paired with efis.")
        try:
            response = self._metanow_fiscal_client().disconnect()
        except efis_client.EfisUnavailable as error:
            raise UserError(f"efis nuk u përgjigj; asgjë nuk ndryshoi. / efis did not answer; nothing changed. ({error})") from error
        if response.status not in (200, 401):
            code = response.body.get("code") if isinstance(response.body, dict) else None
            raise UserError(
                "efis nuk e shkëputi lidhjen; asgjë nuk ndryshoi. / efis did not disconnect; nothing changed. "
                f"({response.status} {code or ''})".rstrip())
        # Walkthrough 14 Dec 2026, item 23: the codes belong to the business disconnected from.
        self._metanow_fiscal_forget_codes()
        company.write({
            "metanow_fiscal_credential": False,
            "metanow_fiscal_tenant": False,
            "metanow_fiscal_channel": False,
            "metanow_fiscal_webhook_id": False,
            "metanow_fiscal_webhook_secret": False,
            "metanow_fiscal_webhook_status": False,
            "metanow_fiscal_authority_environment": False,
        })
        _logger.info("company %s disconnected itself from efis", self.id)
        return True

    def _metanow_fiscal_forget_codes(self):
        """Clear the codes of the business this company was paired with (item 23): the company's
        four codes and its registry, the device codes of its journals and its people's operator
        codes. The next pairing reads the new business's codes, to be chosen again."""
        self.ensure_one()
        company = self.sudo()
        company.write(dict({name: False for name, _ in COMPANY_CODES}, metanow_fiscal_registry=False))
        journals = self.env["account.journal"].sudo().search(
            [("company_id", "=", self.id), ("metanow_fiscal_device_code", "!=", False)])
        for journal in journals:
            journal.write({"metanow_fiscal_device_code": False})
        users = self.env["res.users"].sudo().with_company(self).search([("metanow_fiscal_operator_code", "!=", False)])
        for user in users:
            user.write({"metanow_fiscal_operator_code": False})

    def _metanow_fiscal_forget_unconfirmed_codes(self, registry):
        """Clear each of the company's codes that registry does not confirm (item 23)."""
        self.ensure_one()
        stale = {name: False for name, kind in COMPANY_CODES
                 if self[name] and not registry.confirms(kind, self[name])}
        if stale:
            self.sudo().write(stale)
        return sorted(stale)

    def _metanow_fiscal_einvoice_on(self):
        """Whether an invoice to a business goes out as an e-invoice: the person's setting, and
        efis's platform able to build one (DEV-2451)."""
        self.ensure_one()
        return bool(self.metanow_fiscal_einvoice) and self.metanow_fiscal_einvoice_platform != "off"

    def _metanow_fiscal_einvoice_notice(self):
        """The Settings line while e-invoices are wanted and efis cannot build them, or None."""
        self.ensure_one()
        if not self.metanow_fiscal_einvoice or self.metanow_fiscal_einvoice_platform != "off":
            return None
        return ("Faturat elektronike nuk janë aktive në platformën efis, kështu që faturat dërgohen si fatura "
                "fiskale të thjeshta. Zgjedhja juaj mbetet e ruajtur. "
                "/ E-invoices are not switched on in the efis platform, so invoices are sent as plain fiscal "
                "invoices. Your choice here is kept.")

    def _metanow_fiscal_certificate_notice(self):
        """The Settings warning for the certificate, or None while it is valid."""
        self.ensure_one()
        status = self.metanow_fiscal_certificate_status
        until = str(self.metanow_fiscal_certificate_until or "-")
        if status == "expiring":
            return (f"Certifikata e nënshkrimit në efis skadon më {until}. Ngarkoni certifikatën e re në efis para kësaj date. "
                    f"/ The signing certificate in efis expires on {until}. Upload its replacement to efis before then.")
        if status == "expired":
            return (f"Certifikata e nënshkrimit në efis skadoi më {until}; efis nuk lëshon fatura derisa të ngarkoni një të vlefshme. "
                    f"/ The signing certificate in efis expired on {until}; efis issues no invoices until a valid one is uploaded.")
        if status == "missing":
            return ("efis nuk ka certifikatë nënshkrimi për këtë biznes. "
                    "/ efis has no signing certificate for this business.")
        return None

    def _metanow_fiscal_certificate_activities(self, needed):
        """One To-Do for each Settings administrator of the company while the certificate needs
        attention, and none once it does not (decided 12 Nov 2026)."""
        self.ensure_one()
        partner = self.partner_id
        Activity = self.env["mail.activity"].sudo()
        existing = Activity.search([("res_model", "=", "res.partner"), ("res_id", "=", partner.id),
                                    ("summary", "=", CERTIFICATE_ACTIVITY)])
        if not needed:
            existing.unlink()
            return
        notice = self._metanow_fiscal_certificate_notice()
        group = self.env.ref("base.group_system")
        admins = group.sudo().all_user_ids.filtered(lambda user: self in user.company_ids and not user.share)
        for user in admins - existing.mapped("user_id"):
            partner.sudo().activity_schedule(
                "mail.mail_activity_data_todo", user_id=user.id, summary=CERTIFICATE_ACTIVITY, note=notice)

    def _metanow_fiscal_refresh_registry(self):
        """Read the codes efis has confirmed for this business, and keep them on the company."""
        self.ensure_one()
        try:
            response = self._metanow_fiscal_client().get_registry()
        except efis_client.EfisUnavailable as error:
            raise UserError(f"efis nuk u përgjigj. / efis did not answer. ({error})") from error
        if response.status != 200:
            raise UserError(
                f"efis nuk i dha kodet e regjistruara ({response.status}). "
                f"/ efis did not return the registered codes ({response.status}).")
        try:
            registry = efis_registry.Registry(response.body)
        except ValueError as error:
            raise UserError("efis ktheu kode të palexueshme. / efis returned unreadable codes.") from error
        values = {"metanow_fiscal_registry": registry.to_json()}
        # The software is certified with efis, and its code (Albania's software code, Kosovo's
        # ApplicationId) is efis's to say: where efis confirms exactly one, it is the company's and
        # Settings shows it read-only. Several leave the choice to a person, as before.
        software = registry.only(efis_registry.SOFTWARE)
        if software and self.metanow_fiscal_software_code != software:
            values["metanow_fiscal_software_code"] = software
        self.write(values)
        return registry

    def _metanow_fiscal_refresh_sef_identifier(self):
        """Where receipts are registered before printing (Kosovo), read efis's SEF identifier from
        the business profile and keep it on the company (efis MR !76). Returns the identifier
        efis named, or None.

        efis's is the company's whenever efis names one. Where efis names none (null, or no
        sefIdentifier at all from an efis older than !76), a typed one is left as it is and stays
        editable. A failed or unreadable read changes nothing.
        """
        self.ensure_one()
        profile = self._metanow_fiscal_profile()
        if profile is None or not profile.has_flag(SEND_BEFORE_PRINT) or not self.sudo().metanow_fiscal_tenant:
            return None
        try:
            response = self._metanow_fiscal_client().get_business_profile()
        except (efis_client.EfisUnavailable, UserError) as error:
            _logger.info("efis business profile not read for company %s: %s", self.id, error)
            return None
        body = response.body
        if response.status != 200 or not isinstance(body, dict):
            _logger.info("efis business profile not read for company %s (%s)", self.id, response.status)
            return None
        # Absent (an efis older than !76, or one leaving nulls out) reads as null: none named.
        named = body.get("sefIdentifier")
        named = named.strip() if isinstance(named, str) and named.strip() else None
        values = {}
        if named:
            if self.metanow_fiscal_xk_sef_identifier != named:
                values["metanow_fiscal_xk_sef_identifier"] = named
            if not self.metanow_fiscal_xk_sef_from_efis:
                values["metanow_fiscal_xk_sef_from_efis"] = True
        elif self.metanow_fiscal_xk_sef_from_efis:
            values["metanow_fiscal_xk_sef_from_efis"] = False
        if values:
            self.sudo().write(values)
        return named

    def _metanow_fiscal_registry(self):
        self.ensure_one()
        try:
            return efis_registry.Registry.from_json(self.metanow_fiscal_registry)
        except ValueError:
            return None

    @api.model
    def _metanow_fiscal_choices(self, kind):
        """The confirmed codes of one kind, for a pick list. Every company the user is working in
        counts, so a record of any of them shows its code; each record's own company is checked
        when it is saved."""
        codes = set()
        for company in self.env.companies:
            registry = company._metanow_fiscal_registry()
            if registry is not None:
                codes.update(registry.codes[kind])
        return [(code, code) for code in sorted(codes)]

    def _metanow_fiscal_refresh_profile(self):
        self.ensure_one()
        country = self.country_id.code if self.country_id else None
        if not country:
            raise UserError("Kompania nuk ka shtet. / The company has no country.")
        try:
            response = self._metanow_fiscal_client(authenticated=False).get_profile(country)
        except efis_client.EfisUnavailable as error:
            raise UserError(f"efis nuk u përgjigj. / efis did not answer. ({error})") from error
        if response.status != 200:
            raise UserError(
                f"efis nuk ka profil për {country}. / efis has no profile for {country}.")
        try:
            profile = Profile(response.body)
        except ValueError as error:
            raise UserError("efis ktheu një profil të palexueshëm. / efis returned an unreadable profile.") from error
        self.write({"metanow_fiscal_profile": profile.to_json()})
        return profile

    def _metanow_fiscal_profile(self):
        self.ensure_one()
        try:
            return Profile.from_json(self.metanow_fiscal_profile)
        except ValueError:
            return None

    def _metanow_fiscal_config(self):
        """Plain values for the request body builder."""
        self.ensure_one()
        company = self.sudo()
        status = company.metanow_fiscal_vat_status
        return {
            "client_system": company.metanow_fiscal_channel,
            "tax_id": company.vat,
            "issuer_in_vat": {"in_vat": True, "not_in_vat": False}.get(status),
            "seller_name": company.name,
            "seller_address": " ".join(part for part in (company.street, company.street2) if part) or None,
            "seller_town": company.city,
            "seller_country_code": company.country_id.metanow_fiscal_country_code if company.country_id else None,
            "business_unit_code": company.metanow_fiscal_business_unit_code,
            "operator_code": company.metanow_fiscal_operator_code,
            "software_code": company.metanow_fiscal_software_code,
            "device_code": company.metanow_fiscal_device_code,
            "einvoice": company._metanow_fiscal_einvoice_on(),
        }

    @api.model_create_multi
    def create(self, vals_list):
        companies = super().create(vals_list)
        for company, vals in zip(companies, vals_list):
            company._metanow_fiscal_check_written_codes(vals)
        return companies

    def write(self, vals):
        result = self._metanow_fiscal_write(vals)
        self._metanow_fiscal_check_written_codes(vals)
        return result

    def _metanow_fiscal_check_written_codes(self, vals):
        written = [name for name, _ in COMPANY_CODES if vals.get(name)]
        if written:
            self._check_metanow_fiscal_codes(written)

    def _metanow_fiscal_write(self, vals):
        # Turned on without a day: from today, so the business's whole history is not imported.
        if not (vals.get("metanow_fiscal_inbound_enabled") and not vals.get("metanow_fiscal_inbound_since")):
            return super().write(vals)
        today = fields.Date.context_today(self)
        for company in self:
            super(ResCompany, company).write(dict(
                vals, metanow_fiscal_inbound_since=company.metanow_fiscal_inbound_since or today))
        return True

    def _metanow_fiscal_inbound_ignored(self):
        self.ensure_one()
        try:
            return set(json.loads(self.metanow_fiscal_inbound_ignored or "[]"))
        except ValueError:
            return set()

    def _metanow_fiscal_ignore_inbound(self, inbound_id):
        self.ensure_one()
        ignored = self._metanow_fiscal_inbound_ignored() | {inbound_id}
        self.write({"metanow_fiscal_inbound_ignored": json.dumps(sorted(ignored))})
