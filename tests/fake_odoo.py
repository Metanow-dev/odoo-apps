"""A stand-in for the few pieces of Odoo the module imports, so its models load without a server.

It is the ORM boundary, mocked: a model instance is one record, write() records each call it
receives, and super()._post() and friends stand for what Odoo itself would do. The real ORM is
exercised by the odoo-install CI job (DEV-1731), not here.
"""

import contextlib
import datetime
import sys
import types


class Field:
    default_value = False

    def __init__(self, *args, **kwargs):
        self.args = args
        self.kwargs = kwargs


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


class Env:
    def __init__(self):
        self.cr = Cursor()
        self.refs = {}
        self.models = {"ir.config_parameter": Parameters({"database.uuid": "db-0001"})}
        self.search_results = []
        # The user posting, the company being worked in, and the companies the user has open.
        # A test sets them when it needs them.
        self.user = None
        self.company = None
        self.companies = []

    def __getitem__(self, name):
        return self.models[name]

    def ref(self, xml_id, raise_if_not_found=True):
        if xml_id not in self.refs and raise_if_not_found:
            raise ValueError(xml_id)
        return self.refs.get(xml_id)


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

    def write(self, vals):
        self.writes.append(dict(vals))
        for name, value in vals.items():
            setattr(self, name, value)
        return True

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

    # mail.thread's chatter, recorded. Odoo's account.move inherits it.
    def message_post(self, body=None, **kwargs):
        self.__dict__.setdefault("messages", []).append(body)
        return True

    def search_count(self, domain):
        self.env.counted = getattr(self.env, "counted", []) + [domain]
        return self.env.counts.pop(0) if getattr(self.env, "counts", None) else 0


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
    fields = types.ModuleType("odoo.fields")
    for name in ("Char", "Text", "Selection", "Boolean", "Many2one", "Datetime", "Float", "Monetary"):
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
        "odoo.fields": fields,
        "odoo.models": models,
        "odoo.api": api,
        "odoo.exceptions": exceptions,
        "odoo.tools": tools,
        "odoo.http": http,
    })
    _install_pytz()
    return odoo
