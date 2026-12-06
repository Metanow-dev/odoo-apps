"""An Odoo point-of-sale sale as efis's Kosovo receipt.

The input is plain values the model layer reads from pos.order, so this file is tested without
Odoo. The output uses only property names published in spec/openapi/v1.json
(SubmitDocumentRequest, its nested inputs and DocumentExtensionInput); a test checks every key
against that file, and every code it checks against is read from the country profile efis
served (GET /v1/profiles/XK), never written here.

Three things about Kosovo decide the shape of this file.

The receipt reaches the authority before it is printed (the profile's sendBeforePrint flag), so
the till submits the receipt and then asks what it may print. The answer is efis's: print it
fiscalised, print it marked offline, wait, or do not print it as a fiscal document at all. This
module never decides that itself, and it never prints a receipt efis refused.

efis computes no amount for a Kosovo receipt. ATK's reference material does not show how to
calculate tax, so each line states its untaxed amount and its tax and the receipt states its
totals; efis checks they add up and refuses them otherwise. Everything that would make efis
refuse for a reason this module can see is refused here, while the order is still being
registered, so no number is spent on it.

A Kosovo receipt carries no buyer and states no time of its own: efis dates it from its own
clock, and a receipt that states issuedAt without a special block is refused
(issued_at_set_by_efis). Neither is sent from here.
"""

import json
import re
from decimal import ROUND_HALF_UP, Decimal

from . import money, outcome
from .profile import (
    CATEGORIES,
    CURRENCIES,
    PAYMENT_METHODS,
    RECEIPT_KINDS,
    SEND_BEFORE_PRINT,
    TAX_RATES,
    TOTAL_DECIMALS,
    UNIT_PRICE_DECIMALS,
    UNITS,
)

# The kinds of receipt, as the profile's extension.kind enumeration publishes them. They are
# named here only because the rules differ per kind (a cancellation states why the sale was
# cancelled); a test reads the enumeration and fails if a name here is not one of its codes.
SALE = "sale"
RETURN = "return"
CANCEL = "cancel"

# What efis may answer when the till asks what to print (PrintDecisionResponse.verdict).
WAIT = "wait"
FISCALISED = "fiscalised"
OFFLINE = "offline"
REFUSED = "refused"

# The verdicts that mean a receipt is printed. A receipt marked offline is a fiscal receipt the
# authority has not acknowledged yet; efis keeps sending it inside the legal window.
PRINTABLE = (FISCALISED, OFFLINE)

# Odoo fields on pos.order. Separate from the invoice fields: a point-of-sale receipt and an
# invoice are different records with different lives.
DOCUMENT_ID = "metanow_fiscal_xk_document_id"
STATE = "metanow_fiscal_xk_state"
EFIS_STATE = "metanow_fiscal_xk_efis_state"
FISCAL_NUMBER = "metanow_fiscal_xk_number"
SECURITY_CODE = "metanow_fiscal_xk_security_code"
REGISTRATION_CODE = "metanow_fiscal_xk_registration_code"
QR = "metanow_fiscal_xk_qr"
VERDICT = "metanow_fiscal_xk_verdict"
UNSENT = "metanow_fiscal_xk_unsent"
COPY_MARKER = "metanow_fiscal_xk_copy_marker"
COPIES = "metanow_fiscal_xk_copies"
KIND = "metanow_fiscal_xk_kind"
ERROR = "metanow_fiscal_xk_error"

# On pos.order.line: the VAT letter efis answered for that line. The letter-to-rate table is a
# legal table and stays in efis's country profile, so this field holds what efis said and this
# module derives nothing (DEV-2813).
LINE_TAX_LETTER = "metanow_fiscal_xk_tax_letter"

# On pos.order: the receipt's totals per VAT letter and its totals, as efis read them from the
# coupon it sealed at issue (PrintDecisionResponse.taxGroups and .totals, DEV-2832). Each is
# stored as JSON text whose amounts are strings at the scale they were sealed at, so 4.50 stays
# 4.50; the printed tax block is these values and nothing this module adds up.
TAX_GROUPS = "metanow_fiscal_xk_tax_groups"
TOTALS = "metanow_fiscal_xk_totals"

# Once one of these holds a value it never changes: the receipt's identity and its seal. The QR
# is sealed when the receipt is issued and is the same in every copy of it.
WRITE_ONCE = (DOCUMENT_ID, FISCAL_NUMBER, SECURITY_CODE, QR)

# efis's DocumentResponse property -> Odoo field. A Kosovo receipt has no verification URL of
# Albania's shape: what the citizen scans is the QR the print decision carries.
_RESPONSE_FIELDS = (
    ("id", DOCUMENT_ID),
    ("fiscalNumber", FISCAL_NUMBER),
    ("securityCode", SECURITY_CODE),
    ("registrationCode", REGISTRATION_CODE),
)

# PrintDecisionResponse -> Odoo field.
_DECISION_FIELDS = _RESPONSE_FIELDS[1:] + (("qr", QR),)

# ReceiptCopyResponse -> Odoo field.
_COPY_FIELDS = (
    ("fiscalNumber", FISCAL_NUMBER),
    ("securityCode", SECURITY_CODE),
    ("registrationCode", REGISTRATION_CODE),
    ("qr", QR),
    ("marker", COPY_MARKER),
)


# On account.move: an invoice issued as a receipt (the Point of Sale add-on's fields). Its number,
# NUIKF and ATK transaction id go into the invoice's own fiscal fields (outcome.FISCAL_NUMBER,
# SECURITY_CODE, REGISTRATION_CODE); the QR, the print decision, the receipt's kind and its
# printed figures are a receipt's alone, and carry the names they carry on a till's order, so the
# figures are read and printed by the same code (TAX_GROUPS, TOTALS, KIND below).
INVOICE_QR = "metanow_fiscal_xk_qr"
INVOICE_VERDICT = "metanow_fiscal_xk_verdict"

_INVOICE_DECISION_FIELDS = (
    ("fiscalNumber", outcome.FISCAL_NUMBER),
    ("securityCode", outcome.SECURITY_CODE),
    ("registrationCode", outcome.REGISTRATION_CODE),
    ("qr", INVOICE_QR),
)
INVOICE_WRITE_ONCE = outcome.WRITE_ONCE + (INVOICE_QR,)


def _error_text(response):
    """efis's PlatformError as a receipt stores it: `code: detail (correlation ...)`.

    The code stands before the first colon, which is how the Kosovo till reads a stored
    refusal back (metanow_fiscalization_pos/paper.py, explain).
    """
    body = response.body if isinstance(response.body, dict) else {}
    code = body.get("code") or f"http_{response.status}"
    detail = body.get("detail")
    correlation = body.get("correlationId")
    text = str(code)
    if detail:
        text += f": {detail}"
    if correlation:
        text += f" (correlation {correlation})"
    return text


NAMES = outcome.FieldNames(_RESPONSE_FIELDS, STATE, EFIS_STATE, ERROR, WRITE_ONCE, describe=_error_text)


class Problem(str):
    """One reason efis would refuse a receipt: its English text, and what that text was made of.

    The text is English, Odoo's source language, and reads as a plain string. `template` and
    `values` are kept beside it because this file knows no reader and no language: the Kosovo
    add-on, which is the one that says these to a cashier, looks the template up in its own
    translations and fills it with the same values (DEV-2585). Every template is a literal
    `Problem(...)` here, so the add-on's catalogue test can find each one.
    """

    def __new__(cls, template, **values):
        problem = super().__new__(cls, template % values if values else template)
        problem.template = template
        problem.values = values
        return problem


class ReceiptInvalid(ValueError):
    def __init__(self, problems):
        super().__init__("\n".join(problems))
        self.problems = list(problems)


def _text(value):
    if value is None or value is False:
        return None
    text = str(value).strip()
    return text or None


def _put(target, key, value):
    if value is not None:
        target[key] = value


def _step(places):
    return Decimal(1).scaleb(-places)


def _scaled(value, places):
    """An amount at no more than the decimals the profile publishes, refused never rounded.

    A float read back from Odoo can differ from its exact value in the last binary digit, as it
    can for an invoice (money.FLOAT_NOISE); anything further away than that is not an amount of
    this many decimals and is refused.
    """
    amount = money.to_decimal(value)
    rounded = amount.quantize(_step(places), rounding=ROUND_HALF_UP)
    if abs(amount - rounded) > money.FLOAT_NOISE:
        raise money.NotExact(f"{value!r} has more than {places} decimals")
    return rounded


def _plain(amount):
    """An amount as a string with its decimals, never an exponent and never trimmed."""
    return format(amount, "f")


def _unit_price(line_amount, quantity, places, total_places):
    """The unit price at the published decimals that reproduces the line's amount exactly.

    efis does not derive a Kosovo line's amount from its unit price, but the receipt prints
    both, and a price that does not multiply back to the printed value is wrong on paper. So a
    line whose amount no price of this many decimals reproduces is refused before issuing.
    """
    if quantity == 0:
        raise money.NotExact("a line with no quantity has no unit price")
    price = (line_amount / quantity).quantize(_step(places), rounding=ROUND_HALF_UP)
    if (quantity * price).quantize(_step(total_places), rounding=ROUND_HALF_UP) != line_amount:
        raise money.NotExact(f"{line_amount} is not {quantity} times a {places}-decimal price")
    return price


# ATK identifies the business, its branch, its point of sale and the software by a positive
# whole number (models.proto PosCoupon.BusinessId, BranchId, PosId, ApplicationId; efis's coupon
# builder refuses anything else). efis takes the receipt and spends its number before that
# refusal, so a code that is not one is refused here, before anything is sent.
_WHOLE_NUMBER = re.compile(r"[0-9]{1,19}")


def whole_number(value):
    """True for a positive whole number as ATK identifies a business, a branch, a point of sale
    or the software: digits only, at most nineteen of them, and not zero."""
    text = _text(value)
    return bool(text and _WHOLE_NUMBER.fullmatch(text) and int(text) > 0)


def kinds(profile):
    """The receipt kinds efis publishes for the country, as it publishes them."""
    return profile.codes(RECEIPT_KINDS) if profile is not None else frozenset()


def build(receipt, config, profile):
    """Return the request body for POST /v1/documents, or raise ReceiptInvalid with every problem."""
    problems = []
    if profile is None:
        raise ReceiptInvalid([
            Problem("efis's country profile has not been fetched yet; run the configuration check."),
        ])
    if not profile.has_flag(SEND_BEFORE_PRINT):
        raise ReceiptInvalid([
            Problem("efis does not say this country's receipts are sent before they are printed."),
        ])

    unit_places = profile.limit(UNIT_PRICE_DECIMALS)
    total_places = profile.limit(TOTAL_DECIMALS)
    if unit_places is None or total_places is None:
        raise ReceiptInvalid([
            Problem("The country profile does not publish how many decimals an amount carries."),
        ])

    for name, label in (
        ("client_system", Problem("The company is not paired with efis.")),
        ("tax_id", Problem("The company has no tax number.")),
        ("seller_name", Problem("The company has no name.")),
        ("business_unit_code", Problem("The point of sale has no business unit code.")),
        ("device_code", Problem("The point of sale has no device code.")),
        ("operator_code", Problem("The operator code is missing.")),
        ("software_code", Problem("The software code is missing.")),
        ("location", Problem("The point of sale has no location.")),
        ("business_unit_address", Problem("The point of sale has no address; it is printed on every receipt.")),
        ("sef_identifier", Problem("The SEF identifier is missing; it is printed on every receipt.")),
    ):
        if not _text(config.get(name)):
            problems.append(label)

    problems.extend(_registry_numbers(config))

    issuer_in_vat = config.get("issuer_in_vat")
    if issuer_in_vat not in (True, False):
        problems.append(Problem("Choose whether the company is registered for VAT."))

    reference = _text(receipt.get("reference"))
    if not reference:
        problems.append(Problem("The order has no number."))

    published = kinds(profile)
    kind = _text(receipt.get("kind"))
    if kind not in published:
        problems.append(Problem(
            "efis does not know the receipt kind %(kind)s (%(published)s).",
            kind=kind, published=", ".join(sorted(published))))
        kind = None
    corrective = bool(kind) and profile.flag(RECEIPT_KINDS, kind, "requiresReference")

    original = receipt.get("original") or {}
    original_number = _text(original.get("fiscal_number"))
    original_code = _text(original.get("security_code"))
    if corrective:
        if not original_number or not original_number.isdigit() or int(original_number) == 0:
            problems.append(Problem("A return or a cancellation names the original receipt's number."))
        if not original_code:
            problems.append(Problem("A return or a cancellation names the original receipt's NUIKF."))
    elif original_number or original_code:
        problems.append(Problem("A sale names no original receipt."))

    reason = _text(receipt.get("cancellation_reason"))
    if kind == CANCEL and not reason:
        problems.append(Problem("A cancellation receipt states its reason."))
    if kind != CANCEL and reason:
        problems.append(Problem("Only a cancellation receipt states a reason."))

    currency = _text(receipt.get("currency"))
    currencies = profile.codes(CURRENCIES)
    if currency not in currencies:
        problems.append(Problem(
            "A Kosovo receipt is written in %(currencies)s, not in %(currency)s.",
            currencies=", ".join(sorted(currencies)), currency=currency))

    lines = []
    extension_lines = []
    untaxed_sum = Decimal(0)
    tax_sum = Decimal(0)
    total_sum = Decimal(0)
    source_lines = receipt.get("lines") or []
    if not source_lines:
        problems.append(Problem("The order has no lines."))
    seen_indexes = set()
    for number, line in enumerate(source_lines, start=1):
        built, part, line_problems, amounts = _line(
            number, line, config, profile, corrective, unit_places, total_places)
        problems.extend(line_problems)
        if part is not None and part.get("originalLineIndex") is not None:
            index = part["originalLineIndex"]
            if index in seen_indexes:
                problems.append(Problem(
                    "Line %(line)s: line %(index)s of the original is named twice; merge them into one line.",
                    line=number, index=index))
            seen_indexes.add(index)
        if built is not None:
            lines.append(built)
            extension_lines.append(part)
            untaxed_sum += amounts[0]
            tax_sum += amounts[1]
            total_sum += amounts[2]

    total = untaxed = tax = discount = None
    try:
        total = _scaled(receipt.get("total"), total_places)
        untaxed = _scaled(receipt.get("untaxed"), total_places)
        tax = _scaled(receipt.get("tax"), total_places)
        discount = _scaled(receipt.get("discount") or 0, total_places)
    except (money.NotExact, TypeError):
        problems.append(Problem(
            "The order's totals cannot be expressed with %(places)s decimals.", places=total_places))

    if total is not None and not problems:
        if (total_sum, untaxed_sum, tax_sum) != (total, untaxed, tax):
            problems.append(Problem(
                "The lines do not add up to the order's totals "
                "(untaxed %(untaxed)s, VAT %(tax)s, total %(total)s).",
                untaxed=untaxed_sum, tax=tax_sum, total=total_sum))
        if total <= 0:
            problems.append(Problem("A receipt's total is positive; a return is its own kind of receipt."))
        if discount < 0:
            problems.append(Problem("A discount is not a surcharge."))

    payments, payment_problems = _payments(receipt, profile, total, total_places)
    problems.extend(payment_problems)

    if problems:
        raise ReceiptInvalid(problems)

    extension = {
        "kind": kind,
        "location": _text(config.get("location")),
        "businessUnitAddress": _text(config.get("business_unit_address")),
        "untaxedTotal": _plain(untaxed),
        "taxTotal": _plain(tax),
        "lines": extension_lines,
    }
    if discount > 0:
        extension["totalDiscount"] = _plain(discount)
    if corrective:
        extension["originalFiscalNumber"] = original_number
        extension["originalSecurityCode"] = original_code
    _put(extension, "cancellationReason", reason)

    body = {
        "clientSystem": _text(config.get("client_system")),
        "clientReference": reference,
        "taxId": _text(config.get("tax_id")),
        "issuerInVat": issuer_in_vat,
        "seller": _seller(config),
        "businessUnitCode": _text(config.get("business_unit_code")),
        "deviceCode": _text(config.get("device_code")),
        "operatorCode": _text(config.get("operator_code")),
        "softwareCode": _text(config.get("software_code")),
        "lines": lines,
        "payments": payments,
        "total": _plain(total),
        "extension": extension,
    }
    # issuedAt and buyer are left out on purpose. efis dates a Kosovo receipt from its own
    # clock and refuses one that states its own time (issued_at_set_by_efis); the coupon the
    # authority receives carries no buyer, and a submission that names one is refused.
    return body


def _registry_numbers(config):
    """Every configured code ATK identifies by a positive whole number that is not one."""
    problems = []
    code = _text(config.get("tax_id"))
    if code is not None and not whole_number(code):
        problems.append(Problem(
            "The company's tax number %(code)s is not a positive whole number, which is how ATK identifies a business.",
            code=code))
    code = _text(config.get("business_unit_code"))
    if code is not None and not whole_number(code):
        problems.append(Problem(
            "The business unit code %(code)s is not a positive whole number, which is how ATK identifies a branch.",
            code=code))
    code = _text(config.get("device_code"))
    if code is not None and not whole_number(code):
        problems.append(Problem(
            "The device code %(code)s is not a positive whole number, which is how ATK identifies a point of sale.",
            code=code))
    code = _text(config.get("software_code"))
    if code is not None and not whole_number(code):
        problems.append(Problem(
            "The software code %(code)s is not a positive whole number, which is how ATK identifies the software.",
            code=code))
    return problems


def _line(number, line, config, profile, corrective, unit_places, total_places):
    problems = []
    description = _text(line.get("description"))
    unit = _text(line.get("unit"))
    category = _text(line.get("category"))
    if not description:
        problems.append(Problem("Line %(line)s: the description is missing.", line=number))
    if unit is None:
        problems.append(Problem(
            "Line %(line)s: the Odoo unit of measure is not mapped to an ATK unit.", line=number))
    elif unit not in profile.codes(UNITS):
        problems.append(Problem("Line %(line)s: efis does not know the unit %(unit)s.", line=number, unit=unit))
    if category is None:
        problems.append(Problem("Line %(line)s: the product is not mapped to an ATK category.", line=number))
    elif category not in profile.codes(CATEGORIES):
        problems.append(Problem(
            "Line %(line)s: efis does not know the category %(category)s.", line=number, category=category))

    rate = _text(line.get("tax_rate"))
    exemption = _text(line.get("exemption"))
    rates = profile.tax_rates()
    rate_value = None
    if rate is None:
        problems.append(Problem("Line %(line)s: the Odoo tax is not mapped to a Kosovo VAT rate.", line=number))
    else:
        try:
            rate_value = money.to_decimal(rate)
        except money.NotExact:
            rate_value = None
        if rate_value is None or rate_value not in rates:
            problems.append(Problem(
                "Line %(line)s: efis does not know the VAT rate %(rate)s.", line=number, rate=rate))
            rate_value = None
    if rate_value is not None and exemption is not None and not profile.flag(TAX_RATES, rate, "zero"):
        problems.append(Problem(
            "Line %(line)s: a line exempt from VAT carries no %(rate)s rate.", line=number, rate=rate))
    if config.get("issuer_in_vat") is False and rate_value not in (None, Decimal(0)):
        problems.append(Problem(
            "Line %(line)s: carries VAT, but the company is not registered for VAT.", line=number))

    try:
        quantity = money.to_decimal(line.get("quantity"))
        if not money.fits_ten_places(quantity):
            raise money.NotExact("quantity")
        total = _scaled(line.get("total"), total_places)
        untaxed = _scaled(line.get("untaxed"), total_places)
        tax = _scaled(line.get("tax"), total_places)
    except (money.NotExact, TypeError):
        problems.append(Problem(
            "Line %(line)s: the quantity or the amount cannot be sent exactly.", line=number))
        return None, None, problems, None

    if quantity <= 0:
        problems.append(Problem(
            "Line %(line)s: the quantity must be positive; a return is its own kind of receipt.", line=number))
        return None, None, problems, None
    if untaxed + tax != total:
        problems.append(Problem("Line %(line)s: untaxed plus VAT is not the line total.", line=number))

    index = line.get("original_line_index")
    part = {"category": category, "untaxedAmount": _plain(untaxed), "taxAmount": _plain(tax)}
    if corrective:
        if not isinstance(index, int) or isinstance(index, bool) or index < 0:
            problems.append(Problem(
                "Line %(line)s: the line of the original receipt this line takes back is missing.", line=number))
        else:
            part["originalLineIndex"] = index
    elif index is not None:
        problems.append(Problem(
            "Line %(line)s: a sale takes back no line of an earlier receipt.", line=number))

    try:
        after = _unit_price(total, quantity, unit_places, total_places)
        before = _unit_price(untaxed, quantity, unit_places, total_places)
    except money.NotExact:
        problems.append(Problem(
            "Line %(line)s: the unit price cannot be expressed exactly with %(places)s decimals.",
            line=number, places=unit_places))
        return None, None, problems, None

    discount = line.get("discount_percent")
    if problems:
        return None, None, problems, None

    built = {
        "description": description,
        "unit": unit,
        "quantity": money.format_plain(quantity),
        "unitPriceBeforeTax": _plain(before),
        "unitPriceAfterTax": _plain(after),
        "taxRate": rate,
    }
    _put(built, "exemptionReason", exemption)
    _put(built, "itemCode", _text(line.get("item_code")))
    if discount:
        built["discountPercent"] = money.format_plain(money.to_decimal(discount))
    return built, part, problems, (untaxed, tax, total)


def _payments(receipt, profile, total, total_places):
    """One payment per method, with the change the till gave back taken off.

    Odoo records what the customer tendered and keeps the change separately, so a cash sale of
    ten paid with twenty is two facts, not a twenty-euro receipt. The change is taken off the
    largest payment, which is the one it came out of. Whether ATK requires the payments to add
    up to the total at all is asked in DEV-2561; until it answers, a receipt whose payments do
    not add up to it is refused here rather than sent.
    """
    problems = []
    methods = profile.codes(PAYMENT_METHODS)
    amounts = {}
    order = []
    for number, payment in enumerate(receipt.get("payments") or [], start=1):
        method = _text(payment.get("method"))
        if method is None:
            problems.append(Problem(
                "Payment %(payment)s: the Odoo payment method is not mapped to a Kosovo payment type.",
                payment=number))
            continue
        if method not in methods:
            problems.append(Problem(
                "Payment %(payment)s: efis does not know the payment method %(method)s.",
                payment=number, method=method))
            continue
        try:
            amount = _scaled(payment.get("amount"), total_places)
        except (money.NotExact, TypeError):
            problems.append(Problem(
                "Payment %(payment)s: the amount cannot be expressed with %(places)s decimals.",
                payment=number, places=total_places))
            continue
        if method not in amounts:
            order.append(method)
        amounts[method] = amounts.get(method, Decimal(0)) + amount

    if not amounts:
        if not problems:
            problems.append(Problem("A receipt states at least one payment method."))
        return [], problems

    try:
        change = _scaled(receipt.get("change") or 0, total_places)
    except (money.NotExact, TypeError):
        problems.append(Problem(
            "The change cannot be expressed with %(places)s decimals.", places=total_places))
        return [], problems

    if change > 0:
        largest = max(order, key=lambda method: (amounts[method], order.index(method)))
        amounts[largest] -= change

    paid = sum(amounts.values())
    if total is not None and paid != total:
        problems.append(Problem(
            "The payments (%(paid)s) do not add up to the receipt's total (%(total)s).", paid=paid, total=total))
    for method, amount in amounts.items():
        if amount < 0:
            problems.append(Problem(
                "Payment %(method)s is negative once the change is taken off.", method=method))

    currency = sorted(profile.codes(CURRENCIES))
    return [
        {"method": method, "amount": _plain(amounts[method]), "currency": currency[0] if currency else None}
        for method in order
        if method in amounts
    ], problems


def _seller(config):
    seller = {"name": _text(config.get("seller_name")) or ""}
    _put(seller, "address", _text(config.get("seller_address")))
    _put(seller, "town", _text(config.get("seller_town")))
    _put(seller, "countryCode", _text(config.get("seller_country_code")))
    return seller


# ---------------------------------------------------------------- efis's answers


def submission_values(current, response):
    """One write's worth of values after POST /v1/documents."""
    return outcome.submission_values(current, response, NAMES)


def decision_values(current, response):
    """One write's worth of values after GET /v1/documents/{id}/print-decision.

    The verdict is efis's and is stored as it came. A receipt efis refused is never printed as
    a fiscal document, so it is marked refused rather than left to a person to interpret.
    """
    if response is None:
        return None
    if not (200 <= response.status < 300):
        return outcome.failure_values(response, NAMES)
    body = response.body if isinstance(response.body, dict) else {}
    verdict = _text(body.get("verdict")) or WAIT
    values = outcome.merge(current, body, _DECISION_FIELDS, WRITE_ONCE)
    values[VERDICT] = verdict
    values[UNSENT] = int(body.get("unsent") or 0)
    if verdict == REFUSED:
        values[STATE] = outcome.REJECTED
        values[ERROR] = _text(body.get("reason")) or REFUSED
    else:
        values[ERROR] = False
        if verdict in PRINTABLE:
            values[STATE] = outcome.REGISTERED if verdict == FISCALISED else outcome.SENT
            values.update(_figure_values(current, response))
    return values


def invoice_decision_values(current, response):
    """One write's worth of values on an invoice after GET /v1/documents/{id}/print-decision.

    The same verdicts as a till's, stored in the invoice's own fields: refused is rejected and
    never printed as a fiscal document; fiscalised is registered; offline is printable and still
    being sent by efis, so it is read again; wait is read again.
    """
    if response is None:
        return None
    if not (200 <= response.status < 300):
        return outcome.failure_values(response, outcome.ALBANIA)
    body = response.body if isinstance(response.body, dict) else {}
    verdict = _text(body.get("verdict")) or WAIT
    values = outcome.merge(current, body, _INVOICE_DECISION_FIELDS, INVOICE_WRITE_ONCE)
    if current.get(INVOICE_VERDICT) != verdict:
        values[INVOICE_VERDICT] = verdict
    if verdict == REFUSED:
        values[outcome.STATE] = outcome.REJECTED
        values[outcome.ERROR] = _text(body.get("reason")) or REFUSED
    else:
        if current.get(outcome.ERROR):
            values[outcome.ERROR] = False
        if verdict == FISCALISED:
            values[outcome.STATE] = outcome.REGISTERED
        elif current.get(outcome.STATE) not in outcome.POLLED:
            values[outcome.STATE] = outcome.SENT
        if verdict in PRINTABLE:
            values.update(_figure_values(current, response))
    return values


def _figure_values(current, response):
    """The tax groups and totals of a printable decision, in the same write as the decision.

    They are read from the coupon sealed at issue, so every printable answer for one receipt
    carries the same figures. The first stored are kept: a copy prints what the original
    printed. An answer without them writes nothing, and leaves nothing to be worked out instead.
    """
    groups, totals = printed_figures(response)
    values = {}
    if groups is not None and not current.get(TAX_GROUPS):
        values[TAX_GROUPS] = groups
    if totals is not None and not current.get(TOTALS):
        values[TOTALS] = totals
    return values


def tax_letters(response):
    """The VAT letter of each line, in the order the lines were sent, as efis answered it.

    The printed receipt states its totals per VAT letter, and which letter a rate carries is the
    authority's table. efis publishes the letter per line (PrintDecisionResponse.lines.taxLetter)
    so a till never keeps a second copy of that table and never guesses: a line efis named no
    letter for gets none here, and nothing is put in its place (DEV-2813).
    """
    if response is None:
        return []
    body = response.body if isinstance(response.body, dict) else {}
    lines = body.get("lines")
    if not isinstance(lines, list):
        return []
    return [_text(line.get("taxLetter")) if isinstance(line, dict) else None for line in lines]


# An amount as the OpenAPI document publishes it when it is sent as a string
# (PrintDecisionTaxGroup, PrintDecisionTotals: pattern ^-?(?:0|[1-9]\d*)(?:\.\d+)?$).
_AMOUNT_TEXT = re.compile(r"-?(?:0|[1-9]\d*)(?:\.\d+)?")

# PrintDecisionTaxGroup -> the key the printed block reads it under.
_GROUP_FIELDS = (
    ("taxLetter", "letter"),
    ("taxRate", "rate"),
    ("taxableAmount", "taxable"),
    ("taxAmount", "tax"),
)

# PrintDecisionTotals -> the key the printed block reads it under.
_TOTAL_FIELDS = (("untaxed", "untaxed"), ("tax", "tax"), ("total", "total"))


class _Unreadable(ValueError):
    """A figure efis published that cannot be printed exactly as it came."""


def _exact_body(response):
    """The answer's body with every JSON number with a fraction read as a Decimal.

    Read again from the bytes efis sent, because the client's parsed body went through float
    and 4.50 there is 4.5. A Response built without its bytes (a test, a caller of its own) is
    read as it is, and a float in it is refused by _amount_text rather than trusted.
    """
    if response is None:
        return {}
    raw = getattr(response, "raw", None)
    if raw:
        try:
            text = raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else str(raw)
            body = json.loads(text, parse_float=Decimal)
        except (UnicodeDecodeError, ValueError):
            return {}
    else:
        body = response.body
    return body if isinstance(body, dict) else {}


def _amount_text(value):
    """An amount as the text the receipt prints: exactly as efis published it, sign and scale kept."""
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise _Unreadable(f"{value!r} is not an amount")
        return format(value, "f")
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    if isinstance(value, str) and _AMOUNT_TEXT.fullmatch(value.strip()):
        return value.strip()
    # A float has already lost the scale efis sealed; anything else is not an amount.
    raise _Unreadable(f"{value!r} is not an amount efis published")


def _figures(entry, fields):
    if not isinstance(entry, dict):
        raise _Unreadable("not an object")
    return {key: _amount_text(entry.get(prop)) for prop, key in fields}


def _group(entry):
    if not isinstance(entry, dict):
        raise _Unreadable("not an object")
    letter = _text(entry.get("taxLetter"))
    if not letter:
        raise _Unreadable("a tax group names no letter")
    group = {"letter": letter}
    group.update(_figures(entry, _GROUP_FIELDS[1:]))
    return group


def _dump(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def printed_figures(response):
    """(tax groups, totals) of a print decision, each as the JSON text stored on the order, or None.

    efis reads both from the coupon it sealed at issue and publishes them on the print decision
    (DEV-2832): the groups in the order they were sealed, every amount with the sign and at the
    scale it was sealed with -- a return or a cancellation is sealed positive, and is printed
    positive. Nothing is added up, rounded or turned over here. An answer that carries no
    figures -- a refused receipt, an efis older than DEV-2832 -- gives None, and an answer whose
    figures cannot be printed exactly as they came gives None too: the receipt then prints no
    tax block, never one this module worked out.
    """
    body = _exact_body(response)
    groups = totals = None
    entries = body.get("taxGroups")
    if isinstance(entries, list) and entries:
        try:
            groups = _dump([_group(entry) for entry in entries])
        except _Unreadable:
            groups = None
    if body.get("totals") is not None:
        try:
            totals = _dump(_figures(body.get("totals"), _TOTAL_FIELDS))
        except _Unreadable:
            totals = None
    return groups, totals


def _stored(text):
    if not text:
        return None
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        return None


def stored_tax_groups(text):
    """The tax groups stored on an order, for the printed block: [] when efis published none."""
    groups = _stored(text)
    if not isinstance(groups, list):
        return []
    return [group for group in groups if isinstance(group, dict) and group.get("letter")]


def stored_totals(text):
    """The totals stored on an order, for the printed block: None when efis published none."""
    totals = _stored(text)
    if not isinstance(totals, dict) or not all(key in totals for _, key in _TOTAL_FIELDS):
        return None
    return totals


def copy_values(current, response):
    """One write's worth of values after POST /v1/documents/{id}/copies."""
    if response is None:
        return None
    if not (200 <= response.status < 300):
        return outcome.failure_values(response, NAMES)
    body = response.body if isinstance(response.body, dict) else {}
    values = outcome.merge(current, body, _COPY_FIELDS, WRITE_ONCE)
    values[COPIES] = int(body.get("copy") or 0)
    values[VERDICT] = OFFLINE if body.get("offline") else FISCALISED
    values[ERROR] = False
    return values


def retry_after(response, default=1, longest=15):
    """How long efis asked the till to wait before asking again, inside sane bounds."""
    body = response.body if response is not None and isinstance(response.body, dict) else {}
    try:
        seconds = int(body.get("retryAfterSeconds"))
    except (TypeError, ValueError):
        return default
    return max(default, min(seconds, longest))
