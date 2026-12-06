"""efis's country profile (GET /v1/profiles/{country}), read as data.

BUILD_SPEC 7.4: clients fetch the enumerations rather than hard-coding them. The module keeps
the last profile it fetched and checks every configured code against it before an invoice is
posted. No code list is written into this module.
"""

import json
from decimal import Decimal, InvalidOperation

PAYMENT_METHODS = "paymentMethods"
CURRENCIES = "payments.currency"
COUNTRY_CODES = "buyer.countryCode"
IDENTIFIER_TYPES = "buyer.identifierType"
# DEV-2444: the narrower set a transport document's carrier may be named by.
CARRIER_ID_TYPES = "carrier.idType"
EXEMPTIONS = "lines.exemptionReason"
TAX_RATES = "lines.taxRate"

# Enumerations a country declares for its own extension (BUILD_SPEC 13.2). A country that does
# not declare one serves no values for it, and a module that needs one refuses before issuing
# rather than guessing a code.
UNITS = "lines.unit"
CATEGORIES = "extension.lines.category"
RECEIPT_KINDS = "extension.kind"

# A flag the profile sets for the country as a whole rather than for one code: the taxpayer's
# documents reach the authority before they are printed, so a till asks what it may print.
SEND_BEFORE_PRINT = "sendBeforePrint"

# Limits the profile publishes, by the name it publishes them under.
UNIT_PRICE_DECIMALS = "unitPriceDecimals"
TOTAL_DECIMALS = "totalDecimals"


class Profile:
    def __init__(self, document):
        if not isinstance(document, dict) or not isinstance(document.get("enumerations"), list):
            raise ValueError("not a country profile")
        self.document = document
        self.country = document.get("country")
        self.version = document.get("version")

    @classmethod
    def from_json(cls, text):
        if not text:
            return None
        return cls(json.loads(text))

    def to_json(self):
        return json.dumps(self.document, sort_keys=True, separators=(",", ":"))

    def _enumeration(self, field):
        for enumeration in self.document["enumerations"]:
            names = [name.strip() for name in str(enumeration.get("field", "")).split(",")]
            if field in names:
                return enumeration
        return None

    def codes(self, field):
        enumeration = self._enumeration(field)
        if enumeration is None:
            return frozenset()
        return frozenset(str(value.get("code")) for value in enumeration.get("values", []))

    def flag(self, field, code, flag):
        enumeration = self._enumeration(field)
        for value in (enumeration or {}).get("values", []):
            if value.get("code") == code:
                return bool((value.get("flags") or {}).get(flag))
        return False

    def described(self, field):
        """(code, description) for every value of an enumeration, in the order efis served them."""
        enumeration = self._enumeration(field)
        return tuple(
            (str(value.get("code")), value.get("description") or None)
            for value in (enumeration or {}).get("values", []))

    def national_currency(self):
        """The country's national currency (ISO 4217), as the profile names it (efis MR !76,
        nationalCurrency: ALL in Albania, EUR in Kosovo), or None for a profile fetched from an efis
        that does not name it yet. An amount efis states without a currency is in this one."""
        code = self.document.get("nationalCurrency")
        return code.strip() if isinstance(code, str) and code.strip() else None

    def has_flag(self, name):
        flags = self.document.get("flags")
        return bool(isinstance(flags, dict) and flags.get(name))

    def limit(self, name):
        """A published limit as a whole number, or None when the profile does not publish it."""
        limits = self.document.get("limits")
        if not isinstance(limits, dict) or name not in limits:
            return None
        try:
            return int(limits[name])
        except (TypeError, ValueError):
            return None

    def tax_rates(self):
        rates = set()
        for code in self.codes(TAX_RATES):
            try:
                rates.add(Decimal(code))
            except InvalidOperation:
                continue
        return frozenset(rates)
