"""The testers' walkthrough of 14 Dec 2026 (items 15, 16, 17 and 20 to 23; item 19 is on its own
branch). Mocked ORM and HTTP."""

import io
import unittest
from types import SimpleNamespace

import fake_odoo
import support
from metanow_fiscalization.efis import outcome
from metanow_fiscalization.efis.registry import Registry
from metanow_fiscalization.models import ir_actions_report
from metanow_fiscalization.models.account_move import AccountMove
from metanow_fiscalization.models.res_users import ResUsers
from test_account_move import company, environment, move
from test_printing import Report, numbered, pdf_company, report
from test_inbound import _PdfAnswer

PAIRED = {"credential": "c-9", "tenantId": "shembull", "channel": "odoo"}
SETTINGS_VIEW = support.MODULE_DIR / "views" / "res_config_settings_views.xml"
MOVE_VIEW = support.MODULE_DIR / "views" / "account_move_views.xml"
INVOICE_REPORT = support.MODULE_DIR / "report" / "report_invoice.xml"


def pairing(*after, tenant="shembull"):
    """efis's answers to a pairing: the exchange, the profile, the registry, the health read."""
    return support.FakeOpener(
        (200, dict(PAIRED, tenantId=tenant)), (200, support.PROFILE_DOCUMENT),
        *(after or ((200, support.REGISTRY_DOCUMENT),)),
        (200, {"tenantId": tenant, "einvoicing": "on"}))


class PairingGuideTests(unittest.TestCase):
    """Item 15: the steps to get a pairing code, in efis's own words, beside the code field."""

    def test_the_guide_names_efis_pairing_page_and_the_modules_own_labels(self):
        view = SETTINGS_VIEW.read_text(encoding="utf-8")
        self.assertIn('invisible="metanow_fiscal_tenant"', view)
        for words in ("faqen <em>Lidhja</em> të biznesit", "kanalin <code>odoo</code>",
                      '"Kodi i çiftimit / Pairing code"', '"Çifto me efis / Pair with efis"',
                      '"Kontrollo konfigurimin / Check the configuration"'):
            self.assertIn(words, view)


class PairingTurnsFiscalisationOnTests(unittest.TestCase):
    """Item 16: invoices were not sent because the Fiscalisation switch stayed off."""

    def test_a_successful_pairing_turns_fiscalisation_on(self):
        env = environment()
        record = company(env, opener=pairing(), metanow_fiscal_enabled=False,
                         metanow_fiscal_credential=False, metanow_fiscal_tenant=False)
        record._metanow_fiscal_pair("123-456")
        self.assertTrue(record.metanow_fiscal_enabled)

    def test_a_refused_pairing_leaves_it_off(self):
        env = environment()
        opener = support.FakeOpener((422, {"code": "pairing_code_invalid", "retryable": False, "authorityCode": None}))
        record = company(env, opener=opener, metanow_fiscal_enabled=False)
        with self.assertRaises(fake_odoo.UserError):
            record._metanow_fiscal_pair("000")
        self.assertFalse(record.metanow_fiscal_enabled)


class SoftwareCodeShownAsTextTests(unittest.TestCase):
    """Item 17: the OwlError "reading '1'" was Odoo's read-only selection looking up a software
    code its options, read at page load before pairing, did not have."""

    def test_no_code_pick_list_is_read_only(self):
        view = SETTINGS_VIEW.read_text(encoding="utf-8")
        for name in ("business_unit", "operator", "software", "device"):
            self.assertNotRegex(view, rf'<field name="metanow_fiscal_{name}_code_pick"[^>]*readonly')
        self.assertIn('<field name="metanow_fiscal_software_code_confirmed" readonly="1"/>', view)


class RejectionReasonTests(unittest.TestCase):
    """Item 20: the authority's reason is kept on the invoice and shown at the top of the form."""

    def test_a_rejected_read_keeps_the_latest_authority_message(self):
        document = dict(support.document_response(), state="rejected", attempts=[
            {"number": 1, "at": "2026-12-14T09:00:00Z", "authorityMessage": "Timeout", "authorityCode": "999"},
            {"number": 2, "at": "2026-12-14T09:05:00Z", "authorityMessage": "NUIS i blerësit nuk ekziston",
             "authorityCode": "50"}])
        values = outcome.document_values({}, document)
        self.assertEqual(values[outcome.STATE], outcome.REJECTED)
        self.assertEqual(values[outcome.ERROR], "NUIS i blerësit nuk ekziston\nKodi / Code: 50")

    def test_without_attempts_efis_held_reason_is_kept(self):
        document = dict(support.document_response(), state="rejected", heldReason="buyer unknown")
        self.assertEqual(outcome.document_values({}, document)[outcome.ERROR], "buyer unknown")

    def test_any_other_state_clears_it(self):
        document = dict(support.document_response(), state="accepted", heldReason="old")
        self.assertIs(outcome.document_values({}, document)[outcome.ERROR], False)

    def test_the_form_shows_it_in_a_banner(self):
        view = MOVE_VIEW.read_text(encoding="utf-8")
        self.assertIn('invisible="metanow_fiscal_state != \'rejected\'"', view)
        self.assertIn('invisible="metanow_fiscal_state != \'parked\'"', view)


class PortalTests(unittest.TestCase):
    """Item 21 (P1): a refused or pending invoice shows no fiscal value and cannot be paid online."""

    def invoice(self, state, **overrides):
        env = environment()
        values = dict(metanow_fiscal_state=state, metanow_fiscal_security_code=support.SECURITY_CODE, state="posted")
        values.update(overrides)
        return move(env, company(env), **values)

    def test_what_a_print_may_show_by_state(self):
        expected = {
            outcome.REGISTERED: "fiscal", outcome.SUPERSEDED: "fiscal",
            outcome.REJECTED: "invalid", outcome.REFUSED: "invalid",
            outcome.TO_SEND: "pending", outcome.SENT: "pending", outcome.DEFERRED: "pending", outcome.PARKED: "pending",
        }
        for state, printed in expected.items():
            with self.subTest(state=state):
                self.assertEqual(self.invoice(state)._metanow_fiscal_printed_state(), printed)
        self.assertIsNone(self.invoice(False)._metanow_fiscal_printed_state(), "posted before fiscalisation")

    def test_only_a_registered_invoice_may_be_paid_online(self):
        class Payable(AccountMove):
            # account_payment's answer, as if Odoo would let it be paid.
            def _has_to_be_paid(self):
                return AccountMove._has_to_be_paid(self)

        class Base:
            def _has_to_be_paid(self):
                return True

            def _get_online_payment_error(self):
                return ""

        class Move(AccountMove, Base):
            pass

        env = environment()
        for state, payable in ((outcome.REGISTERED, True), (outcome.REJECTED, False), (outcome.REFUSED, False),
                               (outcome.SENT, False), (outcome.DEFERRED, False), (outcome.TO_SEND, False),
                               (outcome.PARKED, False), (False, True)):
            with self.subTest(state=state):
                record = Move(env, id=42, name="INV/1", move_type="out_invoice", company_id=company(env),
                              metanow_fiscal_state=state)
                self.assertEqual(record._has_to_be_paid(), payable)
                self.assertEqual(bool(record._get_online_payment_error()), not payable)

    def test_the_layout_prints_fiscal_values_only_for_a_registered_invoice(self):
        report_xml = INVOICE_REPORT.read_text(encoding="utf-8")
        self.assertIn('t-if="metanow_fiscal_printed == \'fiscal\' and o.metanow_fiscal_security_code"', report_xml)
        self.assertIn("Waiting for registration", report_xml)
        self.assertIn("This is not a valid fiscal invoice.", report_xml)


class PendingPrintTests(unittest.TestCase):
    """Item 22 (P1): efis's PDF of an invoice still waiting carries the mark; a later rejection
    is said to the invoice's responsible person."""

    def stamped(self, state):
        env = environment()
        owner, _ = pdf_company(env, [_PdfAnswer(b"%PDF-1.7 efis")])
        record = numbered(env, owner, metanow_fiscal_state=state)
        printer = report(env, {42: record})
        marked = []
        printer._metanow_fiscal_pending_stamp = lambda stream, move: marked.append(move.id) or io.BytesIO(b"%PDF marked")
        streams = printer._render_qweb_pdf_prepare_streams("account.report_invoice", None, [42])
        return marked, streams[42]["stream"].getvalue()

    def test_a_sent_or_deferred_invoice_prints_with_the_waiting_mark(self):
        for state in (outcome.SENT, outcome.DEFERRED):
            with self.subTest(state=state):
                self.assertEqual(self.stamped(state), ([42], b"%PDF marked"))

    def test_a_registered_invoice_prints_efis_pdf_untouched(self):
        self.assertEqual(self.stamped(outcome.REGISTERED), ([], b"%PDF-1.7 efis"))

    def test_the_mark_says_it_waits_for_registration(self):
        self.assertIn("WAITING FOR REGISTRATION", ir_actions_report.WAITING_MARK)
        self.assertIn("NË PRITJE TË REGJISTRIMIT", ir_actions_report.WAITING_MARK)

    def test_a_mark_that_cannot_be_drawn_stops_the_print(self):
        env = environment()
        printer = Report(env)
        original = ir_actions_report.stamp_pdf
        ir_actions_report.stamp_pdf = lambda stream, text: (_ for _ in ()).throw(ValueError("broken"))
        try:
            with self.assertRaises(fake_odoo.UserError):
                printer._metanow_fiscal_pending_stamp(io.BytesIO(b"%PDF"), SimpleNamespace(name="INV/1"))
        finally:
            ir_actions_report.stamp_pdf = original

    def test_a_later_rejection_notes_it_and_gives_the_responsible_a_to_do(self):
        env = environment()
        responsible = SimpleNamespace(id=9)
        record = move(env, company(env), metanow_fiscal_state=outcome.SENT, metanow_fiscal_document_id=support.document_response()["id"],
                      metanow_fiscal_security_code=support.SECURITY_CODE, invoice_user_id=responsible)
        answer = SimpleNamespace(status=200, headers={}, body=dict(
            support.document_response(), state="rejected",
            attempts=[{"number": 1, "at": "2026-12-14T09:00:00Z", "authorityMessage": "Gabim", "authorityCode": "50"}]))
        record._metanow_fiscal_apply(outcome.poll_values, answer)
        self.assertEqual(record.metanow_fiscal_state, outcome.REJECTED)
        self.assertEqual(len(record.messages), 1)
        self.assertIn("Gabim", record.messages[0])
        self.assertEqual([(one["user_id"], one["summary"]) for one in record.activities],
                         [(9, "efis: fatura u refuzua / invoice rejected")])
        # Read again, still rejected: said once.
        record._metanow_fiscal_apply(outcome.poll_values, answer)
        self.assertEqual(len(record.messages), 1)


class RepairCodesTests(unittest.TestCase):
    """Item 23: codes of an earlier pairing are cleared, and an old code never blocks saving another."""

    def test_saving_one_code_does_not_check_an_old_one_nobody_touched(self):
        env = environment()
        record = company(env, metanow_fiscal_registry=support.registry().to_json(),
                         metanow_fiscal_software_code="dm303dm303")
        record.write({"metanow_fiscal_operator_code": "oo456oo456"})
        self.assertEqual(record.metanow_fiscal_operator_code, "oo456oo456")
        with self.assertRaises(fake_odoo.ValidationError):
            record.write({"metanow_fiscal_business_unit_code": "typo"})

    def test_a_disconnect_clears_the_codes_the_registry_journals_and_people(self):
        env = environment()
        journal = fake_odoo.Model(env, metanow_fiscal_device_code="dd123dd123")
        person = ResUsers(env, id=7, metanow_fiscal_operator_code="oo456oo456")
        env.search_results = [journal, person]
        record = company(env, opener=support.FakeOpener((200, {"id": "s-1"})),
                         metanow_fiscal_registry=support.registry().to_json(), metanow_fiscal_device_code="dd123dd123")
        record._metanow_fiscal_disconnect()
        for name in ("metanow_fiscal_business_unit_code", "metanow_fiscal_operator_code",
                     "metanow_fiscal_software_code", "metanow_fiscal_device_code", "metanow_fiscal_registry"):
            self.assertFalse(record[name], name)
        self.assertFalse(journal.metanow_fiscal_device_code)
        self.assertFalse(person.metanow_fiscal_operator_code)

    def test_pairing_with_another_business_starts_from_its_codes(self):
        env = environment()
        record = company(env, opener=pairing(tenant="tjeter"), metanow_fiscal_registry=support.registry().to_json(),
                         metanow_fiscal_business_unit_code="bb123bb123")
        record._metanow_fiscal_pair("123-456")
        self.assertEqual(record.metanow_fiscal_tenant, "tjeter")
        self.assertFalse(record.metanow_fiscal_business_unit_code)
        self.assertFalse(record.metanow_fiscal_operator_code)
        self.assertEqual(record.metanow_fiscal_software_code, "ss123ss123", "the one software code, from efis")

    def test_pairing_again_clears_only_the_codes_efis_does_not_confirm(self):
        env = environment()
        registry = dict(support.REGISTRY_DOCUMENT, operators=["oo456oo456"])
        record = company(env, opener=pairing((200, registry)), metanow_fiscal_software_code="dm303dm303")
        record._metanow_fiscal_pair("123-456")
        self.assertEqual(record.metanow_fiscal_business_unit_code, "bb123bb123", "still confirmed: kept")
        self.assertFalse(record.metanow_fiscal_operator_code, "oo123oo123 is no longer confirmed")
        self.assertEqual(record.metanow_fiscal_software_code, "ss123ss123")
        self.assertEqual(record._metanow_fiscal_registry().codes, Registry(registry).codes)


if __name__ == "__main__":
    unittest.main()
