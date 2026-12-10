"""eFis step 3: a company Metanow hosts activates eFis from Settings, in its own country."""

import json
import unittest
from types import SimpleNamespace
from unittest import mock

import fake_odoo
import support  # noqa: F401 -- installs the stand-in Odoo
from metanow_fiscalization.efis import activation
from metanow_fiscalization.models import activation as activation_model
from metanow_fiscalization.models.res_company import ResCompany
from test_account_move import environment

DOOR = {activation.PARAM_URL: "https://metanow.example.invalid/efis/odoo/activation",
        activation.PARAM_TOKEN: "t" * 64, activation.PARAM_NAME: "dyqani"}
OPTIONS = {"state": "options", "countries": {"AL": ["per_business_unit", "per_business_unit_and_payment"],
                                             "XK": ["per_business"]}}


class Company(activation_model.ResCompany, ResCompany):
    pass


class FakeAnswer:
    def __init__(self, status, body):
        self.status, self._raw = status, json.dumps(body).encode()

    def read(self, limit=None):
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class AskTests(unittest.TestCase):
    def test_only_https_is_asked(self):
        with self.assertRaises(ValueError):
            activation.ask("http://metanow.example.invalid/x", {})

    def test_the_answer_is_read_as_json(self):
        seen = []
        opener = lambda request, data=None, timeout=None: seen.append(json.loads(data)) or FakeAnswer(200, {"state": "ready"})
        self.assertEqual(activation.ask(DOOR[activation.PARAM_URL], {"a": 1}, opener=opener), (200, {"state": "ready"}))
        self.assertEqual(seen, [{"a": 1}])

    def test_the_options_are_metanows(self):
        self.assertEqual(activation.options(OPTIONS)["XK"], ("per_business",))
        self.assertEqual(activation.options({"countries": "nonsense"}), {})


class ActivateTests(unittest.TestCase):
    def company(self, country="AL", **values):
        env = environment()
        env.models["ir.config_parameter"].values.update(DOOR)
        env.user.email = "owner@dyqani.example"
        record = Company(env, name="Dyqani", vat="L12345678A", email=False,
                         country_id=SimpleNamespace(id=2, code=country),
                         metanow_fiscal_tenant=False, metanow_fiscal_api_url=False, metanow_fiscal_enabled=False,
                         metanow_fiscal_activation_country=False, metanow_fiscal_activation_state=False,
                         metanow_fiscal_activation_message=False, **values)
        record.paired_with = []
        record._metanow_fiscal_pair = lambda code: record.paired_with.append((record.metanow_fiscal_api_url, code))
        return env, record

    def answers(self, *bodies):
        calls = []

        def ask(url, payload):
            calls.append(payload)
            answer = bodies[len(calls) - 1]
            if isinstance(answer, BaseException):
                raise answer
            return answer
        return calls, mock.patch.object(activation, "ask", side_effect=ask)

    def test_kosovo_needs_no_choice_and_is_paired_when_the_code_comes(self):
        env, record = self.company("XK")
        calls, patch = self.answers((200, OPTIONS), (200, {"state": "ready", "pairingCode": "123456",
                                                           "efisUrl": "https://efis-ks.example.invalid"}),
                                    (200, {"state": "paired"}))
        with patch:
            self.assertTrue(record._metanow_fiscal_activate())
        self.assertEqual(calls[1]["numberingModel"], "per_business")
        self.assertEqual((calls[1]["action"], calls[1]["country"], calls[1]["email"]), ("request", "XK", "owner@dyqani.example"))
        self.assertEqual(record.paired_with, [("https://efis-ks.example.invalid", "123456")])
        self.assertEqual(calls[2]["action"], "paired")
        self.assertEqual(record.metanow_fiscal_activation_state, "paired")

    def test_albania_needs_a_numbering_model_before_anything_is_asked(self):
        env, record = self.company("AL")
        calls, patch = self.answers((200, OPTIONS))
        with patch, self.assertRaises(fake_odoo.UserError):
            record._metanow_fiscal_activate()
        self.assertEqual([c["action"] for c in calls], ["options"])

    def test_a_country_metanow_does_not_offer_is_refused(self):
        env, record = self.company("IT")
        calls, patch = self.answers((200, OPTIONS))
        with patch, self.assertRaises(fake_odoo.UserError):
            record._metanow_fiscal_activate("per_business")

    def test_a_refusal_is_final_and_shown(self):
        env, record = self.company("AL")
        calls, patch = self.answers((200, OPTIONS), (422, {"state": "refused", "message": "One business only."}))
        with patch:
            self.assertFalse(record._metanow_fiscal_activate("per_business_unit"))
        self.assertEqual((record.metanow_fiscal_activation_state, record.metanow_fiscal_activation_message),
                         ("refused", "One business only."))
        self.assertEqual(record.paired_with, [])

    def test_no_answer_leaves_it_requested_for_the_job(self):
        env, record = self.company("AL")
        calls, patch = self.answers((200, OPTIONS), activation.Unreachable("timeout"))
        with patch:
            self.assertFalse(record._metanow_fiscal_activate("per_business_unit"))
        self.assertEqual(record.metanow_fiscal_activation_state, "requested")

    def test_a_database_metanow_does_not_host_has_no_door(self):
        env, record = self.company("AL")
        env.models["ir.config_parameter"].values.pop(activation.PARAM_URL)
        self.assertIsNone(record._metanow_fiscal_activation_door())
        with self.assertRaises(fake_odoo.UserError):
            record._metanow_fiscal_activate("per_business_unit")

    def test_a_paired_company_is_not_activated_again(self):
        env, record = self.company("AL", )
        record.metanow_fiscal_tenant = "dyqani"
        with self.assertRaises(fake_odoo.UserError):
            record._metanow_fiscal_activate("per_business_unit")
