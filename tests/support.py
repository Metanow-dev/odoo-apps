"""Shared fixtures for the module's tests. Nothing here calls a network."""

import io
import json
import sys
import urllib.error
from decimal import Decimal
from pathlib import Path

ODOO_DIR = Path(__file__).resolve().parents[1]
REPO = ODOO_DIR
MODULE_DIR = ODOO_DIR / "metanow_fiscalization"
STOCK_DIR = ODOO_DIR / "metanow_fiscalization_stock"
POS_DIR = ODOO_DIR / "metanow_fiscalization_pos"
# The Kosovo till folded into the Point of Sale add-on: one module set for every country.
KOSOVO_MODULE_DIR = POS_DIR
# efis's published API, copied from the efis version EFIS_IMAGE names. contract/README.md.
OPENAPI = REPO / "contract" / "efis-openapi-v1.json"
# One efis serves both countries since efis MR !73 (develop 45ba22a7, 5 Dec 2026), and publishes
# one API: the Kosovo till is checked against the same copy. The Kosovo profile's reference data,
# the printed receipt's layout and the receipt's refusal codes are copied from that efis too.
# contract/README.md.
KOSOVO_OPENAPI = OPENAPI
KOSOVO_SPEC = REPO / "contract" / "efis-profile-kosovo.json"
KOSOVO_LAYOUT = REPO / "contract" / "efis-kosovo-receipt-layout.json"
# The refusal codes the Kosovo efis gives for a receipt, where it declares them.
KOSOVO_REFUSALS_SOURCE = REPO / "contract" / "efis-ks-KosovoReceiptDraft.cs"

if str(ODOO_DIR) not in sys.path:
    sys.path.insert(0, str(ODOO_DIR))

from fake_odoo import add_addon, install  # noqa: E402

install()
# The base module first: the country layer imports it the way one addon imports another.
add_addon("metanow_fiscalization")
add_addon("metanow_fiscalization_pos")

from metanow_fiscalization.efis.profile import Profile  # noqa: E402
from metanow_fiscalization.efis.registry import Registry  # noqa: E402


def _alias_odoo_addons():
    """Odoo knows the main module as odoo.addons.metanow_fiscalization, and the stock add-on
    imports it so. The same package is registered under that name here."""
    import importlib
    import types
    import metanow_fiscalization  # noqa: F401
    addons = sys.modules.setdefault("odoo.addons", types.ModuleType("odoo.addons"))
    sys.modules["odoo"].addons = addons
    for name in ("", ".efis", ".efis.money", ".efis.registry", ".efis.client", ".efis.outcome", ".efis.payload",
                 ".efis.profile", ".efis.inbound", ".efis.kosovo", ".efis.qr", ".models", ".models.mapping"):
        module = importlib.import_module("metanow_fiscalization" + name)
        sys.modules["odoo.addons.metanow_fiscalization" + name] = module
    addons.metanow_fiscalization = sys.modules["odoo.addons.metanow_fiscalization"]


_alias_odoo_addons()


def openapi():
    return json.loads(OPENAPI.read_text(encoding="utf-8"))


def kosovo_openapi():
    return json.loads(KOSOVO_OPENAPI.read_text(encoding="utf-8"))


def schema_properties(document, name, seen=None):
    """Every property name reachable from an OpenAPI schema, keyed by schema name."""
    schemas = document["components"]["schemas"]
    seen = {} if seen is None else seen
    if name in seen:
        return seen
    schema = schemas[name]
    seen[name] = set(schema.get("properties", {}))
    for prop in schema.get("properties", {}).values():
        for ref in schema_refs(prop):
            schema_properties(document, ref, seen)
    return seen


def schema_refs(node):
    if isinstance(node, dict):
        if "$ref" in node:
            yield node["$ref"].rsplit("/", 1)[-1]
        for value in node.values():
            yield from schema_refs(value)
    elif isinstance(node, list):
        for value in node:
            yield from schema_refs(value)


def kosovo_spec():
    """ATK's reference material as this repository holds it (contract/efis-profile-kosovo.json)."""
    return json.loads(KOSOVO_SPEC.read_text(encoding="utf-8"))


def kosovo_layout():
    """The printed Kosovo receipt as data (contract/efis-kosovo-receipt-layout.json)."""
    return json.loads(KOSOVO_LAYOUT.read_text(encoding="utf-8"))


# A small profile in efis's published shape (CountryProfile). The codes are test data, chosen to
# look like the archived contract's; the module reads whatever efis serves.
PROFILE_DOCUMENT = {
    "country": "AL",
    "nationalCurrency": "ALL",
    "version": "test",
    "contract": "test",
    "limits": {},
    "rules": [],
    "enumerations": [
        {"field": "paymentMethods", "source": "test", "values": [
            {"code": "ACCOUNT", "description": None, "flags": {"cash": False}},
            {"code": "BANKNOTE", "description": None, "flags": {"cash": True}},
        ]},
        {"field": "payments.currency", "source": "test", "values": [
            # As the real profile publishes it: the XSD's CurrencyCodeSType, which has no ALL.
            {"code": "EUR", "description": None, "flags": {}},
        ]},
        {"field": "seller.countryCode, buyer.countryCode", "source": "test", "values": [
            {"code": "ALB", "description": None, "flags": {}},
        ]},
        {"field": "seller.identifierType, buyer.identifierType", "source": "test", "values": [
            {"code": "tax", "description": None, "flags": {"domestic": True}},
            {"code": "passport", "description": None, "flags": {"domestic": False}},
        ]},
        # DEV-2444: the narrower set a transport document's carrier may be named by.
        {"field": "carrier.idType", "source": "test", "values": [
            {"code": "tax", "description": None, "flags": {"domestic": True}},
            {"code": "personal_id", "description": None, "flags": {"domestic": True}},
        ]},
        {"field": "lines.exemptionReason", "source": "test", "values": [
            {"code": "type_1", "description": None, "flags": {"requiresZeroRate": True}},
        ]},
        {"field": "lines.taxRate", "source": "test", "values": [
            {"code": "0", "description": None, "flags": {"zero": True}},
            {"code": "6", "description": None, "flags": {"zero": False}},
            {"code": "10", "description": None, "flags": {"zero": False}},
            {"code": "20", "description": None, "flags": {"zero": False}},
        ]},
    ],
}


# The codes efis has confirmed for the test business (RegistryCodesResponse). config() below
# names the first of each; the second is another confirmed code a person may pick.
REGISTRY_DOCUMENT = {
    "businessUnits": ["bb123bb123", "bb456bb456"],
    "operators": ["oo123oo123", "oo456oo456"],
    "devices": ["dd123dd123", "dd456dd456"],
    "software": ["ss123ss123"],
    "internalAct": None,
    "numberingModel": None,
}


def registry():
    return Registry(json.loads(json.dumps(REGISTRY_DOCUMENT)))


def profile():
    return Profile(json.loads(json.dumps(PROFILE_DOCUMENT)))


def config(**overrides):
    values = {
        "client_system": "odoo",
        "tax_id": "K12345678L",
        "issuer_in_vat": True,
        "seller_name": "Shembull sh.p.k.",
        "seller_address": "Rruga e Durrësit 1",
        "seller_town": "Tiranë",
        "seller_country_code": None,
        "business_unit_code": "bb123bb123",
        "operator_code": "oo123oo123",
        "software_code": "ss123ss123",
        "device_code": None,
    }
    values.update(overrides)
    return values


def line(**overrides):
    values = {
        "description": "Karrige",
        "unit": "copë",
        "quantity": 2.0,
        "price_subtotal": 200.0,
        "price_total": 240.0,
        "item_code": "K-1",
        "taxes": [{"amount_type": "percent", "amount": 20.0, "exemption": False}],
    }
    values.update(overrides)
    return values


def invoice(**overrides):
    values = {
        "reference": "INV/2026/00001",
        "currency": "ALL",
        "company_currency": "ALL",
        "amount_total": 240.0,
        "amount_untaxed": 200.0,
        "amount_tax": 40.0,
        "payment_method": "ACCOUNT",
        "buyer": {
            "name": "Blerës sh.p.k.",
            "identifier": "L98765432K",
            "identifier_type": False,
            "address": "Rruga 2",
            "town": "Durrës",
            "country_code": None,
        },
        "lines": [line()],
    }
    values.update(overrides)
    return values


SECURITY_CODE = "0123456789abcdef0123456789abcdef"


def document_response(**overrides):
    body = {
        "id": "7d4c2b9e-5b8f-4f7e-9a51-3c2d1e0f9a88",
        "state": "numbered",
        "fiscalNumber": "1/2026/bb123bb123",
        "securityCode": SECURITY_CODE,
        "registrationCode": None,
        "verificationUrl": "https://verify.example.invalid/check?code=abc&tin=K12345678L",
    }
    body.update(overrides)
    return body


def json_bytes(body):
    """A body as efis's JSON writer sends it: a Decimal is a number with its own scale.

    Python's json writes no Decimal, and a float would write 4.50 as 4.5, so each Decimal goes
    out as the literal text of its digits -- the bytes a .NET decimal 4.50 is serialised to.
    """
    literals = {}

    def default(value):
        if isinstance(value, Decimal):
            mark = f"<decimal {len(literals)}>"
            literals[mark] = format(value, "f")
            return mark
        raise TypeError(f"{value!r} is not JSON")

    text = json.dumps(body, default=default)
    for mark, literal in literals.items():
        text = text.replace(json.dumps(mark), literal)
    return text.encode("utf-8")


class FakeAnswer:
    def __init__(self, status, body, headers=None):
        self.status = status
        self._raw = b"" if body is None else json_bytes(body)
        self.headers = _Headers(headers or {"Content-Type": "application/json"})

    def read(self):
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _Headers(dict):
    pass


class FakeOpener:
    """Stands for urllib.request.urlopen. Records each request; answers from a queue."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.requests = []

    def __call__(self, request, data=None, timeout=None):
        self.requests.append({
            "method": request.get_method(),
            "url": request.full_url,
            "headers": {name.lower(): value for name, value in request.header_items()},
            "body": None if data is None else json.loads(data.decode("utf-8")),
            "timeout": timeout,
        })
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        status, body = answer
        if status >= 400:
            raise urllib.error.HTTPError(
                request.full_url, status, "error", _Headers({"Content-Type": "application/json"}),
                io.BytesIO(b"" if body is None else json.dumps(body).encode("utf-8")))
        return FakeAnswer(status, body)


# ------------------------------------------------------------------ Kosovo (XK)

# The Kosovo country profile as efis serves it (GET /v1/profiles/XK), assembled here from
# contract/efis-profile-kosovo.json so that every unit, category, rate, receipt kind and payment type
# the tests check against is ATK's own, read from the repository and never retyped. The field
# names and flags are the ones Efis.Api.Profiles.CountryProfiles.Kosovo publishes.


def kosovo_profile_document():
    data = kosovo_spec()
    rates = sorted({letter["rate"] for letter in data["taxLetters"]})
    return {
        "country": data["country"],
        "version": data["version"],
        "contract": data["contract"],
        "limits": {
            "securityCodeLength": data["verificationNumber"]["maxLength"],
            "unitPriceDecimals": data["amounts"]["itemPriceDecimals"],
            "lineTotalDecimals": data["amounts"]["itemTotalDecimals"],
            "totalDecimals": data["amounts"]["couponTotalDecimals"],
        },
        "enumerations": [
            {"field": "paymentMethods, payments.method", "source": "models.proto PaymentType",
             "values": [{"code": entry["code"], "description": None, "flags": {}}
                        for entry in data["paymentTypes"]]},
            {"field": "payments.currency", "source": "Spec 01-06-1967 Art. 25",
             "values": [{"code": data["currency"]["code"], "description": None, "flags": {}}]},
            {"field": "lines.unit", "source": data["units"]["source"],
             "values": [{"code": unit["code"], "description": unit["name"], "flags": {}}
                        for unit in data["units"]["values"]]},
            {"field": "lines.taxRate", "source": "pos-csharp README, tax letters",
             "values": [{"code": str(rate), "description": None, "flags": {"zero": rate == 0}}
                        for rate in rates]},
            {"field": "extension.kind", "source": "models.proto CouponType",
             "values": [{"code": entry["code"].lower(), "description": None,
                         "flags": {"isCorrective": entry["needsReference"],
                                   "requiresReference": entry["needsReference"]}}
                        for entry in data["couponTypes"]]},
            {"field": "extension.lines.category", "source": data["categories"]["source"],
             "values": [{"code": category["code"], "description": category["name"], "flags": {}}
                        for category in data["categories"]["values"]]},
            {"field": "numberingModel", "source": "ATK", "values": [
                {"code": "per_business", "description": None, "flags": {}}]},
        ],
        "rules": [],
        "profiles": [],
        "flags": {"sendBeforePrint": True},
    }


def kosovo_profile():
    return Profile(kosovo_profile_document())


def kosovo_config(**overrides):
    values = {
        "client_system": "odoo",
        "tax_id": "601138177",
        "issuer_in_vat": True,
        "seller_name": "Shembull SH.P.K.",
        "seller_address": "Rruga B 2",
        "seller_town": "Prishtinë",
        "seller_country_code": None,
        "business_unit_code": "1",
        "device_code": "2",
        "operator_code": "3",
        "software_code": "4",
        "location": "Prishtinë",
        "business_unit_address": "Rruga B 2, Prishtinë",
        "sef_identifier": "SEFTEST-900000000-0",
    }
    values.update(overrides)
    return values


def kosovo_line(**overrides):
    values = {
        "description": "Karrige",
        "unit": "CP",
        "category": "TT",
        "quantity": 2.0,
        "untaxed": 20.0,
        "tax": 3.6,
        "total": 23.6,
        "tax_rate": "18",
        "exemption": None,
        "item_code": "K-1",
        "discount_percent": None,
        "original_line_index": None,
    }
    values.update(overrides)
    return values


def kosovo_receipt(**overrides):
    values = {
        "reference": "Order 0001-001-0001",
        "kind": "sale",
        "currency": "EUR",
        "total": 23.6,
        "untaxed": 20.0,
        "tax": 3.6,
        "discount": 0.0,
        "change": 0.0,
        "lines": [kosovo_line()],
        "payments": [{"method": "Cash", "amount": 23.6}],
        "original": None,
        "cancellation_reason": None,
    }
    values.update(overrides)
    return values


KOSOVO_QR = "https://verify.example.invalid/xk?c=0123456789012345"


def print_decision(**overrides):
    body = {
        "verdict": "fiscalised",
        "reason": "The authority accepted the receipt.",
        "fiscalNumber": "17",
        "securityCode": "0123456789012345",
        "registrationCode": "d9b0b4a1-0000-4000-8000-000000000001",
        "qr": KOSOVO_QR,
        "unsent": 0,
        "retryAfterSeconds": None,
        # One line, with the VAT letter efis answered for it: the letter the printed tax group
        # carries (DEV-2813). The letter is efis's, from the country profile's table.
        "lines": [{"taxLetter": kosovo_letter_for("18")}],
        # The receipt's totals per VAT letter and its totals, as efis read them from the coupon
        # it sealed (DEV-2832): JSON numbers at the scale they were sealed at.
        "taxGroups": [kosovo_tax_group("18", "20.00", "3.60")],
        "totals": kosovo_totals("20.00", "3.60", "23.60"),
    }
    body.update(overrides)
    return body


def kosovo_tax_group(rate, taxable, tax, letter=None):
    """One PrintDecisionTaxGroup, its letter the profile's for the rate unless one is named."""
    return {
        "taxLetter": letter or kosovo_letter_for(rate),
        "taxRate": int(rate),
        "taxableAmount": Decimal(taxable),
        "taxAmount": Decimal(tax),
    }


def kosovo_totals(untaxed, tax, total):
    """One PrintDecisionTotals."""
    return {"untaxed": Decimal(untaxed), "tax": Decimal(tax), "total": Decimal(total)}


def kosovo_letter_for(rate):
    """The VAT letter the country profile gives this rate, read from the profile, never written."""
    for entry in kosovo_spec()["taxLetters"]:
        if not entry["exempt"] and str(int(entry["rate"])) == str(rate):
            return entry["letter"]
    raise AssertionError(f"the Kosovo profile publishes no letter for {rate}%")


def receipt_copy(**overrides):
    body = {
        "marker": "KOPJE E KUPONIT",
        "copy": 1,
        "offline": False,
        "fiscalNumber": "17",
        "securityCode": "0123456789012345",
        "registrationCode": "d9b0b4a1-0000-4000-8000-000000000001",
        "qr": KOSOVO_QR,
    }
    body.update(overrides)
    return body


def kosovo_document_response(**overrides):
    body = {
        "id": "2f1a8ec0-0000-4000-8000-000000000017",
        "state": "numbered",
        "fiscalNumber": "17",
        "securityCode": "0123456789012345",
        "registrationCode": None,
        "verificationUrl": None,
    }
    body.update(overrides)
    return body
