"""One module set for every country, on every Odoo edition.

The country is never configured in a module: it follows from which efis the company is paired
with, and what a module does follows the country profile that efis serves. An Albanian and a
Kosovo customer install the same three modules (base, stock, pos).

And the modules run the same on Odoo Community, Enterprise and Odoo.sh: they depend on Community
modules only. An integration with an Enterprise-only module may only ever be a soft check at run
time (is the module installed? then hook), never a manifest dependency, an import or an XML
reference, because a Community database would fail to install the module.
"""

import ast
import re
import unittest
import xml.etree.ElementTree as ElementTree
from types import SimpleNamespace

import support
from metanow_fiscalization.efis.profile import Profile
from metanow_fiscalization.models import mapping

MODULES = {
    "metanow_fiscalization": support.MODULE_DIR,
    "metanow_fiscalization_stock": support.STOCK_DIR,
    "metanow_fiscalization_pos": support.POS_DIR,
}

# The Odoo modules the set may stand on: Community modules, each one a dependency on purpose.
COMMUNITY_DEPENDS = {"account", "stock", "point_of_sale"}

# Modules only Odoo Enterprise ships (odoo/enterprise, series 17 to 20). Not every one of them,
# but every one this kind of module could be tempted to lean on: accounting, documents,
# point of sale, inventory, the web client and the localisations' reports.
ENTERPRISE_ONLY = {
    "web_enterprise", "web_studio", "web_gantt", "web_map", "web_cohort", "web_grid", "web_mobile",
    "account_accountant", "account_reports", "account_asset", "account_budget", "account_followup",
    "account_invoice_extract", "account_bank_statement_import", "account_online_synchronization",
    "account_sepa", "account_batch_payment", "account_consolidation", "account_avatax",
    "accountant", "documents", "documents_account", "sign", "knowledge", "approvals",
    "pos_enterprise", "pos_iot", "pos_restaurant_iot", "pos_preparation_display", "pos_settle_due",
    "pos_l10n_se", "iot", "stock_barcode", "stock_accountant", "stock_enterprise", "quality",
    "quality_control", "mrp_plm", "mrp_workorder", "sale_subscription", "sale_amazon",
    "helpdesk", "planning", "timesheet_grid", "hr_payroll", "industry_fsm", "appointment",
    "marketing_automation", "social", "voip", "whatsapp", "l10n_al_reports", "l10n_xk_reports",
}


def manifest(path):
    return ast.literal_eval((path / "__manifest__.py").read_text(encoding="utf-8"))


def files(path, *suffixes):
    return sorted(p for p in path.rglob("*") if p.is_file() and p.suffix in suffixes and "__pycache__" not in p.parts)


class OneModuleSetTests(unittest.TestCase):
    def test_the_repository_holds_one_module_set_and_no_country_add_on(self):
        found = {path.name for path in support.REPO.iterdir() if (path / "__manifest__.py").is_file()}
        self.assertEqual(found, set(MODULES))

    def test_no_module_decides_by_a_country_code(self):
        # Behaviour follows the profile efis serves (its flags and lists), never `country == 'XK'`.
        offences = []
        for name, path in MODULES.items():
            for source in files(path, ".py", ".xml"):
                text = source.read_text(encoding="utf-8")
                if re.search(r"""['"](AL|XK|ALB|XKX|RKS)['"]""", text):
                    offences.append(f"{name}/{source.relative_to(path)}")
        self.assertEqual(offences, [])

    def test_the_till_applies_where_the_profile_says_a_receipt_goes_before_it_is_printed(self):
        kosovo = support.kosovo_profile()
        albania = support.profile()
        self.assertTrue(kosovo.has_flag("sendBeforePrint"))
        self.assertFalse(albania.has_flag("sendBeforePrint"))

        def company(profile, enabled=True):
            return SimpleNamespace(metanow_fiscal_enabled=enabled, _metanow_fiscal_profile=lambda: profile)

        self.assertTrue(mapping.receipts_first(company(kosovo)))
        self.assertFalse(mapping.receipts_first(company(albania)))
        self.assertFalse(mapping.receipts_first(company(kosovo, enabled=False)))
        self.assertFalse(mapping.receipts_first(company(None)))
        # A profile that says nothing of the flag is a profile without it.
        silent = dict(support.kosovo_profile_document())
        silent.pop("flags")
        self.assertFalse(mapping.receipts_first(company(Profile(silent))))

    def test_every_till_setting_shows_only_where_it_applies(self):
        # An Albanian company sees none of the Kosovo till's settings: each one is shown only when
        # the paired efis's profile sends a receipt before it is printed.
        gate = "not metanow_fiscal_receipts_first"
        pos = support.POS_DIR / "views"
        base = support.MODULE_DIR / "views"
        settings = {
            pos / "mapping_views.xml": ".//field[@name='{}']",
            base / "kosovo_views.xml": ".//field[@name='{}']",
            pos / "pos_config_receipt_views.xml": ".//group[@name='metanow_fiscal_xk']",
            pos / "res_users_views.xml": ".//group[@name='metanow_fiscal_xk']",
            base / "account_move_views.xml": ".//group[@name='metanow_fiscal_xk']",
        }
        mapped = {pos / "mapping_views.xml": 1, base / "kosovo_views.xml": 4}
        for path, xpath in settings.items():
            name = path.name
            root = ElementTree.parse(path).getroot()
            if path in mapped:
                elements = [element for element in root.iter("field")
                            if (element.get("name") or "").startswith("metanow_fiscal_xk_")]
                self.assertEqual(len(elements), mapped[path], name)
            else:
                elements = root.findall(xpath)
                self.assertTrue(elements, name)
            for element in elements:
                self.assertEqual(element.get("invisible"), gate, f"{name}: {element.get('name')}")


class EditionTests(unittest.TestCase):
    """Odoo Community, Enterprise and Odoo.sh alike."""

    def test_no_manifest_depends_on_an_enterprise_only_module(self):
        for name, path in MODULES.items():
            with self.subTest(module=name):
                self.assertEqual(set(manifest(path)["depends"]) & ENTERPRISE_ONLY, set())

    def test_every_dependency_is_a_community_module_or_one_of_the_set(self):
        for name, path in MODULES.items():
            with self.subTest(module=name):
                self.assertLessEqual(set(manifest(path)["depends"]), COMMUNITY_DEPENDS | set(MODULES))

    def test_no_module_imports_an_enterprise_only_module(self):
        offences = []
        for name, path in MODULES.items():
            for source in files(path, ".py"):
                for module in re.findall(r"odoo\.addons\.(\w+)", source.read_text(encoding="utf-8")):
                    if module in ENTERPRISE_ONLY or module not in COMMUNITY_DEPENDS | set(MODULES):
                        offences.append(f"{name}/{source.name}: {module}")
        self.assertEqual(offences, [])

    def test_no_view_or_record_refers_to_an_enterprise_only_module(self):
        offences = []
        for name, path in MODULES.items():
            for source in files(path, ".xml"):
                text = source.read_text(encoding="utf-8")
                for attribute in re.findall(r"""(?:ref|inherit_id|parent|action|groups|t-call)=["']([^"']+)["']""", text):
                    for reference in attribute.split(","):
                        module = reference.strip().split(".", 1)[0]
                        if "." in reference and module in ENTERPRISE_ONLY:
                            offences.append(f"{name}/{source.name}: {reference.strip()}")
        self.assertEqual(offences, [])

    def test_the_test_list_names_modules_that_are_not_community_ones(self):
        # The list above guards the check: a Community module put in it by mistake would make
        # the dependency test pass for the wrong reason.
        self.assertEqual(ENTERPRISE_ONLY & COMMUNITY_DEPENDS, set())


if __name__ == "__main__":
    unittest.main()
