"""A point-of-sale sale as a Kosovo fiscal receipt.

A Kosovo receipt reaches the authority before it is printed, so the order of events at the till
is fixed and this file does them in that order and no other: validate, submit, ask efis what may
be printed, print what efis answered. Nothing here decides whether a receipt is fiscal, what its
number is, what its security code is or whether it may be printed; all four are efis's, and this
module only carries them to the printer.

A sale efis would refuse is refused while the order is being registered, so no number is spent
on it. A sale already submitted is never submitted again: the same idempotency key and the same
body go back, and efis answers with the same receipt. A stored security code, receipt number or
QR code is never replaced.

A paper receipt from the special block (AI MF 01/2026 Art. 45) is the one receipt this module
sends with a time of its own: it is entered in the back office as an order flagged as paper, and
registered against the device incident it was written under, with the serial printed on the paper
and the time written on it (DEV-2586). Every other receipt is sent without a time, as before.
"""

import logging
import time

from odoo import api, fields, models
from odoo.exceptions import UserError

from odoo.addons.metanow_fiscalization.efis import client as efis_client
from odoo.addons.metanow_fiscalization.efis import kosovo, outcome
from odoo.addons.metanow_fiscalization.efis import profile as efis_profile
from odoo.addons.metanow_fiscalization.efis import qr as efis_qr

from .. import paper

_logger = logging.getLogger(__name__)

# Every label, help and message in this module is English, Odoo's source language; the user's
# language picks its Albanian or Serbian (Latin) text from i18n/ (DEV-2585). What the receipt
# prints is not among them: report/pos_order_receipt.xml is fixed legal text, never translated.
FISCAL_STATES = [
    (outcome.TO_SEND, "Queued for efis"),
    (outcome.SENT, "Sent to efis"),
    (outcome.REGISTERED, "Registered"),
    (outcome.DEFERRED, "Deferred"),
    (outcome.REJECTED, "Rejected by the authority"),
    (outcome.SUPERSEDED, "Superseded"),
    (outcome.REFUSED, "Refused by efis, no number spent"),
    (outcome.PARKED, "Waiting for action"),
]

VERDICTS = [
    (kosovo.WAIT, "Waiting for the answer"),
    (kosovo.FISCALISED, "Fiscalised"),
    (kosovo.OFFLINE, "Offline"),
    (kosovo.REFUSED, "Refused"),
]

# The printed tax block and totals, parsed, for point_of_sale.pos_order_receipt: the till renders
# that template from the order's values as plain data, and its template language reads no JSON
# text, so it is handed these already read (report/pos_order_receipt.xml).
PRINTED_TAX_GROUPS = "metanow_fiscal_xk_printed_tax_groups"
PRINTED_TOTALS = "metanow_fiscal_xk_printed_totals"
QR_SRC = "metanow_fiscal_xk_qr_src"

# The fields the point-of-sale client is given, so the receipt it prints can carry them.
POS_FIELDS = [
    kosovo.STATE, kosovo.VERDICT, kosovo.KIND, kosovo.FISCAL_NUMBER, kosovo.SECURITY_CODE,
    kosovo.REGISTRATION_CODE, kosovo.QR, kosovo.UNSENT, kosovo.COPY_MARKER, kosovo.COPIES,
    kosovo.TAX_GROUPS, kosovo.TOTALS, PRINTED_TAX_GROUPS, PRINTED_TOTALS, QR_SRC,
]

# How many times the till asks what it may print before it gives up and leaves the answer to
# the queue. Each wait is the one efis asked for in its own answer (retryAfterSeconds), which
# is the time left of its wait and so shrinks on every ask; a handful of asks is enough for
# that wait to run out, and after it efis answers offline rather than wait.
MOST_ASKS = 5

BATCH = 50

# The order states in which a sale has been paid for and is a record of its own.
PAID_STATES = ("paid", "done")


class PosOrder(models.Model):
    _inherit = "pos.order"

    metanow_fiscal_xk_state = fields.Selection(
        FISCAL_STATES, string="Fiscal state", copy=False, readonly=True, index=True)
    metanow_fiscal_xk_verdict = fields.Selection(
        VERDICTS, string="Print decision", copy=False, readonly=True,
        help="What efis said may be printed.")
    metanow_fiscal_xk_kind = fields.Char(
        string="Receipt kind", copy=False, readonly=True)
    metanow_fiscal_xk_document_id = fields.Char(
        string="efis document", copy=False, readonly=True, index=True)
    metanow_fiscal_xk_efis_state = fields.Char(
        string="State in efis", copy=False, readonly=True)
    metanow_fiscal_xk_number = fields.Char(
        string="Receipt number", copy=False, readonly=True)
    # NUIKF is the authority's own name for the code, the one the receipt prints; it is a name,
    # and reads the same in every language.
    metanow_fiscal_xk_security_code = fields.Char(
        string="NUIKF", copy=False, readonly=True,
        help="The issuer security code, from efis.")
    metanow_fiscal_xk_registration_code = fields.Char(
        string="Transaction number", copy=False, readonly=True)
    metanow_fiscal_xk_qr = fields.Char(
        string="QR code", copy=False, readonly=True,
        help="The QR code's text, sealed when the receipt was issued.")
    metanow_fiscal_xk_unsent = fields.Integer(
        string="Unsent receipts", copy=False, readonly=True,
        help="How many of this business's receipts the authority has not received.")
    metanow_fiscal_xk_copy_marker = fields.Char(string="Copy marker", copy=False, readonly=True)
    metanow_fiscal_xk_copies = fields.Integer(string="Copies", copy=False, readonly=True)
    metanow_fiscal_xk_error = fields.Text(
        string="efis's answer", copy=False, readonly=True)
    metanow_fiscal_xk_key = fields.Char(string="Idempotency key", copy=False, readonly=True)
    metanow_fiscal_xk_attempt = fields.Integer(string="Submission attempt", copy=False, readonly=True, default=0)
    # The printed tax block and totals, as efis read them from the coupon it sealed (DEV-2832):
    # JSON text whose amounts keep the sign and the scale they were sealed with. Stored in the
    # one write of the print decision that carried them, and never worked out here.
    metanow_fiscal_xk_tax_groups = fields.Text(
        string="VAT groups", copy=False, readonly=True,
        help="The receipt's totals per VAT letter, as efis sealed them.")
    metanow_fiscal_xk_totals = fields.Text(
        string="Receipt totals", copy=False, readonly=True,
        help="The receipt's untaxed total, VAT and total, as efis sealed them.")
    # The same two answers read back from that text, for the till's own receipt, which its
    # template reads as plain data. Computed, never stored: the stored text stays the one record.
    metanow_fiscal_xk_printed_tax_groups = fields.Json(
        string="VAT groups as printed", compute="_compute_metanow_fiscal_xk_printed",
        help="The VAT groups the receipt prints, read from what efis sealed.")
    metanow_fiscal_xk_printed_totals = fields.Json(
        string="Receipt totals as printed", compute="_compute_metanow_fiscal_xk_printed",
        help="The totals the receipt prints, read from what efis sealed.")
    metanow_fiscal_xk_qr_src = fields.Char(string="QR code image", compute="_compute_metanow_fiscal_xk_qr_src")
    metanow_fiscal_xk_offline = fields.Boolean(
        string="Offline", compute="_compute_metanow_fiscal_xk_offline",
        help="The receipt is printed marked OFFLINE: the authority could not be reached.")

    # A paper receipt from the special block (DEV-2586). The flag is set when the order is created
    # in the back office for it; the three values are what was sent under the order's current
    # idempotency key, and are changed only while nothing is waiting to be sent under it.
    metanow_fiscal_xk_paper = fields.Boolean(
        string="Paper receipt from the special block",
        copy=False, readonly=True, index=True,
        help="The sale was written by hand while the point of sale did not work, and is registered later.")
    metanow_fiscal_xk_block_incident = fields.Char(
        string="Device incident in efis", copy=False, readonly=True)
    metanow_fiscal_xk_block_serial = fields.Char(
        string="Paper receipt serial", copy=False, readonly=True)
    metanow_fiscal_xk_block_issued_at = fields.Char(
        string="Time written on the paper", copy=False, readonly=True,
        help="As it was sent to efis, with its offset.")

    @api.depends(kosovo.QR)
    def _compute_metanow_fiscal_xk_qr_src(self):
        for order in self:
            order.metanow_fiscal_xk_qr_src = efis_qr.barcode_src(order[kosovo.QR])

    @api.depends(kosovo.TAX_GROUPS, kosovo.TOTALS)
    def _compute_metanow_fiscal_xk_printed(self):
        """The stored groups and totals as the receipt template reads them: a list, and a dict or
        None. Read with the same functions as the printed block, so the two never disagree."""
        for order in self:
            order.metanow_fiscal_xk_printed_tax_groups = kosovo.stored_tax_groups(order[kosovo.TAX_GROUPS])
            order.metanow_fiscal_xk_printed_totals = kosovo.stored_totals(order[kosovo.TOTALS])

    @api.depends(kosovo.VERDICT)
    def _compute_metanow_fiscal_xk_offline(self):
        for order in self:
            order.metanow_fiscal_xk_offline = order[kosovo.VERDICT] == kosovo.OFFLINE

    # ------------------------------------------------------------------ what applies

    def _metanow_fiscal_xk_profile(self):
        self.ensure_one()
        return self.company_id._metanow_fiscal_profile()

    def _metanow_fiscal_xk_applies(self):
        """True when this company's receipts reach the authority before they are printed.

        The question is asked of efis's country profile, not of a country written here: the
        profile's sendBeforePrint flag is what says a till submits a receipt and then asks what
        it may print. Where a document is printed first and registered afterwards, this module
        does nothing and the base module fiscalises the invoice instead.
        """
        self.ensure_one()
        if not self.company_id.metanow_fiscal_enabled:
            return False
        profile = self._metanow_fiscal_xk_profile()
        return profile is not None and profile.has_flag(efis_profile.SEND_BEFORE_PRINT)

    # ------------------------------------------------------------------ reading the order

    def _metanow_fiscal_xk_config(self):
        """Plain values for the receipt builder: who sells, from where, on which till."""
        self.ensure_one()
        company = self.company_id.sudo()
        till = self.config_id
        user = self.user_id or self.env.user
        return {
            "client_system": company.metanow_fiscal_channel,
            "tax_id": company.vat,
            "issuer_in_vat": {"in_vat": True, "not_in_vat": False}.get(company.metanow_fiscal_vat_status),
            "seller_name": company.name,
            "seller_address": " ".join(part for part in (company.street, company.street2) if part) or None,
            "seller_town": company.city,
            "seller_country_code": (
                company.country_id.metanow_fiscal_country_code if company.country_id else None),
            "business_unit_code": till.metanow_fiscal_xk_business_unit_code,
            "device_code": till.metanow_fiscal_xk_device_code,
            "operator_code": self._metanow_fiscal_xk_operator_code(user),
            "software_code": company.metanow_fiscal_software_code,
            "location": till.metanow_fiscal_xk_location,
            "business_unit_address": till.metanow_fiscal_xk_business_unit_address,
            "sef_identifier": company.metanow_fiscal_xk_sef_identifier,
        }

    def _metanow_fiscal_xk_operator_code(self, user=None):
        self.ensure_one()
        user = user or self.user_id or self.env.user
        return user.metanow_fiscal_xk_operator_code or self.config_id.metanow_fiscal_xk_operator_code or None

    def _metanow_fiscal_xk_fiscal_lines(self):
        """The order's lines that become receipt lines, in the order they are sent."""
        self.ensure_one()
        return self.lines.filtered(lambda line: line.product_id)

    def _metanow_fiscal_xk_kind(self):
        """A sale, or a return of an earlier receipt. A cancellation has no action here."""
        self.ensure_one()
        return kosovo.RETURN if self.lines.filtered("refunded_orderline_id") else kosovo.SALE

    def _metanow_fiscal_xk_original(self):
        """The receipt a return takes back, as the till names it: its number and its NUIKF.

        Both are read from the order this one refunds, never typed. efis finds the original in
        the business's own books and refuses a pair that names two different receipts, so a
        wrong reference is refused before a number is spent.
        """
        self.ensure_one()
        orders = self.lines.mapped("refunded_orderline_id.order_id")
        if not orders:
            return None, None
        if len(orders) > 1:
            raise UserError(self.env._("One return receipt takes back one original receipt."))
        original = orders[0]
        if not original[kosovo.FISCAL_NUMBER] or not original[kosovo.SECURITY_CODE]:
            raise UserError(self.env._(
                "%(order)s: the original receipt was not fiscalised by efis, so it cannot be returned here.",
                order=original.name))
        return original, {
            "fiscal_number": original[kosovo.FISCAL_NUMBER],
            "security_code": original[kosovo.SECURITY_CODE],
        }

    def _metanow_fiscal_xk_receipt(self):
        """The order as plain values for the receipt builder."""
        self.ensure_one()
        kind = self._metanow_fiscal_xk_kind()
        _, original = self._metanow_fiscal_xk_original()
        corrective = original is not None
        # A refund's quantities and amounts are negative in Odoo, and a Kosovo receipt of any
        # kind sells positive quantities: the return is the receipt's kind, not a minus sign.
        sign = -1 if corrective else 1
        lines = []
        for line in self._metanow_fiscal_xk_fiscal_lines():
            untaxed = sign * line.price_subtotal
            total = sign * line.price_subtotal_incl
            taxes = line.tax_ids
            unit = line.product_uom_id or line.product_id.uom_id
            refunded = line.refunded_orderline_id
            lines.append({
                "description": line.full_product_name or line.product_id.display_name,
                "unit": unit.metanow_fiscal_xk_unit if unit else None,
                "category": line.product_id._metanow_fiscal_xk_category_code(),
                "quantity": sign * line.qty,
                "untaxed": untaxed,
                "tax": total - untaxed,
                "total": total,
                "tax_rate": taxes[0].metanow_fiscal_xk_rate if len(taxes) == 1 else None,
                "exemption": taxes[0].metanow_fiscal_exemption if len(taxes) == 1 else None,
                "item_code": line.product_id.default_code or None,
                "discount_percent": line.discount or None,
                "original_line_index": refunded.metanow_fiscal_xk_index if corrective and refunded else None,
                "taxes": len(taxes),
            })
        payments = [
            {
                "method": payment.payment_method_id.metanow_fiscal_xk_payment_type,
                "amount": sign * payment.amount,
            }
            for payment in self.payment_ids
        ]
        return {
            "reference": self.pos_reference or self.name,
            "kind": kind,
            "currency": self.currency_id.name,
            "total": sign * self.amount_total,
            "untaxed": sign * (self.amount_total - self.amount_tax),
            "tax": sign * self.amount_tax,
            # Odoo keeps a discount per line, as a percentage, and a Kosovo line's unit
            # prices are the ones charged, so the percentage is what the line states and
            # there is nothing left to take off the receipt as a whole. A receipt-wide
            # discount is a different thing, which the point of sale does not record.
            "discount": 0.0,
            "change": sign * (self.amount_return or 0.0),
            "lines": lines,
            "payments": payments,
            "original": original,
            "cancellation_reason": None,
        }

    def _metanow_fiscal_xk_block(self):
        """The paper receipt's block as it is stored on the order."""
        self.ensure_one()
        return {
            "incident_id": self[paper.INCIDENT] or None,
            "serial": self[paper.SERIAL] or None,
            "issued_at": self[paper.ISSUED_AT] or None,
        }

    def _metanow_fiscal_xk_payload(self, block=None):
        """The request body, or a UserError naming every reason efis would refuse it.

        A paper receipt from the special block carries its block and the time on the paper: the
        stored ones, or `block` when it is being registered and nothing is stored yet. Any other
        receipt carries neither, and so states no time of its own.
        """
        self.ensure_one()
        receipt = self._metanow_fiscal_xk_receipt()
        problems = []
        for number, line in enumerate(receipt["lines"], start=1):
            if line.pop("taxes", 0) > 1:
                problems.append(self.env._(
                    "Line %(line)s: carries more than one tax; a Kosovo line carries one rate.", line=number))
        try:
            body = kosovo.build(receipt, self._metanow_fiscal_xk_config(), self._metanow_fiscal_xk_profile())
        except kosovo.ReceiptInvalid as error:
            problems = [self._metanow_fiscal_xk_say(problem) for problem in error.problems] + problems
            body = None
        if self[paper.PAPER]:
            block = block if block is not None else self._metanow_fiscal_xk_block()
            missing = paper.problems(block)
            problems += [self.env._(problem) for problem in missing]
            if body is not None and not missing:
                body = paper.attach(body, block)
        elif block is not None:
            problems.append(self.env._(
                "Only an order opened for a paper receipt from the special block carries a block."))
        if problems:
            raise UserError(
                self.env._("%(order)s: efis would not accept this receipt.", order=self.name)
                + "\n" + "\n".join(problems))
        return body

    def _metanow_fiscal_xk_say(self, problem):
        """One of the receipt builder's refusals, in the reader's language.

        The builder knows no language: it says each problem in English and keeps the template and
        the values it said it from (kosovo.Problem), so the template is looked up in this module's
        translations and filled with the same values. Its templates are in this module's catalogue
        (i18n/metanow_fiscalization_pos.pot), because this module is the only one that says them.
        """
        if isinstance(problem, kosovo.Problem):
            return self.env._(problem.template, **problem.values)
        return problem

    # ------------------------------------------------------------------ the till's sequence

    def _metanow_fiscal_xk_key_for(self, attempt):
        self.ensure_one()
        # The order's uuid is generated by the point-of-sale client before the sale is synced,
        # so the same physical sale carries the same key however often it is sent again.
        return f"odoo-xk-{self.uuid or self.id}-{attempt}"

    def _metanow_fiscal_xk_queue(self, block=None):
        """Validate the sale and write, in one call, what the submission needs.

        The line indexes are written here and not after the answer: a return names the line of
        the original it takes back by its position in what was sent, and that position is known
        before anything is sent. This is not write-back of an answer from efis. A paper receipt's
        block goes into the same write, so what is queued under a key is what is sent under it.
        """
        self.ensure_one()
        self._metanow_fiscal_xk_payload(block)
        attempt = (self.metanow_fiscal_xk_attempt or 0) + 1
        extra = {}
        if block is not None:
            extra = {
                paper.INCIDENT: block["incident_id"],
                paper.SERIAL: block["serial"],
                paper.ISSUED_AT: block["issued_at"],
            }
        self.write({
            **extra,
            kosovo.STATE: outcome.TO_SEND,
            kosovo.KIND: self._metanow_fiscal_xk_kind(),
            kosovo.ERROR: False,
            "metanow_fiscal_xk_attempt": attempt,
            "metanow_fiscal_xk_key": self._metanow_fiscal_xk_key_for(attempt),
            "lines": [
                (1, line.id, {"metanow_fiscal_xk_index": index})
                for index, line in enumerate(self._metanow_fiscal_xk_fiscal_lines())
            ],
        })

    def _metanow_fiscal_xk_current(self):
        self.ensure_one()
        names = (
            kosovo.DOCUMENT_ID, kosovo.STATE, kosovo.EFIS_STATE, kosovo.FISCAL_NUMBER,
            kosovo.SECURITY_CODE, kosovo.REGISTRATION_CODE, kosovo.QR, kosovo.VERDICT,
            kosovo.COPY_MARKER, kosovo.ERROR, kosovo.TAX_GROUPS, kosovo.TOTALS,
        )
        return {name: self[name] or None for name in names}

    def _metanow_fiscal_xk_store(self, values):
        """The one write of an answer from efis. Never split into several writes."""
        self.ensure_one()
        if values:
            self.write(values)

    def _metanow_fiscal_xk_apply(self, reader, response, extra=None):
        """Read one answer from efis and write it, once.

        `extra` is more of the same answer, already read: it is merged into the one write, so an
        answer that says something about the order and something about its lines is still one
        write. An answer the reader could not read carries nothing extra.
        """
        self.ensure_one()
        try:
            values = reader(self._metanow_fiscal_xk_current(), response)
        except outcome.SecurityCodeConflict as error:
            _logger.error("efis answer conflicts with receipt %s: %s", self.id, error)
            values = {kosovo.STATE: outcome.PARKED, kosovo.ERROR: f"conflict: {error}"}
        except ValueError as error:
            values = {kosovo.ERROR: f"unreadable answer: {error}"}
        else:
            if extra and values:
                values = {**values, **extra}
        self._metanow_fiscal_xk_store(values)
        return values

    def _metanow_fiscal_xk_client(self):
        self.ensure_one()
        return self.company_id._metanow_fiscal_client()

    def _metanow_fiscal_xk_send(self):
        self.ensure_one()
        if self[kosovo.DOCUMENT_ID] or self[kosovo.STATE] != outcome.TO_SEND:
            return
        try:
            body = self._metanow_fiscal_xk_payload()
        except UserError as error:
            # The queue is sending a receipt the till could not: the configuration may have
            # changed since. Nothing was sent, so nothing was numbered; park it for a person
            # rather than stopping the queue on it.
            self._metanow_fiscal_xk_store({kosovo.STATE: outcome.PARKED, kosovo.ERROR: str(error)})
            return
        try:
            response = self._metanow_fiscal_xk_client().submit_document(body, self.metanow_fiscal_xk_key)
        except efis_client.EfisUnavailable as error:
            # Nothing was numbered, so nothing is lost: the same key and the same body go again.
            self._metanow_fiscal_xk_store({kosovo.ERROR: f"efis_unavailable: {error}"})
            return
        except UserError as error:
            self._metanow_fiscal_xk_store({kosovo.STATE: outcome.PARKED, kosovo.ERROR: str(error)})
            return
        self._metanow_fiscal_xk_apply(kosovo.submission_values, response)

    def _metanow_fiscal_xk_decide(self, sleep=None):
        """Ask efis what the till may print, until it says something other than wait.

        Asking is free: nothing is sent, numbered or sealed by it, and the answer is the same
        every time until the authority's changes it. Only the last answer is written, so one
        answer from efis is one write.
        """
        self.ensure_one()
        if not self[kosovo.DOCUMENT_ID]:
            return None
        sleep = sleep or time.sleep
        client = self._metanow_fiscal_xk_client()
        response = None
        for ask in range(MOST_ASKS):
            try:
                response = client.get_print_decision(self[kosovo.DOCUMENT_ID])
            except efis_client.EfisUnavailable as error:
                _logger.info("efis print decision for %s failed: %s", self[kosovo.DOCUMENT_ID], error)
                return None
            body = response.body if isinstance(response.body, dict) else {}
            if response.status != 200 or body.get("verdict") != kosovo.WAIT:
                break
            if ask + 1 < MOST_ASKS:
                sleep(kosovo.retry_after(response))
        return self._metanow_fiscal_xk_apply(
            kosovo.decision_values, response, extra=self._metanow_fiscal_xk_letter_values(response))

    def _metanow_fiscal_xk_letter_values(self, response):
        """The lines' VAT letters from efis's answer, as part of that answer's one write.

        Which VAT letter a line carries is efis's answer and never this module's: the
        letter-to-rate table is the authority's and lives in efis's country profile, so nothing
        here derives a letter, and a line efis named none for keeps none.
        """
        self.ensure_one()
        letters = kosovo.tax_letters(response)
        if not letters:
            return None
        commands = []
        for line in self._metanow_fiscal_xk_fiscal_lines():
            # The line's own position in what was sent, written before anything was sent, so a
            # letter is never put on a line efis answered for a different one.
            index = line.metanow_fiscal_xk_index
            if 0 <= index < len(letters) and letters[index]:
                commands.append((1, line.id, {kosovo.LINE_TAX_LETTER: letters[index]}))
        return {"lines": commands} if commands else None

    def _metanow_fiscal_xk_tax_groups(self):
        """The receipt's totals per VAT letter, for the printed tax block (AI MF 01/2026 Art. 39).

        Exactly what efis published on the print decision, read from the coupon it sealed
        (DEV-2832): in the order they were sealed, each amount as text with the sign and the
        scale it was sealed with, so a return or a cancellation prints positive, as sealed.
        Nothing is added up here and nothing is turned over. Where efis published no groups -- a
        refused receipt, or an efis older than DEV-2832 -- there are none, and the receipt
        prints no tax block rather than one this module worked out.
        """
        self.ensure_one()
        return kosovo.stored_tax_groups(self[kosovo.TAX_GROUPS])

    def _metanow_fiscal_xk_totals(self):
        """The receipt's untaxed total, VAT and total as efis sealed them, or None (DEV-2832)."""
        self.ensure_one()
        return kosovo.stored_totals(self[kosovo.TOTALS])

    def _metanow_fiscal_xk_fiscalise(self, sleep=None):
        """The whole till-side sequence, in the only order Kosovo allows."""
        self.ensure_one()
        if not self._metanow_fiscal_xk_applies() or self[kosovo.DOCUMENT_ID]:
            return
        if self[paper.PAPER]:
            # A paper receipt is registered against its incident, by a person, never as a sale
            # the till just made: sent from here it would carry no block and no paper time.
            return
        self._metanow_fiscal_xk_queue()
        self._metanow_fiscal_xk_send()
        if self[kosovo.DOCUMENT_ID]:
            self._metanow_fiscal_xk_decide(sleep=sleep)

    def _process_order(self, order, existing_order):
        """Where the point-of-sale client's order becomes a record, and a Kosovo receipt.

        The hook the client's sync runs per order (point_of_sale: sync_from_ui calls
        _process_order(order, existing_order)), which is before the server reads the order back
        for the client. That read is how the receipt number, the NUIKF and the QR code reach the
        printed receipt, so the receipt must be fiscalised here and not after it.
        """
        order_id = super()._process_order(order, existing_order)
        record = self.env["pos.order"].browse(order_id)
        if record.exists():
            record._metanow_fiscal_xk_fiscalise()
        return order_id

    @api.model
    def _load_pos_data_fields(self, *args, **kwargs):
        # An empty list is Odoo's "every field" (pos.load.mixin), and Odoo 20's pos.order asks for
        # exactly that. Adding to it would narrow it to these fields alone: the till then loads an
        # order with no lines and cannot open (found by a till tour in Odoo 20). Every field
        # already holds these.
        fields = super()._load_pos_data_fields(*args, **kwargs)
        return fields + [name for name in POS_FIELDS if name not in fields] if fields else fields

    # ------------------------------------------------------------------ the special block

    def _metanow_fiscal_xk_paper_check(self):
        """Refuse, in plain words, a paper receipt that cannot be registered now."""
        self.ensure_one()
        if not self[paper.PAPER]:
            raise UserError(self.env._(
                "%(order)s: this order was not opened for a paper receipt from the special block.",
                order=self.name))
        if not self._metanow_fiscal_xk_applies():
            raise UserError(self.env._(
                "%(order)s: this company's receipts are not sent to efis before they are printed.",
                order=self.name))
        if self.state not in PAID_STATES:
            raise UserError(self.env._(
                "%(order)s: register the paper receipt's payments before sending it.", order=self.name))
        if self[kosovo.DOCUMENT_ID] or self[kosovo.STATE] not in (False, None, outcome.REFUSED):
            raise UserError(self.env._(
                "%(order)s: this paper receipt has already been sent to efis.", order=self.name))

    def _metanow_fiscal_xk_incidents(self):
        """This till's device incidents, from efis, or a UserError in plain words."""
        self.ensure_one()
        try:
            response = paper.list_incidents(self._metanow_fiscal_xk_client())
        except efis_client.EfisUnavailable as error:
            raise UserError(self.env._("efis did not answer. (%(error)s)", error=error)) from error
        till = self.config_id
        try:
            incidents = paper.incidents_for(
                response, till.metanow_fiscal_xk_business_unit_code, till.metanow_fiscal_xk_device_code,
                say=self.env._)
        except paper.IncidentsUnavailable as error:
            raise UserError(str(error)) from error
        if not incidents:
            raise UserError(self.env._(
                "efis has no device incident for the point of sale %(point_of_sale)s. "
                "Record the device's stop in efis first.",
                point_of_sale=f"{till.metanow_fiscal_xk_business_unit_code}/{till.metanow_fiscal_xk_device_code}"))
        return incidents

    def _metanow_fiscal_xk_register_paper(self, incident_id, serial, issued_at, taken=(), sleep=None):
        """Register this paper receipt against a device incident, and say how it went.

        The same sequence as a till's sale, with the paper's block: validate, queue in one write,
        submit, ask what efis decided. A serial efis already lists under this point of sale is
        refused before anything is sent. Returns (registered, message): registered is true once
        efis has numbered the receipt; the message is for the person, never empty when it is not.
        """
        self.ensure_one()
        self._metanow_fiscal_xk_paper_check()
        block = {
            "incident_id": (incident_id or "").strip() or None,
            "serial": (serial or "").strip() or None,
            "issued_at": issued_at or None,
        }
        if block["serial"] and block["serial"] in set(taken or ()):
            taken_refusal = paper.REFUSALS[paper.SERIAL_TAKEN]
            raise UserError(self.env._(taken_refusal) + f" ({block['serial']})")
        self._metanow_fiscal_xk_queue(block)
        self._metanow_fiscal_xk_send()
        if self[kosovo.DOCUMENT_ID]:
            self._metanow_fiscal_xk_decide(sleep=sleep)
        return self._metanow_fiscal_xk_paper_outcome()

    def _metanow_fiscal_xk_paper_outcome(self):
        """(registered, message) for the person who registered the paper receipt."""
        self.ensure_one()
        state = self[kosovo.STATE]
        error = self[kosovo.ERROR]
        # efis's own words, kept as efis wrote them under the plain ones.
        detail = f"\n{error}" if error else ""
        if self[kosovo.DOCUMENT_ID]:
            number = self[kosovo.FISCAL_NUMBER]
            if self[kosovo.VERDICT] == kosovo.REFUSED:
                refused = self.env._(
                    "efis numbered the receipt (%(number)s), but the authority refused it.", number=number)
                return True, (refused + detail).strip()
            if self[kosovo.VERDICT] == kosovo.FISCALISED:
                return True, self.env._("The paper receipt is registered: %(number)s.", number=number)
            return True, self.env._(
                "efis numbered the receipt (%(number)s); the authority's answer follows.", number=number)
        if state == outcome.REFUSED:
            return False, paper.explain(error, say=self.env._)
        if state == outcome.TO_SEND:
            queued = self.env._(
                "efis did not answer. The receipt stays queued and is sent by itself, with the same content.")
            return False, queued + detail
        return False, self.env._("The paper receipt waits for a person to act.") + detail

    def action_metanow_fiscal_xk_special_block(self):
        """Open the form that registers this paper receipt against one of the till's incidents."""
        self.ensure_one()
        self._metanow_fiscal_xk_paper_check()
        incidents = self._metanow_fiscal_xk_incidents()
        wizard = self.env["metanow.fiscal.xk.special.block"].create({
            "order_id": self.id,
            "serial": self[paper.SERIAL] or False,
            "taken_serials": "\n".join(
                sorted({serial for incident in incidents for serial in incident["serials"]})),
            "incident_ids": [
                (0, 0, {
                    "incident": incident["id"],
                    "name": paper.label(incident, say=self.env._),
                    "is_open": incident["restored_at"] is None,
                })
                for incident in incidents
            ],
        })
        wizard._metanow_fiscal_xk_choose(self[paper.INCIDENT])
        return wizard._metanow_fiscal_xk_reopen()

    # ------------------------------------------------------------------ a copy, and the queue

    def action_metanow_fiscal_xk_copy(self):
        """Ask efis for a copy of a printed receipt. Never a second original.

        The copy carries the receipt's own number, NUIKF and QR code as they were issued, and
        the words the copy must print. efis records who asked; a till's own credential cannot
        say who that was, so the operator is named.
        """
        for order in self:
            if order[kosovo.VERDICT] not in kosovo.PRINTABLE:
                raise UserError(order.env._("%(order)s: only a printed receipt is copied.", order=order.name))
            try:
                response = order._metanow_fiscal_xk_client().copy_document(
                    order[kosovo.DOCUMENT_ID], order._metanow_fiscal_xk_operator_code())
            except efis_client.EfisUnavailable as error:
                raise UserError(order.env._("efis did not answer. (%(error)s)", error=error)) from error
            order._metanow_fiscal_xk_apply(kosovo.copy_values, response)
        return True

    def _metanow_fiscal_xk_lock(self):
        """Take this order's row, or report that another worker holds it."""
        self.ensure_one()
        self.env.cr.execute("SELECT id FROM pos_order WHERE id = %s FOR UPDATE SKIP LOCKED", [self.id])
        if not self.env.cr.fetchone():
            return False
        self.invalidate_recordset()
        return True

    @api.model
    def _cron_metanow_fiscal_xk_send(self):
        """Receipts the till could not submit, because efis was not reachable from it."""
        domain = [(kosovo.STATE, "=", outcome.TO_SEND), (kosovo.DOCUMENT_ID, "=", False)]
        for order in self.search(domain, order="id", limit=BATCH):
            if order._metanow_fiscal_xk_lock():
                order._metanow_fiscal_xk_send()

    @api.model
    def _cron_metanow_fiscal_xk_decide(self):
        """Receipts whose answer from the authority has not arrived yet."""
        domain = [
            (kosovo.STATE, "in", [outcome.SENT, outcome.DEFERRED]),
            (kosovo.DOCUMENT_ID, "!=", False),
        ]
        for order in self.search(domain, order="id", limit=BATCH):
            if order._metanow_fiscal_xk_lock():
                order._metanow_fiscal_xk_decide(sleep=lambda seconds: None)

    # ------------------------------------------------------------------ guards

    def write(self, vals):
        block = [name for name in paper.FIELDS if name in vals]
        if block:
            for order in self:
                sent = order[kosovo.DOCUMENT_ID] or order[kosovo.STATE] not in (False, None, outcome.REFUSED)
                for name in block:
                    if sent and (vals[name] or False) != (order[name] or False):
                        raise UserError(order.env._(
                            "%(order)s: %(field)s was sent to efis and is never changed.",
                            order=order.name, field=name))
        changing = [name for name in kosovo.WRITE_ONCE if name in vals]
        if changing:
            for order in self:
                for name in changing:
                    stored = order[name]
                    if stored and vals[name] != stored:
                        raise UserError(order.env._(
                            "%(order)s: %(field)s was stored from efis and is never changed.",
                            order=order.name, field=name))
        return super().write(vals)

    def unlink(self):
        for order in self:
            if order[kosovo.DOCUMENT_ID]:
                raise UserError(order.env._(
                    "%(order)s: the receipt has been fiscalised and is never deleted; it is corrected only "
                    "by a return or a cancellation receipt.", order=order.name))
        return super().unlink()


class PosOrderLine(models.Model):
    _inherit = "pos.order.line"

    # Where this line stood in what was sent to efis, counted from zero. A return names the
    # line of the original it takes back by this position, and efis checks it against the
    # original in the business's own books before a number is spent.
    metanow_fiscal_xk_index = fields.Integer(string="Line sent to efis", copy=False, readonly=True, default=-1)

    # The VAT letter this line's tax group prints under, exactly as efis answered it
    # (PrintDecisionResponse.lines.taxLetter). Which letter a rate carries is the authority's
    # table and lives in efis's country profile: this module keeps no copy of it and derives no
    # letter, so a line efis named no letter for prints under none (DEV-2813).
    metanow_fiscal_xk_tax_letter = fields.Char(
        string="VAT letter", copy=False, readonly=True,
        help="The VAT letter of the tax group, from efis.")
