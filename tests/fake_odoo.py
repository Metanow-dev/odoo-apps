"""A stand-in for the few pieces of Odoo the module imports, so its models load without a server.

It is the ORM boundary, mocked: a model instance is one record, write() records each call it
receives, and super()._post() and friends stand for what Odoo itself would do. The real ORM is
exercised by the odoo-install CI job (DEV-1731), not here.
"""

import contextlib
import datetime
import functools
import importlib
import pkgutil
import sys
import types
from pathlib import Path

import po


class Field:
    default_value = False

    def __init__(self, *args, **kwargs):
        self.args = args
        self.kwargs = kwargs
        # A declared default is what the field reads before anything is written, as in Odoo.
        if "default" in kwargs and not callable(kwargs["default"]):
            self.default_value = kwargs["default"]


class Integer(Field):
    default_value = 0


class Date(Field):
    # Odoo's "today" in the user's time zone; a test passes its own day where it matters.
    @staticmethod
    def context_today(record):
        import datetime
        return datetime.date.today()


class UserError(Exception):
    pass


class ValidationError(Exception):
    pass


class Cursor:
    def __init__(self):
        self.statements = []
        self.locked = set()
        self._last = None

    def execute(self, query, params=None):
        self.statements.append((query, params))
        self._last = params[0] if params else None

    def fetchone(self):
        if self._last in self.locked:
            return None
        return (self._last,)

    @contextlib.contextmanager
    def savepoint(self, flush=True):
        self.statements.append(("SAVEPOINT", None))
        try:
            yield
        except Exception:
            self.statements.append(("ROLLBACK TO SAVEPOINT", None))
            raise


class Trigger:
    def __init__(self):
        self.count = 0

    def _trigger(self):
        self.count += 1


class Parameters:
    def __init__(self, values):
        self.values = values

    def sudo(self):
        return self

    # Odoo 19 reads parameters with get_param; the typed readers are Odoo 20's, so a call to one
    # fails here as it does there.
    def get_param(self, name, default=False):
        return self.values.get(name, default)

    def set_param(self, name, value):
        self.values[name] = value


def _calling_module(frame):
    """The add-on a frame's code belongs to, as Odoo's get_translated_module reads it."""
    name = frame.f_globals.get("__name__", "")
    if name.startswith("odoo.addons."):
        name = name[len("odoo.addons."):]
    return name.split(".", 1)[0]


@functools.lru_cache(maxsize=None)
def code_translations(module, lang):
    """What Odoo's CodeTranslations loads for a module and a language: the Python terms of
    i18n/<base language>.po and then i18n/<lang>.po (get_po_paths), translated ones only."""
    package = sys.modules.get(module)
    if package is None or not getattr(package, "__file__", None):
        return {}
    folder = Path(package.__file__).resolve().parent / "i18n"
    base = lang.split("_", 1)[0]
    found = {}
    for name in dict.fromkeys((base, lang)):
        path = folder / f"{name}.po"
        if path.is_file():
            found.update({entry.msgid: entry.msgstr for entry in po.read(path).entries
                          if entry.is_python and entry.msgstr})
    return found


class Env:
    def __init__(self, lang=None):
        self.cr = Cursor()
        self.refs = {}
        self.models = {"ir.config_parameter": Parameters({"database.uuid": "db-0001"})}
        self.search_results = []
        # The user posting, the company being worked in, and the companies the user has open.
        # A test sets them when it needs them.
        self.user = None
        self.company = None
        self.companies = []
        # The user's language, as Odoo's env.lang. None reads as en_US: the source text.
        self.lang = lang

    def __getitem__(self, name):
        return self.models[name]

    def _(self, source, *args, **kwargs):
        """Odoo's env._: the source in the caller's module's catalogue for env.lang, formatted.

        The module is the calling code's, as Odoo finds it from the caller's frame, so a text is
        looked up in the catalogue of the add-on that says it.
        """
        assert not (args and kwargs), "Use args or kwargs, not both"
        translation = source
        if self.lang and self.lang != "en_US":
            module = _calling_module(sys._getframe(1))
            translation = code_translations(module, self.lang).get(source, source)
        values = args or kwargs
        return translation % values if values else translation

    def ref(self, xml_id, raise_if_not_found=True):
        if xml_id not in self.refs and raise_if_not_found:
            raise ValueError(xml_id)
        return self.refs.get(xml_id)


def _is_commands(value):
    return isinstance(value, list) and bool(value) and all(isinstance(one, tuple) for one in value)


def _path(record, path):
    """Odoo's dotted field path across related records."""
    value = record
    for name in path.split("."):
        if not value:
            return value
        value = getattr(value, name)
    return value


class Records(list):
    """A stand-in for a recordset of related records: a one2many or many2many field.

    Only the four things the module asks of one -- filtered, mapped, indexing, and reading a
    field off a single record -- so the module's own code is exercised and Odoo's is not
    reimplemented here. The real recordset is exercised by the odoo-install CI job.
    """

    def filtered(self, predicate):
        if isinstance(predicate, str):
            return Records(record for record in self if _path(record, predicate))
        return Records(record for record in self if predicate(record))

    def mapped(self, path):
        found = Records()
        for record in self:
            value = _path(record, path)
            values = list(value) if isinstance(value, (list, tuple)) else [value]
            for one in values:
                if one and one not in found:
                    found.append(one)
        return found

    def __getattr__(self, name):
        if len(self) == 1:
            return getattr(self[0], name)
        raise AttributeError(f"{name} of {len(self)} records")


class Model:
    """One record. Unset fields read as Odoo's False (0 for integers)."""

    _inherit = None

    def __init__(self, env=None, **values):
        for name in dir(type(self)):
            attribute = getattr(type(self), name, None)
            if isinstance(attribute, Field):
                object.__setattr__(self, name, attribute.default_value)
        self.env = env or Env()
        self.writes = []
        self.base_calls = []
        self.id = values.pop("id", 1)
        for name, value in values.items():
            setattr(self, name, value)

    def __iter__(self):
        yield self

    def __len__(self):
        return 1

    def __getitem__(self, name):
        return getattr(self, name)

    def ensure_one(self):
        return self

    def sudo(self):
        return self

    def with_company(self, company):
        # Odoo reads company-dependent fields for the given company; a test sets them per company
        # in company_values.
        values = getattr(self, "company_values", {}).get(id(company), {})
        view = type(self).__new__(type(self))
        view.__dict__.update(self.__dict__)
        view.__dict__.update(values)
        return view

    def invalidate_recordset(self, fnames=None):
        self.base_calls.append("invalidate_recordset")

    def exists(self):
        return self

    def browse(self, ids):
        return self

    def write(self, vals):
        self.writes.append(dict(vals))
        for name, value in vals.items():
            if _is_commands(value):
                self._apply_commands(name, value)
                continue
            setattr(self, name, value)
        return True

    def _apply_commands(self, name, commands):
        """Odoo's one2many write commands, as far as the module uses them: (1, id, values)."""
        existing = {record.id: record for record in getattr(self, name, None) or []}
        for command in commands:
            if command[0] != 1:
                raise ValueError(f"only an update command is mocked, not {command[0]}")
            record = existing.get(command[1])
            if record is None:
                raise ValueError(f"{name} has no record {command[1]}")
            for field, value in command[2].items():
                setattr(record, field, value)

    def search(self, domain, order=None, limit=None):
        self.env.last_domain = domain
        return list(self.env.search_results)

    # What Odoo itself does, recorded rather than performed.
    def _post(self, soft=True):
        self.base_calls.append("_post")
        return self

    def button_draft(self):
        # A test sets draft_refusal to stand for Odoo refusing, e.g. a lock date.
        refusal = getattr(self, "draft_refusal", None)
        if refusal:
            raise UserError(refusal)
        self.base_calls.append("button_draft")
        return True

    def button_cancel(self):
        self.base_calls.append("button_cancel")
        return True

    def unlink(self):
        self.base_calls.append("unlink")
        return True

    # Odoo's standard fields a module reads off a record, unset as Odoo leaves them.
    invoice_user_id = False
    create_uid = False

    # mail.activity.mixin's To-Do, recorded. Odoo's account.move inherits it.
    def activity_schedule(self, act_type_xmlid="", date_deadline=None, summary="", note="", **kwargs):
        self.__dict__.setdefault("activities", []).append(dict(kwargs, act_type=act_type_xmlid, summary=summary, note=note))
        return True

    # mail.thread's chatter, recorded. Odoo's account.move inherits it.
    def message_post(self, body=None, **kwargs):
        self.__dict__.setdefault("messages", []).append(body)
        return True

    def search_count(self, domain):
        self.env.counted = getattr(self.env, "counted", []) + [domain]
        return self.env.counts.pop(0) if getattr(self.env, "counts", None) else 0
    def _process_order(self, order, existing_order):
        self.base_calls.append("_process_order")
        return self.id

    def _load_pos_data_fields(self, *args, **kwargs):
        self.base_calls.append("_load_pos_data_fields")
        return ["name"]

    def _get_xml_ids_to_load(self):
        self.base_calls.append("_get_xml_ids_to_load")
        return ["point_of_sale.pos_order_receipt"]


class TransientModel(Model):
    def get_values(self):
        return {}

    def _prepare_default_reversal(self, move):
        # What Odoo's reversal wizard puts on a credit note, reduced to one recorded key.
        return {"ref": "Reversal"}

    def set_values(self):
        self.base_calls.append("set_values")

    # base.module.uninstall's: the modules an uninstall removes, and the uninstall itself.
    def _get_modules(self):
        return [types.SimpleNamespace(name=name) for name in getattr(self, "module_names", ())]

    def action_uninstall(self):
        self.base_calls.append("action_uninstall")
        return True


def _identity_decorator(*args, **kwargs):
    if len(args) == 1 and callable(args[0]) and not kwargs:
        return args[0]

    def wrap(function):
        return function

    return wrap


class _Zone(datetime.tzinfo):
    """One of pytz's timezones, as the modules use one: a stamp with an explicit offset.

    The real zone is used where the interpreter has the zone database (zoneinfo), so a stamp
    carries Albania's offset of the day, summer time included. Where it does not -- the test
    image is python:3.13-alpine, which ships no tzdata -- the offset is CET, which is what
    Albania is on outside summer. A test must therefore read the offset from the stamp it is
    checking rather than expect one, and no test here depends on the hour.
    """

    def __init__(self, name, fallback=datetime.timedelta(hours=1)):
        self._name = name
        self._fallback = fallback
        try:
            import zoneinfo
            self._zone = zoneinfo.ZoneInfo(name)
        except Exception:  # no zone database: the fixed offset below
            self._zone = None

    def utcoffset(self, dt):
        return self._zone.utcoffset(dt) if self._zone else self._fallback

    def dst(self, dt):
        return self._zone.dst(dt) if self._zone else datetime.timedelta(0)

    def tzname(self, dt):
        return self._zone.tzname(dt) if self._zone else self._name

    def localize(self, moment):
        """pytz's own way of giving a naive moment a zone."""
        return moment.replace(tzinfo=self)


def _install_pytz():
    """pytz comes with Odoo, so the stand-in provides it too (DEV-2641)."""
    if "pytz" in sys.modules and not getattr(sys.modules["pytz"], "__fake__", False):
        return sys.modules["pytz"]
    pytz = types.ModuleType("pytz")
    pytz.__fake__ = True
    pytz.utc = _Zone("UTC", datetime.timedelta(0))
    pytz.timezone = lambda name: _Zone(name)
    sys.modules["pytz"] = pytz
    return pytz


def install():
    """Register the stand-in as 'odoo' unless it is already there."""
    if "odoo" in sys.modules and getattr(sys.modules["odoo"], "__fake__", False):
        return sys.modules["odoo"]
    odoo = types.ModuleType("odoo")
    odoo.__fake__ = True
    # odoo.addons is how one addon imports another inside Odoo, and so how this repository's
    # country layer imports the base module. It carries no path of its own: a module reaches it
    # only through add_addon below, which registers the one module object under both names, so
    # an exception raised under either name is the same class and is caught under the other.
    addons = types.ModuleType("odoo.addons")
    addons.__path__ = []
    odoo.addons = addons
    fields = types.ModuleType("odoo.fields")
    for name in ("Char", "Text", "Selection", "Boolean", "Many2one", "One2many", "Datetime", "Float", "Monetary", "Json",
                 "Html", "Binary"):
        setattr(fields, name, type(name, (Field,), {}))
    fields.Integer = Integer
    fields.Date = Date
    models = types.ModuleType("odoo.models")
    models.Model = Model
    models.TransientModel = TransientModel
    api = types.ModuleType("odoo.api")
    api.model = _identity_decorator
    api.depends = _identity_decorator
    api.constrains = _identity_decorator
    api.model_create_multi = _identity_decorator
    exceptions = types.ModuleType("odoo.exceptions")
    exceptions.UserError = UserError
    exceptions.ValidationError = ValidationError
    http = types.ModuleType("odoo.http")
    # The controller base and route decorator, inert; a test sets the module's request.
    http.Controller = type("Controller", (), {})
    http.route = _identity_decorator
    http.request = None
    odoo.http = http
    tools = types.ModuleType("odoo.tools")
    # Odoo escapes the text and turns its line breaks into <br/>; the tests read the text as is.
    tools.plaintext2html = lambda text, container_tag=None, with_paragraph=True: text
    odoo.tools = tools
    odoo.fields = fields
    odoo.models = models
    odoo.api = api
    odoo.exceptions = exceptions
    sys.modules.update({
        "odoo": odoo,
        "odoo.addons": addons,
        "odoo.fields": fields,
        "odoo.models": models,
        "odoo.api": api,
        "odoo.exceptions": exceptions,
        "odoo.tools": tools,
        "odoo.http": http,
    })
    _install_pytz()
    return odoo


def add_addon(name):
    """Make an installed module importable as odoo.addons.<name>, aliased and not re-executed.

    Every submodule is imported and registered too, because an addon imported a second time
    under a second name would be a second set of classes: one UserError that another layer's
    except clause does not catch.
    """
    addons = sys.modules["odoo.addons"]
    module = importlib.import_module(name)
    sys.modules[f"odoo.addons.{name}"] = module
    setattr(addons, name, module)
    for found in pkgutil.walk_packages(module.__path__, name + "."):
        sys.modules[f"odoo.addons.{found.name}"] = importlib.import_module(found.name)
    return module
