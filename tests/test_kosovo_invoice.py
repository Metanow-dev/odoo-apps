"""An invoice of a company whose efis profile sends documents before they are printed (Kosovo):
issued as a receipt without a buyer, through the till's receipt builder. Mocked ORM and HTTP."""

import unittest
from types import SimpleNamespace

import fake_odoo
import support
from metanow_fiscalization.efis import kosovo, outcome
from metanow_fiscalization.efis.client import EfisClient
from metanow_fiscalization.models.account_move import AccountMove as AlbaniaMove
from metanow_fiscalization.models.account_move_receipt import AccountMoveReceipt
from metanow_fiscalization.models.res_company import ResCompany as Company
from metanow_fiscalization.models.res_users import ResUsers


class Move(AccountMoveReceipt, AlbaniaMove):
    """The invoice as Odoo sees it: account_move_receipt.py over account_move.py, both in the
    base module. The Point of Sale add-on is not installed."""


def environment():
    env = fake_odoo.Env()
    env.refs["metanow_fiscalization.ir_cron_metanow_fiscal_send"] = fake_odoo.Trigger()
    env.refs["metanow_fiscalization.ir_cron_metanow_fiscal_poll"] = fake_odoo.Trigger()
    env.user = ResUsers(env, id=2)
    return env


def company(env, opener=None, cls=Company, **overrides):
    values = dict(
        name="Shembull SH.P.K.",
        vat="601138177",
        street="Rruga B 2",
        street2=False,
        city="Prishtinë",
        country_id=SimpleNamespace(code="XK", metanow_fiscal_country_code=False),
        currency_id=SimpleNamespace(name="EUR"),
        metanow_fiscal_enabled=True,
        metanow_fiscal_api_url="https://efis.example.invalid",
        metanow_fiscal_credential="c-1",
        metanow_fiscal_tenant="shembull",
        metanow_fiscal_channel="odoo",
        metanow_fiscal_vat_status="in_vat",
        metanow_fiscal_business_unit_code="1",
        metanow_fiscal_device_code="2",
        metanow_fiscal_operator_code="3",
        metanow_fiscal_software_code="4",
        metanow_fiscal_profile=support.kosovo_profile().to_json(),
        metanow_fiscal_einvoice=False,
        metanow_fiscal_xk_sef_identifier="SEFTEST-900000000-0",
        metanow_fiscal_xk_location="Prishtinë",
        metanow_fiscal_xk_business_unit_address="Rruga B 2, Prishtinë",
    )
    values.update(overrides)
    record = cls(env, **values)
    if opener is not None:
        record._metanow_fiscal_client = lambda authenticated=True: EfisClient(
            record.metanow_fiscal_api_url,
            credential=record.metanow_fiscal_credential if authenticated else None,
            tenant=record.metanow_fiscal_tenant if authenticated else None,
            opener=opener,
        )
    return record


UNIT = SimpleNamespace(metanow_fiscal_xk_unit="CP")
VAT_18 = SimpleNamespace(amount_type="percent", amount=18.0, metanow_fiscal_xk_rate="18",
                         metanow_fiscal_exemption=False)
CHAIR = SimpleNamespace(display_name="Karrige", default_code="K-1", uom_id=UNIT,
                        _metanow_fiscal_xk_category_code=lambda: "TT")
TABLE = SimpleNamespace(display_name="Tavolinë", default_code="T-1", uom_id=UNIT,
                        _metanow_fiscal_xk_category_code=lambda: "TT")


def invoice_line(**overrides):
    values = dict(
        display_type="product", name="Karrige", product_id=CHAIR, product_uom_id=UNIT,
        quantity=2.0, price_unit=11.8, discount=0.0,
        price_subtotal=20.0, price_total=23.6, tax_ids=[VAT_18],
    )
    values.update(overrides)
    return SimpleNamespace(**values)


EURO = SimpleNamespace(name="EUR", compare_amounts=lambda a, b: (round(a, 2) > round(b, 2)) - (round(a, 2) < round(b, 2)))


def move(env, owner, cls=Move, **overrides):
    values = dict(
        id=42,
        name="INV/2026/00001",
        move_type="out_invoice",
        state="posted",
        company_id=owner,
        currency_id=EURO,
        journal_id=SimpleNamespace(metanow_fiscal_payment_method="Cash", metanow_fiscal_device_code=False),
        commercial_partner_id=SimpleNamespace(
            name="Blerës SH.P.K.", vat="810000000", metanow_fiscal_identifier_type=False, is_company=True,
            street="Rruga 2", street2=False, city="Prizren", country_id=False),
        invoice_line_ids=[invoice_line(), invoice_line(display_type="line_note", name="Shënim")],
        amount_total=23.6,
        amount_untaxed=20.0,
        amount_tax=3.6,
        invoice_date_due=False,
        ref=False,
        partner_bank_id=False,
        payment_state="not_paid",
        reversal_move_ids=[],
    )
    values.update(overrides)
    return cls(env, **values)


def fiscalised(env, owner, **overrides):
    """An invoice efis issued as receipt 17, with its NUIKF."""
    values = dict(
        metanow_fiscal_state=outcome.REGISTERED, metanow_fiscal_number="17",
        metanow_fiscal_security_code="0123456789012345", metanow_fiscal_document_id="d-17",
        metanow_fiscal_xk_kind=kosovo.SALE,
    )
    values.update(overrides)
    return move(env, owner, **values)


def credit_note(env, owner, original, **overrides):
    values = dict(id=43, name="RINV/2026/00001", move_type="out_refund", reversed_entry_id=original,
                  ref="Reversal of: INV/2026/00001, wrong customer",
                  invoice_line_ids=[invoice_line()])
    values.update(overrides)
    return move(env, owner, **values)


def sent_body(record, opener):
    record._post()
    record._metanow_fiscal_send()
    return opener.requests[0]["body"]


class PostingTests(unittest.TestCase):
    def test_an_invoice_is_sent_as_a_sale_receipt_without_a_buyer(self):
        env = environment()
        opener = support.FakeOpener((202, support.kosovo_document_response()))
        body = sent_body(move(env, company(env, opener=opener)), opener)
        for absent in ("buyer", "corrects", "paymentDueDate", "electronic", "einvoice", "issuedAt"):
            self.assertNotIn(absent, body)
        self.assertEqual(body["extension"]["kind"], kosovo.SALE)
        self.assertEqual(body["extension"]["location"], "Prishtinë")
        self.assertEqual(body["extension"]["lines"], [{"category": "TT", "untaxedAmount": "20.00", "taxAmount": "3.60"}])
        self.assertEqual(len(body["lines"]), 1, "a note line is not a receipt line")
        self.assertEqual(body["lines"][0]["unit"], "CP")
        self.assertEqual(body["lines"][0]["taxRate"], "18")
        self.assertEqual(body["lines"][0]["unitPriceAfterTax"], "11.8000")
        self.assertEqual(body["payments"], [{"method": "Cash", "amount": "23.60", "currency": "EUR"}])
        self.assertEqual([body["businessUnitCode"], body["deviceCode"], body["softwareCode"]], ["1", "2", "4"])

    def test_the_kind_is_decided_when_posting_and_kept(self):
        env = environment()
        record = move(env, company(env))
        record._post()
        self.assertEqual(record.metanow_fiscal_state, outcome.TO_SEND)
        self.assertEqual(record.metanow_fiscal_xk_kind, kosovo.SALE)

    def test_an_unmapped_line_is_refused_before_posting_and_nothing_is_queued(self):
        env = environment()
        record = move(env, company(env), invoice_line_ids=[invoice_line(product_uom_id=SimpleNamespace(metanow_fiscal_xk_unit=False))])
        with self.assertRaises(fake_odoo.UserError) as raised:
            record._post()
        self.assertIn("ATK unit", str(raised.exception))
        self.assertEqual(record.writes, [])

    def test_a_line_with_two_taxes_is_refused(self):
        env = environment()
        record = move(env, company(env), invoice_line_ids=[invoice_line(tax_ids=[VAT_18, VAT_18])])
        with self.assertRaises(fake_odoo.UserError) as raised:
            record._post()
        self.assertIn("more than one tax", str(raised.exception))

    def test_an_invoice_in_another_currency_is_refused(self):
        env = environment()
        record = move(env, company(env), currency_id=SimpleNamespace(name="ALL", compare_amounts=EURO.compare_amounts))
        with self.assertRaises(fake_odoo.UserError) as raised:
            record._post()
        self.assertIn("EUR", str(raised.exception))

    def test_the_receipt_path_is_the_base_modules_own(self):
        # A Kosovo company invoices with the base module alone: nothing here comes from the
        # Point of Sale add-on, and the Albania builder is never reached.
        import inspect
        source = inspect.getsource(AccountMoveReceipt)
        self.assertNotIn("metanow_fiscalization_pos", source)
        self.assertEqual(AccountMoveReceipt.__module__.split(".")[0], "metanow_fiscalization")

    def test_a_receipt_efis_refused_before_numbering_returns_to_draft_without_its_kind(self):
        env = environment()
        opener = support.FakeOpener((422, {"code": "line_amounts_required", "retryable": False}))
        record = move(env, company(env, opener=opener))
        record._post()
        record._metanow_fiscal_send()
        self.assertEqual(record.metanow_fiscal_state, outcome.REFUSED)
        self.assertIn("button_draft", record.base_calls)
        self.assertFalse(record.metanow_fiscal_xk_kind)

    def test_efis_tracks_no_payment_on_a_receipt(self):
        env = environment()
        self.assertFalse(fiscalised(env, company(env))._metanow_fiscal_payments_apply())


class AnswerTests(unittest.TestCase):
    def sent(self, *answers):
        env = environment()
        opener = support.FakeOpener((202, support.kosovo_document_response()), *answers)
        record = move(env, company(env, opener=opener))
        record._post()
        record._metanow_fiscal_send()
        record.writes.clear()
        return record, opener

    def test_the_print_decision_is_stored_in_one_write(self):
        record, opener = self.sent((200, support.print_decision()))
        self.assertEqual(record.metanow_fiscal_number, "17")
        self.assertEqual(record.metanow_fiscal_state, outcome.SENT)
        record._metanow_fiscal_poll()
        self.assertEqual(opener.requests[-1]["url"],
                         "https://efis.example.invalid/v1/documents/2f1a8ec0-0000-4000-8000-000000000017/print-decision")
        self.assertEqual(len(record.writes), 1, record.writes)
        self.assertEqual(record.metanow_fiscal_state, outcome.REGISTERED)
        self.assertEqual(record.metanow_fiscal_security_code, "0123456789012345")
        self.assertEqual(record.metanow_fiscal_registration_code, "d9b0b4a1-0000-4000-8000-000000000001")
        self.assertEqual(record.metanow_fiscal_xk_qr, support.KOSOVO_QR)
        self.assertEqual(record.metanow_fiscal_xk_verdict, kosovo.FISCALISED)
        self.assertTrue(record.metanow_fiscal_xk_tax_groups)
        printed = record._metanow_fiscal_xk_printed()
        self.assertEqual(printed["number"], "17")
        self.assertEqual(printed["kind"], kosovo.SALE)
        self.assertEqual(printed["sef"], "SEFTEST-900000000-0")
        self.assertTrue(printed["qr_src"].startswith("/report/barcode/?"))

    def test_offline_is_printable_and_read_again(self):
        record, _ = self.sent((200, support.print_decision(verdict="offline", registrationCode=None)))
        record._metanow_fiscal_poll()
        # Still sent, so the poll job reads it again until efis says it is fiscalised.
        self.assertIn(record.metanow_fiscal_state, outcome.POLLED)
        self.assertEqual(record.metanow_fiscal_xk_verdict, kosovo.OFFLINE)
        self.assertEqual(record.metanow_fiscal_xk_qr, support.KOSOVO_QR, "an offline receipt prints its QR")

    def test_a_refused_receipt_is_rejected_and_prints_nothing(self):
        record, _ = self.sent((200, support.print_decision(verdict="refused", reason="ATK refused it.", qr=None,
                                                           taxGroups=None, totals=None)))
        record._metanow_fiscal_poll()
        self.assertEqual(record.metanow_fiscal_state, outcome.REJECTED)
        self.assertEqual(record.metanow_fiscal_error, "ATK refused it.")
        self.assertFalse(record.metanow_fiscal_xk_qr)

    def test_a_stored_nuikf_is_never_replaced(self):
        record, _ = self.sent((200, support.print_decision(securityCode="9999999999999999")))
        record._metanow_fiscal_poll()
        self.assertEqual(record.metanow_fiscal_security_code, "0123456789012345")
        self.assertEqual(record.metanow_fiscal_state, outcome.PARKED)


class CreditNoteTests(unittest.TestCase):
    def sent(self, record, opener):
        record._post()
        record._metanow_fiscal_send()
        return opener.requests[0]["body"]

    def test_a_whole_reversal_of_an_unpaid_invoice_is_a_cancellation(self):
        env = environment()
        opener = support.FakeOpener((202, support.kosovo_document_response(id="d-18", fiscalNumber="18")))
        owner = company(env, opener=opener)
        body = self.sent(credit_note(env, owner, fiscalised(env, owner)), opener)
        self.assertEqual(body["extension"]["kind"], kosovo.CANCEL)
        self.assertEqual(body["extension"]["originalFiscalNumber"], "17")
        self.assertEqual(body["extension"]["originalSecurityCode"], "0123456789012345")
        self.assertEqual(body["extension"]["cancellationReason"], "Reversal of: INV/2026/00001, wrong customer")
        self.assertEqual(body["extension"]["lines"][0]["originalLineIndex"], 0)
        self.assertEqual(body["lines"][0]["quantity"], "2", "a receipt takes back a positive quantity")
        self.assertEqual(body["total"], "23.60")
        self.assertNotIn("corrects", body)

    def test_an_invoice_reversed_by_this_credit_note_alone_is_still_cancelled(self):
        # Odoo reconciles the credit note with the invoice on posting: reversed, not paid.
        env = environment()
        opener = support.FakeOpener((202, support.kosovo_document_response(id="d-18")))
        owner = company(env, opener=opener)
        body = self.sent(credit_note(env, owner, fiscalised(env, owner, payment_state="reversed")), opener)
        self.assertEqual(body["extension"]["kind"], kosovo.CANCEL)

    def test_a_paid_invoice_is_taken_back_by_a_return(self):
        env = environment()
        opener = support.FakeOpener((202, support.kosovo_document_response(id="d-18")))
        owner = company(env, opener=opener)
        body = self.sent(credit_note(env, owner, fiscalised(env, owner, payment_state="paid")), opener)
        self.assertEqual(body["extension"]["kind"], kosovo.RETURN)
        self.assertNotIn("cancellationReason", body["extension"])

    def test_part_of_an_invoice_is_taken_back_by_a_return_naming_its_line(self):
        env = environment()
        opener = support.FakeOpener((202, support.kosovo_document_response(id="d-18")))
        owner = company(env, opener=opener)
        original = fiscalised(env, owner, invoice_line_ids=[
            invoice_line(), invoice_line(name="Tavolinë", product_id=TABLE, quantity=1.0, price_unit=59.0,
                                         price_subtotal=50.0, price_total=59.0)],
            amount_total=82.6, amount_untaxed=70.0, amount_tax=12.6)
        partial = credit_note(env, owner, original, invoice_line_ids=[
            invoice_line(name="Tavolinë", product_id=TABLE, quantity=1.0, price_unit=59.0,
                         price_subtotal=50.0, price_total=59.0)],
            amount_total=59.0, amount_untaxed=50.0, amount_tax=9.0)
        body = self.sent(partial, opener)
        self.assertEqual(body["extension"]["kind"], kosovo.RETURN)
        self.assertEqual(body["extension"]["lines"][0]["originalLineIndex"], 1)

    def test_a_line_the_original_did_not_sell_is_refused(self):
        env = environment()
        owner = company(env)
        record = credit_note(env, owner, fiscalised(env, owner),
                             invoice_line_ids=[invoice_line(product_id=TABLE, name="Tavolinë")])
        with self.assertRaises(fake_odoo.UserError) as raised:
            record._post()
        self.assertIn("takes back no line of the original invoice", str(raised.exception))

    def test_a_credit_note_of_an_invoice_efis_has_not_numbered_is_refused_before_posting(self):
        env = environment()
        owner = company(env)
        record = credit_note(env, owner, move(env, owner, metanow_fiscal_state=outcome.TO_SEND))
        with self.assertRaises(fake_odoo.UserError):
            record._post()
        self.assertNotIn("_post", record.base_calls)

    def test_no_albanian_correction_kind_is_asked_for(self):
        env = environment()
        opener = support.FakeOpener((202, support.kosovo_document_response(id="d-18")))
        owner = company(env, opener=opener)
        record = credit_note(env, owner, fiscalised(env, owner), metanow_fiscal_correction_kind=False)
        self.sent(record, opener)
        self.assertEqual(record.metanow_fiscal_state, outcome.SENT)


class RestoreTests(unittest.TestCase):
    def document(self):
        return support.kosovo_document_response(
            state="registered", registrationCode="d9b0b4a1-0000-4000-8000-000000000001",
            issuedAt="2026-12-05T10:00:00+01:00", clientReference="INV/2026/00001", total="23.60")

    def test_a_restored_receipt_gets_its_qr_back_from_the_print_decision(self):
        env = environment()
        opener = support.FakeOpener((200, support.print_decision()))
        owner = company(env, opener=opener)
        record = move(env, owner)
        self.assertIsNone(record._metanow_fiscal_restore_one(owner._metanow_fiscal_client(), self.document()))
        self.assertTrue(opener.requests[0]["url"].endswith("/print-decision"), "no e-invoice is read for a receipt")
        self.assertEqual(len(opener.requests), 1)
        self.assertEqual(record.metanow_fiscal_xk_qr, support.KOSOVO_QR)
        self.assertEqual(record.metanow_fiscal_security_code, "0123456789012345")
        self.assertEqual(record.metanow_fiscal_xk_kind, kosovo.SALE)
        self.assertEqual(record.metanow_fiscal_state, outcome.REGISTERED)
        self.assertTrue(record.metanow_fiscal_restored)

    def test_no_answer_leaves_the_invoice_for_the_next_run(self):
        env = environment()
        owner = company(env, opener=support.FakeOpener(OSError("refused")))
        record = move(env, owner)
        from metanow_fiscalization.efis import restore
        self.assertEqual(record._metanow_fiscal_restore_one(owner._metanow_fiscal_client(), self.document()),
                         restore.DECISION_UNREAD)
        self.assertEqual(record.writes, [])

    def test_a_receipt_is_matched_without_a_buyer_and_a_credit_note_positive(self):
        env = environment()
        owner = company(env)
        values = credit_note(env, owner, fiscalised(env, owner))._metanow_fiscal_restore_values()
        self.assertIsNone(values["buyer_identifier"])
        self.assertFalse(values["credit_note"])
        self.assertEqual(values["national_currency"], "EUR")


if __name__ == "__main__":
    unittest.main()
