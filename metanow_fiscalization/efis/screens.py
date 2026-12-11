"""The eFis screens inside Odoo (eFis step 3, 10 Dec 2026): periods, timestamps and what efis
answered, as a page. Nothing here imports Odoo.

efis takes a period as two instants with an explicit offset, half-open, and refuses one longer
than 366 days. A day chosen in Odoo is the user's day: it starts at midnight in the user's time
zone, and the period ends at midnight after its last day. Time zones are pytz's, which Odoo ships
(as the till's deposits do).
"""

import datetime
import html

import pytz

MAX_DAYS = 366


def instant(moment, tz_name):
    """An Odoo datetime (naive, UTC) as efis takes it: the user's offset, whole seconds."""
    if not moment:
        return None
    zone = pytz.timezone(tz_name or "UTC")
    aware = pytz.utc.localize(moment) if moment.tzinfo is None else moment
    return aware.astimezone(zone).replace(microsecond=0).isoformat()


def period(date_from, date_to, tz_name):
    """(from, to) for efis: midnight of the first day to midnight after the last, in the user's zone."""
    if not date_from or not date_to:
        raise ValueError("Choose the first and the last day. / Zgjidhni ditën e parë dhe të fundit.")
    if date_to < date_from:
        raise ValueError("The last day is before the first. / Dita e fundit është para së parës.")
    if (date_to - date_from).days + 1 > MAX_DAYS:
        raise ValueError("efis gives at most 366 days at a time. / efis jep deri në 366 ditë njëherësh.")
    zone = pytz.timezone(tz_name or "UTC")
    start = zone.localize(datetime.datetime.combine(date_from, datetime.time()))
    end = zone.localize(datetime.datetime.combine(date_to + datetime.timedelta(days=1), datetime.time()))
    return start.isoformat(), end.isoformat()


def _cell(value):
    if isinstance(value, dict):
        return "; ".join(f"{html.escape(str(k))}: {_cell(v)}" for k, v in value.items() if v not in (None, "", []))
    if isinstance(value, list):
        return ", ".join(_cell(v) for v in value)
    if value is None:
        return ""
    return html.escape(str(value))


def table(rows):
    """A list of objects as an HTML table, its columns in the order efis wrote them."""
    if not rows:
        return "<p>Asgjë. / Nothing.</p>"
    columns = []
    for row in rows:
        for key in (row if isinstance(row, dict) else {}):
            if key not in columns:
                columns.append(key)
    if not columns:
        return "<ul>" + "".join(f"<li>{_cell(row)}</li>" for row in rows) + "</ul>"
    head = "".join(f"<th>{html.escape(c)}</th>" for c in columns)
    body = "".join("<tr>" + "".join(f"<td>{_cell(row.get(c))}</td>" for c in columns) + "</tr>" for row in rows)
    return f'<table class="table table-sm table-striped"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>'


def page(answer):
    """What efis answered, as a page: the plain values first, then each list or section under
    its own heading, in the order efis wrote them."""
    if isinstance(answer, list):
        return table(answer)
    if not isinstance(answer, dict):
        return f"<p>{_cell(answer)}</p>"
    lists = {k: v for k, v in answer.items() if isinstance(v, (list, dict))}
    plain = {k: v for k, v in answer.items() if k not in lists}
    parts = []
    if plain:
        parts.append("<dl>" + "".join(f"<dt>{html.escape(str(k))}</dt><dd>{_cell(v)}</dd>"
                                       for k, v in plain.items()) + "</dl>")
    for key, rows in lists.items():
        inner = table(rows) if isinstance(rows, list) else page(rows)
        parts.append(f"<h4>{html.escape(str(key))}</h4>" + inner)
    return "".join(parts) or "<p>Asgjë. / Nothing.</p>"
