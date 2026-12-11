"""Static checks on the module's source and its package. CLAUDE.md invariants live here."""

import ast
import hashlib
import importlib.util
import json
import re
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ElementTree
import zipfile
from pathlib import Path

import support

# The Odoo series this branch builds. It is stated here, in ODOO_SERIES in .gitlab-ci.yml, and
# in each module's manifest version, which the two tests below hold to it.
SERIES = "19.0"

MODULE = support.MODULE_DIR
STOCK = support.STOCK_DIR
POS = support.POS_DIR


def _token(*parts):
    return "".join(parts)


def module_files(module, *suffixes):
    return sorted(path for path in module.rglob("*") if path.is_file() and path.suffix in suffixes
                  and "__pycache__" not in path.parts)


# CLAUDE.md: "CIS field names never cross the inbound API". The authority's element names and
# abbreviations, assembled so this file does not trip its own check.
AUTHORITY_VOCABULARY = [
    _token("n", "ipt"), _token("nu", "is"), _token("II", "C"), _token("F", "IC"),
    _token("NS", "LF"), _token("NI", "VF"), _token("Type", "OfInv"), _token("Busin", "UnitCode"),
    _token("Soft", "Code"), _token("TCR", "Code"), _token("Issuer", "NUIS"), _token("Pay", "Method"),
    _token("fault", "Code"), _token("Is", "Subseq", "Deliv"),
]

# DEV-1873: the licences apps.odoo.com/apps/upload lists. Anything else is read as proprietary.
STORE_LICENCES = ("GPL-3", "AGPL-3", "LGPL-3", "OPL-1", "OEEL-1",
                  "Other OSI approved licence", "Other proprietary")

GOVERNMENT_HOSTS = [
    _token("tatime", ".gov.", "al"), _token("akshi", ".gov"), _token("e-", "albania"), _token("efis", "kalizimi"),
]

# BUILD_SPEC 10.1 and ARCHITECTURE 39: a module's XML IDs are frozen for its life. Renaming one
# orphans the record it was meant to replace. Adding one means adding it here, in a change a
# human merges.
FROZEN_XML_IDS = {
    "ir_cron_metanow_fiscal_send",
    "ir_cron_metanow_fiscal_poll",
    "view_move_form_metanow_fiscal",
    "view_account_invoice_filter_metanow_fiscal",
    "res_config_settings_view_form_metanow_fiscal",
    "view_account_journal_form_metanow_fiscal",
    "view_tax_form_metanow_fiscal",
    "view_partner_form_metanow_fiscal",
    "view_country_form_metanow_fiscal",
    "report_invoice_document_metanow_fiscal",
    # DEV-2436: the operator code on the user form.
    "view_users_form_metanow_fiscal",
    # DEV-2431: the credit note's kind in the reversal wizard.
    "view_account_move_reversal_metanow_fiscal",
    # DEV-2432: the job that sends invoice payments to efis's receivables.
    "ir_cron_metanow_fiscal_payments",
    # DEV-2433: the job that reads received e-invoices.
    "ir_cron_metanow_fiscal_inbound",
    # DEV-2443: the job that restores fiscal values from efis, and the uninstall warning.
    "ir_cron_metanow_fiscal_restore",
    "view_base_module_uninstall_metanow_fiscal",
    # DEV-1704: the job that reads the certificate's state from efis.
    "ir_cron_metanow_fiscal_health",
    # The Kosovo mappings an invoice needs, moved from the Point of Sale add-on with their IDs'
    # names (decided 5 Dec 2026, before any release of either), and the receipt block an invoice
    # issued as a receipt prints. A human merges this.
    "product_uom_form_view_metanow_fiscal_xk",
    "product_category_form_view_metanow_fiscal_xk",
    "product_template_form_view_metanow_fiscal_xk",
    "view_tax_form_metanow_fiscal_xk",
    "report_invoice_document_metanow_fiscal_xk",
    # eFis step 1, item 3 (10 Dec 2026): added, never renamed.
    "report_invoice_document_metanow_fiscal_test_mark",
    # eFis step 3 (10 Dec 2026): the eFis app and its screens. Added, never renamed; a human merges.
    "ir_cron_metanow_fiscal_activation",
    "metanow_fiscal_screen_view_form",
    "menu_metanow_fiscal_root",
    "menu_metanow_fiscal_books_root",
    "menu_metanow_fiscal_devices_root",
    "menu_metanow_fiscal_tools_root",
    "menu_metanow_fiscal_settings",
    "action_metanow_fiscal_screen_books",
    "action_metanow_fiscal_screen_self_invoices",
    "action_metanow_fiscal_screen_purchase_book",
    "action_metanow_fiscal_screen_period_close",
    "action_metanow_fiscal_screen_archive",
    "action_metanow_fiscal_screen_failed",
    "action_metanow_fiscal_screen_lookup",
    "action_metanow_fiscal_screen_notices",
    "action_metanow_fiscal_screen_devices",
    "action_metanow_fiscal_screen_incidents",
    "action_metanow_fiscal_screen_registry",
    "action_metanow_fiscal_screen_authority",
    "action_metanow_fiscal_screen_usage",
    "menu_metanow_fiscal_screen_books",
    "menu_metanow_fiscal_screen_self_invoices",
    "menu_metanow_fiscal_screen_purchase_book",
    "menu_metanow_fiscal_screen_period_close",
    "menu_metanow_fiscal_screen_archive",
    "menu_metanow_fiscal_screen_failed",
    "menu_metanow_fiscal_screen_lookup",
    "menu_metanow_fiscal_screen_notices",
    "menu_metanow_fiscal_screen_devices",
    "menu_metanow_fiscal_screen_incidents",
    "menu_metanow_fiscal_screen_registry",
    "menu_metanow_fiscal_screen_authority",
    "menu_metanow_fiscal_screen_usage",
}


# DEV-2429: the stock add-on's, frozen the same way.
FROZEN_STOCK_XML_IDS = {
    "ir_cron_metanow_fiscal_wtn_send",
    "ir_cron_metanow_fiscal_wtn_poll",
    "view_warehouse_metanow_fiscal",
    "view_picking_type_form_metanow_fiscal",
    "view_picking_form_metanow_fiscal",
    "report_delivery_document_metanow_fiscal",
    # DEV-2430: the transport invoice switch in Settings.
    "res_config_settings_view_form_metanow_fiscal_stock",
}


# DEV-2437: the Point of Sale add-on's cash register.
FROZEN_CASH_REGISTER_XML_IDS = {
    "ir_cron_metanow_fiscal_pos_send",
    "ir_cron_metanow_fiscal_pos_poll",
    "pos_config_view_form_metanow_fiscal",
    "view_pos_session_form_metanow_fiscal",
}


def _kosovo_till_xml_ids():
    # The Kosovo till folded into the Point of Sale add-on with its IDs (test_kosovo_module).
    from test_kosovo_module import FROZEN_XML_IDS as KOSOVO_TILL_XML_IDS
    return KOSOVO_TILL_XML_IDS


def manifest(module=MODULE):
    return ast.literal_eval((module / "__manifest__.py").read_text(encoding="utf-8"))


class InvariantTests(unittest.TestCase):
    MODULE = MODULE
    REPORT = "report_invoice.xml"

    def test_skip_readonly_check_is_never_used(self):
        banned = _token("skip_", "readonly_", "check")
        offenders = [str(path) for path in module_files(self.MODULE, ".py", ".xml", ".csv", ".js")
                     if banned in path.read_text(encoding="utf-8")]
        ci = support.ODOO_DIR / "ci"
        offenders += [str(path) for path in ci.rglob("*") if path.is_file() and banned in path.read_text(encoding="utf-8")]
        self.assertEqual(offenders, [])

    def test_the_authority_vocabulary_stays_out_of_the_module_code(self):
        offences = []
        for path in module_files(self.MODULE, ".py"):
            source = path.read_text(encoding="utf-8")
            for word in AUTHORITY_VOCABULARY:
                if re.search(rf"\b{re.escape(word)}\b", source, re.IGNORECASE):
                    offences.append(f"{path.name}: {word}")
        self.assertEqual(offences, [])

    def test_the_printed_labels_are_the_only_authority_words_and_only_in_the_report(self):
        report = (self.MODULE / "report" / self.REPORT).read_text(encoding="utf-8")
        for path in module_files(self.MODULE, ".xml"):
            source = path.read_text(encoding="utf-8")
            for word in AUTHORITY_VOCABULARY:
                for match in re.finditer(rf"\b{re.escape(word)}\b", source, re.IGNORECASE):
                    self.assertEqual(path.name, self.REPORT, f"{path.name}: {word}")
                    self.assertIn(f"<strong>{match.group(0)}:</strong>", report, "only as a printed label")

    def test_no_government_host_appears_in_the_module(self):
        offences = []
        for path in module_files(self.MODULE, ".py", ".xml", ".csv"):
            source = path.read_text(encoding="utf-8")
            for host in GOVERNMENT_HOSTS:
                if host.lower() in source.lower():
                    offences.append(f"{path.name}: {host}")
        self.assertEqual(offences, [])

    def test_the_module_never_signs_and_never_holds_a_key(self):
        words = ("pkcs12", "private_key", "load_pem", "load_key_and_certificates", "hashlib", "md5", "sign(")
        offences = [f"{path.name}: {word}" for path in module_files(self.MODULE, ".py")
                    for word in words if word in path.read_text(encoding="utf-8").lower()]
        self.assertEqual(offences, [])

    def test_the_only_hmac_checks_efis_webhook_signatures(self):
        # DEV-1704 (decided 12 Nov 2026): the module checks the signature on efis's webhook posts
        # with the secret efis gave it, and nothing else. It never signs. hmac appears in one
        # file, and only to compare a received signature.
        # The add-ons use none.
        users = [path.relative_to(self.MODULE).as_posix() for path in module_files(self.MODULE, ".py")
                 if "hmac" in path.read_text(encoding="utf-8")]
        self.assertEqual(users, ["efis/webhooks.py"] if self.MODULE == MODULE else [])
        if users:
            source = (MODULE / "efis" / "webhooks.py").read_text(encoding="utf-8")
            self.assertIn("hmac.compare_digest(", source)

    def test_the_odoo_free_layer_imports_without_odoo(self):
        script = (
            "import sys; sys.path.insert(0, sys.argv[1]);"
            "import efis.payload, efis.client, efis.outcome, efis.profile, efis.qr, efis.registry, efis.receivables, efis.payment_records, efis.inbound, efis.restore, efis.webhooks;"
            "assert 'odoo' not in sys.modules"
        )
        subprocess.run([sys.executable, "-I", "-c", script, str(self.MODULE)], check=True)


class ManifestTests(unittest.TestCase):
    MODULE = MODULE
    FROZEN = FROZEN_XML_IDS
    ACCESS_FILES = ["security/ir.model.access.csv"]
    OWN_MODELS = {"metanow.fiscal.screen"}

    def test_one_major_version(self):
        self.assertTrue(manifest(self.MODULE)["version"].startswith(SERIES + "."),
                        f"this tree builds the Odoo {SERIES.split('.')[0]} module only")

    def test_every_data_file_exists_and_parses(self):
        for name in manifest(self.MODULE)["data"]:
            path = self.MODULE / name
            self.assertTrue(path.is_file(), name)
            if path.suffix == ".xml":
                ElementTree.parse(path)

    def test_no_two_fields_of_a_model_share_a_label(self):
        # DEV-2461: Odoo warns at install when two fields of a model have the same label, and shows
        # them as two indistinguishable columns in filters, exports and group-by. account.move's
        # fields reach bank statement lines too, so a clash there shows twice.
        import importlib
        import pkgutil

        import fake_odoo
        from metanow_fiscalization import models as package

        labels = {}
        for info in pkgutil.iter_modules(package.__path__):
            source = importlib.import_module(f"{package.__name__}.{info.name}")
            for owner in vars(source).values():
                if not isinstance(owner, type) or not getattr(owner, "_inherit", None):
                    continue
                for name, field in vars(owner).items():
                    label = isinstance(field, fake_odoo.Field) and field.kwargs.get("string")
                    if label:
                        labels.setdefault((owner._inherit, label), []).append(name)
        clashes = {key: names for key, names in labels.items() if len(names) > 1}
        self.assertEqual(clashes, {})

    def test_no_access_file_is_needed(self):
        # Each module ships an access file only for models of its own, whose file and model were
        # renamed between Odoo 19 and 20 (ir.model.access.csv here on 19.0, ir.access.csv on 20.0). The
        # main module has one since eFis step 3: the transient eFis screen.
        self.assertEqual([name for name in manifest(self.MODULE)["data"] if name.endswith(".csv")],
                         self.ACCESS_FILES)
        source = "\n".join(path.read_text(encoding="utf-8") for path in module_files(self.MODULE, ".py"))
        self.assertEqual(set(re.findall(r'^\s*_name\s*=\s*"([^"]+)"', source, re.MULTILINE)), self.OWN_MODELS,
                         "a new model needs an access rule")
        for model in self.OWN_MODELS:
            rules = (self.MODULE / self.ACCESS_FILES[0]).read_text(encoding="utf-8")
            self.assertIn(model + ",", rules)

    def test_xml_ids_are_frozen(self):
        found = set()
        for path in module_files(self.MODULE, ".xml"):
            for element in ElementTree.parse(path).iter():
                if element.tag in ("record", "template", "menuitem") and element.get("id"):
                    found.add(element.get("id"))
        self.assertEqual(found, self.FROZEN)

    def test_every_python_file_compiles(self):
        for path in module_files(self.MODULE, ".py"):
            compile(path.read_text(encoding="utf-8"), str(path), "exec")


class AppsStoreTests(unittest.TestCase):
    """The Odoo Apps store lists the module from branch 19.0 (README.md). It reads the icon and
    the description page from static/description, and a manifest with a price is a paid app."""

    MODULE = MODULE

    def test_the_store_icon_is_a_png(self):
        icon = self.MODULE / "static" / "description" / "icon.png"
        self.assertTrue(icon.is_file())
        self.assertEqual(icon.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")

    def test_the_store_description_page_parses(self):
        page = self.MODULE / "static" / "description" / "index.html"
        ElementTree.fromstring("<root>" + page.read_text(encoding="utf-8") + "</root>")

    def test_the_store_name_fits(self):
        # Vendor guidelines: explicit, 25 characters or fewer, no company name.
        name = manifest(self.MODULE)["name"]
        self.assertLessEqual(len(name), 25)
        self.assertNotIn("Metanow", name)

    def test_the_description_page_is_english_with_no_external_link_or_script(self):
        # Vendor guidelines: English, no JavaScript, links only into static/description,
        # YouTube, Teams, mailto: and skype:. Any other external link is invalidated.
        page = (self.MODULE / "static" / "description" / "index.html").read_text(encoding="utf-8")
        self.assertNotIn("<script", page.lower())
        self.assertNotRegex(page, r"(?i)(href|src)\s*=\s*[\"']https?://")
        self.assertNotRegex(page, r"[ëç]", "the store page must be in English")
        # The store does not read the page as UTF-8 (the first listing showed "klientÃ«ve").
        self.assertTrue(page.isascii(), "the store page must be plain ASCII")

    def test_every_store_image_exists_and_is_a_png(self):
        # A missing image in the manifest is a scan error, which unpublishes the repository.
        for name in manifest(self.MODULE)["images"]:
            path = self.MODULE / name
            self.assertTrue(path.is_file(), name)
            self.assertEqual(path.read_bytes()[:4], b"\x89PNG", name)
        page = (self.MODULE / "static" / "description" / "index.html").read_text(encoding="utf-8")
        for src in re.findall(r'src="([^"]+)"', page):
            self.assertTrue((self.MODULE / "static" / "description" / src).is_file(), src)

    def test_the_license_file_matches_the_manifest(self):
        self.assertEqual(manifest(self.MODULE)["license"], "OPL-1")
        self.assertIn("Odoo Proprietary License v1.0", (self.MODULE / "LICENSE").read_text(encoding="utf-8"))

    def test_the_module_is_free_and_licensed(self):
        self.assertNotIn("price", manifest(self.MODULE))
        self.assertNotIn("currency", manifest(self.MODULE))
        self.assertTrue(manifest(self.MODULE).get("license"))

    # DEV-1873: the rest of the vendor guidelines, walked point by point on 18 Nov 2026.

    def test_the_license_is_one_the_store_knows(self):
        # The upload page's list. A value outside it is read as "Other Proprietary".
        self.assertIn(manifest(self.MODULE)["license"], STORE_LICENCES)

    def test_the_version_is_the_series_then_major_minor_bugfix(self):
        # Vendor guidelines: the version includes the Odoo version and is major.minor.bugfix.
        version = manifest(self.MODULE)["version"]
        self.assertRegex(version, r"^" + SERIES.replace(".", r"\.") + r"\.\d+\.\d+\.\d+$", version)
        self.assertGreaterEqual(tuple(int(part) for part in version.split(".")[2:]), (1, 0, 0),
                                "a version below 1.0 tells the store the module is beta")

    def test_the_module_is_a_folder_at_the_repository_root(self):
        # The store reads every module folder of the branch; one folder per module, at the root.
        self.assertEqual(self.MODULE.parent, support.REPO)
        self.assertTrue((self.MODULE / "__manifest__.py").is_file())

    def test_the_store_page_advertises_the_external_service_and_what_is_sent(self):
        # Vendor guidelines: an external service is advertised, and data a module sends is
        # declared and opted into. efis is that service; pairing is the opt-in.
        page = (self.MODULE / "static" / "description" / "index.html").read_text(encoding="utf-8")
        self.assertIn("external service", page)
        self.assertIn("efis account", page)
        self.assertRegex(page, r"(?i)nothing (leaves Odoo|is sent) until")

    def test_the_description_page_carries_no_script_frame_or_modal(self):
        # Vendor guidelines: no JavaScript, no static tags or widgets, no modals, and styling
        # only through Bootstrap classes and colour, font, margin, padding and border.
        page = (self.MODULE / "static" / "description" / "index.html").read_text(encoding="utf-8").lower()
        for tag in ("<script", "<iframe", "<style", "<form", "<object", "<embed", "modal", "<t "):
            self.assertNotIn(tag, page, tag)
        for style in re.findall(r'style\s*=\s*"([^"]*)"', page):
            for declaration in (part for part in style.split(";") if part.strip()):
                name = declaration.split(":")[0].strip()
                self.assertTrue(name.startswith(("color", "font", "margin", "padding", "border")),
                                f"{name} is not a style the store keeps")

    def test_the_cover_is_the_first_image_and_the_big_screenshot_is_named_for_it(self):
        # The store's thumbnail is the first image; its big screenshot is the first image whose
        # name ends in _screenshot. A module that lists none scores lower but is still published.
        images = manifest(self.MODULE)["images"]
        if not images:
            return
        self.assertTrue(Path(images[0]).name.startswith("cover"), images[0])
        self.assertTrue([name for name in images if Path(name).stem.endswith("_screenshot")],
                        "no image is named so the store shows it as the big screenshot")

    def test_no_documentation_file_the_store_would_read_instead(self):
        # doc/index.rst is loaded automatically and must be pure rst; a non-HTML description
        # scores lower. The store page is the HTML one, so there is no rst to go wrong.
        self.assertFalse(list(self.MODULE.rglob("*.rst")))


# DEV-2429: the stock add-on is held to the same invariants, manifest checks and store rules. It
# ships in the same repository and branch 19.0, where the store reads every module folder.
class StockInvariantTests(InvariantTests):
    MODULE = STOCK
    REPORT = "report_deliveryslip.xml"

    def test_the_odoo_free_layer_imports_without_odoo(self):
        # The add-on's request builder uses the main module's money formatting, which Odoo knows
        # as odoo.addons.metanow_fiscalization.efis. Nothing of Odoo's ORM is loaded.
        script = (
            "import sys, types, importlib.util; sys.path.insert(0, sys.argv[1]);"
            "import efis, efis.money;"
            "addons = types.ModuleType('odoo.addons'); main = types.ModuleType('odoo.addons.metanow_fiscalization');"
            "sys.modules.update({'odoo': types.ModuleType('odoo'), 'odoo.addons': addons,"
            " 'odoo.addons.metanow_fiscalization': main, 'odoo.addons.metanow_fiscalization.efis': efis,"
            " 'odoo.addons.metanow_fiscalization.efis.money': efis.money});"
            "spec = importlib.util.spec_from_file_location('transport', sys.argv[2]);"
            "spec.loader.exec_module(importlib.util.module_from_spec(spec));"
            "assert not [name for name in sys.modules if name in ('odoo.models', 'odoo.fields', 'odoo.api')]"
        )
        subprocess.run([sys.executable, "-I", "-c", script, str(MODULE), str(STOCK / "efis" / "transport.py")], check=True)


class StockManifestTests(ManifestTests):
    MODULE = STOCK
    FROZEN = FROZEN_STOCK_XML_IDS
    ACCESS_FILES = []
    OWN_MODELS = set()

    def test_it_is_an_add_on_to_the_main_module_and_stock(self):
        self.assertEqual(manifest(STOCK)["depends"], ["metanow_fiscalization", "stock"])
        self.assertNotIn("stock", manifest(MODULE)["depends"], "the main module never makes a customer install Inventory")


class StockAppsStoreTests(AppsStoreTests):
    MODULE = STOCK


# DEV-2437: the Point of Sale add-on, likewise. It prints nothing, so it has no report.
class PosInvariantTests(InvariantTests):
    MODULE = POS
    REPORT = None

    def test_the_printed_labels_are_the_only_authority_words_and_only_in_the_report(self):
        for path in module_files(POS, ".xml"):
            source = path.read_text(encoding="utf-8")
            for word in AUTHORITY_VOCABULARY:
                self.assertNotRegex(source, rf"(?i)\b{re.escape(word)}\b", f"{path.name}: {word}")

    def test_the_odoo_free_layer_imports_without_odoo(self):
        script = (
            "import sys, types, importlib.util; sys.path.insert(0, sys.argv[1]);"
            "import efis, efis.money;"
            "main = types.ModuleType('odoo.addons.metanow_fiscalization');"
            "sys.modules.update({'odoo': types.ModuleType('odoo'), 'odoo.addons': types.ModuleType('odoo.addons'),"
            " 'odoo.addons.metanow_fiscalization': main, 'odoo.addons.metanow_fiscalization.efis': efis,"
            " 'odoo.addons.metanow_fiscalization.efis.money': efis.money});"
            "spec = importlib.util.spec_from_file_location('deposits', sys.argv[2]);"
            "spec.loader.exec_module(importlib.util.module_from_spec(spec));"
            "assert not [name for name in sys.modules if name in ('odoo.models', 'odoo.fields', 'odoo.api')]"
        )
        subprocess.run([sys.executable, "-I", "-c", script, str(MODULE), str(POS / "efis" / "deposits.py")], check=True)


class PosManifestTests(ManifestTests):
    MODULE = POS
    FROZEN = FROZEN_CASH_REGISTER_XML_IDS

    def test_xml_ids_are_frozen(self):
        self.FROZEN = FROZEN_CASH_REGISTER_XML_IDS | _kosovo_till_xml_ids()
        super().test_xml_ids_are_frozen()

    def test_no_access_file_is_needed(self):
        # The cash register adds fields to existing models only. The Kosovo till brings the
        # special block's two transient models, whose access rules are its one access file, in
        # Odoo 19's ir.model.access format (test_kosovo_module, the access rule check); no other model
        # of its own and no other access file.
        from test_kosovo_module import OWN_MODELS
        self.assertEqual([name for name in manifest(self.MODULE)["data"] if name.endswith(".csv")],
                         ["security/ir.model.access.csv"])
        source = "\n".join(path.read_text(encoding="utf-8") for path in module_files(self.MODULE, ".py"))
        self.assertEqual(set(re.findall(r'^\s*_name\s*=\s*"([^"]+)"', source, re.MULTILINE)), OWN_MODELS)

    def test_it_is_an_add_on_to_the_main_module_and_point_of_sale(self):
        self.assertEqual(manifest(POS)["depends"], ["metanow_fiscalization", "point_of_sale"])
        self.assertNotIn("point_of_sale", manifest(MODULE)["depends"], "the main module never makes a customer install POS")


class PosAppsStoreTests(AppsStoreTests):
    MODULE = POS


def _package_tool():
    spec = importlib.util.spec_from_file_location("odoo_package", support.ODOO_DIR / "tools" / "package.py")
    package = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(package)
    return package


class PackageTests(unittest.TestCase):
    def build(self, out, **options):
        return _package_tool().build(out, **options)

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
        self.assertIn("metanow_fiscalization/__manifest__.py", names)
        self.assertTrue(all(name.startswith("metanow_fiscalization/") for name in names))
        self.assertFalse([name for name in names if "__pycache__" in name or "/tests/" in name])
        self.assertFalse([name for name in names if Path(name).suffix in (".pem", ".key", ".p12", ".pfx")])

    def test_the_stock_add_on_is_its_own_reproducible_zip(self):
        # DEV-2429: each module ships alone, so a customer without Inventory never gets the add-on.
        with tempfile.TemporaryDirectory() as first, tempfile.TemporaryDirectory() as second:
            path, digest = self.build(first, module="metanow_fiscalization_stock", manifest=True)
            _, again = self.build(second, module="metanow_fiscalization_stock")
            with zipfile.ZipFile(path) as archive:
                names = archive.namelist()
            facts = json.loads(Path(first, "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(digest, again)
        self.assertEqual(path.name, f"metanow_fiscalization_stock-{manifest(STOCK)['version']}.zip")
        self.assertTrue(all(name.startswith("metanow_fiscalization_stock/") for name in names))
        self.assertFalse([name for name in names if "__pycache__" in name])
        self.assertEqual(facts["module"], "metanow_fiscalization_stock")

    def test_only_this_repository_s_modules_are_packaged(self):
        with tempfile.TemporaryDirectory() as out, self.assertRaises(ValueError):
            self.build(out, module="sale")

    def test_no_manifest_is_written_unless_asked(self):
        with tempfile.TemporaryDirectory() as out:
            self.build(out)
            self.assertFalse(Path(out, "manifest.json").exists())

    def test_the_manifest_states_the_zip_it_sits_beside(self):
        # The web app's Plugins page shows these facts as they are; a wrong size or checksum
        # here is a wrong statement to the customer about the file they install.
        with tempfile.TemporaryDirectory() as out:
            path, digest = self.build(out, manifest=True)
            facts = json.loads(Path(out, "manifest.json").read_text(encoding="utf-8"))
            size = len(path.read_bytes())
        self.assertEqual(set(facts), {"module", "fileName", "version", "size", "sha256"})
        self.assertEqual(facts["module"], "metanow_fiscalization")
        self.assertEqual(facts["fileName"], path.name)
        self.assertEqual(facts["version"], manifest()["version"])
        self.assertEqual(facts["fileName"], f"metanow_fiscalization-{manifest()['version']}.zip")
        self.assertEqual(facts["size"], size)
        self.assertEqual(facts["sha256"], digest)
        self.assertRegex(facts["sha256"], r"^[0-9a-f]{64}$")

    def test_the_manifest_is_reproducible(self):
        with tempfile.TemporaryDirectory() as first, tempfile.TemporaryDirectory() as second:
            self.build(first, manifest=True)
            self.build(second, manifest=True)
            self.assertEqual(Path(first, "manifest.json").read_bytes(), Path(second, "manifest.json").read_bytes())

    def test_the_command_line_writes_the_manifest(self):
        with tempfile.TemporaryDirectory() as out:
            result = subprocess.run(
                [sys.executable, str(support.ODOO_DIR / "tools" / "package.py"), "--out", out, "--manifest"],
                capture_output=True, text=True, check=True)
            zip_path, digest = result.stdout.split()
            facts = json.loads(Path(out, "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(facts["fileName"], Path(zip_path).name)
        self.assertEqual(facts["sha256"], digest)


if __name__ == "__main__":
    unittest.main()
