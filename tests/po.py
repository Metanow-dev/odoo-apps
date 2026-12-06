"""A reader for the gettext catalogues Odoo ships in a module's i18n/ folder (DEV-2585).

Enough of the PO format for what Odoo writes and reads: comments (`#.` extracted, `#:`
references, `#,` flags), msgid, msgstr and their continuation lines, and the escapes `quote()` in
odoo/tools/translate.py writes. Nothing here imports Odoo, so the catalogue is checked in the
`odoo` CI stage without a server.
"""

import re
from pathlib import Path

_ESCAPES = {"n": "\n", "t": "\t", '"': '"', "\\": "\\"}


def _unquote(text):
    text = text.strip()
    if not (text.startswith('"') and text.endswith('"')):
        raise ValueError(f"not a quoted PO string: {text!r}")
    return re.sub(r"\\(.)", lambda match: _ESCAPES.get(match.group(1), match.group(1)), text[1:-1])


class Entry:
    def __init__(self):
        self.msgid = None
        self.msgstr = None
        self.comments = []
        self.references = []
        self.flags = []

    @property
    def is_python(self):
        """A term Odoo's exporter took from a Python file (`#. odoo-python`)."""
        return "odoo-python" in self.comments

    @property
    def is_header(self):
        return self.msgid == ""


class Catalogue:
    def __init__(self, path, header, entries, leading_comments):
        self.path = Path(path)
        self.header = header
        self.entries = entries
        self.leading_comments = leading_comments

    def by_msgid(self):
        return {entry.msgid: entry for entry in self.entries}

    def translations(self):
        """msgid -> msgstr, the translated ones only: what Odoo looks a code term up in."""
        return {entry.msgid: entry.msgstr for entry in self.entries if entry.msgstr}

    def header_field(self, name):
        for line in self.header.splitlines():
            key, _, value = line.partition(":")
            if key.strip() == name:
                return value.strip()
        return None


def read(path):
    """The catalogue at `path`. Raises ValueError on a line it cannot read, naming the line."""
    path = Path(path)
    entries = []
    leading_comments = []
    current = Entry()
    field = None
    seen_entry = False

    def finish():
        nonlocal current, field
        if current.msgid is not None:
            if current.msgstr is None:
                raise ValueError(f"{path.name}: msgid {current.msgid!r} has no msgstr")
            entries.append(current)
        current = Entry()
        field = None

    for number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw.strip()
        try:
            if not line:
                finish()
                continue
            if line.startswith("#"):
                if current.msgstr is not None:
                    finish()
                if not seen_entry and current.msgid is None and not line.startswith(("#.", "#:", "#,")):
                    leading_comments.append(line[1:].strip())
                elif line.startswith("#."):
                    current.comments.append(line[2:].strip())
                elif line.startswith("#:"):
                    current.references.extend(line[2:].split())
                elif line.startswith("#,"):
                    current.flags.extend(flag.strip() for flag in line[2:].split(","))
                continue
            if line.startswith("msgid "):
                if current.msgstr is not None:
                    finish()
                seen_entry = True
                current.msgid = _unquote(line[len("msgid "):])
                field = "msgid"
                continue
            if line.startswith("msgstr "):
                current.msgstr = _unquote(line[len("msgstr "):])
                field = "msgstr"
                continue
            if line.startswith('"') and field:
                setattr(current, field, getattr(current, field) + _unquote(line))
                continue
        except ValueError as error:
            raise ValueError(f"{path.name}:{number}: {error}") from error
        raise ValueError(f"{path.name}:{number}: cannot read {raw!r}")
    finish()
    header = ""
    if entries and entries[0].is_header:
        header = entries.pop(0).msgstr
    return Catalogue(path, header, entries, leading_comments)


_PLACEHOLDER = re.compile(r"%(?:\((\w+)\))?[sdrf%]")


def placeholders(text):
    """The %-placeholders a text is formatted with, as a sorted list (a translation keeps them)."""
    return sorted(match.group(0) for match in _PLACEHOLDER.finditer(text) if match.group(0) != "%%")
