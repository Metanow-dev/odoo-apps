"""The Kosovo add-on in Albanian and Serbian (Latin), through Odoo's own catalogues (DEV-2585, DEV-2586).

Kosovo has two official languages, and a cashier or a manager reads the add-on in the one their
Odoo user is set to. The source text is English, Odoo's own source language; i18n/ holds the
template Odoo's exporter writes (metanow_fiscalization_pos.pot) and one catalogue per language,
sq.po and sr@latin.po, which Odoo loads by the user's language.

What is pinned here, without an Odoo server:

* every text the module shows -- a Python message, a field's label or help, a selection's label,
  a view's words, an action, a menu, a scheduled job -- is in the template, and the template holds
  nothing the module no longer says;
* every term of the template has its Albanian and its Serbian text, keeps its placeholders, and
  keeps the references Odoo matches it by: **a missing key fails CI**;
* the fixed legal words the receipt prints (spec/kosovo/receipt-layout/receipt.json) are never a
  term, so the printed receipt is byte for byte the same in every language;
* the Serbian catalogue says, in its header, that a machine drafted it and that a native speaker
  has not read it yet;
* a cashier set to Albanian or Serbian reads a refusal, the paper receipt's form and its incident
  list in that language, through the module's own code paths.
"""

import ast
import re
import unittest
import xml.etree.ElementTree as ElementTree
from types import SimpleNamespace

import fake_odoo
import po
import support
from metanow_fiscalization.efis import kosovo
from metanow_fiscalization.efis import profile as efis_profile
from odoo.addons.metanow_fiscalization_pos import paper
from odoo.addons.metanow_fiscalization_pos.models import mapping
from test_pos_order import company, environment, order, order_line, till

MODULE = support.KOSOVO_MODULE_DIR
MODULE_NAME = MODULE.name
I18N = MODULE / "i18n"
TEMPLATE = I18N / f"{MODULE_NAME}.pot"
# Odoo's language codes and the file each one reads (odoo/tools/translate.py get_po_paths): sq_AL
# reads sq.po, its base language; Serbian in Latin script is sr@latin and reads sr@latin.po.
LANGUAGES = {"sq_AL": I18N / "sq.po", "sr@latin": I18N / "sr@latin.po"}

# The receipt builder lives in the base module and knows no language; its refusals are said to a
# cashier only by this module, so their templates are this module's terms (kosovo.Problem).
RECEIPT_BUILDER = support.MODULE_DIR / "efis" / "kosovo.py"

RECEIPT_TEMPLATE = MODULE / "report" / "pos_order_receipt.xml"
RECEIPT_TEMPLATE_ID = "pos_receipt_fiscal_block_metanow_fiscal_xk"
# The printed block itself, over plain values, which the template above and the point-of-sale
# receipt both call (DEV-2832 follow-up).
RECEIPT_VALUES_TEMPLATE_ID = "pos_receipt_fiscal_values_metanow_fiscal_xk"
RECEIPT_TILL_TEMPLATE_ID = "pos_order_receipt_metanow_fiscal_xk"

# Fields every model has, which Odoo labels itself and exports for a model this module defines.
MAGIC_FIELDS = {"id", "display_name", "create_uid", "create_date", "write_uid", "write_date"}

# What Odoo translates in a view's arch, as xml_translate reads it (odoo/tools/translate.py).
TRANSLATED_ATTRIBUTES = ("string", "help", "sum", "avg", "confirm", "placeholder", "alt", "title",
                         "aria-label", "aria-keyshortcuts", "aria-placeholder", "aria-roledescription",
                         "aria-valuetext", "value_label", "data-tooltip", "label")


def _words(text):
    return " ".join(text.split())


# ------------------------------------------------------------------ what the module says


def _python_terms(path, callables=("_", "_lt"), constructors=()):
    """Literal texts passed to _(), _lt() or env._() -- what Odoo's exporter collects -- and to
    any named constructor (the receipt builder's Problem)."""
    terms = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if not isinstance(node, ast.Call) or not node.args:
            continue
        name = node.func.id if isinstance(node.func, ast.Name) else (
            node.func.attr if isinstance(node.func, ast.Attribute) else None)
        if name in callables or name in constructors:
            first = node.args[0]
            if isinstance(first, ast.Constant) and isinstance(first.value, str):
                terms.add(first.value)
    return terms


def _module_constants(tree):
    return {target.id: node.value for node in tree.body if isinstance(node, ast.Assign)
            for target in node.targets if isinstance(target, ast.Name)}


def _model_terms(path):
    """Field labels, helps, selection labels and model descriptions declared in a Python file."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    constants = _module_constants(tree)
    terms = set()
    for cls in (node for node in tree.body if isinstance(node, ast.ClassDef)):
        for statement in cls.body:
            if not isinstance(statement, ast.Assign):
                continue
            value = statement.value
            names = [target.id for target in statement.targets if isinstance(target, ast.Name)]
            if names == ["_description"] and isinstance(value, ast.Constant):
                terms.add(value.value)
            if not (isinstance(value, ast.Call) and isinstance(value.func, ast.Attribute)
                    and isinstance(value.func.value, ast.Name) and value.func.value.id == "fields"):
                continue
            for keyword in value.keywords:
                if keyword.arg in ("string", "help") and isinstance(keyword.value, ast.Constant):
                    terms.add(keyword.value.value)
            if value.func.attr == "Selection" and value.args:
                selection = value.args[0]
                if isinstance(selection, ast.Name):
                    selection = constants[selection.id]
                elif isinstance(selection, ast.Attribute) and isinstance(selection.value, ast.Name):
                    # A list another file of the package declares (deposit.STATES).
                    sibling = ast.parse((path.parent / f"{selection.value.id}.py").read_text(encoding="utf-8"))
                    selection = _module_constants(sibling)[selection.attr]
                for option in selection.elts:
                    terms.add(option.elts[1].value)
    return terms


def _arch_terms(element):
    """A view's translatable words, leaving out what t-translation="off" fences off.

    As xml_translate, a text with no letter in it (a "1" setting an attribute) is not a term.
    """
    if element.get("t-translation", "").strip() == "off":
        return set()
    terms = {element.get(name) for name in TRANSLATED_ATTRIBUTES if element.get(name)}
    for text in (element.text, element.tail):
        if text and text.strip():
            terms.add(_words(text))
    for child in element:
        terms |= _arch_terms(child)
        if child.tail and child.tail.strip() and child.get("t-translation", "").strip() == "off":
            terms.add(_words(child.tail))
    return {term for term in terms if re.search(r"[^\W\d_]", term)}


def _xml_terms(path):
    terms = set()
    for element in ElementTree.parse(path).getroot():
        if element.tag == "menuitem" and element.get("name"):
            terms.add(element.get("name"))
        if element.tag == "template":
            for child in element:
                terms |= _arch_terms(child)
        if element.tag != "record":
            continue
        model = element.get("model")
        for field in element.findall("field"):
            name = field.get("name")
            if model == "ir.ui.view" and name == "arch":
                for child in field:
                    terms |= _arch_terms(child)
            elif model in ("ir.actions.act_window", "ir.cron") and name == "name":
                terms.add(field.text.strip())
            elif model == "ir.actions.act_window" and name == "help":
                for child in field:
                    terms |= {term for term in _arch_terms(child) if term}
    return terms


def _manifest_terms():
    manifest = ast.literal_eval((MODULE / "__manifest__.py").read_text(encoding="utf-8"))
    return {manifest["name"], manifest["summary"], manifest["description"]}


def source_terms():
    """Every text the module shows a person, read from its source as Odoo's exporter reads it."""
    terms = _manifest_terms()
    for path in sorted(MODULE.rglob("*.py")):
        if "__pycache__" in path.parts:
            continue
        terms |= _python_terms(path) | _model_terms(path)
    terms |= _python_terms(RECEIPT_BUILDER, callables=(), constructors=("Problem",))
    data = ast.literal_eval((MODULE / "__manifest__.py").read_text(encoding="utf-8"))["data"]
    for name in data:
        if name.endswith(".xml"):
            terms |= _xml_terms(MODULE / name)
    return terms


def own_models():
    source = "\n".join(path.read_text(encoding="utf-8") for path in MODULE.rglob("*.py"))
    return {name.replace(".", "_") for name in re.findall(r'^\s*_name\s*=\s*"([^"]+)"', source, re.MULTILINE)}


def is_odoos_own(entry):
    """A term Odoo itself puts in the module's template: the name of a model the module only
    extends, or the label of a field every model has. Its text is Odoo's, not the module's."""
    own = own_models()
    for reference in entry.references:
        kind, _, xml_id = reference.partition(":")[2].partition(":")
        name = xml_id.split(".", 1)[-1]
        if kind == "ir.model,name" and name.removeprefix("model_") not in own:
            continue
        if kind == "ir.model.fields,field_description" and name.rsplit("__", 1)[-1] in MAGIC_FIELDS:
            continue
        return False
    return True


def fixed_texts():
    """The words the printed receipt carries as the spec writes them, in every language."""
    layout = support.kosovo_layout()
    texts = set(layout["labels"].values()) | set(layout["notices"].values())
    texts |= {kind["caption"] for kind in layout["receiptKinds"].values()}
    return {text for text in texts if text.strip("-").strip()}


def _contains(text, fixed):
    return re.search(rf"(?<!\w){re.escape(fixed)}(?!\w)", text) is not None


# ------------------------------------------------------------------ the catalogues


class CatalogueTests(unittest.TestCase):
    """The template is what the module says, and each language says all of it."""

    @classmethod
    def setUpClass(cls):
        cls.template = po.read(TEMPLATE)
        cls.languages = {lang: po.read(path) for lang, path in LANGUAGES.items()}

    def test_the_folder_holds_the_template_and_one_catalogue_per_language(self):
        self.assertEqual(
            sorted(path.name for path in I18N.iterdir()),
            sorted([TEMPLATE.name] + [path.name for path in LANGUAGES.values()]))

    def test_every_text_the_module_says_is_in_the_template(self):
        missing = sorted(source_terms() - set(self.template.by_msgid()))
        self.assertEqual(missing, [], "regenerate i18n/metanow_fiscalization_pos.pot (see its header)")

    def test_the_template_holds_nothing_the_module_no_longer_says(self):
        said = source_terms()
        stale = sorted(entry.msgid for entry in self.template.entries
                       if entry.msgid not in said and not is_odoos_own(entry))
        self.assertEqual(stale, [])

    def test_the_template_has_no_translation_and_no_duplicate(self):
        msgids = [entry.msgid for entry in self.template.entries]
        self.assertEqual(len(msgids), len(set(msgids)))
        self.assertEqual([entry.msgid for entry in self.template.entries if entry.msgstr], [])

    def test_every_term_has_its_albanian_and_its_serbian_text(self):
        # The check DEV-2585 asks for: a key with no text in either language fails CI.
        for lang, catalogue in self.languages.items():
            with self.subTest(lang=lang):
                translated = catalogue.translations()
                missing = sorted(entry.msgid for entry in self.template.entries
                                 if not translated.get(entry.msgid, "").strip())
                self.assertEqual(missing, [], f"{lang}: terms with no text")

    def test_a_catalogue_holds_the_templates_terms_and_no_other(self):
        for lang, catalogue in self.languages.items():
            with self.subTest(lang=lang):
                self.assertEqual(sorted(catalogue.by_msgid()), sorted(self.template.by_msgid()))

    def test_a_term_keeps_the_references_and_the_python_mark_odoo_loads_it_by(self):
        # Odoo finds a field's label by its reference and loads a Python message only when the
        # entry is marked odoo-python, so a catalogue that drops either reads as untranslated.
        template = self.template.by_msgid()
        for lang, catalogue in self.languages.items():
            for entry in catalogue.entries:
                with self.subTest(lang=lang, msgid=entry.msgid):
                    source = template[entry.msgid]
                    self.assertEqual(sorted(entry.references), sorted(source.references))
                    self.assertEqual(entry.is_python, source.is_python)

    def test_a_translation_keeps_its_placeholders(self):
        for lang, catalogue in self.languages.items():
            for entry in catalogue.entries:
                with self.subTest(lang=lang, msgid=entry.msgid):
                    self.assertEqual(po.placeholders(entry.msgstr), po.placeholders(entry.msgid))

    def test_each_catalogue_names_its_language(self):
        self.assertEqual(self.languages["sq_AL"].header_field("Language"), "sq")
        self.assertEqual(self.languages["sr@latin"].header_field("Language"), "sr@latin")
        for catalogue in self.languages.values():
            self.assertIn("charset=UTF-8", catalogue.header_field("Content-Type"))

    def test_the_serbian_catalogue_says_it_is_a_machine_draft_awaiting_a_native_reader(self):
        header = " ".join(self.languages["sr@latin"].leading_comments).lower()
        self.assertIn("machine-drafted", header)
        self.assertIn("native", header)

    def test_the_receipt_builders_refusals_are_python_terms(self):
        # They are said through env._ in this module, which reads only odoo-python terms.
        template = self.template.by_msgid()
        for term in _python_terms(RECEIPT_BUILDER, callables=(), constructors=("Problem",)):
            with self.subTest(term=term):
                self.assertTrue(template[term].is_python)

    def test_every_field_states_its_english_label(self):
        # A field without a label is exported under one Odoo makes up from its name, which no
        # translator would recognise; each one says what it is, in English.
        unlabelled = []
        for path in sorted(MODULE.rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if (isinstance(node, ast.Assign) and isinstance(node.value, ast.Call)
                        and isinstance(node.value.func, ast.Attribute)
                        and isinstance(node.value.func.value, ast.Name)
                        and node.value.func.value.id == "fields"):
                    keywords = {keyword.arg for keyword in node.value.keywords}
                    if not keywords & {"string", "related"}:
                        unlabelled.append(f"{path.name}: {node.targets[0].id}")
        self.assertEqual(unlabelled, [])


class FixedLegalTextTests(unittest.TestCase):
    """What the receipt prints is the spec's wording in every language (DEV-2585)."""

    @classmethod
    def setUpClass(cls):
        cls.template = po.read(TEMPLATE)
        cls.languages = {lang: po.read(path) for lang, path in LANGUAGES.items()}

    def test_the_fixed_words_include_the_three_the_spec_names(self):
        self.assertTrue({"e-kupon", "OFFLINE", "KOPJE E KUPONIT"} <= fixed_texts())

    def test_the_printed_block_is_fenced_off_from_translation(self):
        root = ElementTree.parse(RECEIPT_TEMPLATE).getroot()
        templates = {element.get("id"): element for element in root}
        children = list(templates[RECEIPT_VALUES_TEMPLATE_ID])
        self.assertEqual(len(children), 1, "the whole printed block is one element")
        self.assertEqual(children[0].get("t-translation"), "off")
        self.assertEqual(_arch_terms(children[0]), set())
        # The two ways in print nothing of their own, so they hold no term either.
        for name in (RECEIPT_TEMPLATE_ID, RECEIPT_TILL_TEMPLATE_ID):
            self.assertEqual(_arch_terms(templates[name]), set(), name)

    def test_no_term_comes_from_the_printed_block(self):
        for catalogue in [self.template, *self.languages.values()]:
            for entry in catalogue.entries:
                for reference in entry.references:
                    for template_id in (RECEIPT_TEMPLATE_ID, RECEIPT_VALUES_TEMPLATE_ID, RECEIPT_TILL_TEMPLATE_ID):
                        self.assertNotIn(template_id, reference, f"{catalogue.path.name}: {entry.msgid}")

    def test_no_fixed_word_is_a_term_of_its_own(self):
        # A term equal to a printed word could be translated, and the receipt would then print
        # the translation. NUIKF is the form's label of the code too, and is kept by the test below.
        terms = set(self.template.by_msgid())
        self.assertEqual(sorted((fixed_texts() & terms) - {"NUIKF"}), [])

    def test_a_fixed_word_inside_a_term_stays_byte_for_byte_in_every_language(self):
        for lang, catalogue in self.languages.items():
            for entry in catalogue.entries:
                for fixed in fixed_texts():
                    if _contains(entry.msgid, fixed):
                        with self.subTest(lang=lang, msgid=entry.msgid, fixed=fixed):
                            self.assertTrue(_contains(entry.msgstr, fixed), entry.msgstr)

    def test_the_printed_block_reads_the_same_in_every_language(self):
        # The block as Odoo would render it with each catalogue applied: every word the block
        # holds is replaced by its translation if a catalogue had one. None has, so the bytes do
        # not move.
        original = RECEIPT_TEMPLATE.read_bytes()
        for lang, catalogue in self.languages.items():
            with self.subTest(lang=lang):
                self.assertEqual(_translated(RECEIPT_TEMPLATE, catalogue.translations()), original)


def _translated(path, translations):
    """The template's bytes with every translatable word of it replaced as xml_translate would."""
    tree = ElementTree.parse(path)

    def visit(element):
        if element.get("t-translation", "").strip() == "off":
            return
        for name in TRANSLATED_ATTRIBUTES:
            if element.get(name) in translations:
                element.set(name, translations[element.get(name)])
        if element.text and _words(element.text) in translations:
            element.text = translations[_words(element.text)]
        for child in element:
            visit(child)
            if child.tail and _words(child.tail) in translations:
                child.tail = translations[_words(child.tail)]

    root = tree.getroot()
    before = ElementTree.tostring(root)
    for template in root:
        for child in template:
            visit(child)
    after = ElementTree.tostring(root)
    # Nothing translated: the file Odoo renders is the file as written. Anything translated: the
    # rewritten tree, which can never equal the original bytes.
    return path.read_bytes() if after == before else after


# ------------------------------------------------------------------ in the reader's language


def _in(lang):
    """An environment whose user reads `lang`, as Odoo's env.lang."""
    env = environment()
    env.lang = lang
    return env


def _catalogue(lang):
    return po.read(LANGUAGES[lang]).translations()


class ReaderLanguageTests(unittest.TestCase):
    """The module's own code paths, said in the language the user is set to."""

    def test_an_english_user_reads_the_source_text(self):
        for lang in (None, "en_US"):
            with self.subTest(lang=lang):
                env = _in(lang)
                record = order(env, company(env), config_id=till(metanow_fiscal_xk_location=False))
                with self.assertRaises(fake_odoo.UserError) as caught:
                    record._metanow_fiscal_xk_payload()
                self.assertEqual(str(caught.exception),
                                 f"{record.name}: efis would not accept this receipt.\n"
                                 "The point of sale has no location.")

    def test_a_refusal_of_the_receipt_builder_is_said_in_the_users_language(self):
        for lang in LANGUAGES:
            with self.subTest(lang=lang):
                env = _in(lang)
                record = order(env, company(env), lines=[order_line(env, tax_ids=[])])
                with self.assertRaises(fake_odoo.UserError) as caught:
                    record._metanow_fiscal_xk_payload()
                text = str(caught.exception)
                said = _catalogue(lang)
                head = said["%(order)s: efis would not accept this receipt."] % {"order": record.name}
                line = said["Line %(line)s: the Odoo tax is not mapped to a Kosovo VAT rate."] % {"line": 1}
                self.assertEqual(text, f"{head}\n{line}")

    def test_a_refusal_of_the_module_itself_is_said_in_the_users_language(self):
        for lang in LANGUAGES:
            with self.subTest(lang=lang):
                env = _in(lang)
                record = order(env, company(env))
                with self.assertRaises(fake_odoo.UserError) as caught:
                    record._metanow_fiscal_xk_paper_check()
                expected = _catalogue(lang)[
                    "%(order)s: this order was not opened for a paper receipt from the special block."]
                self.assertEqual(str(caught.exception), expected % {"order": record.name})

    def test_the_paper_receipts_refusal_reads_in_the_users_language_and_keeps_efis_words(self):
        for lang in LANGUAGES:
            with self.subTest(lang=lang):
                said = _catalogue(lang)
                text = paper.explain("special_block_serial_taken: A-7 is taken.", say=_say(lang))
                self.assertEqual(text.splitlines(), [
                    said[paper.REFUSED_NO_NUMBER],
                    said[paper.REFUSALS[paper.SERIAL_TAKEN]],
                    "efis: special_block_serial_taken: A-7 is taken.",
                ])

    def test_an_incident_in_the_list_reads_in_the_users_language_with_its_times_as_efis_gave_them(self):
        incident = {"stopped_at": "2026-11-30T08:00:00+00:00", "restored_at": None,
                    "cause": "Pajisja nuk ndizet", "register_by": "2026-12-07T08:00:00+00:00"}
        for lang in LANGUAGES:
            with self.subTest(lang=lang):
                said = _catalogue(lang)
                self.assertEqual(
                    paper.label(incident, say=_say(lang)),
                    f"2026-11-30T08:00:00+00:00 → {said['still open']} · Pajisja nuk ndizet · "
                    + said["register by %(time)s"] % {"time": "2026-12-07T08:00:00+00:00"})

    def test_every_receipt_builder_refusal_has_a_translation_that_formats(self):
        # Each template is filled with the values it is said with; a translation that dropped
        # or renamed a placeholder would raise here rather than at the till.
        for lang in LANGUAGES:
            said = _catalogue(lang)
            for template in _python_terms(RECEIPT_BUILDER, callables=(), constructors=("Problem",)):
                with self.subTest(lang=lang, template=template):
                    names = re.findall(r"%\((\w+)\)s", template)
                    values = {name: "1" for name in names}
                    self.assertTrue((said[template] % values if values else said[template]).strip())

    def test_a_mapping_refusal_names_the_field_by_its_label_in_the_users_language(self):
        # The label is the one Odoo translated from the field's string (Field._description_string),
        # so the refusal reads as the form the code was typed into.
        for lang in LANGUAGES:
            with self.subTest(lang=lang):
                said = _catalogue(lang)
                env = _in(lang)
                env.company = company(env)
                record = _Configured(env, "metanow_fiscal_xk_unit", "XX", label=said["ATK unit"])
                with self.assertRaises(fake_odoo.ValidationError) as caught:
                    mapping.check([record], "metanow_fiscal_xk_unit", efis_profile.UNITS)
                first = str(caught.exception).splitlines()[0]
                self.assertEqual(first, said["%(label)s: %(code)s is not a code efis publishes."]
                                 % {"label": said["ATK unit"], "code": "XX"})

    def test_a_problem_reads_as_its_english_text_and_keeps_what_it_was_made_of(self):
        problem = kosovo.Problem("Line %(line)s: efis does not know the unit %(unit)s.", line=2, unit="XX")
        self.assertEqual(problem, "Line 2: efis does not know the unit XX.")
        self.assertEqual(problem.template, "Line %(line)s: efis does not know the unit %(unit)s.")
        self.assertEqual(problem.values, {"line": 2, "unit": "XX"})


class _Configured:
    """A record with one mapped code, and the field Odoo would describe in the user's language."""

    def __init__(self, env, field, code, label):
        self.env = env
        setattr(self, field, code)
        self._fields = {field: SimpleNamespace(_description_string=lambda _env: label)}

    def __getitem__(self, name):
        return getattr(self, name)


def _say(lang):
    """env._ for a user reading `lang`, called from the paper module as the model layer calls it."""
    return _in(lang)._


if __name__ == "__main__":
    unittest.main()
