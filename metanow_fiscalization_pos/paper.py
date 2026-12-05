"""A paper receipt from the special block, in efis's own words (DEV-2586, AI MF 01/2026 Art. 45).

When a point of sale stops working, the cashier writes receipts by hand from the special block,
and they are registered with the authority later. efis already knows how: the stop is a device
incident (GET /v1/device-incidents lists the business's incidents), and a paper receipt is an
ordinary POST /v1/documents that carries two things an ordinary receipt never does:

* extension.specialBlock {incidentId, serial}: the incident it was written under and the serial
  printed on the paper, and
* issuedAt: the time written on the paper.

Nothing else differs, so this file adds exactly those two to the body kosovo.build made and
touches nothing else in it. An ordinary receipt keeps leaving issuedAt out: efis dates it from its
own clock and refuses one that states its own time.

Every property name here is one spec/openapi/v1.json publishes (SubmitDocumentRequest.issuedAt,
DocumentExtensionInput.specialBlock, SpecialBlockInput, DeviceIncidentListResponse and
DeviceIncidentResponse); a test checks each against that file. Nothing here imports Odoo.

What a person reads is English here, Odoo's source language, and is said in the reader's language
by the caller: a function that words something takes `say`, which the model layer passes as
`env._` (DEV-2585). The texts kept as constants are marked with `_lt` below so that Odoo's
exporter puts them in this module's catalogue; the model layer translates them where it uses them.
"""

import datetime


def _lt(source):
    """Mark a text for this module's catalogue (Odoo's exporter collects `_lt("...")`).

    A marker only, and not Odoo's lazy translation: nothing here knows the reader's language, so
    the text stays English until the model layer passes it through `env._`.
    """
    return source


def _plain(template, **values):
    """Say a text in English, Odoo's source language: what `say` does when no language is given."""
    return template % values if values else template


# GET /v1/device-incidents: the business's device incidents, latest stop first, each with the
# paper receipts already registered under it. Read through the base module's client, so the call
# carries the same credential and tenant and fails the same way as every other call to efis.
LIST_DEVICE_INCIDENTS = ("GET", "/v1/device-incidents")

ROUTES = (LIST_DEVICE_INCIDENTS,)

# Fields on pos.order. A paper receipt is entered in the back office as an order of its own, and
# the flag is set when it is created there; a sale the till synced never carries it.
PAPER = "metanow_fiscal_xk_paper"
INCIDENT = "metanow_fiscal_xk_block_incident"
SERIAL = "metanow_fiscal_xk_block_serial"
ISSUED_AT = "metanow_fiscal_xk_block_issued_at"

# What was sent under an idempotency key is never changed while that key may be sent again:
# these change only before the first submission, or after efis refused one, which spends no
# number and is answered by a new submission under a new key.
FIELDS = (PAPER, INCIDENT, SERIAL, ISSUED_AT)

# efis's own refusal codes for a paper receipt (KosovoReceiptRefusals in
# src/Efis.Api/Documents/Kosovo/KosovoReceiptDraft.cs; a test reads that file so a renamed code
# fails here), each said in plain words. A code not listed still reaches the person, in efis's
# own words.
SERIAL_TAKEN = "special_block_serial_taken"

REFUSALS = {
    SERIAL_TAKEN: _lt(
        "This serial is already registered for another receipt of this point of sale. "
        "Check the number printed on the paper."),
    "special_block_time_outside_the_incident": _lt(
        "The time written on the paper is not inside the chosen incident (from the stop to the "
        "restore), or it is in the future."),
    "device_incident_not_found": _lt(
        "The chosen incident is not this point of sale's."),
    "special_block_incomplete": _lt(
        "The paper receipt is missing its incident, its serial or the time written on it, or "
        "the serial is too long."),
    "special_block_not_applicable": _lt(
        "efis registers no paper receipts from the special block for this country."),
    "issued_at_set_by_efis": _lt(
        "Only a paper receipt from the special block states its own time."),
}

REFUSED_NO_NUMBER = _lt(
    "efis refused the paper receipt and spent no number. Correct it and register it again.")

# What a paper receipt's block is missing, before anything is numbered. The wizard refuses the
# first one too, before it asks the order to register anything.
NO_INCIDENT = _lt("Choose the device incident the receipt was written under.")
NO_SERIAL = _lt("Enter the serial printed on the paper receipt.")
NO_PAPER_TIME = _lt("Enter the date and time written on the paper receipt.")


class IncidentsUnavailable(Exception):
    """efis did not list the device incidents. The text is for the person, in plain words."""


def _text(value):
    if value is None or value is False:
        return None
    text = str(value).strip()
    return text or None


def issued_at(value):
    """The time written on the paper, as efis reads a timestamp: an explicit offset, no fraction.

    Odoo keeps a datetime in UTC without an offset, so the offset stated is UTC's own. The instant
    is the one the person entered; efis reads the instant, not the wall clock it was written in.
    """
    if value in (None, False, ""):
        return None
    if isinstance(value, str):
        value = datetime.datetime.fromisoformat(value.strip())
    if not isinstance(value, datetime.datetime):
        raise ValueError(f"not a time: {value!r}")
    if value.tzinfo is not None:
        value = value.astimezone(datetime.timezone.utc).replace(tzinfo=None)
    return value.replace(microsecond=0).strftime("%Y-%m-%dT%H:%M:%S") + "+00:00"


def problems(block):
    """What is missing from a paper receipt's block, before anything is numbered, in English.

    Each is one of the marked constants above, so the model layer says it in the reader's language
    with `env._`.
    """
    found = []
    if not _text(block.get("incident_id")):
        found.append(NO_INCIDENT)
    if not _text(block.get("serial")):
        found.append(NO_SERIAL)
    if not _text(block.get("issued_at")):
        found.append(NO_PAPER_TIME)
    return found


def attach(body, block):
    """The body kosovo.build made, with the paper's block and time added and nothing else changed."""
    missing = problems(block)
    if missing:
        raise ValueError("\n".join(missing))
    paper = dict(body)
    extension = dict(paper.get("extension") or {})
    extension["specialBlock"] = {
        "incidentId": _text(block["incident_id"]),
        "serial": _text(block["serial"]),
    }
    paper["extension"] = extension
    paper["issuedAt"] = _text(block["issued_at"])
    return paper


def list_incidents(client):
    """efis's answer to GET /v1/device-incidents, through the base module's client."""
    return client._call(LIST_DEVICE_INCIDENTS, {})


def _platform_error(response):
    body = response.body if isinstance(response.body, dict) else {}
    code = _text(body.get("code")) or f"http_{response.status}"
    detail = _text(body.get("detail"))
    return f"{code}: {detail}" if detail else code


def incidents_for(response, business_unit_code, device_code, say=_plain):
    """This point of sale's incidents from efis's list: the open one first, then latest stop first.

    Incidents are per point of sale (its business unit and device codes), and a paper receipt is
    registered only under one of its own point of sale's, so the others are left out. Each comes
    back with the serials already registered under it, so a serial taken before can be named
    before anything is sent. A refusal is worded with `say`.
    """
    if response is None or not (200 <= response.status < 300):
        if response is not None and response.status in (401, 403):
            raise IncidentsUnavailable(say(_lt(
                "efis no longer recognises this company; pair it again. (%(detail)s)"),
                detail=_platform_error(response)))
        if response is None:
            raise IncidentsUnavailable(say(_lt("efis did not list the device incidents. (no answer)")))
        raise IncidentsUnavailable(say(_lt(
            "efis did not list the device incidents. (%(detail)s)"), detail=_platform_error(response)))
    body = response.body if isinstance(response.body, dict) else {}
    items = body.get("items")
    if not isinstance(items, list):
        raise IncidentsUnavailable(say(_lt("efis answered without a list of incidents.")))
    unit, device = _text(business_unit_code), _text(device_code)
    found = []
    for item in items:
        if not isinstance(item, dict) or not _text(item.get("id")):
            continue
        if _text(item.get("businessUnitCode")) != unit or _text(item.get("deviceCode")) != device:
            continue
        receipts = item.get("receipts") if isinstance(item.get("receipts"), list) else []
        found.append({
            "id": _text(item["id"]),
            "stopped_at": _text(item.get("stoppedAt")),
            "restored_at": _text(item.get("restoredAt")),
            "register_by": _text(item.get("registerBy")),
            "cause": _text(item.get("cause")),
            "serials": [
                _text(receipt.get("serial")) for receipt in receipts
                if isinstance(receipt, dict) and _text(receipt.get("serial"))],
        })
    # efis lists the latest stop first; the one still open, if any, is the likeliest choice.
    return sorted(found, key=lambda incident: incident["restored_at"] is not None)


def label(incident, say=_plain):
    """How an incident reads in the list a person picks from, worded with `say`."""
    restored = incident.get("restored_at") or say(_lt("still open"))
    text = f"{incident.get('stopped_at')} → {restored}"
    if incident.get("cause"):
        text += f" · {incident['cause']}"
    if incident.get("register_by"):
        text += " · " + say(_lt("register by %(time)s"), time=incident["register_by"])
    return text


def explain(error, say=_plain):
    """A stored refusal from efis in plain words, with efis's own text kept after them.

    The stored text is kosovo.py's reading of efis's PlatformError, `code: detail`, so the
    code is what stands before the first colon. The plain words are said with `say`; efis's own
    text is kept as efis wrote it.
    """
    text = _text(error)
    if not text:
        return say(REFUSED_NO_NUMBER)
    code = text.split(":", 1)[0].strip()
    plain = REFUSALS.get(code)
    lines = [say(REFUSED_NO_NUMBER)]
    if plain:
        lines.append(say(plain))
    lines.append(f"efis: {text}")
    return "\n".join(lines)
