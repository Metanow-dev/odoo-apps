"""The base module's Kosovo texts in Albanian and Serbian (Latin).

The base module writes its texts in Albanian and English side by side. Its Kosovo parts -- the
unit, category and VAT mappings, the invoice issued as a receipt (models/account_move_receipt.py)
and the receipt builder's refusals (efis/kosovo.py) -- are written in English, Odoo's source
language, because Kosovo reads Albanian and Serbian: i18n/ holds their template and one catalogue
per language, which Odoo loads by the user's language (they moved here from the Point of Sale
add-on with the mappings, 5 Dec 2026).

Pinned here: every such text is in the template; every term has its Albanian and its Serbian
text and keeps its placeholders and references; the Serbian catalogue says it is a machine
draft; and a mapping refusal reads in the user's language.
"""

import ast
import unittest
from types import SimpleNamespace

import fake_odoo
import po
import support
from metanow_fiscalization.efis import profile as efis_profile
from metanow_fiscalization.models import mapping
from test_account_move import environment

MODULE = support.MODULE_DIR
I18N = MODULE / "i18n"
TEMPLATE = I18N / "metanow_fiscalization.pot"
LANGUAGES = {"sq_AL": I18N / "sq.po", "sr@latin": I18N / "sr@latin.po"}

# The files whose every text is English and goes through the catalogue.
ENGLISH_FILES = ("models/product.py", "models/uom_uom.py", "models/mapping.py", "models/account_move_receipt.py")
RECEIPT_BUILDER = MODULE / "efis" / "kosovo.py"


def _said(path, constructors=("Problem",)):
    """Every literal a file says through env._ or one of `constructors`, and every field label
    and help, in the order of the source."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    terms = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        said = (isinstance(func, ast.Attribute) and func.attr == "_") or (
            isinstance(func, ast.Name) and func.id in constructors)
        if said and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
            terms.add(node.args[0].value)
        if isinstance(func, ast.Attribute) and getattr(func.value, "id", None) == "fields":
            for keyword in node.keywords:
                if keyword.arg in ("string", "help") and isinstance(keyword.value, ast.Constant):
                    terms.add(keyword.value.value)
    return terms


def source_terms():
    terms = _said(RECEIPT_BUILDER)
    for name in ENGLISH_FILES:
        terms |= _said(MODULE / name)
    return terms


class CatalogueTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.template = po.read(TEMPLATE)
        cls.languages = {lang: po.read(path) for lang, path in LANGUAGES.items()}

    def test_every_kosovo_text_of_the_module_is_in_the_template(self):
        self.assertEqual(sorted(source_terms() - set(self.template.by_msgid())), [])

    def test_the_template_has_no_translation_and_no_duplicate(self):
        msgids = [entry.msgid for entry in self.template.entries]
        self.assertEqual(len(msgids), len(set(msgids)))
        self.assertEqual([entry.msgid for entry in self.template.entries if entry.msgstr], [])

    def test_every_term_has_its_albanian_and_its_serbian_text(self):
        for lang, catalogue in self.languages.items():
            with self.subTest(lang=lang):
                translated = catalogue.translations()
                self.assertEqual(sorted(entry.msgid for entry in self.template.entries
                                        if not translated.get(entry.msgid, "").strip()), [])
                self.assertEqual(sorted(catalogue.by_msgid()), sorted(self.template.by_msgid()))

    def test_a_term_keeps_its_references_its_python_mark_and_its_placeholders(self):
        template = self.template.by_msgid()
        for lang, catalogue in self.languages.items():
            for entry in catalogue.entries:
                with self.subTest(lang=lang, msgid=entry.msgid):
                    source = template[entry.msgid]
                    self.assertEqual(sorted(entry.references), sorted(source.references))
                    self.assertEqual(entry.is_python, source.is_python)
                    self.assertEqual(po.placeholders(entry.msgstr), po.placeholders(entry.msgid))

    def test_every_reference_is_the_base_modules_own(self):
        for entry in self.template.entries:
            for reference in entry.references:
                self.assertNotIn("metanow_fiscalization_pos", reference, entry.msgid)

    def test_the_serbian_catalogue_says_it_is_a_machine_draft_awaiting_a_native_reader(self):
        header = " ".join(self.languages["sr@latin"].leading_comments).lower()
        self.assertIn("machine-drafted", header)
        self.assertIn("native", header)


class PrintedBlockTests(unittest.TestCase):
    """The receipt block an invoice issued as a receipt prints: the printed layout's own words,
    fixed legal text that is never translated (contract/efis-kosovo-receipt-layout.json)."""

    def block(self):
        import xml.etree.ElementTree as ElementTree
        root = ElementTree.parse(MODULE / "report" / "report_invoice.xml").getroot()
        template = next(t for t in root.iter("template") if t.get("id") == "report_invoice_document_metanow_fiscal_xk")
        return next(e for e in template.iter("div") if e.get("id") == "metanow_fiscal_xk")

    def test_the_block_is_fenced_off_from_translation(self):
        self.assertEqual(self.block().get("t-translation"), "off")

    def test_every_word_it_prints_is_the_layouts_own(self):
        layout = support.kosovo_layout()
        allowed = set(layout["labels"].values()) | set(layout["notices"].values())
        allowed |= {kind["caption"] for kind in layout["receiptKinds"].values()}
        printed = set()
        for element in self.block().iter():
            for text in (element.text,):
                text = " ".join((text or "").split()).rstrip(":").strip()
                if text and element.tag not in ("span",):
                    printed.add(text)
        self.assertTrue(printed)
        self.assertEqual(sorted(printed - allowed), [])
        for label in ("couponId", "verificationNo", "transactionNo", "application", "coupon"):
            self.assertIn(layout["labels"][label], printed)


class _Configured:
    """A record with one mapped code, and the field Odoo would describe in the user's language."""

    def __init__(self, env, field, code, label):
        self.env = env
        setattr(self, field, code)
        self._fields = {field: SimpleNamespace(_description_string=lambda _env: label)}

    def __getitem__(self, name):
        return getattr(self, name)


class ReaderLanguageTests(unittest.TestCase):
    def test_a_mapping_refusal_names_the_field_by_its_label_in_the_users_language(self):
        # The label is the one Odoo translated from the field's string (Field._description_string),
        # so the refusal reads as the form the code was typed into.
        for lang, path in LANGUAGES.items():
            with self.subTest(lang=lang):
                said = po.read(path).translations()
                env = environment()
                env.lang = lang
                env.company = SimpleNamespace(metanow_fiscal_enabled=True,
                                              _metanow_fiscal_profile=support.kosovo_profile)
                record = _Configured(env, "metanow_fiscal_xk_unit", "XX", label=said["ATK unit"])
                with self.assertRaises(fake_odoo.ValidationError) as caught:
                    mapping.check([record], "metanow_fiscal_xk_unit", efis_profile.UNITS)
                first = str(caught.exception).splitlines()[0]
                self.assertEqual(first, said["%(label)s: %(code)s is not a code efis publishes."]
                                 % {"label": said["ATK unit"], "code": "XX"})


if __name__ == "__main__":
    unittest.main()
