"""Activating eFis from the client's own Odoo (eFis step 3, 10 Dec 2026).

A database Metanow hosts carries three parameters, written by Metanow's platform when it installs
this module: metanow_platform.efis_activation_url (Metanow's Odoo, https only),
metanow_platform.efis_activation_token (this database's own token) and
metanow_platform.efis_activation_name (the database's name as Metanow knows it). With them, a
company asks Metanow to create its eFis business and is given a single-use pairing code back,
which this module exchanges for its credential exactly as a person typing it would.

Nothing here talks to efis, and nothing here holds a key. A client fault (4xx) is final: it is
shown, never retried. Only an answer that did not arrive is asked again, by the job.
"""

import json
import urllib.error
import urllib.request

# The countries Metanow activates and their numbering models are Metanow's to say (the door's
# "options" answer, {country code: [numbering model, ...]}), never written here: behaviour follows
# data, not a country code. The company asks for its own country (res.company.country_id).

PARAM_URL = "metanow_platform.efis_activation_url"
PARAM_TOKEN = "metanow_platform.efis_activation_token"
PARAM_NAME = "metanow_platform.efis_activation_name"
PARAM_OPTIONS = "metanow_fiscal.activation_options"
STATES = ("requested", "ready", "paired", "refused")
MAX_ANSWER = 64 * 1024


class Unreachable(Exception):
    """Metanow's Odoo did not answer: ask again later."""


def ask(url, payload, opener=urllib.request.urlopen, timeout=20):
    """POST payload to Metanow's activation door. (status, body). Raises Unreachable."""
    if not url or not url.startswith("https://"):
        raise ValueError("The activation address must be https. / Adresa e aktivizimit duhet të jetë https.")
    data = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(url, data=data, method="POST",
                                     headers={"Content-Type": "application/json", "Accept": "application/json"})
    try:
        with opener(request, data=data, timeout=timeout) as answer:
            status, raw = answer.status, answer.read(MAX_ANSWER)
    except urllib.error.HTTPError as error:
        status, raw = error.code, error.read(MAX_ANSWER) if error.fp else b""
        if status >= 500:
            raise Unreachable(f"HTTP {status}") from error
    except (urllib.error.URLError, OSError, TimeoutError) as error:
        raise Unreachable(str(error)) from error
    try:
        body = json.loads(raw.decode("utf-8")) if raw else {}
    except ValueError:
        body = {}
    return status, body if isinstance(body, dict) else {}


def options(body):
    """{country code: (numbering model, ...)} from the door's options answer; {} when unreadable."""
    countries = body.get("countries") if isinstance(body, dict) else None
    if not isinstance(countries, dict):
        return {}
    return {str(code).upper(): tuple(str(m) for m in models)
            for code, models in countries.items() if isinstance(models, list) and models}
