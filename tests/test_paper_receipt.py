"""A paper receipt from the special block (DEV-2586), against a mocked ORM and a mocked HTTP client.

What is pinned here: an ordinary receipt still states no time and no block; a paper receipt adds
exactly extension.specialBlock {incidentId, serial} and issuedAt, the time on the paper, and
nothing else differs; a refusal is said to the person in plain words and spends no number; and
what was queued under an idempotency key is what is sent under it, however often.
"""

import datetime
import re
import unittest
import urllib.error

import fake_odoo
import support
from metanow_fiscalization.efis import kosovo, outcome
from odoo.addons.metanow_fiscalization_pos import paper
from odoo.addons.metanow_fiscalization_pos.wizard.special_block import SpecialBlock, SpecialBlockIncident
from test_pos_order import company, environment, order, till_order

INCIDENT = "5b0c9d2e-0000-4000-8000-0000000000a1"
EARLIER = "5b0c9d2e-0000-4000-8000-0000000000a0"
OTHER_TILL = "5b0c9d2e-0000-4000-8000-0000000000b0"
PAPER_TIME = datetime.datetime(2026, 11, 30, 8, 15, 0)
ISSUED_AT = "2026-11-30T08:15:00+00:00"
KEY = "odoo-xk-7d4c2b9e-5b8f-4f7e-9a51-3c2d1e0f9a88"


def incident(**overrides):
    """One DeviceIncidentResponse, as efis publishes it (spec/openapi/v1.json)."""
    body = {
        "id": INCIDENT,
        "businessUnitCode": "1",
        "deviceCode": "2",
        "stoppedAt": "2026-11-30T08:00:00+00:00",
        "cause": "Pajisja nuk ndizet",
        "openedAt": "2026-11-30T08:05:00+00:00",
        "restoredAt": None,
        "repairBy": "2026-12-02T08:00:00+00:00",
        "registerBy": "2026-12-07T08:00:00+00:00",
        "repairSource": "test",
        "registerSource": "test",
        "receipts": [],
    }
    body.update(overrides)
    return body


def incidents(*items):
    return {"items": list(items)}


def refusal(code, detail=None):
    return {"code": code, "detail": detail, "retryable": False, "authorityCode": None}


def paper_order(*answers, **overrides):
    overrides.setdefault("state", "paid")
    overrides.setdefault(paper.PAPER, True)
    return till_order(*answers, **overrides)


def register(record, serial="A-0007", incident_id=INCIDENT, issued_at=ISSUED_AT, taken=()):
    return record._metanow_fiscal_xk_register_paper(
        incident_id, serial, issued_at, taken=taken, sleep=lambda seconds: None)


def without_block(body):
    plain = dict(body)
    plain.pop("issuedAt", None)
    extension = dict(plain["extension"])
    extension.pop("specialBlock", None)
    plain["extension"] = extension
    return plain


class OrdinaryReceiptTests(unittest.TestCase):
    """An ordinary receipt is exactly what it was before the special block was built."""

    def test_an_ordinary_till_receipt_still_states_no_time_and_no_block(self):
        record, opener = till_order((202, support.kosovo_document_response()), (200, support.print_decision()))
        record._metanow_fiscal_xk_fiscalise()
        body = opener.requests[0]["body"]
        self.assertNotIn("issuedAt", body, "Kosovo refuses an ordinary receipt that states its own time")
        self.assertNotIn("specialBlock", body["extension"])

    def test_the_ordinary_body_is_the_receipt_builders_own_unchanged(self):
        env = environment()
        record = order(env, company(env))
        self.assertEqual(
            record._metanow_fiscal_xk_payload(),
            kosovo.build(record._metanow_fiscal_xk_receipt(), record._metanow_fiscal_xk_config(),
                         record._metanow_fiscal_xk_profile()))

    def test_a_block_is_refused_on_an_order_that_is_not_a_paper_receipt(self):
        env = environment()
        record = order(env, company(env))
        with self.assertRaises(fake_odoo.UserError) as caught:
            record._metanow_fiscal_xk_payload({"incident_id": INCIDENT, "serial": "A-1", "issued_at": ISSUED_AT})
        self.assertIn("special block", str(caught.exception))

    def test_a_paper_order_is_never_sent_as_a_sale_the_till_just_made(self):
        record, opener = paper_order((202, support.kosovo_document_response()))
        record._process_order({"uuid": record.uuid}, False)
        record._metanow_fiscal_xk_fiscalise()
        self.assertEqual(opener.requests, [])
        self.assertEqual(record.writes, [])

    def test_an_order_that_is_not_a_paper_receipt_cannot_be_registered_as_one(self):
        record, opener = till_order(state="paid")
        with self.assertRaises(fake_odoo.UserError):
            register(record)
        self.assertEqual(opener.requests, [])


class PaperReceiptTests(unittest.TestCase):
    def test_the_paper_receipt_adds_its_block_and_the_paper_time_and_nothing_else(self):
        record, opener = paper_order((202, support.kosovo_document_response()), (200, support.print_decision()))
        registered, message = register(record)
        submitted, asked = opener.requests
        body = submitted["body"]
        self.assertEqual((submitted["method"], submitted["url"].endswith("/v1/documents")), ("POST", True))
        self.assertEqual(body["issuedAt"], ISSUED_AT)
        self.assertEqual(body["extension"]["specialBlock"], {"incidentId": INCIDENT, "serial": "A-0007"})
        env = environment()
        ordinary = order(env, company(env))._metanow_fiscal_xk_payload()
        self.assertEqual(without_block(body), ordinary, "only the block and the paper's time differ")
        self.assertTrue(asked["url"].endswith("/print-decision"))
        self.assertTrue(registered)
        self.assertIn("17", message)
        self.assertEqual(record[kosovo.VERDICT], kosovo.FISCALISED)

    def test_the_block_is_queued_in_the_one_write_that_queues_the_receipt(self):
        record, _ = paper_order((202, support.kosovo_document_response()), (200, support.print_decision()))
        register(record)
        queued, submitted, decided = record.writes
        self.assertEqual(queued[kosovo.STATE], outcome.TO_SEND)
        self.assertEqual(
            (queued[paper.INCIDENT], queued[paper.SERIAL], queued[paper.ISSUED_AT]),
            (INCIDENT, "A-0007", ISSUED_AT))
        self.assertNotIn(paper.SERIAL, submitted)
        self.assertNotIn(paper.SERIAL, decided)
        self.assertEqual(len(record.writes), 3, "one write to queue, then one per answer from efis")

    def test_the_serial_is_sent_as_printed_without_surrounding_space(self):
        record, opener = paper_order((202, support.kosovo_document_response()), (200, support.print_decision()))
        register(record, serial="  A-0007 ")
        self.assertEqual(opener.requests[0]["body"]["extension"]["specialBlock"]["serial"], "A-0007")

    def test_a_serial_efis_refuses_as_taken_is_said_in_plain_words_and_spends_no_number(self):
        record, opener = paper_order(
            (422, refusal("special_block_serial_taken", "Point of sale 1/2 already registered the paper receipt A-0007.")))
        registered, message = register(record)
        self.assertFalse(registered)
        self.assertEqual(len(opener.requests), 1, "a refused receipt asks for no print decision")
        self.assertEqual(record[kosovo.STATE], outcome.REFUSED)
        self.assertFalse(record[kosovo.DOCUMENT_ID])
        self.assertIn(paper.REFUSALS["special_block_serial_taken"], message)
        self.assertIn("spent no number", message)
        self.assertIn("already registered the paper receipt A-0007", message, "efis's own words are kept")

    def test_after_a_refusal_the_corrected_serial_is_sent_under_a_new_key(self):
        record, opener = paper_order(
            (422, refusal("special_block_serial_taken")),
            (202, support.kosovo_document_response()),
            (200, support.print_decision()))
        register(record, serial="A-0007")
        registered, _ = register(record, serial="A-0008")
        first, second = opener.requests[0], opener.requests[1]
        self.assertTrue(registered)
        self.assertEqual(first["headers"]["idempotency-key"], f"{KEY}-1")
        self.assertEqual(second["headers"]["idempotency-key"], f"{KEY}-2")
        self.assertEqual(second["body"]["extension"]["specialBlock"]["serial"], "A-0008")
        self.assertEqual(record[paper.SERIAL], "A-0008")

    def test_a_serial_efis_already_lists_is_refused_before_anything_is_sent(self):
        record, opener = paper_order()
        with self.assertRaises(fake_odoo.UserError) as caught:
            register(record, serial="A-0007", taken=["A-0006", "A-0007"])
        self.assertIn(paper.REFUSALS["special_block_serial_taken"], str(caught.exception))
        self.assertEqual(opener.requests, [])
        self.assertEqual(record.writes, [])

    def test_every_refusal_reaches_the_person_and_none_is_swallowed(self):
        for code in paper.REFUSALS:
            with self.subTest(code=code):
                record, _ = paper_order((422, refusal(code, "efis's detail")))
                registered, message = register(record)
                self.assertFalse(registered)
                self.assertIn(paper.REFUSALS[code], message)
                self.assertIn("efis's detail", message)

    def test_a_refusal_efis_names_in_words_this_module_does_not_know_still_reaches_the_person(self):
        record, _ = paper_order((422, refusal("something_new", "A reason efis gives.")))
        registered, message = register(record)
        self.assertFalse(registered)
        self.assertIn(paper.REFUSED_NO_NUMBER, message)
        self.assertIn("something_new: A reason efis gives.", message)

    def test_a_paper_receipt_missing_its_serial_or_time_is_refused_before_anything_is_sent(self):
        for serial, issued_at in (("   ", ISSUED_AT), ("A-1", None)):
            with self.subTest(serial=serial, issued_at=issued_at):
                record, opener = paper_order()
                with self.assertRaises(fake_odoo.UserError):
                    register(record, serial=serial, issued_at=issued_at)
                self.assertEqual(opener.requests, [])
                self.assertEqual(record.writes, [])

    def test_an_unpaid_paper_order_is_not_sent(self):
        record, opener = paper_order(state="draft")
        with self.assertRaises(fake_odoo.UserError) as caught:
            register(record)
        self.assertIn("payments", str(caught.exception))
        self.assertEqual(opener.requests, [])

    def test_a_paper_receipt_already_numbered_is_never_registered_again(self):
        record, opener = paper_order(**{kosovo.DOCUMENT_ID: "2f1a8ec0-0000-4000-8000-000000000017"})
        with self.assertRaises(fake_odoo.UserError):
            register(record)
        self.assertEqual(opener.requests, [])

    def test_no_answer_keeps_it_queued_and_the_queue_sends_the_same_key_and_body(self):
        record, opener = paper_order(
            urllib.error.URLError("down"),
            (202, support.kosovo_document_response()))
        registered, message = register(record)
        self.assertFalse(registered)
        self.assertIn("sent by itself", message)
        self.assertEqual(record[kosovo.STATE], outcome.TO_SEND)
        record._metanow_fiscal_xk_send()
        first, second = opener.requests
        self.assertEqual(first["headers"]["idempotency-key"], second["headers"]["idempotency-key"])
        self.assertEqual(first["body"], second["body"])
        self.assertEqual(second["body"]["issuedAt"], ISSUED_AT)

    def test_what_was_queued_under_a_key_is_never_changed(self):
        record, _ = paper_order(urllib.error.URLError("down"))
        register(record)
        for name, value in ((paper.SERIAL, "A-9"), (paper.INCIDENT, EARLIER),
                            (paper.ISSUED_AT, "2026-11-30T09:00:00+00:00"), (paper.PAPER, False)):
            with self.subTest(name=name), self.assertRaises(fake_odoo.UserError):
                record.write({name: value})
        self.assertEqual(record[paper.SERIAL], "A-0007")

    def test_the_authority_refusing_a_numbered_paper_receipt_is_said_too(self):
        record, _ = paper_order(
            (202, support.kosovo_document_response()),
            (200, support.print_decision(verdict="refused", qr=None, registrationCode=None, reason="ATK said no.")))
        registered, message = register(record)
        self.assertTrue(registered, "efis numbered it, so it is not registered a second time")
        self.assertIn("authority refused it", message)
        self.assertIn("ATK said no.", message)


class IncidentTests(unittest.TestCase):
    def test_the_tills_incidents_are_read_from_efis_open_one_first_and_no_other_tills(self):
        record, opener = paper_order((200, incidents(
            incident(id=EARLIER, restoredAt="2026-11-20T12:00:00+00:00",
                     receipts=[{"serial": "A-0001", "documentId": INCIDENT, "recordedAt": "2026-11-21T08:00:00+00:00"}]),
            incident(id=OTHER_TILL, deviceCode="9"),
            incident(),
        )))
        found = record._metanow_fiscal_xk_incidents()
        request = opener.requests[0]
        self.assertEqual((request["method"], request["url"]), ("GET", "https://efis.example.invalid/v1/device-incidents"))
        self.assertEqual(request["headers"]["x-credential"], "c-1")
        self.assertEqual(request["headers"]["x-tenant-id"], "shembull")
        self.assertEqual([one["id"] for one in found], [INCIDENT, EARLIER])
        self.assertEqual(found[1]["serials"], ["A-0001"])

    def test_a_till_with_no_incident_is_told_to_record_the_stop_first(self):
        record, _ = paper_order((200, incidents(incident(deviceCode="9"))))
        with self.assertRaises(fake_odoo.UserError) as caught:
            record._metanow_fiscal_xk_incidents()
        self.assertIn("Record the device's stop in efis first", str(caught.exception))

    def test_a_list_efis_refuses_is_said_in_plain_words(self):
        record, _ = paper_order((409, refusal("device_incident_not_applicable", "No special block here.")))
        with self.assertRaises(fake_odoo.UserError) as caught:
            record._metanow_fiscal_xk_incidents()
        self.assertIn("efis did not list the device incidents", str(caught.exception))
        self.assertIn("device_incident_not_applicable: No special block here.", str(caught.exception))

    def test_no_answer_from_efis_is_said_in_plain_words(self):
        record, _ = paper_order(urllib.error.URLError("down"))
        with self.assertRaises(fake_odoo.UserError) as caught:
            record._metanow_fiscal_xk_incidents()
        self.assertIn("efis did not answer", str(caught.exception))


class _WizardModel:
    """env['metanow.fiscal.xk.special.block']: create() as the ORM does, one2many commands included."""

    def __init__(self, env):
        self.env = env
        self.created = []

    def create(self, values):
        values = dict(values)
        commands = values.pop("incident_ids", [])
        wizard = SpecialBlock(self.env, id=len(self.created) + 1, **values)
        wizard.incident_ids = fake_odoo.Records(
            SpecialBlockIncident(self.env, id=number, wizard_id=wizard, **command[2])
            for number, command in enumerate(commands, start=1))
        wizard.order_id = self.env.models["pos.order"]
        self.created.append(wizard)
        return wizard


class WizardTests(unittest.TestCase):
    def opened(self, *answers, **overrides):
        record, opener = paper_order(*answers, **overrides)
        model = _WizardModel(record.env)
        record.env.models["metanow.fiscal.xk.special.block"] = model
        action = record.action_metanow_fiscal_xk_special_block()
        return record, opener, model.created[0], action

    def test_the_form_opens_on_the_tills_incidents_with_the_open_one_chosen(self):
        _, _, wizard, action = self.opened((200, incidents(
            incident(id=EARLIER, restoredAt="2026-11-20T12:00:00+00:00",
                     receipts=[{"serial": "A-0001", "documentId": INCIDENT, "recordedAt": "2026-11-21T08:00:00+00:00"}]),
            incident())))
        self.assertEqual(action["res_model"], "metanow.fiscal.xk.special.block")
        self.assertEqual(action["target"], "new")
        self.assertEqual([option.incident for option in wizard.incident_ids], [INCIDENT, EARLIER])
        self.assertEqual(wizard.incident_id.incident, INCIDENT)
        self.assertEqual(wizard.taken_serials, "A-0001")
        self.assertIn("still open", wizard.incident_ids[0].name)

    def test_registering_sends_the_chosen_incident_the_serial_and_the_paper_time(self):
        record, opener, wizard, _ = self.opened(
            (200, incidents(incident())),
            (202, support.kosovo_document_response()),
            (200, support.print_decision()))
        wizard.serial = "A-0007"
        wizard.paper_time = PAPER_TIME
        action = wizard.action_metanow_fiscal_xk_register()
        self.assertEqual(record[kosovo.VERDICT], kosovo.FISCALISED)
        body = opener.requests[1]["body"]
        self.assertEqual(body["issuedAt"], ISSUED_AT)
        self.assertEqual(body["extension"]["specialBlock"], {"incidentId": INCIDENT, "serial": "A-0007"})
        self.assertEqual(action["tag"], "display_notification")
        self.assertEqual(action["params"]["next"], {"type": "ir.actions.act_window_close"})

    def test_a_refusal_keeps_the_form_open_with_efiss_answer_in_plain_words(self):
        _, _, wizard, _ = self.opened(
            (200, incidents(incident())),
            (422, refusal("special_block_serial_taken", "Point of sale 1/2 already registered the paper receipt A-0007.")))
        wizard.serial = "A-0007"
        wizard.paper_time = PAPER_TIME
        action = wizard.action_metanow_fiscal_xk_register()
        self.assertEqual((action["res_model"], action["res_id"], action["target"]),
                         ("metanow.fiscal.xk.special.block", wizard.id, "new"))
        self.assertIn(paper.REFUSALS["special_block_serial_taken"], wizard.message)
        wizard._compute_can_register()
        self.assertTrue(wizard.can_register, "a refused receipt spent no number and may be corrected")

    def test_a_serial_efis_lists_is_refused_by_the_form_before_anything_is_sent(self):
        _, opener, wizard, _ = self.opened((200, incidents(incident(
            receipts=[{"serial": "A-0007", "documentId": EARLIER, "recordedAt": "2026-11-30T09:00:00+00:00"}]))))
        wizard.serial = "A-0007"
        wizard.paper_time = PAPER_TIME
        with self.assertRaises(fake_odoo.UserError):
            wizard.action_metanow_fiscal_xk_register()
        self.assertEqual(len(opener.requests), 1, "only the list of incidents was read")

    def test_the_form_does_not_open_for_an_order_that_is_not_a_paper_receipt(self):
        record, opener = till_order(state="paid")
        with self.assertRaises(fake_odoo.UserError):
            record.action_metanow_fiscal_xk_special_block()
        self.assertEqual(opener.requests, [])


class HelperTests(unittest.TestCase):
    def test_the_paper_time_has_an_explicit_offset_and_no_fraction(self):
        self.assertEqual(paper.issued_at(datetime.datetime(2026, 11, 30, 8, 15, 0, 123456)), ISSUED_AT)
        self.assertEqual(paper.issued_at("2026-11-30 08:15:00"), ISSUED_AT)
        local = datetime.datetime(2026, 11, 30, 9, 15, tzinfo=datetime.timezone(datetime.timedelta(hours=1)))
        self.assertEqual(paper.issued_at(local), ISSUED_AT, "the same instant, stated in UTC")
        self.assertIsNone(paper.issued_at(False))
        self.assertRegex(paper.issued_at(PAPER_TIME), r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d$")

    def test_attaching_the_block_leaves_the_body_it_was_given_alone(self):
        body = {"extension": {"kind": "sale"}, "total": "1.00"}
        attached = paper.attach(body, {"incident_id": INCIDENT, "serial": "A-1", "issued_at": ISSUED_AT})
        self.assertEqual(body, {"extension": {"kind": "sale"}, "total": "1.00"})
        self.assertEqual(attached["extension"], {"kind": "sale", "specialBlock": {"incidentId": INCIDENT, "serial": "A-1"}})

    def test_an_empty_refusal_still_says_no_number_was_spent(self):
        self.assertEqual(paper.explain(False), paper.REFUSED_NO_NUMBER)


class ContractTests(unittest.TestCase):
    """Every route and property name this file uses is one efis publishes."""

    def test_the_route_is_in_the_openapi_document_with_its_method(self):
        paths = support.kosovo_openapi()["paths"]
        for method, path in paper.ROUTES:
            self.assertIn(path, paths, path)
            self.assertIn(method.lower(), paths[path], f"{method} {path}")

    def test_every_property_sent_or_read_is_published(self):
        document = support.kosovo_openapi()
        schemas = document["components"]["schemas"]
        self.assertIn("issuedAt", schemas["SubmitDocumentRequest"]["properties"])
        self.assertIn("specialBlock", schemas["DocumentExtensionInput"]["properties"])
        self.assertEqual(set(schemas["SpecialBlockInput"]["properties"]), {"incidentId", "serial"})
        self.assertIn("items", schemas["DeviceIncidentListResponse"]["properties"])
        read = {"id", "businessUnitCode", "deviceCode", "stoppedAt", "restoredAt", "registerBy", "cause", "receipts"}
        self.assertLessEqual(read, set(schemas["DeviceIncidentResponse"]["properties"]))
        self.assertIn("serial", schemas["RegisteredPaperReceipt"]["properties"])
        source = (support.KOSOVO_MODULE_DIR / "paper.py").read_text(encoding="utf-8")
        for name in read | {"incidentId", "serial", "issuedAt", "specialBlock", "items"}:
            self.assertIn(f'"{name}"', source, name)

    def test_every_refusal_named_in_plain_words_is_one_efis_gives(self):
        source = support.KOSOVO_REFUSALS_SOURCE.read_text(encoding="utf-8")
        published = set(re.findall(r'public const string \w+ = "([a-z_]+)";', source))
        self.assertLessEqual(set(paper.REFUSALS), published)


if __name__ == "__main__":
    unittest.main()
