"""The testers' walkthrough of 14 Dec 2026, item 19: a line description longer than the
authority accepts is refused before a number is spent. Mocked ORM and HTTP."""

import unittest
from types import SimpleNamespace

import fake_odoo
import support
from metanow_fiscalization.efis.payload import LINE_DESCRIPTION_LIMIT, PayloadInvalid, build
from test_account_move import company, environment, move


class LineDescriptionTests(unittest.TestCase):
    """Item 19: a description longer than the authority accepts is refused before a number is spent."""

    def build(self, description):
        invoice = support.invoice(lines=[support.line(description=description)])
        return build(invoice, support.config(), support.profile())

    def test_the_limit_is_the_authoritys_fifty(self):
        self.assertEqual(LINE_DESCRIPTION_LIMIT, 50)

    def test_a_description_at_the_limit_is_sent_whole(self):
        description = "K" * LINE_DESCRIPTION_LIMIT
        self.assertEqual(self.build(description)["lines"][0]["description"], description)

    def test_a_longer_one_is_refused_naming_the_line_and_the_limit(self):
        with self.assertRaises(PayloadInvalid) as raised:
            self.build("Karrige zyre ergonomike me mbështetëse koke dhe krahë")
        problem = "\n".join(raised.exception.problems)
        self.assertIn("Line 1", problem)
        self.assertIn("at most 50", problem)
        self.assertIn("Karrige zyre", problem)

    def test_posting_is_rolled_back_and_nothing_is_queued(self):
        env = environment()
        record = move(env, company(env), invoice_line_ids=[SimpleNamespace(
            display_type="product", name="X" * 51, product_id=False, product_uom_id=SimpleNamespace(name="copë"),
            quantity=2.0, price_subtotal=200.0, price_total=240.0,
            tax_ids=[SimpleNamespace(amount_type="percent", amount=20.0, metanow_fiscal_exemption=False)])])
        with self.assertRaises(fake_odoo.UserError) as raised:
            record._post()
        self.assertIn("51", str(raised.exception))
        self.assertEqual(record.writes, [])


if __name__ == "__main__":
    unittest.main()
