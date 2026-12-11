# DEV-2585 / DEV-2586: the Kosovo till (metanow_fiscalization_pos) in Albanian and Serbian (Latin), checked in a real Odoo.
# Run by odoo-install.sh with `odoo shell -d ci_xk < ci/check_xk_languages.py`, after the
# POS add-on (which holds the Kosovo till) was installed with --load-language=sq_AL,sr@latin. Prints XK-LANGUAGES-PASSED or raises.
#
# The unit tests (tests/test_kosovo_i18n.py) pin the catalogues without Odoo; this checks the
# step they cannot: that Odoo itself loads them, so a user's language picks the text, on every
# kind of term the add-on has -- a field's label, a selection, a view, a menu, an action, a
# scheduled job, a Python message -- and that the printed receipt block stays byte for byte the
# same in every language. Every expected text is read from the catalogue file, never retyped.
#
# `env` is provided by `odoo shell`. Nothing is committed and nothing is sent anywhere.

from types import SimpleNamespace

from odoo.addons.metanow_fiscalization.efis import kosovo
from odoo.addons.metanow_fiscalization_pos import paper
from odoo.modules.module import get_module_path
from odoo.tools.translate import translation_file_reader

MODULE = "metanow_fiscalization_pos"
LANGUAGES = {"sq_AL": "sq.po", "sr@latin": "sr@latin.po"}
RECEIPT = f"{MODULE}.pos_receipt_fiscal_block_metanow_fiscal_xk"


def catalogue(filename):
    with open(f"{get_module_path(MODULE)}/i18n/{filename}", "rb") as handle:
        return {row["src"]: row["value"] for row in translation_file_reader(handle, fileformat="po")
                if row.get("value")}


def check(label, found, expected):
    if found != expected:
        raise AssertionError(f"{label}: expected {expected!r}, found {found!r}")
    print(f"ok  {label}: {found!r}")


installed = env["res.lang"].search([("code", "in", list(LANGUAGES)), ("active", "=", True)]).mapped("code")
check("languages loaded", sorted(installed), sorted(LANGUAGES))

for lang, filename in LANGUAGES.items():
    said = catalogue(filename)
    local = env(context=dict(env.context, lang=lang))
    orders = local["pos.order"]

    field = local["ir.model.fields"]._get("pos.order", "metanow_fiscal_xk_state")
    check(f"{lang} field label", field.field_description, said["Fiscal state"])
    check(f"{lang} field help", local["ir.model.fields"]._get("pos.order", "metanow_fiscal_xk_verdict").help,
          said["What efis said may be printed."])
    selection = dict(orders._fields["metanow_fiscal_xk_state"]._description_selection(local))
    check(f"{lang} selection label", selection["parked"], said["Waiting for action"])

    view = local.ref(f"{MODULE}.view_pos_pos_form_metanow_fiscal_xk")
    for term in ("Fiscalisation with efis", "Ask efis for a copy", "Register the paper receipt with efis"):
        check(f"{lang} view term {term!r}", said[term] in view.arch_db, True)
    check(f"{lang} menu", local.ref(f"{MODULE}.menu_pos_order_metanow_fiscal_xk_paper").name,
          said["Paper receipt from the special block"])
    check(f"{lang} action", local.ref(f"{MODULE}.action_pos_order_metanow_fiscal_xk_paper").name,
          said["Paper receipt from the special block"])
    # A job's name is its server action's, which is where Odoo keeps the translation; ir.cron's own
    # cron_name is a stored copy in the source language, Odoo's choice and not this module's.
    check(f"{lang} scheduled job",
          local.ref(f"{MODULE}.ir_cron_metanow_fiscal_xk_send").ir_actions_server_id.name,
          said["efis: send queued receipts"])

    # Python messages: said through the module's own code, which finds its catalogue by module.
    problem = kosovo.Problem("Line %(line)s: efis does not know the unit %(unit)s.", line=1, unit="XX")
    check(f"{lang} receipt builder refusal", orders._metanow_fiscal_xk_say(problem),
          said[problem.template] % problem.values)
    check(f"{lang} paper incident label",
          paper.label({"stopped_at": "2026-11-30T08:00:00+00:00", "restored_at": None}, say=local._),
          f"2026-11-30T08:00:00+00:00 → {said['still open']}")
    check(f"{lang} paper refusal", paper.explain("", say=local._), said[paper.REFUSED_NO_NUMBER])

# DEV-2832: the tax block and totals are efis's, stored on the order as the print decision carried
# them, and printed as they came. The two fields exist in the installed model, and a stored answer
# reads back through the model's own code with its scale: 4.50 stays 4.50.
for name in (kosovo.TAX_GROUPS, kosovo.TOTALS):
    check(f"pos.order has {name}", env["pos.order"]._fields[name].type, "text")
answer = SimpleNamespace(status=200, body=None, raw=(
    b'{"verdict":"offline","taxGroups":[{"taxLetter":"D","taxRate":8,"taxableAmount":2.96,'
    b'"taxAmount":0.24},{"taxLetter":"E","taxRate":18,"taxableAmount":4.50,"taxAmount":0.81}],'
    b'"totals":{"untaxed":7.46,"tax":1.05,"total":8.51}}'))
groups, totals = kosovo.printed_figures(answer)
check("stored tax groups", kosovo.stored_tax_groups(groups)[1]["taxable"], "4.50")
check("stored totals", kosovo.stored_totals(totals)["total"], "8.51")

# The printed block: fixed legal text, rendered in each language and compared byte for byte.
# metanow_fiscal_authority_environment: what efis last said it verifies against (eFis step 1).
company = SimpleNamespace(metanow_fiscal_xk_sef_identifier="SEFTEST-900000000-0",
                          metanow_fiscal_authority_environment="production")
order = SimpleNamespace(
    metanow_fiscal_xk_verdict="offline", metanow_fiscal_xk_kind="return",
    metanow_fiscal_xk_copy_marker="KOPJE E KUPONIT", metanow_fiscal_xk_number="17",
    metanow_fiscal_xk_security_code="0123456789012345",
    metanow_fiscal_xk_registration_code="d9b0b4a1-0000-4000-8000-000000000001",
    metanow_fiscal_xk_qr_src=False, company_id=company, currency_id=env.company.currency_id,
    _metanow_fiscal_xk_tax_groups=lambda: kosovo.stored_tax_groups(groups),
    _metanow_fiscal_xk_totals=lambda: kosovo.stored_totals(totals))
rendered = {
    lang: str(env["ir.qweb"].with_context(lang=lang)._render(RECEIPT, {"order": order})).encode("utf-8")
    for lang in ("en_US", *LANGUAGES)
}
for word in ("e-kupon", "KUPON I KTHIMIT", "<span>KOPJE E KUPONIT</span>", "OFFLINE",
             "Aplikacioni: <span>SEFTEST-900000000-0</span>", "Nr. i kuponit: <span>17</span>",
             "NUIKF: <span>0123456789012345</span>",
             "Nr. i transaksionit: <span>d9b0b4a1-0000-4000-8000-000000000001</span>",
             "Grupet e TVSH", "<span>D</span>", "<span>2.96</span>", "<span>0.24</span>",
             "<span>E</span>", "<span>4.50</span>", "<span>0.81</span>",
             "Totali pa TVSH: <span>7.46</span>", "TVSH: <span>1.05</span>",
             "TOTALI: <span>8.51</span>"):
    check(f"receipt prints {word!r}", word.encode("utf-8") in rendered["en_US"], True)

# A receipt efis published no figures for prints no tax block and no totals, never worked-out ones.
bare = SimpleNamespace(**{**vars(order), "_metanow_fiscal_xk_tax_groups": lambda: [],
                          "_metanow_fiscal_xk_totals": lambda: None})
bare_receipt = str(env["ir.qweb"]._render(RECEIPT, {"order": bare}))

# eFis step 1, item 3: a business efis verifies against ATK's test environment prints the test
# notices on every receipt; one verified against production never does.
check("a production receipt prints no test notice", b"NUK \xc3\x8bSHT\xc3\x8b DOKUMENT FISKAL" in rendered["en_US"], False)
test_order = SimpleNamespace(**{**vars(order), "company_id": SimpleNamespace(
    **{**vars(company), "metanow_fiscal_authority_environment": "test"})})
test_receipt = str(env["ir.qweb"]._render(RECEIPT, {"order": test_order}))
for word in ("TEST - NUK \u00cbSHT\u00cb DOKUMENT FISKAL", "TEST - NIJE FISKALNI DOKUMENT"):
    check(f"a test receipt prints {word!r}", word in test_receipt, True)
for word in ("Grupet e TVSH", "Totali pa TVSH", "TOTALI"):
    check(f"a receipt without figures prints no {word!r}", word in bare_receipt, False)
for lang in LANGUAGES:
    check(f"receipt in {lang} is byte for byte the English one", rendered[lang] == rendered["en_US"], True)

# DEV-2832 follow-up: the block is on Odoo 20's own point-of-sale receipt. The till renders
# point_of_sale.pos_order_receipt itself from the templates Odoo hands it, so the inheritance must
# apply against Odoo 20's real anchor, the template the block is written in must be handed over
# with it, and the till must be given the values the block reads.
VALUES = f"{MODULE}.pos_receipt_fiscal_values_metanow_fiscal_xk"
check("the till loads the fiscal block's template", VALUES in env["ir.ui.view"]._get_xml_ids_to_load(), True)
till_receipt = env["ir.qweb"]._get_template("point_of_sale.pos_order_receipt")[1]
till_receipt = till_receipt if isinstance(till_receipt, str) else str(till_receipt)
check("the till's receipt calls the fiscal block", VALUES in till_receipt, True)
check("the fiscal block comes before the receipt's footer",
      till_receipt.index(VALUES) < till_receipt.index('name="before-footer"'), True)
for name in ("metanow_fiscal_xk_printed_tax_groups", "metanow_fiscal_xk_printed_totals"):
    check(f"pos.order has {name}", env["pos.order"]._fields[name].type, "json")
# Odoo 20's pos.order hands the till every field, which pos.load.mixin spells as an empty list:
# the add-on must leave it so (adding to it once left the till an order with no lines).
order_fields = env["pos.order"]._load_pos_data_fields(env["pos.config"])
check("the till is given every order field", order_fields, [])
for name in ("metanow_fiscal_xk_printed_tax_groups", "metanow_fiscal_xk_printed_totals", "metanow_fiscal_xk_qr_src"):
    check(f"the till is given {name}", name in env["pos.order"]._load_data_relations(order_fields), True)
company_fields = env["res.company"]._load_pos_data_fields(env["pos.config"])
check("the till is given the SEF identifier",
      not company_fields or "metanow_fiscal_xk_sef_identifier" in company_fields, True)

# The block over the plain values the till's receipt hands it prints what the record block prints.
fiscal = {
    "verdict": "offline", "kind": "return", "copy_marker": "KOPJE E KUPONIT", "test": False,
    "sef": "SEFTEST-900000000-0",
    "number": "17", "security_code": "0123456789012345",
    "registration_code": "d9b0b4a1-0000-4000-8000-000000000001", "qr_src": False,
    "tax_groups": kosovo.stored_tax_groups(groups), "totals": kosovo.stored_totals(totals),
}
plain = str(env["ir.qweb"]._render(VALUES, {"fiscal": fiscal})).encode("utf-8")
check("the till's block prints what the record block prints", plain == rendered["en_US"], True)
check("the till's block prints the test notices for a test business",
      "TEST - NIJE FISKALNI DOKUMENT" in str(env["ir.qweb"]._render(VALUES, {"fiscal": {**fiscal, "test": True}})), True)

print("XK-LANGUAGES-PASSED")
