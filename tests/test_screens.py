"""eFis step 3: the eFis screens inside Odoo, read and written with the company's own credential."""

import datetime
import re
import unittest
from pathlib import Path

import support
import fake_odoo
from metanow_fiscalization.efis import client as efis_client
from metanow_fiscalization.efis import screens
from metanow_fiscalization.efis.client import EfisClient
from metanow_fiscalization.models.fiscal_screen import MetanowFiscalScreen
from test_account_move import company, environment

BASE = "https://efis.example.invalid"
VIEWS = Path(__file__).resolve().parents[1] / "metanow_fiscalization" / "views" / "fiscal_screen_views.xml"
PERSON = {"id": 7, "name": "Arta Hoxha"}


class PeriodTests(unittest.TestCase):
    # The test image has no zone database, so the offset is read from the stamp, never expected
    # (fake_odoo._Zone): what is checked is that there is one, and the midnights.
    def test_a_period_is_the_users_days_half_open_with_their_offset(self):
        start, end = screens.period(datetime.date(2026, 11, 1), datetime.date(2026, 11, 30), "Europe/Tirane")
        self.assertRegex(start, r"^2026-11-01T00:00:00[+-]\d\d:\d\d$")
        self.assertRegex(end, r"^2026-12-01T00:00:00[+-]\d\d:\d\d$")

    def test_more_than_366_days_or_a_reversed_period_is_refused_before_asking(self):
        with self.assertRaises(ValueError):
            screens.period(datetime.date(2025, 1, 1), datetime.date(2026, 1, 2), "UTC")
        with self.assertRaises(ValueError):
            screens.period(datetime.date(2026, 2, 1), datetime.date(2026, 1, 1), "UTC")

    def test_an_instant_has_an_offset_and_no_fraction_of_a_second(self):
        moment = datetime.datetime(2026, 12, 10, 9, 30, 15, 123456)  # Odoo: naive, UTC
        stamp = screens.instant(moment, "Europe/Tirane")
        self.assertRegex(stamp, r"^2026-12-10T\d\d:30:15[+-]\d\d:\d\d$")


class PageTests(unittest.TestCase):
    def test_what_efis_wrote_is_escaped(self):
        html = screens.page({"notices": [{"businessUnitCode": "<script>x</script>", "filedBy": "A & B"}]})
        self.assertNotIn("<script>", html)
        self.assertIn("&lt;script&gt;", html)
        self.assertIn("A &amp; B", html)

    def test_sections_and_plain_values_both_show(self):
        html = screens.page({"reviewBy": "2026-12-11", "selfInvoices": {"rows": [{"id": "1"}], "unsplit": 0}})
        self.assertIn("reviewBy", html)
        self.assertIn("selfInvoices", html)
        self.assertIn("<td>1</td>", html)


class ClientTests(unittest.TestCase):
    def client(self, *answers):
        opener = support.FakeOpener(*answers)
        return EfisClient(BASE, credential="c-1", tenant="shembull", opener=opener), opener

    def test_a_statement_names_the_odoo_user_to_efis(self):
        client, opener = self.client((201, {"id": "n-1"}))
        client.record_offline_notice({"businessUnitCode": "bb123bb123"}, PERSON)
        headers = opener.requests[0]["headers"]
        self.assertEqual((headers["x-acting-user-id"], headers["x-acting-user-name"], headers["x-acting-via"]),
                         ("7", "Arta Hoxha", "odoo"))
        self.assertEqual(headers["x-credential"], "c-1")

    def test_no_person_no_statement(self):
        client, opener = self.client()
        for call in (lambda: client.record_offline_notice({}, None),
                     lambda: client.open_device_incident({}, {"id": 7}),
                     lambda: client.get_archive("a", "b", {})):
            with self.assertRaises(ValueError):
                call()
        self.assertEqual(opener.requests, [])

    def test_the_books_check_and_the_reads_carry_the_period(self):
        client, opener = self.client((202, {"state": "requested"}), (200, {"sales": {}}))
        client.request_books_check("2026-11-01T00:00:00+01:00", "2026-12-01T00:00:00+01:00", PERSON)
        client.get_books("2026-11-01T00:00:00+01:00", "2026-12-01T00:00:00+01:00")
        self.assertIn("/v1/reports/books/check?from=2026-11-01T00%3A00%3A00%2B01%3A00", opener.requests[0]["url"])
        self.assertEqual(opener.requests[0]["method"], "POST")
        self.assertIn("/v1/reports/books?from=", opener.requests[1]["url"])

    def test_a_device_is_regular_or_vending_and_has_a_key(self):
        client, opener = self.client()
        with self.assertRaises(ValueError):
            client.register_device({"kind": "OTHER"}, "k-1")
        with self.assertRaises(ValueError):
            client.register_device({"kind": "REGULAR"}, "")
        self.assertEqual(opener.requests, [])

    def test_the_documents_to_act_on_are_efis_own_must_act_list(self):
        client, opener = self.client((200, {"items": []}))
        client.list_documents_to_act_on()
        self.assertTrue(opener.requests[0]["url"].endswith("/v1/documents?mustAct=true"))

    def test_every_new_route_is_declared(self):
        for route in (efis_client.LIST_OFFLINE_NOTICES, efis_client.RECORD_RECONNECTION, efis_client.GET_ARCHIVE,
                      efis_client.REQUEST_BOOKS_CHECK, efis_client.GET_TRANSPORT_INVOICE_PDF,
                      efis_client.OPEN_DEVICE_INCIDENT, efis_client.ASK_TAXPAYER_LOOKUP,
                      efis_client.GET_BUSINESS_MONTHLY_USAGE):
            self.assertIn(route, efis_client.ROUTES)


class ScreenTests(unittest.TestCase):
    def screen(self, *answers, **values):
        env = environment()
        env.user.name = "Arta Hoxha"
        env.user.tz = "Europe/Tirane"
        opener = support.FakeOpener(*answers)
        record = MetanowFiscalScreen(env, **dict({"company_id": company(env, opener=opener),
                                                  "date_from": datetime.date(2026, 11, 1),
                                                  "date_to": datetime.date(2026, 11, 30)}, **values))
        return record, opener

    def test_reading_the_books_shows_what_efis_answered(self):
        record, opener = self.screen((200, {"reviewBy": "2026-12-11", "sales": {"rows": [{"fiscalNumber": "F-1"}]}}),
                                     kind="books")
        record.action_load()
        self.assertIn("F-1", record.result_html)
        self.assertRegex(opener.requests[0]["url"], r"from=2026-11-01T00%3A00%3A00%2[BD]\d\d%3A\d\d")

    def test_the_self_invoices_are_the_books_self_invoice_section(self):
        record, _ = self.screen((200, {"sales": {"rows": [{"fiscalNumber": "S-1"}]},
                                       "selfInvoices": {"rows": [{"fiscalNumber": "V-1"}]}}), kind="self_invoices")
        record.action_load()
        self.assertIn("V-1", record.result_html)
        self.assertNotIn("S-1", record.result_html)

    def test_this_months_use_is_read_for_the_month_of_from(self):
        record, opener = self.screen((200, {"month": "2026-11", "documents": {"invoices": {"accepted": 7}},
                                            "failed": 1, "tills": 2, "users": 3}), kind="usage")
        record.action_load()
        self.assertTrue(opener.requests[0]["url"].endswith("/v1/usage/business/monthly?month=2026-11"))
        self.assertIn("2026-11", record.result_html)
        self.assertIn("invoices", record.result_html)

    def test_an_offline_notice_needs_its_facts_before_anything_is_sent(self):
        record, opener = self.screen(kind="notices")
        with self.assertRaises(fake_odoo.UserError):
            record.action_record_notice()
        self.assertEqual(opener.requests, [])

    def test_an_offline_notice_is_sent_with_the_users_offset_and_name(self):
        record, opener = self.screen((201, {"id": "n-1"}), kind="notices", notice_unit="bb123bb123",
                                     notice_disconnected_at=datetime.datetime(2026, 12, 9, 7, 0, 0),
                                     notice_filed_on=datetime.date(2026, 12, 9), notice_filed_by="")
        record.action_record_notice()
        sent = opener.requests[0]
        body = dict(sent["body"])
        self.assertRegex(body.pop("disconnectedAt"), r"^2026-12-09T\d\d:00:00[+-]\d\d:\d\d$")
        self.assertEqual(body, {"businessUnitCode": "bb123bb123", "filedOn": "2026-12-09", "filedBy": "Arta Hoxha"})
        self.assertEqual(sent["headers"]["x-acting-user-name"], "Arta Hoxha")

    def test_efis_saying_no_is_shown_in_its_words(self):
        record, _ = self.screen((409, {"code": "device_incident_already_open"}), kind="incidents",
                                incident_unit="bb123bb123", incident_device="dd123dd123",
                                incident_stopped_at=datetime.datetime(2026, 12, 10, 8, 0, 0))
        with self.assertRaises(fake_odoo.UserError) as raised:
            record.action_open_incident()
        self.assertIn("device_incident_already_open", str(raised.exception))

    def test_an_unpaired_company_is_told_so(self):
        record, opener = self.screen(kind="registry")
        record.company_id.metanow_fiscal_tenant = False
        with self.assertRaises(fake_odoo.UserError):
            record.action_load()
        self.assertEqual(opener.requests, [])

    def test_the_app_has_a_menu_for_every_screen(self):
        from metanow_fiscalization.models.fiscal_screen import KINDS
        view = VIEWS.read_text(encoding="utf-8")
        self.assertIn('id="menu_metanow_fiscal_root"', view)
        for kind, _ in KINDS:
            self.assertIn(f'id="menu_metanow_fiscal_screen_{kind}"', view, kind)
