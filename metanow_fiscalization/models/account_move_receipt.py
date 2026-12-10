"""A customer invoice as a Kosovo fiscal receipt, without a buyer.

Where the company's efis profile sends documents to the authority before they are printed
(sendBeforePrint), there is no invoice of Albania's kind: what the authority receives is a receipt
(e-kupon), and a receipt names no buyer. An Odoo invoice is therefore issued as a sale receipt and
a credit note as a return or a cancellation of it, through the same receipt builder the till uses
(efis/kosovo.py), with the same unit, category and VAT mappings. The buyer stays on Odoo's own
document only; nothing about them is sent.

account_move.py posts, queues, sends and stores efis's answers as for any invoice and calls this
file's methods where the profile sets sendBeforePrint; this file supplies the receipt and reads
efis's print decision, which carries the QR the receipt prints. It is loaded after
account_move.py (models/__init__.py). Nothing here decides a number, a code or whether the receipt
may be printed: all are efis's. The Point of Sale add-on is not needed for any of it.
"""

from odoo import api, fields, models
from odoo.exceptions import UserError

from ..efis import client as efis_client
from ..efis import kosovo, outcome
from ..efis import qr as efis_qr

# Unlike the rest of this module, whose texts are written in Albanian and English side by side,
# every label, help and message here is English, Odoo's source language, and the user's language
# picks its Albanian or Serbian (Latin) text from i18n/: Kosovo reads both (DEV-2585).
VERDICTS = [
    (kosovo.WAIT, "Waiting for the answer"),
    (kosovo.FISCALISED, "Fiscalised"),
    (kosovo.OFFLINE, "Offline"),
    (kosovo.REFUSED, "Refused"),
]

# The states of an invoice whose receipt a credit note may take back: efis numbered it and the
# authority did not refuse it.
RETURNABLE_STATES = (outcome.SENT, outcome.DEFERRED, outcome.REGISTERED, outcome.SUPERSEDED)


class AccountMoveReceipt(models.Model):
    _inherit = "account.move"

    metanow_fiscal_xk_qr = fields.Char(
        string="Receipt QR", copy=False, readonly=True,
        help="The QR efis sealed with the receipt, exactly as efis returned it.")
    metanow_fiscal_xk_qr_src = fields.Char(string="Receipt QR image", compute="_compute_metanow_fiscal_xk_qr_src")
    metanow_fiscal_xk_verdict = fields.Selection(
        VERDICTS, string="Print decision", copy=False, readonly=True,
        help="What efis said may be printed.")
    # Decided when the invoice is posted and kept, so a resend sends what was validated.
    metanow_fiscal_xk_kind = fields.Char(string="Receipt kind", copy=False, readonly=True)
    metanow_fiscal_xk_tax_groups = fields.Text(
        string="VAT groups", copy=False, readonly=True,
        help="The receipt's totals per VAT letter, as efis sealed them.")
    metanow_fiscal_xk_totals = fields.Text(
        string="Receipt totals", copy=False, readonly=True,
        help="The receipt's untaxed total, VAT and total, as efis sealed them.")

    @api.depends(kosovo.INVOICE_QR)
    def _compute_metanow_fiscal_xk_qr_src(self):
        for move in self:
            move.metanow_fiscal_xk_qr_src = efis_qr.barcode_src(move[kosovo.INVOICE_QR])

    def _metanow_fiscal_current(self):
        current = super()._metanow_fiscal_current()
        current[kosovo.INVOICE_QR] = self[kosovo.INVOICE_QR] or None
        current[kosovo.INVOICE_VERDICT] = self[kosovo.INVOICE_VERDICT] or None
        current[kosovo.TAX_GROUPS] = self[kosovo.TAX_GROUPS] or None
        current[kosovo.TOTALS] = self[kosovo.TOTALS] or None
        return current

    def _metanow_fiscal_xk_printed(self):
        """The invoice's receipt block as the printed block's plain values (report/report_invoice.xml)."""
        self.ensure_one()
        return {
            "verdict": self[kosovo.INVOICE_VERDICT],
            "kind": self[kosovo.KIND],
            "copy_marker": False,
            "test": self.company_id._metanow_fiscal_is_test(),
            "sef": self.company_id.metanow_fiscal_xk_sef_identifier,
            "number": self.metanow_fiscal_number,
            "security_code": self.metanow_fiscal_security_code,
            "registration_code": self.metanow_fiscal_registration_code,
            "qr_src": efis_qr.barcode_src(self[kosovo.INVOICE_QR]),
            "tax_groups": kosovo.stored_tax_groups(self[kosovo.TAX_GROUPS]),
            "totals": kosovo.stored_totals(self[kosovo.TOTALS]),
        }

    def _post(self, soft=True):
        posted = super()._post(soft)
        # The kind (sale, return or cancellation) is decided once, as the posting validated it.
        for move in posted:
            if move._metanow_fiscal_applies() and move._metanow_fiscal_receipts_first() and not move[kosovo.KIND]:
                move.write({kosovo.KIND: move._metanow_fiscal_receipt()["kind"]})
        return posted

    def button_draft(self):
        # Only an invoice efis refused before numbering returns to draft (the base module refuses
        # the others); posted again, it is a new receipt whose kind is decided again.
        result = super().button_draft()
        kept = [move for move in self if move[kosovo.KIND]]
        for move in kept:
            move.write({kosovo.KIND: False})
        return result

    # ------------------------------------------------------------------ reading the invoice

    def _metanow_fiscal_receipt_config(self, operator=None):
        """Plain values for the receipt builder: the company's codes, the journal's device."""
        self.ensure_one()
        config = self._metanow_fiscal_config(operator)
        company = self.company_id.sudo()
        config.update({
            "location": company.metanow_fiscal_xk_location,
            "business_unit_address": company.metanow_fiscal_xk_business_unit_address,
            "sef_identifier": company.metanow_fiscal_xk_sef_identifier,
        })
        return config

    def _metanow_fiscal_receipt_lines(self):
        """The invoice's lines that become receipt lines, in the order they are sent."""
        self.ensure_one()
        return [line for line in self.invoice_line_ids if line.display_type == "product"]

    def _metanow_fiscal_receipt_line(self, line):
        taxes = line.tax_ids
        unit = line.product_uom_id or (line.product_id.uom_id if line.product_id else None)
        return {
            "description": line.name or (line.product_id.display_name if line.product_id else None),
            "unit": unit.metanow_fiscal_xk_unit if unit else None,
            "category": line.product_id._metanow_fiscal_xk_category_code() if line.product_id else None,
            "quantity": line.quantity,
            "untaxed": line.price_subtotal,
            "tax": line.price_total - line.price_subtotal,
            "total": line.price_total,
            "tax_rate": taxes[0].metanow_fiscal_xk_rate if len(taxes) == 1 else None,
            "exemption": taxes[0].metanow_fiscal_exemption if len(taxes) == 1 else None,
            "item_code": (line.product_id.default_code if line.product_id else None) or None,
            "discount_percent": line.discount or None,
            "original_line_index": None,
            "taxes": len(taxes),
        }

    def _metanow_fiscal_receipt_original(self):
        """The receipt a credit note takes back: the invoice it reverses, and its number and NUIKF."""
        self.ensure_one()
        original = self.reversed_entry_id
        if not original:
            raise UserError(self.env._(
                "%(move)s: the credit note refers to no invoice; create it from the invoice with \"Credit note\".",
                move=self.name))
        if (original.metanow_fiscal_state not in RETURNABLE_STATES
                or not original.metanow_fiscal_number or not original.metanow_fiscal_security_code):
            raise UserError(self.env._(
                "%(move)s: the invoice %(original)s was not fiscalised by efis, so it cannot be taken back yet.",
                move=self.name, original=original.name))
        return original, {
            "fiscal_number": original.metanow_fiscal_number,
            "security_code": original.metanow_fiscal_security_code,
        }

    @staticmethod
    def _metanow_fiscal_receipt_same_line(line, sold):
        return (line.product_id == sold.product_id
                and line.product_uom_id == sold.product_uom_id
                and line.price_unit == sold.price_unit
                and (line.discount or 0) == (sold.discount or 0)
                and line.tax_ids == sold.tax_ids)

    def _metanow_fiscal_receipt_taken_back(self, original):
        """For each of this credit note's lines, the position of the original's line it takes back.

        The original's lines were sent in order, so a line's position is its index on the receipt.
        Odoo's reversal copies the lines in that order, so the line at the same position is tried
        first, then any unused line selling the same product at the same price, unit, discount and
        taxes. A line that takes back none of them is None, and the builder refuses it.
        """
        sold = original._metanow_fiscal_receipt_lines()
        used = set()
        indexes = []
        for position, line in enumerate(self._metanow_fiscal_receipt_lines()):
            candidates = ([position] if position < len(sold) else []) + list(range(len(sold)))
            index = next((candidate for candidate in candidates
                          if candidate not in used and self._metanow_fiscal_receipt_same_line(line, sold[candidate])
                          and line.quantity <= sold[candidate].quantity), None)
            if index is not None:
                used.add(index)
            indexes.append(index)
        return indexes

    def _metanow_fiscal_receipt_kind(self, original, indexes):
        """A return, or a cancellation where the credit note takes back the whole invoice first.

        A cancellation takes back every line of the original in full, before anything else
        happened to it: no payment on it and no other credit note. Anything else is a return.
        """
        self.ensure_one()
        sold = original._metanow_fiscal_receipt_lines()
        lines = self._metanow_fiscal_receipt_lines()
        whole = (len(lines) == len(sold) and None not in indexes
                 and all(line.quantity == sold[index].quantity for line, index in zip(lines, indexes))
                 and self.currency_id.compare_amounts(self.amount_total, original.amount_total) == 0)
        others = [move for move in (original.reversal_move_ids or [])
                  if move != self and move.state == "posted"]
        # Odoo reconciles a posted credit note with the invoice it reverses before the kind is
        # read, so an invoice nothing else touched reads as reversed by this one, not as unpaid
        # (found in a real Odoo 20, 5 Dec 2026). A payment makes it partial, in payment or paid.
        untouched = original.payment_state in ("not_paid", "reversed") and not others
        return kosovo.CANCEL if whole and untouched else kosovo.RETURN

    def _metanow_fiscal_receipt(self):
        """The invoice or credit note as plain values for the receipt builder."""
        self.ensure_one()
        lines = [self._metanow_fiscal_receipt_line(line) for line in self._metanow_fiscal_receipt_lines()]
        original = reason = None
        kind = kosovo.SALE
        if self.move_type == "out_refund":
            source, original = self._metanow_fiscal_receipt_original()
            indexes = self._metanow_fiscal_receipt_taken_back(source)
            for line, index in zip(lines, indexes):
                line["original_line_index"] = index
            kind = self[kosovo.KIND] or self._metanow_fiscal_receipt_kind(source, indexes)
            if kind == kosovo.CANCEL:
                # Odoo's reversal states why the invoice was reversed in the credit note's
                # reference. ATK's list of reasons is not published yet (DEV-2578), so efis takes
                # the text as it is.
                reason = self.ref or self.name
        return {
            "reference": self.name,
            "kind": kind,
            "currency": self.currency_id.name,
            "total": self.amount_total,
            "untaxed": self.amount_untaxed,
            "tax": self.amount_tax,
            # Odoo keeps a discount per line, as a percentage; there is no invoice-wide one.
            "discount": 0.0,
            "change": 0.0,
            "lines": lines,
            "payments": [{"method": self.journal_id.metanow_fiscal_payment_method, "amount": self.amount_total}],
            "original": original,
            "cancellation_reason": reason,
        }

    # ------------------------------------------------------------------ the base module's hooks

    def _metanow_fiscal_receipt_payload(self, operator=None):
        self.ensure_one()
        receipt = self._metanow_fiscal_receipt()
        problems = []
        for number, line in enumerate(receipt["lines"], start=1):
            if line.pop("taxes", 0) > 1:
                problems.append(self.env._(
                    "Line %(line)s: carries more than one tax; a Kosovo line carries one rate.", line=number))
            if line["original_line_index"] is None and receipt["original"] is not None:
                problems.append(self.env._(
                    "Line %(line)s: takes back no line of the original invoice; a credit note takes back what was sold.",
                    line=number))
                line["original_line_index"] = -1
        body = None
        try:
            body = kosovo.build(
                receipt, self._metanow_fiscal_receipt_config(operator), self.company_id._metanow_fiscal_profile())
        except kosovo.ReceiptInvalid as error:
            problems = [self._metanow_fiscal_xk_say(problem) for problem in error.problems] + problems
        if problems:
            raise UserError(
                self.env._("%(move)s: efis would not accept this invoice as a receipt.", move=self.name)
                + "\n" + "\n".join(dict.fromkeys(problems)))
        return body

    def _metanow_fiscal_receipt_check_credit_note(self):
        self.ensure_one()
        self._metanow_fiscal_receipt_original()

    def _metanow_fiscal_receipt_poll(self, client):
        self.ensure_one()
        response = client.get_print_decision(self.metanow_fiscal_document_id)
        self._metanow_fiscal_apply(kosovo.invoice_decision_values, response)
        return True

    def _metanow_fiscal_receipt_restore_values(self, client, document, current):
        """What a restore writes for an invoice issued as a receipt, or None when efis did not
        answer: the document's values, and the QR, verdict and printed figures of its print
        decision, which efis answers again for the asking (sealed at issue, the same every time).

        The kind is the invoice's own for a sale. For a credit note, whether it was a return or a
        cancellation is not in what efis answers, so it is left empty and the printed block shows
        no caption for it (README, known limits).
        """
        self.ensure_one()
        values = outcome.document_values(current, document)
        try:
            decision = client.get_print_decision(document["id"])
        except efis_client.EfisUnavailable:
            return None
        if not (200 <= decision.status < 300):
            return None
        merged = dict(current, **values)
        values.update(kosovo.invoice_decision_values(merged, decision) or {})
        if self.move_type == "out_invoice":
            values[kosovo.KIND] = kosovo.SALE
        return values

    # ------------------------------------------------------------------ the printed receipt

    # Since efis MR !76, GET /v1/documents/{id}/pdf answers a Kosovo document in the Kosovo receipt
    # layout: efis's composition of the coupon sealed at issue, marked OFFLINE where the paper is.
    # It prints only what efis's print decision allows (409 receipt_not_printed while the answer is
    # awaited, 409 receipt_refused once refused), so the invoice prints the same way.

    def _metanow_fiscal_receipt_printable(self):
        """True when efis numbered the receipt and its print decision says it may be printed."""
        self.ensure_one()
        return (bool(self.metanow_fiscal_document_id)
                and self[kosovo.INVOICE_VERDICT] in (kosovo.FISCALISED, kosovo.OFFLINE))

    def _metanow_fiscal_receipt_print_refusal(self):
        """Why this invoice issued as a receipt cannot be printed now, or None. As for any fiscal
        invoice, Odoo's layout is never printed in the place of the receipt."""
        self.ensure_one()
        if self[kosovo.INVOICE_VERDICT] == kosovo.REFUSED or self.metanow_fiscal_state == outcome.REJECTED:
            return self.env._(
                "%(move)s: the authority refused this receipt; it is not a fiscal document and is not printed.",
                move=self.name)
        if (self.metanow_fiscal_state and self.metanow_fiscal_state != outcome.REFUSED
                and not self._metanow_fiscal_receipt_printable()):
            return self.env._(
                "%(move)s: the receipt is waiting for the authority's answer; print it once efis has it.",
                move=self.name)
        return None

    def _metanow_fiscal_receipt_pdf_refusal(self, response):
        """Why efis gave no PDF for this receipt, for the person who pressed Print or Send.

        efis answers 409 receipt_render_unavailable while it cannot compose the receipt as its
        paper prints it (for a Kosovo business, until the official ATK logo arrives with the
        certification documents, by design), receipt_not_printed while the authority's answer is
        awaited, and receipt_refused once refused. Each is said in a sentence, then efis's own
        detail and code; nothing is printed in Odoo's layout in its place.
        """
        self.ensure_one()
        body = response.body if isinstance(response.body, dict) else {}
        code = body.get("code")
        if code == "receipt_render_unavailable":
            said = self.env._("%(move)s: efis cannot print this Kosovo document yet. Try again later.", move=self.name)
        elif code == "receipt_not_printed":
            said = self.env._(
                "%(move)s: the receipt is waiting for the authority's answer; print it once efis has it.",
                move=self.name)
        elif code == "receipt_refused":
            said = self.env._(
                "%(move)s: the authority refused this receipt; it is not a fiscal document and is not printed.",
                move=self.name)
        else:
            said = self.env._("%(move)s: efis did not return the receipt's PDF.", move=self.name)
        return said + "\n" + outcome.error_text(response)

    def _metanow_fiscal_xk_say(self, problem):
        """One of the receipt builder's refusals, in the reader's language (as the till says it)."""
        if isinstance(problem, kosovo.Problem):
            return self.env._(problem.template, **problem.values)
        return problem
