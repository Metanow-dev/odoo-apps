"""The Kosovo point-of-sale layer against a mocked ORM boundary and a mocked HTTP client."""

import unittest
from unittest import mock
import urllib.error
from decimal import Decimal
from types import SimpleNamespace

import fake_odoo
import support
from metanow_fiscalization.efis import kosovo, outcome
from metanow_fiscalization.efis.client import EfisClient
from metanow_fiscalization.models.res_company import ResCompany as AlbaniaCompany
from odoo.addons.metanow_fiscalization_pos.models.ir_ui_view import IrUiView
from odoo.addons.metanow_fiscalization_pos.models.pos_order import (
    POS_FIELDS, PRINTED_TAX_GROUPS, PRINTED_TOTALS, QR_SRC, PosOrder, PosOrderLine)
from odoo.addons.metanow_fiscalization_pos.models.res_company import ResCompany
from metanow_fiscalization.models.product import (
    ProductCategory,
    ProductProduct,
    ProductTemplate,
)
from odoo.addons.metanow_fiscalization_pos.models.res_company import ResCompany as KosovoCompany


class Company(AlbaniaCompany, KosovoCompany):
    """The company as Odoo sees it with both layers installed: one record, both field sets."""


ANSWER_FIELDS = {
    kosovo.DOCUMENT_ID, kosovo.FISCAL_NUMBER, kosovo.SECURITY_CODE, kosovo.STATE,
    kosovo.EFIS_STATE, kosovo.ERROR,
}

# The receipt's number and its security code came with the submission and are stored already,
# so the decision writes what is new: the registration code, the QR code, the verdict, the count
# of unsent receipts, the lines' VAT letters (DEV-2813) and the tax groups and totals efis sealed
# (DEV-2832) -- all of it in the one write.
DECISION_FIELDS = {
    kosovo.REGISTRATION_CODE, kosovo.QR, kosovo.VERDICT, kosovo.UNSENT, kosovo.STATE, kosovo.ERROR,
    "lines", kosovo.TAX_GROUPS, kosovo.TOTALS,
}


def company(env, opener=None, **overrides):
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
        metanow_fiscal_software_code="4",
        metanow_fiscal_profile=support.kosovo_profile().to_json(),
        metanow_fiscal_xk_sef_identifier="SEFTEST-900000000-0",
    )
    values.update(overrides)
    record = Company(env, **values)
    if opener is not None:
        record._metanow_fiscal_client = lambda authenticated=True: EfisClient(
            record.metanow_fiscal_api_url,
            credential=record.metanow_fiscal_credential if authenticated else None,
            tenant=record.metanow_fiscal_tenant if authenticated else None,
            opener=opener,
        )
    return record


def till(**overrides):
    values = dict(
        metanow_fiscal_xk_business_unit_code="1",
        metanow_fiscal_xk_device_code="2",
        metanow_fiscal_xk_operator_code="3",
        metanow_fiscal_xk_location="Prishtinë",
        metanow_fiscal_xk_business_unit_address="Rruga B 2, Prishtinë",
    )
    values.update(overrides)
    return SimpleNamespace(**values)


def product(env, category="TT", own=None, unit="CP"):
    categ = ProductCategory(env, id=7, metanow_fiscal_xk_category=category, parent_id=None)
    template = ProductTemplate(env, id=7, metanow_fiscal_xk_category=own)
    record = ProductProduct(env, id=7)
    record.product_tmpl_id = template
    record.categ_id = categ
    record.display_name = "Karrige"
    record.default_code = "K-1"
    record.uom_id = SimpleNamespace(metanow_fiscal_xk_unit=unit)
    return record


def order_line(env, line_id=1, **overrides):
    values = dict(
        qty=2.0,
        price_subtotal=20.0,
        price_subtotal_incl=23.6,
        discount=0.0,
        full_product_name="Karrige",
        refunded_orderline_id=None,
        tax_ids=[SimpleNamespace(metanow_fiscal_xk_rate="18", metanow_fiscal_exemption=False)],
    )
    values.update(overrides)
    record = PosOrderLine(env, id=line_id)
    record.product_id = values.pop("product_id", None) or product(env)
    record.product_uom_id = values.pop("product_uom_id", record.product_id.uom_id)
    for name, value in values.items():
        setattr(record, name, value)
    return record


def payment(method="Cash", amount=23.6):
    return SimpleNamespace(
        payment_method_id=SimpleNamespace(metanow_fiscal_xk_payment_type=method), amount=amount)


def order(env, owner, lines=None, payments=None, **overrides):
    values = dict(
        id=42,
        name="Order 0001-001-0001",
        pos_reference="Order 0001-001-0001",
        uuid="7d4c2b9e-5b8f-4f7e-9a51-3c2d1e0f9a88",
        company_id=owner,
        config_id=till(),
        user_id=SimpleNamespace(metanow_fiscal_xk_operator_code=False),
        currency_id=SimpleNamespace(name="EUR"),
        amount_total=23.6,
        amount_tax=3.6,
        amount_return=0.0,
    )
    values.update(overrides)
    record = PosOrder(env, **values)
    record.lines = fake_odoo.Records(lines if lines is not None else [order_line(env)])
    record.payment_ids = fake_odoo.Records(payments if payments is not None else [payment()])
    for line in record.lines:
        line.order_id = record
    env.models["pos.order"] = record
    return record


def environment():
    return fake_odoo.Env()


def till_order(*answers, **overrides):
    env = environment()
    opener = support.FakeOpener(*answers)
    owner = company(env, opener=opener, **overrides.pop("company", {}))
    return order(env, owner, **overrides), opener


class SequenceTests(unittest.TestCase):
    def test_a_sale_is_submitted_and_then_the_till_asks_what_to_print(self):
        record, opener = till_order(
            (202, support.kosovo_document_response()),
            (200, support.print_decision()))
        record._metanow_fiscal_xk_fiscalise()
        submitted, asked = opener.requests
        self.assertEqual((submitted["method"], submitted["url"].endswith("/v1/documents")), ("POST", True))
        self.assertEqual(submitted["headers"]["idempotency-key"],
                         "odoo-xk-7d4c2b9e-5b8f-4f7e-9a51-3c2d1e0f9a88-1")
        self.assertTrue(asked["url"].endswith(
            "/v1/documents/2f1a8ec0-0000-4000-8000-000000000017/print-decision"))
        self.assertEqual(asked["method"], "GET")
        self.assertEqual(record[kosovo.VERDICT], kosovo.FISCALISED)
        self.assertEqual(record[kosovo.SECURITY_CODE], "0123456789012345")
        self.assertEqual(record[kosovo.QR], support.KOSOVO_QR)

    def test_the_submitted_body_is_the_kosovo_receipt(self):
        record, opener = till_order(
            (202, support.kosovo_document_response()), (200, support.print_decision()))
        record._metanow_fiscal_xk_fiscalise()
        body = opener.requests[0]["body"]
        self.assertNotIn("issuedAt", body)
        self.assertNotIn("buyer", body)
        self.assertEqual(body["extension"]["kind"], kosovo.SALE)
        self.assertEqual(body["extension"]["lines"], [
            {"category": "TT", "untaxedAmount": "20.00", "taxAmount": "3.60"}])
        self.assertEqual(body["lines"][0]["unit"], "CP")
        self.assertEqual(body["payments"], [{"method": "Cash", "amount": "23.60", "currency": "EUR"}])
        self.assertEqual(body["operatorCode"], "3", "the till's operator, when the user has no code")

    def test_the_users_own_operator_code_names_who_is_at_the_till(self):
        record, opener = till_order(
            (202, support.kosovo_document_response()), (200, support.print_decision()),
            user_id=SimpleNamespace(metanow_fiscal_xk_operator_code="9"))
        record._metanow_fiscal_xk_fiscalise()
        self.assertEqual(opener.requests[0]["body"]["operatorCode"], "9")

    def test_each_answer_from_efis_is_exactly_one_write(self):
        record, _ = till_order(
            (202, support.kosovo_document_response()), (200, support.print_decision()))
        record._metanow_fiscal_xk_fiscalise()
        queued, submitted, decided = record.writes
        self.assertEqual(queued[kosovo.STATE], outcome.TO_SEND)
        self.assertEqual(set(submitted), ANSWER_FIELDS)
        self.assertEqual(set(decided), DECISION_FIELDS)
        self.assertEqual(len(record.writes), 3)

    def test_a_wait_is_asked_again_for_the_time_efis_asked_for_and_written_once(self):
        record, opener = till_order(
            (202, support.kosovo_document_response()),
            (200, support.print_decision(verdict="wait", registrationCode=None, retryAfterSeconds=4)),
            (200, support.print_decision()))
        slept = []
        record._metanow_fiscal_xk_fiscalise(sleep=slept.append)
        self.assertEqual(slept, [4])
        self.assertEqual(len(opener.requests), 3)
        self.assertEqual(record[kosovo.VERDICT], kosovo.FISCALISED)
        self.assertEqual(len(record.writes), 3, "one write for the one decision that was reached")

    def test_an_offline_decision_prints_the_receipt_and_shows_what_is_unsent(self):
        record, _ = till_order(
            (202, support.kosovo_document_response()),
            (200, support.print_decision(verdict="offline", registrationCode=None, unsent=3)))
        record._metanow_fiscal_xk_fiscalise()
        self.assertEqual(record[kosovo.VERDICT], kosovo.OFFLINE)
        self.assertEqual(record.metanow_fiscal_xk_unsent, 3)
        record._compute_metanow_fiscal_xk_offline()
        self.assertTrue(record.metanow_fiscal_xk_offline)
        record._compute_metanow_fiscal_xk_qr_src()
        self.assertIn("barLevel=M", record.metanow_fiscal_xk_qr_src)

    def test_a_refused_receipt_is_marked_refused_and_is_not_printed(self):
        record, _ = till_order(
            (202, support.kosovo_document_response()),
            (200, support.print_decision(verdict="refused", qr=None, registrationCode=None)))
        record._metanow_fiscal_xk_fiscalise()
        self.assertEqual(record[kosovo.VERDICT], kosovo.REFUSED)
        self.assertEqual(record[kosovo.STATE], outcome.REJECTED)
        self.assertNotIn(record[kosovo.VERDICT], kosovo.PRINTABLE)

    def test_a_refusal_at_submission_asks_for_no_print_decision(self):
        record, opener = till_order(
            (422, {"code": "document_invalid", "retryable": False, "authorityCode": None}))
        record._metanow_fiscal_xk_fiscalise()
        self.assertEqual(len(opener.requests), 1)
        self.assertEqual(record[kosovo.STATE], outcome.REFUSED)
        self.assertFalse(record[kosovo.DOCUMENT_ID])

    def test_no_answer_leaves_the_receipt_queued_with_the_same_key_and_body(self):
        record, opener = till_order(
            urllib.error.URLError("down"),
            (202, support.kosovo_document_response()),
            (200, support.print_decision()))
        record._metanow_fiscal_xk_fiscalise()
        self.assertEqual(record[kosovo.STATE], outcome.TO_SEND)
        record._metanow_fiscal_xk_send()
        first, second = opener.requests[0], opener.requests[1]
        self.assertEqual(first["headers"]["idempotency-key"], second["headers"]["idempotency-key"])
        self.assertEqual(first["body"], second["body"])

    def test_a_receipt_already_numbered_is_never_submitted_again(self):
        record, opener = till_order((200, support.print_decision()))
        record.metanow_fiscal_xk_document_id = "2f1a8ec0-0000-4000-8000-000000000017"
        record._metanow_fiscal_xk_fiscalise()
        self.assertEqual(opener.requests, [])

    def test_a_conflicting_security_code_is_never_written(self):
        record, _ = till_order(
            (202, support.kosovo_document_response()),
            (200, support.print_decision(securityCode="9" * 16)))
        record._metanow_fiscal_xk_fiscalise()
        self.assertEqual(record[kosovo.SECURITY_CODE], "0123456789012345")
        self.assertEqual(record[kosovo.STATE], outcome.PARKED)

    def test_the_order_the_client_synced_is_fiscalised_before_it_is_read_back(self):
        record, opener = till_order(
            (202, support.kosovo_document_response()), (200, support.print_decision()))
        self.assertEqual(record._process_order({"uuid": record.uuid}, False), record.id)
        self.assertEqual(record.base_calls, ["_process_order"])
        self.assertEqual(len(opener.requests), 2)
        self.assertEqual(record[kosovo.VERDICT], kosovo.FISCALISED)


class RefusalTests(unittest.TestCase):
    def refused(self, **overrides):
        record, opener = till_order(**overrides)
        with self.assertRaises(fake_odoo.UserError) as caught:
            record._metanow_fiscal_xk_fiscalise()
        self.assertEqual(opener.requests, [], "nothing is sent")
        self.assertEqual(record.writes, [], "nothing is written")
        return str(caught.exception)

    def test_an_unmapped_unit_refuses_the_sale_before_anything_is_sent(self):
        env = environment()
        line = order_line(env, product_uom_id=SimpleNamespace(metanow_fiscal_xk_unit=False))
        self.assertIn("unit of measure", self.refused(lines=[line]))

    def test_an_unmapped_category_refuses_the_sale(self):
        env = environment()
        line = order_line(env, product_id=product(env, category=False))
        self.assertIn("ATK category", self.refused(lines=[line]))

    def test_an_unmapped_tax_refuses_the_sale(self):
        env = environment()
        line = order_line(env, tax_ids=[
            SimpleNamespace(metanow_fiscal_xk_rate=False, metanow_fiscal_exemption=False)])
        self.assertIn("VAT rate", self.refused(lines=[line]))

    def test_two_taxes_on_one_line_refuse_the_sale(self):
        env = environment()
        tax = SimpleNamespace(metanow_fiscal_xk_rate="18", metanow_fiscal_exemption=False)
        self.assertIn("more than one tax", self.refused(lines=[order_line(env, tax_ids=[tax, tax])]))

    def test_an_unmapped_payment_method_refuses_the_sale(self):
        self.assertIn("not mapped", self.refused(payments=[payment(method=False)]))

    def test_a_missing_sef_identifier_refuses_the_sale(self):
        self.assertIn("SEF", self.refused(company={"metanow_fiscal_xk_sef_identifier": False}))

    def test_a_till_with_no_location_refuses_the_sale(self):
        self.assertIn("no location", self.refused(config_id=till(metanow_fiscal_xk_location=False)))

    def test_a_till_with_no_device_code_refuses_the_sale(self):
        self.assertIn("no device code", self.refused(config_id=till(metanow_fiscal_xk_device_code=False)))


class QueueTests(unittest.TestCase):
    def test_a_receipt_the_queue_can_no_longer_build_is_parked_and_the_queue_goes_on(self):
        # The till queued it and efis was not reachable; by the time the queue runs, a mapping
        # has been taken away. Nothing was sent, so nothing was numbered.
        record, opener = till_order(urllib.error.URLError("down"))
        record._metanow_fiscal_xk_fiscalise()
        record.config_id = till(metanow_fiscal_xk_location=False)
        record.writes.clear()
        record._metanow_fiscal_xk_send()
        self.assertEqual(record[kosovo.STATE], outcome.PARKED)
        self.assertEqual(len(record.writes), 1)
        self.assertEqual(len(opener.requests), 1, "nothing was sent a second time")


class CategoryTests(unittest.TestCase):
    def test_a_products_own_code_wins_over_its_categorys(self):
        env = environment()
        item = product(env, category="TT", own="UR")
        self.assertEqual(item._metanow_fiscal_xk_category_code(), "UR")

    def test_a_category_inherits_its_parents_code(self):
        env = environment()
        parent = ProductCategory(env, id=1, metanow_fiscal_xk_category="AU", parent_id=None)
        child = ProductCategory(env, id=2, metanow_fiscal_xk_category=False, parent_id=parent)
        self.assertEqual(child._metanow_fiscal_xk_category_code(), "AU")

    def test_an_unmapped_tree_resolves_to_nothing_rather_than_a_guess(self):
        env = environment()
        parent = ProductCategory(env, id=1, metanow_fiscal_xk_category=False, parent_id=None)
        child = ProductCategory(env, id=2, metanow_fiscal_xk_category=False, parent_id=parent)
        self.assertIsNone(child._metanow_fiscal_xk_category_code())


class TaxLetterTests(unittest.TestCase):
    """Each line keeps the VAT letter efis answered for it (DEV-2813).

    Which letter a rate carries is the authority's table, published as efis's country profile
    data. The module keeps no copy of it and derives no letter: it stores what efis answered.
    """

    @staticmethod
    def letter(rate):
        return support.kosovo_letter_for(rate)

    @staticmethod
    def lines(env):
        """Two lines at two different rates."""
        return [
            order_line(env, line_id=1),
            order_line(
                env, line_id=2, qty=1.0, price_subtotal=10.0, price_subtotal_incl=10.8,
                tax_ids=[SimpleNamespace(metanow_fiscal_xk_rate="8", metanow_fiscal_exemption=False)]),
        ]

    def fiscalised(self, *letters):
        env = environment()
        opener = support.FakeOpener(
            (202, support.kosovo_document_response()),
            (200, support.print_decision(
                lines=None if letters == (None,) else [{"taxLetter": letter} for letter in letters])))
        record = order(
            env, company(env, opener=opener), lines=self.lines(env),
            payments=[payment(amount=34.4)], amount_total=34.4, amount_tax=4.4)
        record._metanow_fiscal_xk_fiscalise()
        return record

    def test_each_line_carries_the_letter_efis_answered_for_it(self):
        record = self.fiscalised(self.letter("18"), self.letter("8"))
        self.assertEqual(
            [line[kosovo.LINE_TAX_LETTER] for line in record.lines],
            [self.letter("18"), self.letter("8")])

    def test_a_line_efis_named_no_letter_for_gets_none(self):
        # Never a default: efis refuses a line its letter table has no letter for before the
        # receipt is numbered, so a line with no letter here is one nothing is known about.
        record = self.fiscalised(self.letter("18"), None)
        self.assertEqual(
            [line[kosovo.LINE_TAX_LETTER] for line in record.lines], [self.letter("18"), False])

    def test_an_answer_that_names_no_line_leaves_the_letters_alone(self):
        record = self.fiscalised(None)
        self.assertEqual([line[kosovo.LINE_TAX_LETTER] for line in record.lines], [False, False])
        self.assertNotIn("lines", record.writes[-1])

    def test_the_module_reads_the_letter_and_never_the_rate_it_sent(self):
        # The rate goes out with the receipt; the letter comes back. Nothing maps one to the
        # other here, so a line whose rate efis answered a different letter for keeps that
        # letter and not one derived from the rate.
        record = self.fiscalised(self.letter("8"), self.letter("18"))
        self.assertEqual(
            [line[kosovo.LINE_TAX_LETTER] for line in record.lines],
            [self.letter("8"), self.letter("18")])


class PrintedFiguresTests(unittest.TestCase):
    """The printed tax block and totals are what efis published, and this module sums nothing.

    efis reads the receipt's totals per VAT letter and its totals from the coupon it sealed at
    issue and publishes them on the print decision (DEV-2832). The module stores them in the one
    write of that answer and the receipt prints them as they came: in the order sealed, at the
    scale sealed, with the sign sealed.
    """

    def decided(self, order_lines=None, amounts=None, **decision):
        """An order fiscalised against efis's answer, its lines and amounts Odoo's own."""
        env = environment()
        opener = support.FakeOpener(
            (202, support.kosovo_document_response()), (200, support.print_decision(**decision)))
        amounts = amounts or {}
        record = order(
            env, company(env, opener=opener), lines=order_lines(env) if order_lines else None,
            payments=[payment(amount=amounts.get("amount_total", 23.6))], **amounts)
        record._metanow_fiscal_xk_fiscalise()
        return record, opener

    def test_the_figures_are_stored_in_the_one_write_of_the_decision(self):
        record, _ = self.decided()
        decision = record.writes[-1]
        self.assertIn(kosovo.TAX_GROUPS, decision)
        self.assertIn(kosovo.TOTALS, decision)
        self.assertIn(kosovo.VERDICT, decision)
        self.assertEqual(len(record.writes), 3, "queued, submitted, decided: nothing written apart")

    def test_several_rates_print_one_group_each_in_the_order_efis_sealed_them(self):
        # The lines are 18% then 8%; efis sealed the groups 8% then 18%. The receipt prints
        # efis's order and efis's amounts, not a grouping of the lines made here.
        groups = [
            support.kosovo_tax_group("8", "2.96", "0.24"),
            support.kosovo_tax_group("18", "9.58", "0.92"),
        ]
        record, _ = self.decided(
            order_lines=TaxLetterTests.lines, amounts={"amount_total": 34.4, "amount_tax": 4.4},
            lines=[{"taxLetter": support.kosovo_letter_for(rate)} for rate in ("18", "8")],
            taxGroups=groups, totals=support.kosovo_totals("12.54", "1.16", "13.70"))
        self.assertEqual(record._metanow_fiscal_xk_tax_groups(), [
            {"letter": support.kosovo_letter_for("8"), "rate": "8", "taxable": "2.96", "tax": "0.24"},
            {"letter": support.kosovo_letter_for("18"), "rate": "18", "taxable": "9.58", "tax": "0.92"},
        ])
        self.assertEqual(
            record._metanow_fiscal_xk_totals(), {"untaxed": "12.54", "tax": "1.16", "total": "13.70"},
            "efis's totals, not the order's 30.00 / 4.40 / 34.40")

    def test_an_exempt_group_prints_as_efis_sealed_it(self):
        exempt = support.kosovo_tax_group("0", "5.00", "0.00", letter="A")
        record, _ = self.decided(
            taxGroups=[exempt], totals=support.kosovo_totals("5.00", "0.00", "5.00"))
        self.assertEqual(
            record._metanow_fiscal_xk_tax_groups(),
            [{"letter": "A", "rate": "0", "taxable": "5.00", "tax": "0.00"}])
        self.assertEqual(record._metanow_fiscal_xk_totals()["tax"], "0.00")

    def test_the_scale_efis_sealed_is_kept_from_the_bytes_to_the_receipt(self):
        # 4.50 read through a float is 4.5. The amounts are read again from the bytes efis sent,
        # as Decimals, and stored as their text.
        record, _ = self.decided(
            taxGroups=[support.kosovo_tax_group("18", "4.50", "0.810")],
            totals=support.kosovo_totals("4.50", "0.810", "5.310"))
        self.assertEqual(
            record._metanow_fiscal_xk_tax_groups(),
            [{"letter": support.kosovo_letter_for("18"), "rate": "18", "taxable": "4.50", "tax": "0.810"}])
        self.assertEqual(
            record._metanow_fiscal_xk_totals(), {"untaxed": "4.50", "tax": "0.810", "total": "5.310"})
        for amount in record._metanow_fiscal_xk_totals().values():
            self.assertEqual(str(Decimal(amount)), amount)

    def test_a_return_prints_positive_as_efis_sealed_it(self):
        # Odoo's refund is negative; ATK's return coupon is sealed positive. The receipt prints
        # what was sealed, and this module turns no sign over in either direction.
        env = environment()
        _, original_line = sold(env)
        opener = support.FakeOpener(
            (202, support.kosovo_document_response(fiscalNumber="18")),
            (200, support.print_decision(fiscalNumber="18")))
        line = order_line(
            env, line_id=21, qty=-2.0, price_subtotal=-20.0, price_subtotal_incl=-23.6,
            refunded_orderline_id=original_line)
        record = order(env, company(env, opener=opener), lines=[line], id=43, amount_total=-23.6,
                       amount_tax=-3.6, payments=[payment(amount=-23.6)])
        record._metanow_fiscal_xk_fiscalise()
        self.assertEqual(record[kosovo.KIND], kosovo.RETURN)
        self.assertEqual(
            record._metanow_fiscal_xk_tax_groups(),
            [{"letter": support.kosovo_letter_for("18"), "rate": "18", "taxable": "20.00", "tax": "3.60"}])
        self.assertEqual(
            record._metanow_fiscal_xk_totals(), {"untaxed": "20.00", "tax": "3.60", "total": "23.60"})

    def test_a_cancellation_prints_its_figures_as_efis_sealed_them(self):
        # A cancellation is not issued from this till; its print decision is read like any
        # other, and its figures are printed as sealed, positive, never turned over.
        env = environment()
        opener = support.FakeOpener((200, support.print_decision(fiscalNumber="19")))
        record = order(env, company(env, opener=opener), amount_total=-23.6, amount_tax=-3.6)
        record.write({
            kosovo.DOCUMENT_ID: "2f1a8ec0-0000-4000-8000-000000000019",
            kosovo.KIND: kosovo.CANCEL,
            kosovo.STATE: outcome.SENT,
        })
        record.writes.clear()
        record._metanow_fiscal_xk_decide(sleep=lambda seconds: None)
        self.assertEqual(len(record.writes), 1)
        self.assertEqual(
            record._metanow_fiscal_xk_tax_groups(),
            [{"letter": support.kosovo_letter_for("18"), "rate": "18", "taxable": "20.00", "tax": "3.60"}])
        self.assertEqual(record._metanow_fiscal_xk_totals()["total"], "23.60")

    def test_a_refused_receipt_stores_no_figures_and_prints_no_block(self):
        record, _ = self.decided(
            verdict="refused", qr=None, registrationCode=None, lines=None, taxGroups=None, totals=None)
        self.assertNotIn(kosovo.TAX_GROUPS, record.writes[-1])
        self.assertNotIn(kosovo.TOTALS, record.writes[-1])
        self.assertEqual(record._metanow_fiscal_xk_tax_groups(), [])
        self.assertIsNone(record._metanow_fiscal_xk_totals())

    def test_an_efis_that_publishes_no_figures_gets_no_block_worked_out_for_it(self):
        # An efis older than DEV-2832 answers the letters and no groups. The lines carry their
        # letters and their amounts, and the receipt still prints no tax block: nothing here
        # adds them up instead.
        record, _ = self.decided(taxGroups=None, totals=None)
        self.assertEqual(
            [line[kosovo.LINE_TAX_LETTER] for line in record.lines], [support.kosovo_letter_for("18")])
        self.assertNotIn(kosovo.TAX_GROUPS, record.writes[-1])
        self.assertEqual(record._metanow_fiscal_xk_tax_groups(), [])
        self.assertIsNone(record._metanow_fiscal_xk_totals())

    def test_the_first_figures_stored_are_the_ones_a_copy_prints(self):
        record, _ = self.decided(verdict="offline", registrationCode=None)
        stored = record[kosovo.TAX_GROUPS]
        record.company_id._metanow_fiscal_client = lambda authenticated=True: EfisClient(
            "https://efis.example.invalid", credential="c-1", tenant="shembull",
            opener=support.FakeOpener((200, support.print_decision(
                taxGroups=[support.kosovo_tax_group("18", "20.00", "3.61")]))))
        record._metanow_fiscal_xk_decide(sleep=lambda seconds: None)
        self.assertEqual(record[kosovo.VERDICT], kosovo.FISCALISED)
        self.assertEqual(record[kosovo.TAX_GROUPS], stored)
        self.assertNotIn(kosovo.TAX_GROUPS, record.writes[-1])

    def test_the_module_sums_no_line_amount_for_the_printed_block(self):
        # The order's lines say 20.00 / 3.60 and efis sealed something else on purpose: what is
        # printed is efis's, so no client-side sum can stand in for it.
        record, _ = self.decided(
            taxGroups=[support.kosovo_tax_group("18", "1.00", "0.18")],
            totals=support.kosovo_totals("1.00", "0.18", "1.18"))
        self.assertEqual(record._metanow_fiscal_xk_tax_groups()[0]["taxable"], "1.00")
        self.assertEqual(record._metanow_fiscal_xk_totals()["total"], "1.18")


def sold(env, **overrides):
    """An order already fiscalised, as the original of a return."""
    owner = company(env)
    line = order_line(env, line_id=11)
    record = order(env, owner, lines=[line], id=41, **overrides)
    record.write({
        kosovo.FISCAL_NUMBER: "17",
        kosovo.SECURITY_CODE: "0123456789012345",
        kosovo.DOCUMENT_ID: "2f1a8ec0-0000-4000-8000-000000000017",
        kosovo.VERDICT: kosovo.FISCALISED,
        "lines": [(1, 11, {"metanow_fiscal_xk_index": 0})],
    })
    record.writes.clear()
    return record, line


class ReturnTests(unittest.TestCase):
    def refund_of(self, original_line, **answers):
        env = original_line.env
        opener = support.FakeOpener(*answers.pop("answers"))
        owner = company(env, opener=opener)
        line = order_line(
            env, line_id=21, qty=-2.0, price_subtotal=-20.0, price_subtotal_incl=-23.6,
            refunded_orderline_id=original_line)
        record = order(env, owner, lines=[line], id=43, amount_total=-23.6, amount_tax=-3.6,
                       payments=[payment(amount=-23.6)], **answers)
        return record, opener

    def test_a_refund_becomes_a_return_receipt_naming_the_original(self):
        env = environment()
        original, original_line = sold(env)
        record, opener = self.refund_of(original_line, answers=[
            (202, support.kosovo_document_response(fiscalNumber="18")),
            (200, support.print_decision(fiscalNumber="18"))])
        record._metanow_fiscal_xk_fiscalise()
        body = opener.requests[0]["body"]
        self.assertEqual(body["extension"]["kind"], kosovo.RETURN)
        self.assertEqual(body["extension"]["originalFiscalNumber"], "17")
        self.assertEqual(body["extension"]["originalSecurityCode"], "0123456789012345")
        self.assertEqual(body["extension"]["lines"][0]["originalLineIndex"], 0)
        self.assertEqual(body["lines"][0]["quantity"], "2", "a return sells a positive quantity")
        self.assertEqual(body["total"], "23.60")
        self.assertEqual(body["payments"], [{"method": "Cash", "amount": "23.60", "currency": "EUR"}])
        self.assertEqual(record[kosovo.KIND], kosovo.RETURN)

    def test_the_line_index_is_the_position_the_original_was_sent_in(self):
        env = environment()
        original, original_line = sold(env)
        self.assertEqual(original_line.metanow_fiscal_xk_index, 0)
        self.assertEqual(
            [line.metanow_fiscal_xk_index for line in original._metanow_fiscal_xk_fiscal_lines()], [0])

    def test_a_refund_of_a_receipt_efis_never_issued_is_refused(self):
        env = environment()
        owner = company(env)
        unfiscalised = order_line(env, line_id=31)
        order(env, owner, lines=[unfiscalised], id=44)
        record, opener = self.refund_of(unfiscalised, answers=[])
        with self.assertRaises(fake_odoo.UserError) as caught:
            record._metanow_fiscal_xk_fiscalise()
        self.assertIn("not fiscalised", str(caught.exception))
        self.assertEqual(opener.requests, [])

    def test_a_return_takes_back_one_original_receipt_only(self):
        env = environment()
        _, first = sold(env)
        second_env = environment()
        _, second = sold(second_env)
        owner = company(env)
        lines = [
            order_line(env, line_id=51, qty=-1.0, price_subtotal=-10.0, price_subtotal_incl=-11.8,
                       refunded_orderline_id=first),
            order_line(env, line_id=52, qty=-1.0, price_subtotal=-10.0, price_subtotal_incl=-11.8,
                       refunded_orderline_id=second),
        ]
        record = order(env, owner, lines=lines, id=45, amount_total=-23.6, amount_tax=-3.6)
        with self.assertRaises(fake_odoo.UserError) as caught:
            record._metanow_fiscal_xk_receipt()
        self.assertIn("one original receipt", str(caught.exception))


class CopyTests(unittest.TestCase):
    def printed(self, *answers):
        record, opener = till_order(*answers)
        record.metanow_fiscal_xk_document_id = "2f1a8ec0-0000-4000-8000-000000000017"
        record.metanow_fiscal_xk_number = "17"
        record.metanow_fiscal_xk_security_code = "0123456789012345"
        record.metanow_fiscal_xk_qr = support.KOSOVO_QR
        record.metanow_fiscal_xk_verdict = kosovo.FISCALISED
        record.writes.clear()
        return record, opener

    def test_a_copy_names_the_operator_and_is_written_once(self):
        record, opener = self.printed((200, support.receipt_copy(copy=2)))
        record.action_metanow_fiscal_xk_copy()
        asked = opener.requests[0]
        self.assertEqual(asked["method"], "POST")
        self.assertTrue(asked["url"].endswith(
            "/v1/documents/2f1a8ec0-0000-4000-8000-000000000017/copies"))
        self.assertEqual(asked["body"], {"operatorCode": "3"})
        self.assertEqual(len(record.writes), 1)
        self.assertEqual(record.metanow_fiscal_xk_copy_marker, "KOPJE E KUPONIT")
        self.assertEqual(record.metanow_fiscal_xk_copies, 2)
        self.assertEqual(record[kosovo.SECURITY_CODE], "0123456789012345")

    def test_a_receipt_that_was_never_printed_has_no_copy(self):
        record, opener = till_order()
        with self.assertRaises(fake_odoo.UserError):
            record.action_metanow_fiscal_xk_copy()
        self.assertEqual(opener.requests, [])


class GuardTests(unittest.TestCase):
    def fiscalised(self):
        env = environment()
        record = order(env, company(env))
        record.metanow_fiscal_xk_document_id = "2f1a8ec0-0000-4000-8000-000000000017"
        record.metanow_fiscal_xk_security_code = "0123456789012345"
        return record

    def test_a_fiscalised_receipt_is_never_deleted(self):
        record = self.fiscalised()
        with self.assertRaises(fake_odoo.UserError):
            record.unlink()
        self.assertEqual(record.base_calls, [])

    def test_a_stored_security_code_number_or_qr_is_never_overwritten(self):
        record = self.fiscalised()
        for field in (kosovo.SECURITY_CODE, kosovo.DOCUMENT_ID):
            with self.assertRaises(fake_odoo.UserError):
                record.write({field: "something else"})
        record.write({kosovo.SECURITY_CODE: "0123456789012345"})

    def test_nothing_happens_where_a_document_is_printed_before_it_is_registered(self):
        env = environment()
        opener = support.FakeOpener()
        owner = company(env, opener=opener, metanow_fiscal_profile=support.profile().to_json())
        record = order(env, owner)
        self.assertFalse(record._metanow_fiscal_xk_applies())
        record._metanow_fiscal_xk_fiscalise()
        self.assertEqual(opener.requests, [])
        self.assertEqual(record.writes, [])

    def test_nothing_happens_while_fiscalisation_is_off(self):
        env = environment()
        opener = support.FakeOpener()
        record = order(env, company(env, opener=opener, metanow_fiscal_enabled=False))
        record._metanow_fiscal_xk_fiscalise()
        self.assertEqual(opener.requests, [])
        self.assertEqual(record.writes, [])


class PosClientTests(unittest.TestCase):
    def test_the_till_is_given_what_the_receipt_prints(self):
        for field in (kosovo.FISCAL_NUMBER, kosovo.SECURITY_CODE, kosovo.REGISTRATION_CODE,
                      kosovo.QR, kosovo.VERDICT, kosovo.UNSENT, kosovo.COPY_MARKER,
                      kosovo.TAX_GROUPS, kosovo.TOTALS):
            self.assertIn(field, POS_FIELDS)

    def test_the_fields_are_added_to_the_ones_the_point_of_sale_already_loads(self):
        env = environment()
        record = order(env, company(env))
        self.assertEqual(record._load_pos_data_fields("config"), ["name"] + POS_FIELDS)

    def test_every_field_stays_every_field(self):
        # Odoo 20's pos.order loads every field into the till, which pos.load.mixin spells as an
        # empty list. Adding to it narrowed it to the fiscal fields alone, and the till could not
        # open an order with no lines (found by a till tour in a throwaway Odoo 20).
        env = environment()
        record = order(env, company(env))
        with mock.patch.object(fake_odoo.Model, "_load_pos_data_fields", return_value=[]):
            self.assertEqual(record._load_pos_data_fields("config"), [])
            self.assertEqual(ResCompany()._load_pos_data_fields("config"), [])

    def test_the_till_is_given_the_printed_figures_already_read_and_the_qr_image(self):
        # The till renders point_of_sale.pos_order_receipt from the order's values as plain data,
        # and that template reads no JSON text (DEV-2832 follow-up).
        for field in (PRINTED_TAX_GROUPS, PRINTED_TOTALS, QR_SRC):
            self.assertIn(field, POS_FIELDS)

    def test_the_printed_figures_are_the_stored_ones_read_back(self):
        env = environment()
        record = order(env, company(env))
        groups = '[{"letter": "E", "rate": "18", "taxable": "4.50", "tax": "0.81"}]'
        record.metanow_fiscal_xk_tax_groups = groups
        record.metanow_fiscal_xk_totals = '{"untaxed": "4.50", "tax": "0.81", "total": "5.31"}'
        record._compute_metanow_fiscal_xk_printed()
        self.assertEqual(record[PRINTED_TAX_GROUPS], record._metanow_fiscal_xk_tax_groups())
        self.assertEqual(record[PRINTED_TAX_GROUPS][0]["taxable"], "4.50")
        self.assertEqual(record[PRINTED_TOTALS], {"untaxed": "4.50", "tax": "0.81", "total": "5.31"})

    def test_a_receipt_efis_published_no_figures_for_is_given_none(self):
        # A list and a false value: the template tests the list's length and the totals' truth,
        # which read the same in Python and in the till's JavaScript.
        env = environment()
        record = order(env, company(env))
        record._compute_metanow_fiscal_xk_printed()
        self.assertEqual((record[PRINTED_TAX_GROUPS], record[PRINTED_TOTALS]), ([], None))

    def test_the_till_is_given_the_sef_identifier_and_the_template_the_block_is_written_in(self):
        self.assertEqual(
            ResCompany()._load_pos_data_fields("config"),
            ["name", "metanow_fiscal_xk_sef_identifier", "metanow_fiscal_authority_environment"])
        self.assertEqual(
            IrUiView()._get_xml_ids_to_load(),
            ["point_of_sale.pos_order_receipt", "metanow_fiscalization_pos.pos_receipt_fiscal_values_metanow_fiscal_xk"])


if __name__ == "__main__":
    unittest.main()
