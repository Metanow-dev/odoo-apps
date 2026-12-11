"""eFis step 1, as this module uses it: the paired system disconnects itself, and every print of a
business efis verifies against the authority's test environment carries the TEST mark."""

import json
import unittest
from pathlib import Path
from types import SimpleNamespace

import support
from metanow_fiscalization.efis import client as efis_client
from metanow_fiscalization.efis.client import EfisClient
from test_account_move import company, environment

BASE = "https://efis.example.invalid"
REPO = Path(__file__).resolve().parents[1]
INVOICE_REPORT = REPO / "metanow_fiscalization" / "report" / "report_invoice.xml"
TILL_RECEIPT = REPO / "metanow_fiscalization_pos" / "report" / "pos_order_receipt.xml"
SETTINGS_VIEW = REPO / "metanow_fiscalization" / "views" / "res_config_settings_views.xml"


def health(environment_name, **extra):
    return (200, dict({"tenantId": "shembull", "status": "ok", "attention": [], "einvoicing": "on",
                       "authorityEnvironment": environment_name,
                       "certificate": {"status": "valid", "notAfter": "2027-11-01T00:00:00Z"}}, **extra))


class DisconnectClientTests(unittest.TestCase):
    def test_disconnect_posts_to_the_current_systems_revoke_with_the_credential(self):
        opener = support.FakeOpener((200, {"id": "s-1"}))
        EfisClient(BASE, credential="c-1", tenant="shembull", opener=opener).disconnect()
        request = opener.requests[0]
        self.assertEqual(request["method"], "POST")
        self.assertTrue(request["url"].endswith("/v1/client-systems/current/revoke"), request["url"])
        self.assertEqual(request["headers"].get("x-credential"), "c-1")

    def test_the_route_is_one_the_module_declares(self):
        self.assertIn(efis_client.REVOKE_CURRENT_CLIENT_SYSTEM, efis_client.ROUTES)


class DisconnectCompanyTests(unittest.TestCase):
    def paired(self, answer):
        env = environment()
        record = company(env, opener=support.FakeOpener(answer),
                         metanow_fiscal_webhook_id="w-1", metanow_fiscal_webhook_secret="s",
                         metanow_fiscal_authority_environment="test")
        return record

    def test_a_disconnect_forgets_the_credential_the_business_and_the_webhook(self):
        record = self.paired((200, {"id": "s-1"}))
        self.assertTrue(record._metanow_fiscal_disconnect())
        for name in ("metanow_fiscal_credential", "metanow_fiscal_tenant", "metanow_fiscal_channel",
                     "metanow_fiscal_webhook_id", "metanow_fiscal_webhook_secret",
                     "metanow_fiscal_authority_environment"):
            self.assertFalse(record[name], name)

    def test_a_credential_efis_no_longer_knows_is_read_as_disconnected(self):
        record = self.paired((401, {"code": "unauthenticated"}))
        record._metanow_fiscal_disconnect()
        self.assertFalse(record.metanow_fiscal_credential)

    def test_any_other_answer_changes_nothing_and_says_why(self):
        from odoo.exceptions import UserError
        record = self.paired((403, {"code": "not_a_paired_system"}))
        with self.assertRaises(UserError) as raised:
            record._metanow_fiscal_disconnect()
        self.assertIn("not_a_paired_system", str(raised.exception))
        self.assertEqual(record.metanow_fiscal_credential, "c-1")

    def test_an_unpaired_company_has_nothing_to_disconnect(self):
        from odoo.exceptions import UserError
        env = environment()
        record = company(env, opener=support.FakeOpener(), metanow_fiscal_credential=False)
        with self.assertRaises(UserError):
            record._metanow_fiscal_disconnect()

    def test_settings_offers_the_disconnect_to_administrators_with_a_confirmation(self):
        view = SETTINGS_VIEW.read_text(encoding="utf-8")
        self.assertIn('name="action_metanow_fiscal_disconnect"', view)
        start = view.index('name="action_metanow_fiscal_disconnect"')
        button = view[start:view.index("/>", start)]
        self.assertIn('groups="base.group_system"', button)
        self.assertIn("confirm=", button)


class TestMarkTests(unittest.TestCase):
    def read(self, answer):
        env = environment()
        record = company(env, opener=support.FakeOpener(answer))
        record._metanow_fiscal_refresh_einvoice_platform()
        return record

    def test_the_health_read_keeps_the_authority_environment(self):
        self.assertTrue(self.read(health("test"))._metanow_fiscal_is_test())
        self.assertFalse(self.read(health("production"))._metanow_fiscal_is_test())

    def test_an_efis_that_does_not_say_marks_nothing(self):
        env = environment()
        record = company(env, opener=support.FakeOpener((200, {"tenantId": "shembull", "einvoicing": "on"})))
        record._metanow_fiscal_refresh_einvoice_platform()
        self.assertFalse(record._metanow_fiscal_is_test())

    def test_a_word_efis_does_not_send_is_not_kept(self):
        self.assertFalse(self.read(health("staging")).metanow_fiscal_authority_environment)

    def test_the_invoice_prints_efis_own_mark_and_the_receipt_the_layouts_notices(self):
        report = INVOICE_REPORT.read_text(encoding="utf-8")
        self.assertIn("TEST – NUK ËSHTË DOKUMENT FISKAL", report)  # efis InvoicePrint.SandboxBanner
        notices = support.kosovo_layout()["notices"]
        self.assertIn(notices["test"], report)
        self.assertIn(notices["testSr"], report)
        self.assertIn("_metanow_fiscal_is_test()", report)

    def test_the_till_receipt_prints_the_layouts_test_notices(self):
        receipt = TILL_RECEIPT.read_text(encoding="utf-8")
        notices = support.kosovo_layout()["notices"]
        self.assertIn(notices["test"], receipt)
        self.assertIn(notices["testSr"], receipt)
        # Odoo 19: the server template prints an order from the back office (one dict); the till
        # prints the OWL template point_of_sale.OrderReceipt, which must carry the same notices.
        self.assertEqual(receipt.count("'test':"), 1)
        till = (REPO / "metanow_fiscalization_pos" / "static" / "src" / "app" / "order_receipt.xml").read_text(
            encoding="utf-8")
        self.assertIn(notices["test"], till)
        self.assertIn(notices["testSr"], till)
        self.assertIn("order.company.metanow_fiscal_authority_environment === 'test'", till)

    def test_the_till_is_given_the_environment(self):
        source = (REPO / "metanow_fiscalization_pos" / "models" / "res_company.py").read_text(encoding="utf-8")
        self.assertIn('"metanow_fiscal_authority_environment"', source)


if __name__ == "__main__":
    unittest.main()
