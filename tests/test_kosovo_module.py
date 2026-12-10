"""Static checks on the Kosovo till's source and its package.

The Kosovo till lives in the Point of Sale add-on, metanow_fiscalization_pos, beside the Albanian
cash register: one module set for every country, switched on by the paired efis's country
profile. These checks hold for the whole module.

What CLAUDE.md binds an Odoo module to holds for this one too: skip_readonly_check is never
used, the authority's vocabulary never reaches the module, XML IDs are frozen, no key is ever
held or committed, and the zip is reproducible. The printed words are checked against
spec/kosovo/receipt-layout/receipt.json rather than read from this file, so the layout is
changed there and not here.
"""

import ast
import csv
import hashlib
import importlib.util
import re
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ElementTree
import zipfile
from pathlib import Path

import support
from test_module import AUTHORITY_VOCABULARY, FROZEN_XML_IDS as BASE_XML_IDS, GOVERNMENT_HOSTS
from test_module import FROZEN_CASH_REGISTER_XML_IDS

MODULE = support.KOSOVO_MODULE_DIR
MODULE_NAME = MODULE.name


def _token(*parts):
    return "".join(parts)


# The Kosovo authority's own wire names (its coupon message), which belong to efis's gateway and
# never to a client: this module speaks efis's published property names only. Assembled so this
# file does not trip its own check.
KOSOVO_WIRE_VOCABULARY = [
    _token("Pos", "Coupon"), _token("Coupon", "Id"), _token("Business", "Id"),
    _token("Branch", "Id"), _token("Pos", "Id"), _token("Application", "Id"),
    _token("Verification", "No"), _token("Reference", "No"), _token("Total", "NoTax"),
    _token("Total", "ForTax"), _token("Total", "Tax"), _token("Coupon", "Item"),
    _token("Tax", "Group"),
]

# BUILD_SPEC 10.1 and ARCHITECTURE 39: a module's XML IDs are frozen for its life. Adding one
# means adding it here, in a change a human merges.
FROZEN_XML_IDS = {
    "ir_cron_metanow_fiscal_xk_send",
    "ir_cron_metanow_fiscal_xk_decide",
    "pos_config_view_form_metanow_fiscal_xk",
    "view_pos_pos_form_metanow_fiscal_xk",
    "view_users_form_metanow_fiscal_xk",
    "pos_payment_method_view_form_metanow_fiscal_xk",
    "pos_receipt_fiscal_block_metanow_fiscal_xk",
    # DEV-2586: a paper receipt from the special block. Added, none renamed; a human merges this.
    "view_pos_pos_form_metanow_fiscal_xk_paper",
    "action_pos_order_metanow_fiscal_xk_paper",
    "menu_pos_order_metanow_fiscal_xk_paper",
    "metanow_fiscal_xk_special_block_view_form",
    # DEV-2832 follow-up: the fiscal block over plain values, and the block on Odoo 20's own
    # point-of-sale receipt. Added, none renamed; a human merges this.
    "pos_receipt_fiscal_values_metanow_fiscal_xk",
    "pos_order_receipt_metanow_fiscal_xk",
}
# Moved to the base module (decided 5 Dec 2026, before any release): the unit, category and VAT
# mapping views (product_uom_form_view_metanow_fiscal_xk, product_category_form_view_metanow_fiscal_xk,
# product_template_form_view_metanow_fiscal_xk, view_tax_form_metanow_fiscal_xk) and the SEF
# identifier's setting (res_config_settings_view_form_metanow_fiscal_xk, now in the base module's
# own settings block). Their records go from this add-on when it is upgraded.

# The models this module defines, each with its access rule (security/ir.access.csv). Both are
# the special block's form, transient, and reachable by whoever works at a point of sale.
OWN_MODELS = {
    "metanow.fiscal.xk.special.block",
    "metanow.fiscal.xk.special.block.incident",
}


def module_files(*suffixes):
    return sorted(path for path in MODULE.rglob("*") if path.is_file() and path.suffix in suffixes
                  and "__pycache__" not in path.parts)


def manifest():
    return ast.literal_eval((MODULE / "__manifest__.py").read_text(encoding="utf-8"))


class InvariantTests(unittest.TestCase):
    def test_skip_readonly_check_is_never_used(self):
        banned = _token("skip_", "readonly_", "check")
        offenders = [str(path) for path in module_files(".py", ".xml", ".csv", ".js")
                     if banned in path.read_text(encoding="utf-8")]
        self.assertEqual(offenders, [])

    def test_the_authority_vocabulary_stays_out_of_the_module(self):
        offences = []
        for path in module_files(".py", ".xml"):
            source = path.read_text(encoding="utf-8")
            for word in AUTHORITY_VOCABULARY + KOSOVO_WIRE_VOCABULARY:
                if re.search(rf"\b{re.escape(word)}\b", source, re.IGNORECASE):
                    offences.append(f"{path.name}: {word}")
        self.assertEqual(offences, [])

    def test_no_government_host_appears_in_the_module(self):
        offences = []
        for path in module_files(".py", ".xml", ".csv"):
            source = path.read_text(encoding="utf-8").lower()
            for host in GOVERNMENT_HOSTS:
                if host.lower() in source:
                    offences.append(f"{path.name}: {host}")
        self.assertEqual(offences, [])

    def test_the_module_names_no_address_but_its_own_vendors(self):
        # It talks to efis, at the address the company configured, and to nothing else. No host
        # is written into it.
        for path in module_files(".py", ".xml"):
            for url in re.findall(r"https?://[^\s\"'<>)]+", path.read_text(encoding="utf-8")):
                self.assertTrue(url.startswith("https://metanow.com"), f"{path.name}: {url}")

    def test_the_module_never_signs_and_never_holds_a_key(self):
        words = ("pkcs12", "private_key", "load_pem", "load_key_and_certificates", "hashlib", "md5", "sign(")
        offences = [f"{path.name}: {word}" for path in module_files(".py")
                    for word in words if word in path.read_text(encoding="utf-8").lower()]
        self.assertEqual(offences, [])

    def test_the_module_computes_no_number_and_no_security_code(self):
        # Every one of them is efis's. The module carries what efis returned and nothing else.
        source = "\n".join(path.read_text(encoding="utf-8") for path in module_files(".py"))
        for banned in ("random", "uuid4", "secrets"):
            self.assertNotIn(banned, source, banned)

    def test_the_module_keeps_no_table_of_vat_letters(self):
        # Which VAT letter a rate carries is the authority's table, published as efis's country
        # profile data (DEV-2566). The module prints the letter efis answered for the line and
        # names no letter of its own, so the table stays in one place (DEV-2813).
        source = "\n".join(path.read_text(encoding="utf-8") for path in module_files(".py", ".xml"))
        for entry in support.kosovo_spec()["taxLetters"]:
            self.assertNotRegex(
                source, rf"""['"]{re.escape(entry["letter"])}['"]""", entry["letter"])


class ManifestTests(unittest.TestCase):
    def test_one_major_version(self):
        self.assertTrue(manifest()["version"].startswith("20.0."), "this tree builds the Odoo 20 module only")

    def test_it_depends_on_the_base_module_and_on_the_point_of_sale(self):
        self.assertEqual(manifest()["depends"], ["metanow_fiscalization", "point_of_sale"])

    def test_it_is_not_installed_by_itself(self):
        # An Albanian company running Odoo's point of sale must not start sending Kosovo
        # receipts because both modules happen to be present.
        self.assertFalse(manifest()["auto_install"])

    def test_every_data_file_exists_and_parses(self):
        for name in manifest()["data"]:
            path = MODULE / name
            self.assertTrue(path.is_file(), name)
            if path.suffix == ".xml":
                ElementTree.parse(path)

    def test_every_model_of_its_own_has_an_access_rule_and_nothing_else_does(self):
        # The module adds fields to existing models, and two transient models of its own for the
        # special block's form (DEV-2586). A new model needs an access rule, in Odoo 20's
        # ir.access format, loaded before any view names the model.
        source = "\n".join(path.read_text(encoding="utf-8") for path in module_files(".py"))
        self.assertEqual(set(re.findall(r'^\s*_name\s*=\s*"([^"]+)"', source, re.MULTILINE)), OWN_MODELS)
        data = manifest()["data"]
        self.assertEqual([name for name in data if name.endswith(".csv")], ["security/ir.access.csv"])
        self.assertEqual(data[0], "security/ir.access.csv")
        with (MODULE / "security" / "ir.access.csv").open(encoding="utf-8", newline="") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual({row["model_id"] for row in rows}, OWN_MODELS)
        for row in rows:
            self.assertEqual(row["group_id/id"], "point_of_sale.group_pos_user", row["id"])
            self.assertEqual(row["operation"], "crud", row["id"])
            self.assertEqual(row["domain"], "", row["id"])

    def test_xml_ids_are_frozen(self):
        found = set()
        for path in module_files(".xml"):
            for element in ElementTree.parse(path).iter():
                if element.tag in ("record", "template", "menuitem") and element.get("id"):
                    found.add(element.get("id"))
        # The module's IDs are the Kosovo till's and the cash register's, none renamed.
        self.assertEqual(found, FROZEN_XML_IDS | FROZEN_CASH_REGISTER_XML_IDS)

    def test_no_xml_id_of_the_base_module_is_reused(self):
        self.assertEqual(FROZEN_XML_IDS & BASE_XML_IDS, set())

    def test_the_store_name_fits(self):
        name = manifest()["name"]
        self.assertLessEqual(len(name), 25)
        self.assertNotIn("Metanow", name)

    def test_the_license_file_matches_the_manifest(self):
        self.assertEqual(manifest()["license"], "OPL-1")
        self.assertIn("Odoo Proprietary License v1.0", (MODULE / "LICENSE").read_text(encoding="utf-8"))

    def test_the_module_is_free_and_licensed(self):
        self.assertNotIn("price", manifest())
        self.assertNotIn("currency", manifest())
        self.assertTrue(manifest().get("license"))

    def test_every_python_file_compiles(self):
        for path in module_files(".py"):
            compile(path.read_text(encoding="utf-8"), str(path), "exec")


class PrintedWordsTests(unittest.TestCase):
    """What the receipt prints is the layout's wording, not this module's."""

    def receipt(self):
        return (MODULE / "report" / "pos_order_receipt.xml").read_text(encoding="utf-8")

    def test_the_labels_are_the_printed_layouts_own(self):
        labels = support.kosovo_layout()["labels"]
        source = self.receipt()
        for name in ("coupon", "verificationNo", "transactionNo", "couponId", "application",
                     "taxGroups", "totalNoTax", "totalTax", "total"):
            self.assertIn(labels[name], source, name)

    def test_the_offline_notice_is_the_printed_layouts_own(self):
        self.assertIn(support.kosovo_layout()["notices"]["offline"], self.receipt())

    def test_the_caption_of_every_receipt_kind_is_the_printed_layouts_own(self):
        kinds = support.kosovo_layout()["receiptKinds"]
        source = self.receipt()
        for kind, entry in kinds.items():
            self.assertIn(entry["caption"], source, kind)
            self.assertIn(f"'{kind}'", source, kind)

    def test_the_printed_layout_and_the_profile_name_the_same_receipt_kinds(self):
        # The caption is chosen by the kind efis publishes, so the two lists must agree or a
        # receipt would print a caption for a kind it is not.
        self.assertEqual(
            set(support.kosovo_layout()["receiptKinds"]),
            {entry["code"].lower() for entry in support.kosovo_spec()["couponTypes"]})

    def test_the_copy_marker_is_not_written_here_but_printed_as_efis_returned_it(self):
        source = self.receipt()
        self.assertNotIn(support.kosovo_layout()["notices"]["copy"], source)
        self.assertIn("metanow_fiscal_xk_copy_marker", source)

    def test_a_receipt_the_authority_refused_prints_no_fiscal_block(self):
        # Two comparisons, not `in [...]`: the till converts the template to JavaScript by
        # rewriting its text, and in JavaScript `in` asks for an index, not a value.
        self.assertIn("fiscal['verdict'] == 'fiscalised' or fiscal['verdict'] == 'offline'", self.receipt())

    def test_every_printed_value_is_written_with_a_directive_odoo_20_renders(self):
        # Odoo 20's QWeb dropped t-esc and t-raw: it warns "Unknown directives" and renders the
        # element empty, so a receipt printed with them carried no number and no NUIKF. Found by
        # rendering the block in a real Odoo 20 (ci/check_xk_languages.py, DEV-2585).
        for path in module_files(".xml"):
            source = path.read_text(encoding="utf-8")
            # t-key is the point-of-sale client's Owl directive; the server's QWeb warns it is
            # unknown, so it is not written in a server-rendered template either.
            for directive in ("t-esc=", "t-raw=", "t-key="):
                self.assertNotIn(directive, source, f"{path.name}: {directive}")
        source = self.receipt()
        # Each value is printed with t-out from the block's own values, and both ways in -- the
        # order record, and the dicts the point-of-sale receipt is handed -- fill it from the field.
        for key, field, owner in (("number", "metanow_fiscal_xk_number", "order"),
                                  ("security_code", "metanow_fiscal_xk_security_code", "order"),
                                  ("registration_code", "metanow_fiscal_xk_registration_code", "order"),
                                  ("copy_marker", "metanow_fiscal_xk_copy_marker", "order"),
                                  ("sef", "metanow_fiscal_xk_sef_identifier", "company")):
            self.assertIn(f"t-out=\"fiscal['{key}']\"", source, key)
            record = f"'{key}': order.company_id.{field}" if owner == "company" else f"'{key}': order.{field}"
            self.assertIn(record, source, key)
            self.assertIn(f"'{key}': {owner}.get('{field}')", source, key)

    def test_the_tax_block_prints_what_efis_published_and_sums_nothing(self):
        # The groups and the totals are efis's, read from the sealed coupon and stored on the
        # order (DEV-2832); the template prints their text as it came. It reads no line, no tax
        # and no Odoo amount, and formats nothing through a float widget that would round 4.50
        # or print a currency the layout does not.
        source = self.receipt()
        for read in ("_metanow_fiscal_xk_tax_groups()", "_metanow_fiscal_xk_totals()",
                     "metanow_fiscal_xk_printed_tax_groups", "metanow_fiscal_xk_printed_totals",
                     "tax_group['letter']", "tax_group['taxable']", "tax_group['tax']",
                     "fiscal['totals']['untaxed']", "fiscal['totals']['tax']", "fiscal['totals']['total']"):
            self.assertIn(read, source, read)
        for summing in ("tax_ids", "price_subtotal", "amount_total", "amount_tax", "lines",
                        "sum(", "monetary", "t-options"):
            self.assertNotIn(summing, source.split("-->", 1)[1], summing)

    def test_the_order_model_adds_no_line_amount_up_for_the_receipt(self):
        # The client-side sum _metanow_fiscal_xk_tax_groups once did is gone (DEV-2832): the
        # method reads the stored figures and nothing else.
        source = (MODULE / "models" / "pos_order.py").read_text(encoding="utf-8")
        method = source.split("    def _metanow_fiscal_xk_tax_groups(self):", 1)[1].split("\n    def ", 1)[0]
        self.assertIn("kosovo.stored_tax_groups(self[kosovo.TAX_GROUPS])", method)
        for summing in ("price_subtotal", "+=", "quantize", "Decimal", "lines"):
            self.assertNotIn(summing, method.split('"""')[-1], summing)


class TillReceiptTests(unittest.TestCase):
    """The fiscal block on Odoo 20's own point-of-sale receipt (DEV-2832 follow-up).

    Odoo 20 prints the till's receipt from the server template point_of_sale.pos_order_receipt:
    in Python for a receipt mailed or printed from the back office, and in the till's browser,
    which converts the template's Python to JavaScript by rewriting its text
    (point_of_sale/static/src/app/utils/convert_python_template.js). That the anchor exists and the
    block renders is checked in a real Odoo 20 (ci/check_xk_languages.py); what can be read
    from the source is checked here: where the block goes, and that every expression it holds
    means the same once rewritten.
    """

    # What the till's converter rewrites, mirrored: .get('key') with one argument, len(), and
    # the Python words. Anything else is read by the browser as JavaScript as it stands.
    DOT_GET = re.compile(r"\.get\(\s*(['\"])(.*?)\1\s*\)")

    def templates(self):
        root = ElementTree.parse(MODULE / "report" / "pos_order_receipt.xml").getroot()
        return {element.get("id"): element for element in root if element.tag == "template"}

    def till_expressions(self):
        """Every directive's expression in the two templates the till renders."""
        found = []
        for name in ("pos_order_receipt_metanow_fiscal_xk", "pos_receipt_fiscal_values_metanow_fiscal_xk"):
            for element in self.templates()[name].iter():
                found += [(name, key, value) for key, value in element.attrib.items() if key.startswith("t-")]
        return found

    def test_the_block_goes_on_the_point_of_sale_receipt_before_its_footer(self):
        inherit = self.templates()["pos_order_receipt_metanow_fiscal_xk"]
        self.assertEqual(inherit.get("inherit_id"), "point_of_sale.pos_order_receipt")
        xpath = inherit.find("xpath")
        self.assertEqual((xpath.get("expr"), xpath.get("position")), ("//div[@name='before-footer']", "before"))
        self.assertEqual(
            [child.get("t-call") for child in xpath if child.get("t-call")],
            ["metanow_fiscalization_pos.pos_receipt_fiscal_values_metanow_fiscal_xk"])

    def test_the_record_block_and_the_till_block_print_one_template(self):
        templates = self.templates()
        called = "metanow_fiscalization_pos.pos_receipt_fiscal_values_metanow_fiscal_xk"
        for name in ("pos_receipt_fiscal_block_metanow_fiscal_xk", "pos_order_receipt_metanow_fiscal_xk"):
            calls = [element.get("t-call") for element in templates[name].iter() if element.get("t-call")]
            self.assertEqual(calls, [called], name)
            # Neither prints a word of its own: every printed word is in the one block.
            texts = [text.strip() for element in templates[name].iter()
                     for text in (element.text, element.tail) if text and text.strip()]
            self.assertEqual(texts, [], name)

    def test_the_till_reads_every_expression_as_python_does(self):
        for name, directive, expression in self.till_expressions():
            with self.subTest(template=name, directive=directive):
                # `in` asks JavaScript for an index; a method call, or .get with a default, is not
                # rewritten and fails on a plain object; len() is rewritten only around a name.
                self.assertNotRegex(expression, r"\bin\b")
                self.assertNotRegex(expression, r"\.get\([^)]*,")
                self.assertNotRegex(expression, r"len\([^)]*\.get\(")
                rewritten = self.DOT_GET.sub(lambda match: f"['{match.group(2)}']", expression)
                self.assertNotRegex(rewritten, r"\.\w+\(", "a method call the browser cannot make")
                self.assertNotIn("t-key", directive)

    def test_the_till_block_reads_plain_values_only(self):
        # The till's order and company are dicts, so nothing here reads an attribute of a record.
        for name, _, expression in self.till_expressions():
            if name == "pos_order_receipt_metanow_fiscal_xk":
                self.assertNotRegex(expression, r"\b(order|company)\.(?!get\()", expression)

    def test_the_till_is_handed_what_the_block_reads(self):
        source = (MODULE / "models" / "pos_order.py").read_text(encoding="utf-8")
        inherit = ElementTree.tostring(self.templates()["pos_order_receipt_metanow_fiscal_xk"], encoding="unicode")
        for field in re.findall(r"order\.get\('(\w+)'\)", inherit):
            with self.subTest(field=field):
                constant = {
                    "metanow_fiscal_xk_printed_tax_groups": "PRINTED_TAX_GROUPS",
                    "metanow_fiscal_xk_printed_totals": "PRINTED_TOTALS",
                    "metanow_fiscal_xk_qr_src": "QR_SRC",
                }.get(field)
                self.assertTrue(constant is None or constant in source.split("POS_FIELDS = [", 1)[1].split("]", 1)[0], field)
        company = (MODULE / "models" / "res_company.py").read_text(encoding="utf-8")
        self.assertIn('"metanow_fiscal_xk_sef_identifier", "metanow_fiscal_authority_environment"]', company)
        view = (MODULE / "models" / "ir_ui_view.py").read_text(encoding="utf-8")
        self.assertIn("metanow_fiscalization_pos.pos_receipt_fiscal_values_metanow_fiscal_xk", view)


def _package_tool():
    spec = importlib.util.spec_from_file_location("odoo_package", support.ODOO_DIR / "tools" / "package.py")
    package = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(package)
    return package


class PackageTests(unittest.TestCase):
    def build(self, out, **options):
        return _package_tool().build(out, module=MODULE_NAME, **options)

    def test_the_module_is_one_the_packaging_tool_knows(self):
        self.assertIn(MODULE_NAME, _package_tool().MODULES)

    def test_the_zip_is_reproducible_and_checksummed(self):
        with tempfile.TemporaryDirectory() as first, tempfile.TemporaryDirectory() as second:
            path_a, digest_a = self.build(first)
            path_b, digest_b = self.build(second)
            self.assertEqual(digest_a, digest_b)
            self.assertEqual(hashlib.sha256(path_a.read_bytes()).hexdigest(), digest_a)
            checksum = Path(first, path_a.name + ".sha256").read_text(encoding="ascii")
            self.assertEqual(checksum, f"{digest_a}  {path_a.name}\n")

    def test_the_zip_holds_the_module_and_nothing_else(self):
        with tempfile.TemporaryDirectory() as out:
            path, _ = self.build(out)
            with zipfile.ZipFile(path) as archive:
                names = archive.namelist()
        self.assertIn(f"{MODULE_NAME}/__manifest__.py", names)
        self.assertTrue(all(name.startswith(f"{MODULE_NAME}/") for name in names))
        self.assertFalse([name for name in names if "__pycache__" in name or "/tests/" in name])
        self.assertFalse([name for name in names if Path(name).suffix in (".pem", ".key", ".p12", ".pfx")])

    def test_the_zip_ships_the_albanian_and_serbian_catalogues(self):
        # DEV-2585: Odoo reads a user's language from the module's own i18n/, so the zip a
        # customer installs carries the template and both catalogues.
        with tempfile.TemporaryDirectory() as out:
            path, _ = self.build(out)
            with zipfile.ZipFile(path) as archive:
                names = set(archive.namelist())
        for name in (f"{MODULE_NAME}.pot", "sq.po", "sr@latin.po"):
            self.assertIn(f"{MODULE_NAME}/i18n/{name}", names)

    def test_the_base_module_is_still_built_by_the_bare_command(self):
        with tempfile.TemporaryDirectory() as out:
            result = subprocess.run(
                [sys.executable, str(support.ODOO_DIR / "tools" / "package.py"), "--out", out],
                capture_output=True, text=True, check=True)
            zip_path, _ = result.stdout.split()
        self.assertEqual(Path(zip_path).name.split("-")[0], "metanow_fiscalization")

    def test_the_manifest_states_the_module_it_describes(self):
        with tempfile.TemporaryDirectory() as out:
            self.build(out, manifest=True)
            facts = __import__("json").loads(Path(out, "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(facts["module"], MODULE_NAME)
        self.assertEqual(facts["fileName"], f"{MODULE_NAME}-{manifest()['version']}.zip")


if __name__ == "__main__":
    unittest.main()
