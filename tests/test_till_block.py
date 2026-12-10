"""eFis step 3: a fiscal till does not open while eFis cannot fiscalise its sales."""

import unittest
import urllib.error

import support
from metanow_fiscalization_pos.models.res_company import ResCompany as PosCompany
from test_account_move import company, environment


def refusal(answer, profile=None, **values):
    env = environment()
    if profile is not None:
        values["metanow_fiscal_profile"] = profile.to_json()
    record = company(env, opener=support.FakeOpener(answer), **values)
    return PosCompany._metanow_fiscal_till_refusal(record)


def healthy(**extra):
    return (200, dict({"tenantId": "shembull", "status": "ok", "attention": []}, **extra))


class TillTests(unittest.TestCase):
    def test_a_healthy_business_opens(self):
        self.assertIsNone(refusal(healthy()))

    def test_a_suspended_business_is_refused(self):
        self.assertIn("suspended", refusal((403, {"code": "business_suspended"})))

    def test_a_forgotten_credential_is_refused(self):
        self.assertIn("pair it again", refusal((401, {"code": "unauthenticated"})))

    def test_a_business_that_cannot_sign_is_refused(self):
        words = refusal(healthy(status="attention", attention=["certificate_expired", "documents_deferred"]))
        self.assertIn("certificate_expired", words)
        self.assertNotIn("documents_deferred", words)

    def test_other_attention_does_not_stop_the_till(self):
        self.assertIsNone(refusal(healthy(status="attention", attention=["certificate_expiring"])))

    def test_no_answer_stops_only_a_till_whose_receipts_go_first(self):
        down = urllib.error.URLError("unreachable")
        self.assertIsNone(refusal(down, profile=support.profile()))
        self.assertIn("not answering", refusal(down, profile=support.kosovo_profile()))

    def test_a_company_without_efis_is_not_asked(self):
        self.assertIsNone(refusal(healthy(), metanow_fiscal_tenant=False))
        self.assertIsNone(refusal(healthy(), metanow_fiscal_enabled=False))
