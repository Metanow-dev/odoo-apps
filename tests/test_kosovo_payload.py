"""The Kosovo receipt builder, with no Odoo.

Every code it is tested against is read from spec/profiles/kosovo.json, through the country
profile efis serves, so no unit, category, rate, receipt kind or payment type is written here.
"""

import json
import unittest
from decimal import Decimal

import support
from metanow_fiscalization.efis import kosovo, money, outcome
from metanow_fiscalization.efis.client import EfisClient, Response
from metanow_fiscalization.efis.profile import Profile

EMPTY = {}


def build(**receipt):
    return kosovo.build(support.kosovo_receipt(**receipt), support.kosovo_config(), support.kosovo_profile())


def refusal(receipt=None, **config):
    with_config = support.kosovo_config(**config)
    try:
        kosovo.build(receipt or support.kosovo_receipt(), with_config, support.kosovo_profile())
    except kosovo.ReceiptInvalid as error:
        return "\n".join(error.problems)
    raise AssertionError("the receipt was not refused")


class KindTests(unittest.TestCase):
    def test_the_kinds_this_module_names_are_the_ones_atk_publishes(self):
        published = {entry["code"].lower() for entry in support.kosovo_spec()["couponTypes"]}
        self.assertEqual({kosovo.SALE, kosovo.RETURN, kosovo.CANCEL}, published)

    def test_an_unpublished_kind_is_refused(self):
        self.assertIn("efis does not know", refusal(support.kosovo_receipt(kind="credit_note")))


class BodyTests(unittest.TestCase):
    def test_every_property_is_one_the_openapi_document_publishes(self):
        document = support.kosovo_openapi()
        schemas = support.schema_properties(document, "SubmitDocumentRequest")
        body = build()
        self.assertLessEqual(set(body), schemas["SubmitDocumentRequest"])
        self.assertLessEqual(set(body["seller"]), schemas["PartyInput"])
        self.assertLessEqual(set(body["extension"]), schemas["DocumentExtensionInput"])
        for line in body["lines"]:
            self.assertLessEqual(set(line), schemas["LineInput"])
        for part in body["extension"]["lines"]:
            self.assertLessEqual(set(part), schemas["DocumentExtensionLineInput"])
        for payment in body["payments"]:
            self.assertLessEqual(set(payment), schemas["PaymentInput"])

    def test_a_sale_becomes_the_request_efis_publishes(self):
        body = build()
        self.assertEqual(body["clientReference"], "Order 0001-001-0001")
        self.assertEqual(body["total"], "23.60")
        self.assertEqual(body["extension"]["kind"], kosovo.SALE)
        self.assertEqual(body["extension"]["untaxedTotal"], "20.00")
        self.assertEqual(body["extension"]["taxTotal"], "3.60")
        self.assertEqual(body["lines"], [{
            "description": "Karrige",
            "unit": "CP",
            "quantity": "2",
            "unitPriceBeforeTax": "10.0000",
            "unitPriceAfterTax": "11.8000",
            "taxRate": "18",
            "itemCode": "K-1",
        }])
        self.assertEqual(body["extension"]["lines"], [
            {"category": "TT", "untaxedAmount": "20.00", "taxAmount": "3.60"}])
        self.assertEqual(body["payments"], [{"method": "Cash", "amount": "23.60", "currency": "EUR"}])

    def test_a_receipt_never_states_its_own_time(self):
        # Kosovo refuses one (issued_at_set_by_efis): efis dates a receipt from its own clock.
        self.assertNotIn("issuedAt", build())

    def test_a_receipt_names_no_buyer(self):
        # The coupon the authority receives carries no buyer, so the submission names none.
        body = build()
        self.assertNotIn("buyer", body)
        self.assertNotIn("buyerPresent", body)
        self.assertNotIn("buyerRequired", body)

    def test_the_registry_codes_are_the_tills_own(self):
        body = build()
        self.assertEqual(
            [body["businessUnitCode"], body["deviceCode"], body["operatorCode"], body["softwareCode"]],
            ["1", "2", "3", "4"])

    def test_a_code_atk_identifies_by_a_whole_number_is_refused_when_it_is_not_one(self):
        # efis's coupon builder refuses these after the number is spent, so they are refused here.
        self.assertIn("business unit code bb123bb123", refusal(business_unit_code="bb123bb123"))
        self.assertIn("device code 0", refusal(device_code="0"))
        self.assertIn("software code -4", refusal(software_code="-4"))
        self.assertIn("tax number K12345678L", refusal(tax_id="K12345678L"))
        self.assertIn("device code 2.0", refusal(device_code="2.0"))
        # The operator is not identified by a number: any code efis confirmed is sent as it is.
        self.assertEqual(kosovo.build(support.kosovo_receipt(), support.kosovo_config(operator_code="op-3"),
                                      support.kosovo_profile())["operatorCode"], "op-3")

    def test_a_whole_number_is_digits_only_and_not_zero(self):
        for value in ("1", "42", " 7 ", "9" * 19):
            self.assertTrue(kosovo.whole_number(value), value)
        for value in (None, "", "0", "00", "-1", "1.0", "1e3", "x1", "9" * 20):
            self.assertFalse(kosovo.whole_number(value), value)

    def test_the_sef_identifier_is_not_sent_but_is_required_to_print(self):
        # efis puts the certified identifier on the receipt from its own configuration; a till
        # never states it. It is still required here, because the receipt is printed by Odoo and
        # AI MF 01/2026 Art. 39 puts it on every receipt.
        self.assertNotIn("sefIdentifier", build())
        self.assertNotIn("sefIdentifier", build()["extension"])
        self.assertIn("SEF", refusal(sef_identifier=None))

    def test_the_unit_address_and_the_location_are_sent_because_the_receipt_prints_them(self):
        body = build()
        self.assertEqual(body["extension"]["location"], "Prishtinë")
        self.assertEqual(body["extension"]["businessUnitAddress"], "Rruga B 2, Prishtinë")
        self.assertIn("no location", refusal(location=None))
        self.assertIn("no address", refusal(business_unit_address=None))


class MappingTests(unittest.TestCase):
    def test_every_unit_atk_publishes_is_accepted(self):
        for unit in sorted(support.kosovo_profile().codes("lines.unit")):
            body = build(lines=[support.kosovo_line(unit=unit)])
            self.assertEqual(body["lines"][0]["unit"], unit)

    def test_every_category_atk_publishes_is_accepted(self):
        for category in sorted(support.kosovo_profile().codes("extension.lines.category")):
            body = build(lines=[support.kosovo_line(category=category)])
            self.assertEqual(body["extension"]["lines"][0]["category"], category)

    def test_the_profile_carries_all_of_atks_units_and_categories(self):
        spec = support.kosovo_spec()
        profile = support.kosovo_profile()
        self.assertEqual(len(profile.codes("lines.unit")), len(spec["units"]["values"]))
        # 53 categories, two of which ATK gives the same code (spec/profiles/kosovo.json marks
        # it pending). The wire value is the code, so the module can only know the codes.
        self.assertEqual(
            profile.codes("extension.lines.category"),
            {category["code"] for category in spec["categories"]["values"]})

    def test_an_unmapped_unit_refuses_the_sale_and_names_the_line(self):
        problems = refusal(support.kosovo_receipt(lines=[support.kosovo_line(unit=None)]))
        self.assertIn("Line 1", problems)
        self.assertIn("unit of measure", problems)

    def test_an_unmapped_category_refuses_the_sale(self):
        problems = refusal(support.kosovo_receipt(lines=[support.kosovo_line(category=None)]))
        self.assertIn("ATK category", problems)

    def test_a_unit_or_a_category_outside_the_published_list_is_refused(self):
        self.assertIn("unit XX", refusal(support.kosovo_receipt(lines=[support.kosovo_line(unit="XX")])))
        self.assertIn(
            "category XX", refusal(support.kosovo_receipt(lines=[support.kosovo_line(category="XX")])))

    def test_an_unmapped_tax_refuses_the_sale(self):
        self.assertIn(
            "VAT rate", refusal(support.kosovo_receipt(lines=[support.kosovo_line(tax_rate=None)])))

    def test_a_rate_outside_the_published_list_is_refused(self):
        receipt = support.kosovo_receipt(
            lines=[support.kosovo_line(tax_rate="20", tax=4.0, total=24.0)], total=24.0, tax=4.0,
            payments=[{"method": "Cash", "amount": 24.0}])
        self.assertIn("VAT rate 20", refusal(receipt))

    def test_every_rate_atk_publishes_is_accepted(self):
        for rate in sorted(support.kosovo_profile().codes("lines.taxRate"), key=int):
            tax = (Decimal("20") * Decimal(rate) / Decimal(100)).quantize(Decimal("0.01"))
            total = Decimal("20") + tax
            receipt = support.kosovo_receipt(
                lines=[support.kosovo_line(tax_rate=rate, tax=float(tax), total=float(total))],
                total=float(total), tax=float(tax),
                payments=[{"method": "Cash", "amount": float(total)}])
            body = kosovo.build(receipt, support.kosovo_config(), support.kosovo_profile())
            self.assertEqual(body["lines"][0]["taxRate"], rate)

    def test_an_exempt_line_carries_a_zero_rate_only(self):
        exempt = support.kosovo_line(exemption="type_1", tax_rate="18")
        self.assertIn("exempt from VAT", refusal(support.kosovo_receipt(lines=[exempt])))
        zero = support.kosovo_line(exemption="type_1", tax_rate="0", tax=0.0, total=20.0)
        body = kosovo.build(
            support.kosovo_receipt(lines=[zero], total=20.0, tax=0.0,
                                   payments=[{"method": "Cash", "amount": 20.0}]),
            support.kosovo_config(), support.kosovo_profile())
        self.assertEqual(body["lines"][0]["exemptionReason"], "type_1")

    def test_a_company_outside_vat_carries_no_vat(self):
        self.assertIn("not registered for VAT", refusal(issuer_in_vat=False))

    def test_an_unmapped_payment_method_refuses_the_sale(self):
        receipt = support.kosovo_receipt(payments=[{"method": None, "amount": 23.6}])
        self.assertIn("not mapped", refusal(receipt))

    def test_every_payment_type_atk_publishes_is_accepted(self):
        for method in sorted(support.kosovo_profile().codes("paymentMethods")):
            body = build(payments=[{"method": method, "amount": 23.6}])
            self.assertEqual(body["payments"][0]["method"], method)


class AmountTests(unittest.TestCase):
    def test_a_total_carries_the_decimals_the_profile_publishes(self):
        self.assertEqual(support.kosovo_profile().limit("totalDecimals"), 2)
        self.assertEqual(build()["total"], "23.60")

    def test_a_unit_price_carries_the_decimals_the_profile_publishes(self):
        self.assertEqual(support.kosovo_profile().limit("unitPriceDecimals"), 4)
        line = support.kosovo_line(quantity=3.0, untaxed=30.0, tax=5.4, total=35.4)
        body = build(lines=[line], total=35.4, untaxed=30.0, tax=5.4,
                     payments=[{"method": "Cash", "amount": 35.4}])
        self.assertEqual(body["lines"][0]["unitPriceAfterTax"], "11.8000")

    def test_an_amount_with_more_decimals_is_refused_not_rounded(self):
        receipt = support.kosovo_receipt(total=23.605, payments=[{"method": "Cash", "amount": 23.605}])
        self.assertIn("decimals", refusal(receipt))

    def test_a_unit_price_that_no_published_price_reproduces_is_refused(self):
        # Three thousand of something for one euro: no price of four decimals multiplies back
        # to it, so the receipt would print a unit price and a line value that disagree.
        line = support.kosovo_line(quantity=3000.0, untaxed=1.0, tax=0.0, total=1.0, tax_rate="0")
        receipt = support.kosovo_receipt(
            lines=[line], total=1.0, untaxed=1.0, tax=0.0,
            payments=[{"method": "Cash", "amount": 1.0}])
        self.assertIn("unit price", refusal(receipt))

    def test_a_line_whose_parts_do_not_add_up_is_refused(self):
        line = support.kosovo_line(untaxed=20.0, tax=3.6, total=24.0)
        self.assertIn("is not the line total", refusal(support.kosovo_receipt(lines=[line])))

    def test_lines_that_do_not_add_up_to_the_totals_are_refused(self):
        self.assertIn("do not add up", refusal(support.kosovo_receipt(total=24.0, tax=4.0)))

    def test_a_line_with_no_quantity_is_refused(self):
        self.assertIn(
            "quantity", refusal(support.kosovo_receipt(lines=[support.kosovo_line(quantity=0.0)])))

    def test_a_receipt_with_no_lines_is_refused(self):
        self.assertIn("has no lines", refusal(support.kosovo_receipt(lines=[])))

    def test_a_line_discount_is_carried_as_the_percentage_odoo_holds(self):
        body = build(lines=[support.kosovo_line(discount_percent=10.0)])
        self.assertEqual(body["lines"][0]["discountPercent"], "10")


class PaymentTests(unittest.TestCase):
    def test_the_change_comes_off_the_payment_it_came_out_of(self):
        body = build(payments=[{"method": "Cash", "amount": 30.0}], change=6.4)
        self.assertEqual(body["payments"], [{"method": "Cash", "amount": "23.60", "currency": "EUR"}])

    def test_payments_of_one_method_are_one_payment(self):
        body = build(payments=[{"method": "Cash", "amount": 20.0}, {"method": "Cash", "amount": 3.6}])
        self.assertEqual(body["payments"], [{"method": "Cash", "amount": "23.60", "currency": "EUR"}])

    def test_two_methods_stay_two_payments_in_the_order_they_were_taken(self):
        body = build(payments=[{"method": "CreditCard", "amount": 20.0}, {"method": "Cash", "amount": 3.6}])
        self.assertEqual([payment["method"] for payment in body["payments"]], ["CreditCard", "Cash"])

    def test_payments_that_do_not_add_up_to_the_total_are_refused(self):
        self.assertIn(
            "do not add up to the receipt's total", refusal(
                support.kosovo_receipt(payments=[{"method": "Cash", "amount": 20.0}])))

    def test_a_receipt_with_no_payment_is_refused(self):
        self.assertIn("payment method", refusal(support.kosovo_receipt(payments=[])))

    def test_the_currency_is_the_only_one_the_profile_publishes(self):
        self.assertEqual(build()["payments"][0]["currency"], "EUR")
        self.assertIn("EUR", refusal(support.kosovo_receipt(currency="ALL")))


def a_return(**overrides):
    values = dict(
        kind=kosovo.RETURN,
        original={"fiscal_number": "17", "security_code": "0123456789012345"},
        lines=[support.kosovo_line(original_line_index=0)],
    )
    values.update(overrides)
    return support.kosovo_receipt(**values)


class CorrectionTests(unittest.TestCase):
    def test_a_return_names_the_original_and_the_line_it_takes_back(self):
        body = kosovo.build(a_return(), support.kosovo_config(), support.kosovo_profile())
        self.assertEqual(body["extension"]["kind"], kosovo.RETURN)
        self.assertEqual(body["extension"]["originalFiscalNumber"], "17")
        self.assertEqual(body["extension"]["originalSecurityCode"], "0123456789012345")
        self.assertEqual(body["extension"]["lines"][0]["originalLineIndex"], 0)
        self.assertEqual(body["lines"][0]["quantity"], "2", "a return sells a positive quantity")

    def test_a_return_without_the_originals_security_code_is_refused(self):
        self.assertIn("NUIKF", refusal(a_return(original={"fiscal_number": "17"})))

    def test_a_return_without_the_originals_number_is_refused(self):
        self.assertIn(
            "original receipt's number", refusal(a_return(original={"security_code": "0123456789012345"})))

    def test_a_return_whose_line_names_no_original_line_is_refused(self):
        self.assertIn(
            "of the original receipt", refusal(a_return(lines=[support.kosovo_line(original_line_index=None)])))

    def test_two_lines_may_not_take_back_the_same_line_of_the_original(self):
        lines = [
            support.kosovo_line(original_line_index=0, quantity=1.0, untaxed=10.0, tax=1.8, total=11.8),
            support.kosovo_line(original_line_index=0, quantity=1.0, untaxed=10.0, tax=1.8, total=11.8),
        ]
        self.assertIn("named twice", refusal(a_return(lines=lines)))

    def test_a_sale_names_no_original(self):
        self.assertIn(
            "names no original receipt",
            refusal(support.kosovo_receipt(original={"fiscal_number": "17", "security_code": "x"})))
        self.assertIn(
            "takes back no line",
            refusal(support.kosovo_receipt(lines=[support.kosovo_line(original_line_index=0)])))

    def test_a_cancellation_states_its_reason_and_only_a_cancellation_does(self):
        cancel = a_return(kind=kosovo.CANCEL, cancellation_reason="Gabim i operatorit")
        body = kosovo.build(cancel, support.kosovo_config(), support.kosovo_profile())
        self.assertEqual(body["extension"]["cancellationReason"], "Gabim i operatorit")
        self.assertIn("states its reason", refusal(a_return(kind=kosovo.CANCEL)))
        self.assertIn(
            "Only a cancellation receipt", refusal(support.kosovo_receipt(cancellation_reason="x")))


class ProfileTests(unittest.TestCase):
    def test_a_country_that_prints_before_it_registers_has_no_receipt_to_build(self):
        document = support.kosovo_profile_document()
        document["flags"] = {}
        self.assertIn(
            "before they are printed",
            refusal_with(support.kosovo_receipt(), support.kosovo_config(), Profile(document)))

    def test_a_profile_that_publishes_no_decimals_builds_nothing(self):
        document = support.kosovo_profile_document()
        document["limits"] = {}
        self.assertIn(
            "decimals",
            refusal_with(support.kosovo_receipt(), support.kosovo_config(), Profile(document)))

    def test_no_profile_at_all_builds_nothing(self):
        self.assertIn("country profile", refusal_with(support.kosovo_receipt(), support.kosovo_config(), None))

    def test_an_unpaired_company_builds_nothing(self):
        self.assertIn("not paired", refusal(client_system=None))


def refusal_with(receipt, config, profile):
    try:
        kosovo.build(receipt, config, profile)
    except kosovo.ReceiptInvalid as error:
        return "\n".join(error.problems)
    raise AssertionError("the receipt was not refused")


class AnswerTests(unittest.TestCase):
    def test_a_submission_is_one_set_of_values(self):
        values = kosovo.submission_values(EMPTY, Response(202, support.kosovo_document_response()))
        self.assertEqual(values[kosovo.DOCUMENT_ID], "2f1a8ec0-0000-4000-8000-000000000017")
        self.assertEqual(values[kosovo.FISCAL_NUMBER], "17")
        self.assertEqual(values[kosovo.SECURITY_CODE], "0123456789012345")
        self.assertEqual(values[kosovo.STATE], outcome.SENT)
        self.assertIs(values[kosovo.ERROR], False)

    def test_a_refusal_is_terminal_and_a_lost_credential_parks(self):
        refused = kosovo.submission_values(
            EMPTY, Response(422, {"code": "document_invalid", "retryable": False}))
        self.assertEqual(refused[kosovo.STATE], outcome.REFUSED)
        for status in (401, 403):
            parked = kosovo.submission_values(EMPTY, Response(status, {"code": "unauthorised"}))
            self.assertEqual(parked[kosovo.STATE], outcome.PARKED)

    def test_nothing_is_written_while_a_retry_is_in_order(self):
        for answer in (Response(429, {"code": "rate_limited", "retryable": True}), Response(502, None)):
            values = kosovo.submission_values(EMPTY, answer)
            self.assertNotIn(kosovo.STATE, values, answer)

    def test_a_fiscalised_decision_is_what_the_till_prints(self):
        values = kosovo.decision_values(EMPTY, Response(200, support.print_decision()))
        self.assertEqual(values[kosovo.VERDICT], kosovo.FISCALISED)
        self.assertEqual(values[kosovo.QR], support.KOSOVO_QR)
        self.assertEqual(values[kosovo.FISCAL_NUMBER], "17")
        self.assertEqual(values[kosovo.REGISTRATION_CODE], "d9b0b4a1-0000-4000-8000-000000000001")
        self.assertEqual(values[kosovo.STATE], outcome.REGISTERED)
        self.assertEqual(values[kosovo.UNSENT], 0)

    def test_an_offline_decision_prints_the_receipt_and_counts_what_is_unsent(self):
        answer = support.print_decision(verdict="offline", registrationCode=None, unsent=4)
        values = kosovo.decision_values(EMPTY, Response(200, answer))
        self.assertEqual(values[kosovo.VERDICT], kosovo.OFFLINE)
        self.assertEqual(values[kosovo.UNSENT], 4)
        self.assertEqual(values[kosovo.STATE], outcome.SENT)
        self.assertIn(values[kosovo.VERDICT], kosovo.PRINTABLE)

    def test_a_wait_leaves_the_receipt_where_it_was(self):
        answer = support.print_decision(verdict="wait", registrationCode=None, retryAfterSeconds=9)
        values = kosovo.decision_values(EMPTY, Response(200, answer))
        self.assertEqual(values[kosovo.VERDICT], kosovo.WAIT)
        self.assertNotIn(kosovo.STATE, values)
        self.assertNotIn(values[kosovo.VERDICT], kosovo.PRINTABLE)

    def test_a_refused_receipt_is_never_printed_as_a_fiscal_document(self):
        answer = support.print_decision(verdict="refused", qr=None, registrationCode=None,
                                        reason="The authority refused it.")
        values = kosovo.decision_values(EMPTY, Response(200, answer))
        self.assertEqual(values[kosovo.VERDICT], kosovo.REFUSED)
        self.assertEqual(values[kosovo.STATE], outcome.REJECTED)
        self.assertNotIn(kosovo.QR, values)
        self.assertNotIn(values[kosovo.VERDICT], kosovo.PRINTABLE)

    def test_the_letter_is_read_under_the_name_the_openapi_document_publishes(self):
        schemas = support.schema_properties(support.kosovo_openapi(), "PrintDecisionResponse")
        self.assertIn("lines", schemas["PrintDecisionResponse"])
        self.assertIn("taxLetter", schemas["PrintDecisionLine"])

    def test_the_lines_vat_letters_are_read_from_the_decision(self):
        # The receipt prints its tax groups per VAT letter, and which letter a rate carries is
        # the authority's table: efis answers the letter per line and this module reads it,
        # keeping no copy of the table (DEV-2813).
        letters = [entry["letter"] for entry in support.kosovo_spec()["taxLetters"]]
        answer = support.print_decision(lines=[{"taxLetter": letter} for letter in letters])
        self.assertEqual(kosovo.tax_letters(Response(200, answer)), letters)

    def test_a_decision_that_names_no_line_names_no_letter(self):
        for body in (support.print_decision(lines=None), support.print_decision(lines=[])):
            self.assertEqual(kosovo.tax_letters(Response(200, body)), [])
        self.assertEqual(kosovo.tax_letters(None), [])

    def test_a_line_with_no_letter_gets_none_and_never_a_default(self):
        answer = support.print_decision(lines=[{"taxLetter": None}, {}, {"taxLetter": "  "}])
        self.assertEqual(kosovo.tax_letters(Response(200, answer)), [None, None, None])

    def test_a_decision_never_replaces_a_stored_security_code(self):
        stored = {kosovo.SECURITY_CODE: "0123456789012345"}
        with self.assertRaises(outcome.SecurityCodeConflict):
            kosovo.decision_values(stored, Response(200, support.print_decision(securityCode="9" * 16)))

    def test_a_copy_carries_the_receipt_as_it_was_issued_and_the_words_a_copy_prints(self):
        stored = {kosovo.SECURITY_CODE: "0123456789012345", kosovo.FISCAL_NUMBER: "17",
                  kosovo.QR: support.KOSOVO_QR}
        values = kosovo.copy_values(stored, Response(200, support.receipt_copy(copy=2)))
        self.assertEqual(values[kosovo.COPIES], 2)
        self.assertEqual(values[kosovo.COPY_MARKER], "KOPJE E KUPONIT")
        self.assertEqual(values[kosovo.VERDICT], kosovo.FISCALISED)
        self.assertNotIn(kosovo.SECURITY_CODE, values, "the stored code is not written again")

    def test_a_copy_of_an_offline_receipt_is_also_offline(self):
        values = kosovo.copy_values(EMPTY, Response(200, support.receipt_copy(offline=True)))
        self.assertEqual(values[kosovo.VERDICT], kosovo.OFFLINE)

    def test_the_wait_efis_asked_for_is_the_wait_the_till_takes(self):
        self.assertEqual(kosovo.retry_after(Response(200, support.print_decision(retryAfterSeconds=9))), 9)
        self.assertEqual(kosovo.retry_after(Response(200, support.print_decision(retryAfterSeconds=0))), 1)
        self.assertEqual(kosovo.retry_after(Response(200, support.print_decision(retryAfterSeconds=900))), 15)
        self.assertEqual(kosovo.retry_after(Response(200, support.print_decision())), 1)

    def test_accepted_is_not_settled(self):
        self.assertEqual(outcome.odoo_state("accepted"), outcome.REGISTERED)
        self.assertNotEqual(outcome.odoo_state("accepted"), "settled")


def raw_decision(**overrides):
    """A print decision as efis sends it: the bytes, with each amount at its sealed scale."""
    raw = support.json_bytes(support.print_decision(**overrides))
    # The parsed body is the client's, through float, as EfisClient builds it.
    return Response(200, json.loads(raw), raw=raw)


class PrintedFiguresTests(unittest.TestCase):
    """The tax groups and totals efis read from the sealed coupon, read exactly (DEV-2832)."""

    def test_they_are_read_under_the_names_the_openapi_document_publishes(self):
        schemas = support.schema_properties(support.kosovo_openapi(), "PrintDecisionResponse")
        self.assertLessEqual({"taxGroups", "totals"}, schemas["PrintDecisionResponse"])
        self.assertEqual(
            {"taxLetter", "taxRate", "taxableAmount", "taxAmount"}, schemas["PrintDecisionTaxGroup"])
        self.assertEqual({"untaxed", "tax", "total"}, schemas["PrintDecisionTotals"])

    def test_the_amounts_keep_the_scale_and_the_order_efis_sealed(self):
        groups, totals = kosovo.printed_figures(raw_decision(
            taxGroups=[support.kosovo_tax_group("8", "2.96", "0.24"),
                       support.kosovo_tax_group("18", "4.50", "0.81")],
            totals=support.kosovo_totals("7.46", "1.05", "8.51")))
        self.assertEqual(kosovo.stored_tax_groups(groups), [
            {"letter": support.kosovo_letter_for("8"), "rate": "8", "taxable": "2.96", "tax": "0.24"},
            {"letter": support.kosovo_letter_for("18"), "rate": "18", "taxable": "4.50", "tax": "0.81"},
        ])
        self.assertEqual(kosovo.stored_totals(totals), {"untaxed": "7.46", "tax": "1.05", "total": "8.51"})

    def test_a_number_read_through_a_float_is_not_trusted(self):
        # The parsed body went through float, where 4.50 is 4.5: without the bytes it came as, an
        # amount sent as a JSON number cannot be printed as sealed, and nothing is printed.
        floats = support.print_decision(
            taxGroups=[{"taxLetter": "E", "taxRate": 18, "taxableAmount": 4.5, "taxAmount": 0.81}],
            totals={"untaxed": 4.5, "tax": 0.81, "total": 5.31})
        self.assertEqual(kosovo.printed_figures(Response(200, floats)), (None, None))

    def test_an_amount_sent_as_text_is_kept_as_it_was_sent(self):
        # The OpenAPI document lets efis send an amount as a string of its pattern.
        groups, totals = kosovo.printed_figures(Response(200, support.print_decision(
            taxGroups=[{"taxLetter": "D", "taxRate": "8", "taxableAmount": "2.960", "taxAmount": "0.24"}],
            totals={"untaxed": "2.960", "tax": "0.24", "total": "3.200"})))
        self.assertEqual(kosovo.stored_tax_groups(groups)[0]["taxable"], "2.960")
        self.assertEqual(kosovo.stored_totals(totals)["total"], "3.200")

    def test_a_sign_is_printed_as_efis_sealed_it_and_never_turned_over(self):
        groups, totals = kosovo.printed_figures(Response(200, support.print_decision(
            taxGroups=[{"taxLetter": "E", "taxRate": "18", "taxableAmount": "-20.00", "taxAmount": "-3.60"}],
            totals={"untaxed": "-20.00", "tax": "-3.60", "total": "-23.60"})))
        self.assertEqual(kosovo.stored_tax_groups(groups)[0]["taxable"], "-20.00")
        self.assertEqual(kosovo.stored_totals(totals)["total"], "-23.60")

    def test_figures_that_cannot_be_printed_as_they_came_are_not_printed(self):
        for groups in ([{"taxRate": "18", "taxableAmount": "1.00", "taxAmount": "0.18"}],
                       [{"taxLetter": "E", "taxRate": "18", "taxableAmount": "1,00", "taxAmount": "0.18"}],
                       [{"taxLetter": "E", "taxRate": "18", "taxableAmount": True, "taxAmount": "0.18"}],
                       ["E"], []):
            with self.subTest(groups=groups):
                self.assertIsNone(kosovo.printed_figures(Response(200, support.print_decision(
                    taxGroups=groups)))[0])
        self.assertIsNone(kosovo.printed_figures(Response(200, support.print_decision(
            totals={"untaxed": "1.00", "tax": "0.18"})))[1])

    def test_a_decision_without_figures_has_none(self):
        for overrides in ({"taxGroups": None, "totals": None}, {}):
            body = support.print_decision()
            for name in ("taxGroups", "totals"):
                body.pop(name)
            body.update(overrides)
            with self.subTest(overrides=overrides):
                self.assertEqual(kosovo.printed_figures(Response(200, body)), (None, None))
        self.assertEqual(kosovo.printed_figures(None), (None, None))
        self.assertEqual(kosovo.printed_figures(Response(200, None, raw=b"not json")), (None, None))

    def test_a_printable_decision_carries_its_figures_into_the_one_write(self):
        values = kosovo.decision_values(EMPTY, raw_decision())
        self.assertEqual(kosovo.stored_totals(values[kosovo.TOTALS]),
                         {"untaxed": "20.00", "tax": "3.60", "total": "23.60"})
        self.assertIn(kosovo.TAX_GROUPS, values)

    def test_a_refused_or_waiting_decision_stores_no_figures(self):
        for verdict in (kosovo.REFUSED, kosovo.WAIT):
            with self.subTest(verdict=verdict):
                values = kosovo.decision_values(EMPTY, raw_decision(verdict=verdict))
                self.assertNotIn(kosovo.TAX_GROUPS, values)
                self.assertNotIn(kosovo.TOTALS, values)

    def test_stored_figures_are_not_replaced(self):
        stored = {kosovo.TAX_GROUPS: '[{"letter":"E"}]', kosovo.TOTALS: '{"untaxed":"1"}'}
        values = kosovo.decision_values(stored, raw_decision())
        self.assertNotIn(kosovo.TAX_GROUPS, values)
        self.assertNotIn(kosovo.TOTALS, values)

    def test_what_is_stored_reads_back_empty_when_it_is_not_figures(self):
        for text in (None, False, "", "not json", "{}", '[{"rate":"8"}]'):
            with self.subTest(text=text):
                self.assertEqual(kosovo.stored_tax_groups(text), [])
                self.assertIsNone(kosovo.stored_totals(text))

    def test_the_client_keeps_the_bytes_efis_sent(self):
        opener = support.FakeOpener((200, support.print_decision()))
        client = EfisClient("https://efis.example.invalid", credential="c", tenant="t", opener=opener)
        response = client.get_print_decision("2f1a8ec0-0000-4000-8000-000000000017")
        self.assertEqual(response.raw, support.json_bytes(support.print_decision()))
        self.assertIn(b'"taxableAmount": 20.00', response.raw)


class MoneyTests(unittest.TestCase):
    def test_the_invoice_rounding_rule_is_untouched(self):
        self.assertEqual(money.format_money(Decimal("240")), "240.00")
        self.assertEqual(money.round_cents(Decimal("0.125")), Decimal("0.13"))


if __name__ == "__main__":
    unittest.main()
