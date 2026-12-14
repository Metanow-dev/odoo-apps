"""efis's answer, as the one set of values Odoo writes back.

Every answer becomes exactly one dict, and the model layer passes it to exactly one write().
Each API call is its own transaction (docs/research/odoo_integration_surfaces.md), so three
writes would be three chances to leave an invoice with a security code and no state.

What is stored is what efis returned: its document id, the fiscal number, the security code,
the registration code and the verification URL. Raw request and response bytes are efis's to
keep, never this module's. A security code, once stored, is never replaced: an answer that
carries a different one is a conflict, raised, not written.
"""

# Odoo-side states. "accepted" is not "settled": the authority registering an invoice is the
# state "registered"; whether it is settled is efis's to say and is not mapped here.
TO_SEND = "to_send"
SENT = "sent"
REGISTERED = "registered"
DEFERRED = "deferred"
REJECTED = "rejected"
SUPERSEDED = "superseded"
REFUSED = "refused"
PARKED = "parked"

# Still to be read again from efis.
POLLED = (SENT, DEFERRED)

# A refused document was never numbered by efis, so the invoice may go back to draft.
RESETTABLE = (REFUSED,)

# Every value of DocumentResponse.state in the OpenAPI copy is mapped here on purpose; a test
# checks that against contract/efis-openapi-v1.json. "draft" is stored in efis and not yet
# numbered: it is still efis's to finish, so it is read again like a sent document.
_EFIS_STATES = {
    "draft": SENT,
    "numbered": SENT,
    "signed": SENT,
    "submitted": SENT,
    "accepted": REGISTERED,
    "settled": REGISTERED,
    "deferred": DEFERRED,
    "rejected": REJECTED,
    "repudiated": REJECTED,
    "superseded": SUPERSEDED,
}
KNOWN_EFIS_STATES = frozenset(_EFIS_STATES)

DOCUMENT_ID = "metanow_fiscal_document_id"
STATE = "metanow_fiscal_state"
EFIS_STATE = "metanow_fiscal_efis_state"
FISCAL_NUMBER = "metanow_fiscal_number"
SECURITY_CODE = "metanow_fiscal_security_code"
REGISTRATION_CODE = "metanow_fiscal_registration_code"
VERIFICATION_URL = "metanow_fiscal_verification_url"
ISSUED_AT = "metanow_fiscal_issued_at"
ERROR = "metanow_fiscal_error"
WARNINGS = "metanow_fiscal_warnings"
ELECTRONIC = "metanow_fiscal_electronic"
EINVOICE_STATE = "metanow_fiscal_einvoice_state"
EINVOICE_EIC = "metanow_fiscal_einvoice_eic"
EINVOICE_ERROR = "metanow_fiscal_einvoice_error"

# EinvoiceOutboundView.state values after which efis does nothing more with the e-invoice:
# the authority returned its EIC, or refused the request (a client fault). "queued", "sending"
# and "unanswered" (no trusted answer yet, reconciled by efis) are read again.
EINVOICE_FINAL = ("registered", "refused")

# Fields that, once they hold a value, never change.
WRITE_ONCE = (DOCUMENT_ID, FISCAL_NUMBER, SECURITY_CODE, REGISTRATION_CODE, ISSUED_AT, EINVOICE_EIC)

# efis's DocumentResponse / DocumentDetailResponse property -> Odoo field.
_RESPONSE_FIELDS = (
    ("id", DOCUMENT_ID),
    ("fiscalNumber", FISCAL_NUMBER),
    ("securityCode", SECURITY_CODE),
    ("registrationCode", REGISTRATION_CODE),
    ("verificationUrl", VERIFICATION_URL),
    ("issuedAt", ISSUED_AT),
)

_RETRY_STATUSES = (429,)


class FieldNames:
    """Where one record kind stores what efis answered.

    A country layer stores the same answer on its own Odoo model under its own field names,
    and the rules about *which* answer is terminal, retried or parked are the same in every
    country: a client fault is terminal, a lost credential parks, nothing else resends. So the
    field names are data here and the classification below is written once.
    """

    def __init__(self, response, state, efis_state, error, write_once, warnings=None, describe=None):
        self.response = tuple(response)
        self.state = state
        self.efis_state = efis_state
        self.error = error
        self.write_once = tuple(write_once)
        # DocumentDetailResponse.warnings, where the record kind stores them; None: not stored.
        self.warnings = warnings
        # How a refusal is written into `error`: error_text below unless the country layer
        # reads its stored errors in a form of its own.
        self._describe = describe

    def describe(self, response):
        return (self._describe or error_text)(response)


ALBANIA = FieldNames(_RESPONSE_FIELDS, STATE, EFIS_STATE, ERROR, WRITE_ONCE, WARNINGS)


class SecurityCodeConflict(Exception):
    """efis answered with a value different from one already stored on the invoice."""


def odoo_state(efis_state):
    return _EFIS_STATES.get((efis_state or "").strip().lower(), SENT)


def document_values(current, document, names=None):
    """One write's worth of values for an efis document, merged onto what is stored.

    current: the record's stored values, keyed by Odoo field name.
    document: efis's DocumentResponse or DocumentDetailResponse body.
    names: which Odoo fields hold them; Albania's invoice fields by default.
    """
    names = names or ALBANIA
    if not isinstance(document, dict) or not document.get("id"):
        raise ValueError("efis answered without a document id")
    values = merge(current, document, names.response, names.write_once)
    # DocumentDetailResponse.warnings: present on a read, absent from the submission answer.
    # Only a body that carries the list replaces what is stored, and only where the record kind
    # has a field for it.
    if names.warnings and "warnings" in document:
        warnings = [str(item) for item in (document.get("warnings") or []) if item not in (None, "")]
        values[names.warnings] = "\n".join(warnings) or False
    efis_state = str(document.get("state") or "")
    values[names.efis_state] = efis_state
    values[names.state] = odoo_state(efis_state)
    # Walkthrough 14 Dec 2026, item 20: a refused document says why on the record itself, so a
    # person does not look it up in efis. Any other state has no error to show.
    values[names.error] = (rejection_reason(document) or False) if values[names.state] == REJECTED else False
    return values


def rejection_reason(document):
    """Why the authority refused a document, as efis's read says it, or None.

    DocumentDetailResponse.attempts: the latest attempt that carries the authority's message or
    code. Without one, efis's own reason for holding the document (heldReason).
    """
    attempts = document.get("attempts") if isinstance(document, dict) else None
    for attempt in reversed(attempts if isinstance(attempts, list) else []):
        if not isinstance(attempt, dict):
            continue
        message = str(attempt.get("authorityMessage") or "").strip()
        code = str(attempt.get("authorityCode") or "").strip()
        if message and code:
            return f"{message}\nKodi / Code: {code}"
        if message or code:
            return message or f"Kodi / Code: {code}"
    held = str(document.get("heldReason") or "").strip() if isinstance(document, dict) else ""
    return held or None


def merge(current, answer, mapping, write_once):
    """What of an answer from efis is new, with a stored write-once value never replaced.

    An absent value is not written as empty: efis fills a registration code later, and an
    answer that does not carry one says nothing about the one already stored.
    """
    values = {}
    for prop, field in mapping:
        incoming = answer.get(prop)
        stored = current.get(field) or None
        if incoming in (None, ""):
            continue
        incoming = str(incoming)
        if field in write_once and stored is not None:
            if stored != incoming:
                raise SecurityCodeConflict(
                    f"{field}: stored {stored!r}, efis answered {incoming!r}; the stored value is kept")
            continue
        if stored != incoming:
            values[field] = incoming
    return values


def error_text(response):
    """efis's PlatformError for a person: its sentence in full first, then the code for support.

    DEV-2641: the add-ons render a refusal with this too, so a refused transport document says
    what a refused invoice says (DEV-2223).
    """
    body = response.body if isinstance(response.body, dict) else {}
    code = body.get("code") or f"http_{response.status}"
    detail = str(body.get("detail") or "").strip()
    correlation = body.get("correlationId")
    reference = f"Kodi / Code: {code}"
    if correlation:
        reference += f" · {correlation}"
    return f"{detail}\n{reference}" if detail else reference


# The answers to POST /v1/documents that efis gives before anything is numbered: the body was
# refused as it stands (spec/openapi/v1.json; efis DocumentSubmission.IssueStoredAsync). Only
# these send the invoice back to draft for correction. Any other refusal stays as it is.
REFUSED_BEFORE_NUMBERING = (400, 422)


def returns_to_draft(response):
    """True when efis refused the invoice before numbering it, so Odoo may correct it in draft."""
    return response is not None and response.status in REFUSED_BEFORE_NUMBERING


def failure_values(response, names=None):
    """What one failed answer writes, or None to leave the record queued as it is.

    A refusal (a 4xx other than 401, 403 and 429) is terminal: it is parked for correction and
    never retried, like a client fault. 401 and 403 park it until the company is paired again.
    No answer, 429, and a 5xx that efis does not mark as final are retried later with the same
    idempotency key and the same body, which efis answers with the same document.
    """
    names = names or ALBANIA
    if response is None:
        return None
    status = response.status
    body = response.body if isinstance(response.body, dict) else {}
    retryable = body.get("retryable")
    if status in (401, 403):
        return {names.state: PARKED, names.error: names.describe(response)}
    if status in _RETRY_STATUSES or (status >= 500 and retryable is not False):
        return {names.error: names.describe(response)}
    if 400 <= status < 500 and retryable is True:
        return {names.error: names.describe(response)}
    if status >= 500:
        return {names.state: PARKED, names.error: names.describe(response)}
    return {names.state: REFUSED, names.error: names.describe(response)}


def submission_values(current, response, names=None):
    """Values for one write after POST /v1/documents. None means: leave the record queued."""
    if response is None:
        return None
    if 200 <= response.status < 300:
        return document_values(current, response.body, names)
    return failure_values(response, names)


def poll_values(current, response, names=None):
    """Values for one write after GET /v1/documents/{id}, or None when nothing changed."""
    names = names or ALBANIA
    if response is None or not (200 <= response.status < 300):
        if response is not None and response.status in (401, 403):
            return {names.state: PARKED, names.error: names.describe(response)}
        return None
    values = document_values(current, response.body, names)
    changed = {key: value for key, value in values.items() if current.get(key) != value}
    if not changed:
        return None
    # Write the whole set when anything changed, so the record never holds half an answer.
    return values


def einvoice_values(current, response):
    """Values for GET /v1/documents/{id}/einvoice, or None when there is nothing new to store.

    404 means efis has not built the e-invoice yet: it is exchanged only after fiscalisation.
    An EIC, once stored, is never replaced.
    """
    if response is None or response.status != 200 or not isinstance(response.body, dict):
        return None
    body = response.body
    values = {}
    state = str(body.get("state") or "")
    if state:
        values[EINVOICE_STATE] = state
    eic = body.get("eic")
    stored = current.get(EINVOICE_EIC) or None
    if eic:
        eic = str(eic)
        if stored is not None and stored != eic:
            raise SecurityCodeConflict(
                f"{EINVOICE_EIC}: stored {stored!r}, efis answered {eic!r}; the stored value is kept")
        if stored is None:
            values[EINVOICE_EIC] = eic
    # Only efis's sentence is read. The authority's numeric code beside it stays in efis: its
    # name is the authority's vocabulary, which this module does not carry.
    fault = str(body.get("faultText") or "").strip()
    values[EINVOICE_ERROR] = fault or False
    changed = {key: value for key, value in values.items() if (current.get(key) or False) != value}
    return changed or None


def einvoice_pending(values):
    """Whether an invoice sent as an e-invoice still waits for efis to finish exchanging it."""
    return bool(values.get(ELECTRONIC)) and values.get(EINVOICE_STATE) not in EINVOICE_FINAL
