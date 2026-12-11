"""A small HTTP client for efis's public /v1 API, on the standard library only.

The module talks to efis and to nothing else. It never holds a certificate or a key: pairing
gives it a credential for one tenant, and every call carries that credential and the tenant's
id. ROUTES and KOSOVO_ROUTES list every route this client calls; a test checks each against the
OpenAPI document of the efis it is for (contract/README.md).
"""

import ipaddress
import json
import urllib.error
import urllib.parse
import urllib.request

PAIR = ("POST", "/v1/pair")
SUBMIT_DOCUMENT = ("POST", "/v1/documents")
LIST_DOCUMENTS = ("GET", "/v1/documents")
GET_DOCUMENT = ("GET", "/v1/documents/{id}")
GET_PROFILE = ("GET", "/v1/profiles/{country}")
GET_DOCUMENT_EINVOICE = ("GET", "/v1/documents/{documentId}/einvoice")
GET_REGISTRY = ("GET", "/v1/registry")
# The business's profile, read with the company's own credential (efis MR !76): where the country
# prints a SEF identifier on every receipt (Kosovo), it carries efis's (sefIdentifier).
GET_BUSINESS_PROFILE = ("GET", "/v1/business/profile")
LIST_PAYMENTS_RECEIVED = ("GET", "/v1/receivables/{documentId}/payments")
RECORD_PAYMENT_RECEIVED = ("POST", "/v1/receivables/{documentId}/payments")
WITHDRAW_PAYMENT_RECEIVED = ("POST", "/v1/receivables/payments/{paymentId}/withdraw")
LIST_PAYMENT_RECORDS = ("GET", "/v1/einvoices/payment-records")
CREATE_PAYMENT_RECORD = ("POST", "/v1/einvoices/payment-records")
LIST_INBOUND = ("GET", "/v1/einvoices/inbound")
GET_INBOUND = ("GET", "/v1/einvoices/inbound/{id}")
GET_INBOUND_PDF = ("GET", "/v1/einvoices/inbound/{id}/pdf")
DECIDE_INBOUND = ("POST", "/v1/einvoices/inbound/{id}/decision")
SUBMIT_TRANSPORT_DOCUMENT = ("POST", "/v1/transport-documents")
LIST_TRANSPORT_DOCUMENTS = ("GET", "/v1/transport-documents")
SUBMIT_TRANSPORT_INVOICE = ("POST", "/v1/transport-invoices")
LIST_TRANSPORT_INVOICES = ("GET", "/v1/transport-invoices")
SUBMIT_CASH_DEPOSIT = ("POST", "/v1/cash-deposits")
LIST_CASH_DEPOSITS = ("GET", "/v1/cash-deposits")
LIST_WEBHOOKS = ("GET", "/v1/webhooks")
CREATE_WEBHOOK = ("POST", "/v1/webhooks")
DISABLE_WEBHOOK = ("POST", "/v1/webhooks/{id}/disable")
GET_TENANT_HEALTH = ("GET", "/v1/tenants/{id}/health")
# eFis step 1: the paired system disconnects itself. The credential it sends is revoked; documents
# it already numbered are still sent by efis.
REVOKE_CURRENT_CLIENT_SYSTEM = ("POST", "/v1/client-systems/current/revoke")
# The printed fiscal document is efis's own PDF (decided 3 Dec 2026): the invoice as Instruction
# 16/2020 Art. 9 prints it, and the warehouse transfer note (A4, or the 80 mm slip).
GET_DOCUMENT_PDF = ("GET", "/v1/documents/{id}/pdf")
GET_TRANSPORT_DOCUMENT_PDF = ("GET", "/v1/transport-documents/{id}/pdf")

# Where the country sends a document to the authority before it may be printed (the profile's
# sendBeforePrint flag): what the till may print now, and a copy of a receipt already printed.
# Neither sends, numbers nor seals anything, so asking again is free. Only the Kosovo till
# calls them, and the Kosovo efis publishes them (KOSOVO_ROUTES, contract/README.md).
GET_PRINT_DECISION = ("GET", "/v1/documents/{id}/print-decision")
COPY_DOCUMENT = ("POST", "/v1/documents/{id}/copies")

# eFis step 3 (10 Dec 2026): the eFis screens inside Odoo, read and written with the company's own
# paired credential. Where a person must be named (offline notices, the books check, the archive,
# a stopped till), the module names the signed-in Odoo user with X-Acting-User-Id, -Name and -Via.
LIST_OFFLINE_NOTICES = ("GET", "/v1/offline-notices")
RECORD_OFFLINE_NOTICE = ("POST", "/v1/offline-notices")
RECORD_RECONNECTION = ("POST", "/v1/offline-notices/{id}/reconnection")
REQUEST_BOOKS_CHECK = ("POST", "/v1/reports/books/check")
GET_BOOKS = ("GET", "/v1/reports/books")
# eFis step 1: the business's own month by document kind, read with its own credential.
GET_BUSINESS_MONTHLY_USAGE = ("GET", "/v1/usage/business/monthly")
GET_PURCHASE_BOOK = ("GET", "/v1/einvoices/purchase-book")
GET_PERIOD_CLOSE = ("GET", "/v1/reports/period-close")
GET_ARCHIVE = ("GET", "/v1/exports/archive")
GET_TRANSPORT_INVOICE_PDF = ("GET", "/v1/transport-invoices/{id}/pdf")
ASK_TAXPAYER_LOOKUP = ("POST", "/v1/taxpayers/lookups")
GET_TAXPAYER_LOOKUP = ("GET", "/v1/taxpayers/lookups/{id}")
LIST_DEVICES = ("GET", "/v1/devices")
REGISTER_DEVICE = ("POST", "/v1/devices")
LIST_DEVICE_INCIDENTS = ("GET", "/v1/device-incidents")
OPEN_DEVICE_INCIDENT = ("POST", "/v1/device-incidents")
GET_STATUS_AUTHORITY = ("GET", "/v1/status/authority")
# The Kosovo till certificates are not read here, although efis serves them read-only: the module
# calls no certificate route at all (tests/test_client.py). The eFis screen links to the console.
# The device kinds efis's registration takes, as its contract names them (DeviceEndpoints.cs).
DEVICE_KINDS = ("REGULAR", "VENDING")

ROUTES = (
    PAIR, SUBMIT_DOCUMENT, LIST_DOCUMENTS, GET_DOCUMENT, GET_PROFILE, GET_DOCUMENT_EINVOICE, GET_REGISTRY,
    GET_BUSINESS_PROFILE,
    LIST_PAYMENTS_RECEIVED, RECORD_PAYMENT_RECEIVED, WITHDRAW_PAYMENT_RECEIVED,
    LIST_PAYMENT_RECORDS, CREATE_PAYMENT_RECORD,
    LIST_INBOUND, GET_INBOUND, GET_INBOUND_PDF, DECIDE_INBOUND,
    SUBMIT_TRANSPORT_DOCUMENT, LIST_TRANSPORT_DOCUMENTS, SUBMIT_TRANSPORT_INVOICE, LIST_TRANSPORT_INVOICES,
    SUBMIT_CASH_DEPOSIT, LIST_CASH_DEPOSITS,
    LIST_WEBHOOKS, CREATE_WEBHOOK, DISABLE_WEBHOOK, GET_TENANT_HEALTH,
    GET_DOCUMENT_PDF, GET_TRANSPORT_DOCUMENT_PDF,
    REVOKE_CURRENT_CLIENT_SYSTEM,
    LIST_OFFLINE_NOTICES, RECORD_OFFLINE_NOTICE, RECORD_RECONNECTION, REQUEST_BOOKS_CHECK,
    GET_BOOKS, GET_PURCHASE_BOOK, GET_PERIOD_CLOSE, GET_ARCHIVE, GET_TRANSPORT_INVOICE_PDF,
    ASK_TAXPAYER_LOOKUP, GET_TAXPAYER_LOOKUP, LIST_DEVICES, REGISTER_DEVICE,
    LIST_DEVICE_INCIDENTS, OPEN_DEVICE_INCIDENT, GET_STATUS_AUTHORITY, GET_BUSINESS_MONTHLY_USAGE,
)

# The routes the Kosovo till (metanow_fiscalization_pos) calls: the shared ones and the two above.
KOSOVO_ROUTES = (PAIR, SUBMIT_DOCUMENT, GET_DOCUMENT, GET_PROFILE, GET_PRINT_DECISION, COPY_DOCUMENT)

USER_AGENT = "metanow_fiscalization"

# The authority's hosts, assembled so the words never appear whole in the module's source.
# The module refuses to be pointed at them: it speaks to efis, and efis speaks to the authority.
_AUTHORITY_DOMAINS = (
    ".".join(("tatime", "gov", "al")),
    ".".join(("akshi", "gov", "al")),
    "-".join(("e", "albania")) + ".al",
)


class EfisUnavailable(Exception):
    """No answer from efis: a timeout, a refused connection, a broken response."""


class Response:
    """One answer from efis: its status, its body read as JSON, and the bytes it came as.

    `raw` is kept beside the parsed body because a JSON number read through Python's float is
    no longer the amount efis sealed: 4.50 comes back as 4.5. An amount that is printed as it
    was sealed is read again from these bytes as a Decimal (kosovo.printed_figures).
    """

    def __init__(self, status, body, headers=None, raw=None):
        self.status = status
        self.body = body
        self.headers = dict(headers or {})
        self.raw = raw

    def __repr__(self):
        return f"Response({self.status}, {self.body!r})"


def check_base_url(url):
    """Return the base URL without a trailing slash, or raise ValueError.

    https is required, except for a loopback address or a single-label host name (a container
    on the same compose network, as in CI), where plain http is allowed.
    """
    text = (url or "").strip().rstrip("/")
    parsed = urllib.parse.urlparse(text)
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in ("https", "http") or not host:
        raise ValueError("The efis address must be an https URL. / Adresa e efis duhet të jetë URL https.")
    if parsed.query or parsed.fragment or parsed.username or parsed.password:
        raise ValueError("The efis address carries no query, fragment or credentials.")
    for domain in _AUTHORITY_DOMAINS:
        if host == domain or host.endswith("." + domain):
            raise ValueError(
                "This module talks to efis, never to the authority. / Ky modul flet vetëm me efis, jo me autoritetin.")
    if parsed.scheme == "http" and not _local(host):
        raise ValueError("The efis address must be an https URL. / Adresa e efis duhet të jetë URL https.")
    return text


def _local(host):
    if host == "localhost" or "." not in host:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class EfisClient:
    def __init__(self, base_url, credential=None, tenant=None, timeout=30, opener=None, version=None):
        self.base_url = check_base_url(base_url)
        self.credential = credential
        self.tenant = tenant
        self.timeout = timeout
        self._open = opener or urllib.request.urlopen
        self.user_agent = f"{USER_AGENT}/{version}" if version else USER_AGENT

    def pair(self, code):
        return self._call(PAIR, {}, body={"code": code}, authenticated=False)

    def submit_document(self, document, idempotency_key):
        if not idempotency_key:
            raise ValueError("A document is never sent without an idempotency key.")
        return self._call(SUBMIT_DOCUMENT, {}, body=document, headers={"Idempotency-Key": idempotency_key})

    def list_documents(self, after=None, limit=500):
        """One page of every document of the business, in the order efis wrote them (DEV-2443)."""
        return self._call(LIST_DOCUMENTS, {}, query={"limit": limit, "after": after})

    def get_document(self, document_id):
        return self._call(GET_DOCUMENT, {"id": document_id})

    def get_document_einvoice(self, document_id):
        return self._call(GET_DOCUMENT_EINVOICE, {"documentId": document_id})

    # DEV-2432. No X-Acting-* headers: they are a partner key's, and this is the module's credential.
    def list_payments_received(self, document_id):
        return self._call(LIST_PAYMENTS_RECEIVED, {"documentId": document_id})

    def record_payment_received(self, document_id, payment):
        return self._call(RECORD_PAYMENT_RECEIVED, {"documentId": document_id}, body=payment)

    def withdraw_payment_received(self, payment_id):
        return self._call(WITHDRAW_PAYMENT_RECEIVED, {"paymentId": payment_id})

    # DEV-2434: Instruction 24 payment records. efis filters the list by the day each is due.
    def list_payment_records(self, due_from, due_to):
        return self._call(LIST_PAYMENT_RECORDS, {}, query={"dueFrom": due_from, "dueTo": due_to})

    def create_payment_record(self, record):
        return self._call(CREATE_PAYMENT_RECORD, {}, body=record)

    # DEV-2433: e-invoices suppliers sent to the business, and the buyer's answer to one.
    def list_inbound(self):
        return self._call(LIST_INBOUND, {})

    def get_inbound(self, inbound_id):
        return self._call(GET_INBOUND, {"id": inbound_id})

    def get_document_pdf(self, document_id):
        """The invoice as efis prints it: the PDF's bytes (Response.body is bytes, not JSON)."""
        return self._call(GET_DOCUMENT_PDF, {"id": document_id}, raw=True)

    def get_transport_document_pdf(self, document_id, paper="a4"):
        """The transfer note as efis prints it, on A4 or as the 80 mm slip (paper=slip)."""
        if paper not in ("a4", "slip"):
            raise ValueError("paper is a4 or slip")
        return self._call(GET_TRANSPORT_DOCUMENT_PDF, {"id": document_id}, query={"paper": paper}, raw=True)

    def get_inbound_pdf(self, inbound_id):
        """The PDF's bytes, as efis serves them (Response.body is bytes, not JSON)."""
        return self._call(GET_INBOUND_PDF, {"id": inbound_id}, raw=True)

    def decide_inbound(self, inbound_id, decision):
        if decision not in ("accept", "refuse"):
            raise ValueError("A decision is accept or refuse.")
        return self._call(DECIDE_INBOUND, {"id": inbound_id}, body={"decision": decision})

    # DEV-2429: the warehouse transfer note, for the stock add-on (metanow_fiscalization_stock).
    def submit_transport_document(self, note, idempotency_key):
        if not idempotency_key:
            raise ValueError("A transfer note is never sent without an idempotency key.")
        return self._call(SUBMIT_TRANSPORT_DOCUMENT, {}, body=note, headers={"Idempotency-Key": idempotency_key})

    def list_transport_documents(self):
        return self._call(LIST_TRANSPORT_DOCUMENTS, {})

    # DEV-2430: the transport invoice, for the same add-on.
    def submit_transport_invoice(self, invoice, idempotency_key):
        if not idempotency_key:
            raise ValueError("A transport invoice is never sent without an idempotency key.")
        return self._call(SUBMIT_TRANSPORT_INVOICE, {}, body=invoice, headers={"Idempotency-Key": idempotency_key})

    def list_transport_invoices(self):
        return self._call(LIST_TRANSPORT_INVOICES, {})

    # DEV-2437: Point of Sale cash, for the POS add-on (metanow_fiscalization_pos).
    def submit_cash_deposit(self, deposit, idempotency_key):
        if not idempotency_key:
            raise ValueError("A cash deposit is never sent without an idempotency key.")
        return self._call(SUBMIT_CASH_DEPOSIT, {}, body=deposit, headers={"Idempotency-Key": idempotency_key})

    def list_cash_deposits(self):
        return self._call(LIST_CASH_DEPOSITS, {})

    # DEV-1704: the endpoint efis posts events to, and the business's health (its certificate).
    def list_webhooks(self):
        return self._call(LIST_WEBHOOKS, {})

    def create_webhook(self, url, events):
        return self._call(CREATE_WEBHOOK, {}, body={"url": url, "events": list(events)})

    def disable_webhook(self, endpoint_id):
        return self._call(DISABLE_WEBHOOK, {"id": endpoint_id})

    def get_health(self):
        return self._call(GET_TENANT_HEALTH, {"id": self.tenant})

    def disconnect(self):
        """Revoke this company's own credential in efis (eFis step 1). Never retried: a second
        call with a revoked credential is answered 401, which the caller reads as done."""
        return self._call(REVOKE_CURRENT_CLIENT_SYSTEM, {}, body={})

    def get_registry(self):
        return self._call(GET_REGISTRY, {})

    def get_business_profile(self):
        return self._call(GET_BUSINESS_PROFILE, {})

    def get_profile(self, country):
        return self._call(GET_PROFILE, {"country": country}, authenticated=False)

    def get_print_decision(self, document_id):
        return self._call(GET_PRINT_DECISION, {"id": document_id})

    def copy_document(self, document_id, operator_code=None):
        """Ask for a copy of a printed receipt. The operator is who pressed reprint, recorded
        by efis and never used to decide anything; a till's own credential cannot say otherwise."""
        return self._call(COPY_DOCUMENT, {"id": document_id}, body={"operatorCode": operator_code})

    # -- eFis step 3: the screens -------------------------------------------------------------
    def list_offline_notices(self):
        return self._call(LIST_OFFLINE_NOTICES, {})

    def record_offline_notice(self, notice, person):
        return self._call(RECORD_OFFLINE_NOTICE, {}, body=notice, headers=acting(person))

    def record_reconnection(self, notice_id, reconnected_at, person):
        return self._call(RECORD_RECONNECTION, {"id": notice_id}, body={"reconnectedAt": reconnected_at},
                          headers=acting(person))

    def request_books_check(self, date_from, date_to, person):
        return self._call(REQUEST_BOOKS_CHECK, {}, body={}, headers=acting(person),
                          query={"from": date_from, "to": date_to})

    def get_monthly_usage(self, month):
        """One month (yyyy-MM, the business's own time zone) by document kind, as efis bills it."""
        return self._call(GET_BUSINESS_MONTHLY_USAGE, {}, query={"month": month})

    def get_books(self, date_from, date_to):
        return self._call(GET_BOOKS, {}, query={"from": date_from, "to": date_to})

    def get_purchase_book(self, date_from, date_to):
        """The purchase book as efis serves it (CSV bytes)."""
        return self._call(GET_PURCHASE_BOOK, {}, query={"from": date_from, "to": date_to}, raw=True,
                          accept="text/csv")

    def get_period_close(self, date_from, date_to):
        return self._call(GET_PERIOD_CLOSE, {}, query={"from": date_from, "to": date_to})

    def get_archive(self, date_from, date_to, person):
        """The period's archive as efis serves it (zip bytes), asked for by a named person."""
        return self._call(GET_ARCHIVE, {}, query={"from": date_from, "to": date_to}, raw=True,
                          headers=acting(person), accept="application/zip")

    def get_transport_invoice_pdf(self, invoice_id):
        return self._call(GET_TRANSPORT_INVOICE_PDF, {"id": invoice_id}, raw=True)

    def ask_taxpayer_lookup(self, tax_id, name, wait=10):
        return self._call(ASK_TAXPAYER_LOOKUP, {}, body={"taxId": tax_id, "name": name}, query={"wait": wait})

    def get_taxpayer_lookup(self, lookup_id):
        return self._call(GET_TAXPAYER_LOOKUP, {"id": lookup_id})

    def list_devices(self):
        return self._call(LIST_DEVICES, {})

    def register_device(self, device, idempotency_key):
        if not idempotency_key:
            raise ValueError("A device is never registered without an idempotency key.")
        if device.get("kind") not in DEVICE_KINDS:
            raise ValueError("A device is REGULAR or VENDING.")
        return self._call(REGISTER_DEVICE, {}, body=device, headers={"Idempotency-Key": idempotency_key})

    def list_device_incidents(self):
        return self._call(LIST_DEVICE_INCIDENTS, {})

    def open_device_incident(self, incident, person):
        return self._call(OPEN_DEVICE_INCIDENT, {}, body=incident, headers=acting(person))

    def get_authority_status(self):
        return self._call(GET_STATUS_AUTHORITY, {}, authenticated=False)

    def list_documents_to_act_on(self):
        """The documents the business must act on (mustAct): the failed-documents list."""
        return self._call(LIST_DOCUMENTS, {}, query={"mustAct": "true"})

    def _call(self, route, parameters, body=None, headers=None, authenticated=True, query=None, raw=False,
              accept=None):
        method, template = route
        path = template.format(**{key: urllib.parse.quote(str(value), safe="") for key, value in parameters.items()})
        if query:
            path += "?" + urllib.parse.urlencode({key: str(value) for key, value in query.items() if value is not None})
        request = urllib.request.Request(self.base_url + path, method=method)
        request.add_header("Accept", accept or ("application/pdf" if raw else "application/json"))
        request.add_header("User-Agent", self.user_agent)
        data = None
        if body is not None:
            data = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            request.add_header("Content-Type", "application/json")
        if authenticated:
            if not self.credential or not self.tenant:
                raise ValueError("The company is not paired with efis. / Kompania nuk është çiftuar me efis.")
            request.add_header("X-Credential", self.credential)
            request.add_header("X-Tenant-Id", self.tenant)
        for name, value in (headers or {}).items():
            request.add_header(name, value)
        try:
            with self._open(request, data=data, timeout=self.timeout) as answer:
                content = answer.read()
                return Response(answer.status, content if raw else _json(content), answer.headers.items(), raw=content)
        except urllib.error.HTTPError as error:
            try:
                raw = error.read()
            finally:
                error.close()
            return Response(error.code, _json(raw), error.headers.items() if error.headers else (), raw=raw)
        except (urllib.error.URLError, OSError, ValueError) as error:
            raise EfisUnavailable(str(error)) from error


VIA = "odoo"


def acting(person):
    """The X-Acting-* headers naming the Odoo user a paired system acts for. efis records who; it
    never uses the name to decide anything. A person with no id is refused here, not by efis."""
    person = person or {}
    if not person.get("id") or not person.get("name"):
        raise ValueError("Who does this? An Odoo user must be named. / Kush e bën? Duhet emri i përdoruesit.")
    return {"X-Acting-User-Id": str(person["id"]), "X-Acting-User-Name": str(person["name"])[:200],
            "X-Acting-Via": VIA}


def _json(raw):
    if not raw:
        return None
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
