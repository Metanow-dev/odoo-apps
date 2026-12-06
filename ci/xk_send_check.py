# One efis serves Albania and Kosovo (efis MR !73): the Kosovo database pairs with the Kosovo
# business the driver provisioned, reads its country profile from that efis, and sends an invoice
# as a Kosovo receipt. Run by ci/odoo-install.sh with `odoo shell -d ci_xk`; prints
# XK-SEND-PASSED or raises.
#
# The business's point of sale holds no ATK certificate: this job reaches no authority, and efis
# has no ATK stand-in on the network. So efis reads the receipt in full and then refuses it
# before numbering it, with point_of_sale_not_onboarded. Any other refusal is a receipt efis would
# not take, and fails the check. Nothing reaches ATK.
import os

env = env  # noqa: F821 -- odoo shell provides it
company = env.company
euro = env["res.currency"].with_context(active_test=False).search([("name", "=", "EUR")], limit=1)
euro.active = True
# A Kosovo company keeps its books in EUR; Odoo allows the change while it has no entries. The
# invoice below states EUR either way.
if not env["account.move.line"].search_count([("company_id", "=", company.id)]):
    company.currency_id = euro
company.write({
    "name": "Odoo CI Kosovo",
    "country_id": env["res.country"].search([("code", "=", "XK")], limit=1).id,
    "vat": os.environ["EFIS_XK_TAX_ID"],
    "street": "Rruga B 2",
    "city": "Prishtine",
    "metanow_fiscal_api_url": os.environ["EFIS_BASE_URL"],
})
company._metanow_fiscal_pair(os.environ["EFIS_XK_PAIRING_CODE"])
# The profile efis returned at pairing decides the flow, never the country code.
profile = company._metanow_fiscal_profile()
assert profile is not None and profile.has_flag("sendBeforePrint"), (
    f"efis's profile for the company does not send receipts first: {company.metanow_fiscal_profile}")
print("XK-PAIRED", company.metanow_fiscal_tenant)
# efis MR !76: pairing read the SEF identifier from efis's business profile (the deployment's,
# EFIS_KOSOVO_SEF_IDENTIFIER in ci/odoo-install.sh), so it is not typed here.
assert company.metanow_fiscal_xk_sef_identifier == "SEFTEST-900000000-0" and company.metanow_fiscal_xk_sef_from_efis, (
    f"pairing did not read the SEF identifier from efis: {company.metanow_fiscal_xk_sef_identifier!r}")
print("XK-SEF", company.metanow_fiscal_xk_sef_identifier)

company.write({
    "metanow_fiscal_enabled": True,
    "metanow_fiscal_vat_status": "in_vat",
    "metanow_fiscal_business_unit_code": os.environ["EFIS_XK_BUSINESS_UNIT_CODE"],
    "metanow_fiscal_device_code": os.environ["EFIS_XK_DEVICE_CODE"],
    "metanow_fiscal_operator_code": os.environ["EFIS_XK_OPERATOR_CODE"],
    "metanow_fiscal_software_code": os.environ["EFIS_XK_SOFTWARE_CODE"],
    "metanow_fiscal_xk_location": "Prishtine",
    "metanow_fiscal_xk_business_unit_address": "Rruga B 2, Prishtine",
})
company.invalidate_recordset()
assert company.metanow_fiscal_receipts_first, "the enabled Kosovo company does not send receipts first"
env.ref("uom.product_uom_unit").metanow_fiscal_xk_unit = "CP"
category = env["product.category"].create({"name": "Mobilje CI", "metanow_fiscal_xk_category": "TT"})
tax = env["account.tax"].create({"name": "TVSH 18% (CI XK)", "amount": 18.0, "type_tax_use": "sale",
                                 "company_id": company.id, "metanow_fiscal_xk_rate": "18"})
product = env["product.product"].create({"name": "Karrige CI", "categ_id": category.id, "list_price": 10.0,
                                         "taxes_id": [(6, 0, tax.ids)]})
journal = env["account.journal"].search([("type", "=", "sale"), ("company_id", "=", company.id)], limit=1)
journal.metanow_fiscal_payment_method = "Cash"
partner = env["res.partner"].create({"name": "Bleres CI", "is_company": True})
invoice = env["account.move"].create({
    "move_type": "out_invoice", "partner_id": partner.id, "journal_id": journal.id, "currency_id": euro.id,
    "invoice_line_ids": [(0, 0, {"product_id": product.id, "quantity": 2, "price_unit": 10.0,
                                 "tax_ids": [(6, 0, tax.ids)]})],
})
invoice.action_post()
assert invoice.metanow_fiscal_state == "to_send", invoice.metanow_fiscal_state
invoice._metanow_fiscal_send()
error = invoice.metanow_fiscal_error or ""
print("XK-SENT", invoice.metanow_fiscal_state, error.replace("\n", " ")[:300])
assert "point_of_sale_not_onboarded" in error, f"efis did not read the receipt as a Kosovo receipt: {error}"
assert not invoice.metanow_fiscal_number, "efis numbered a receipt from a point of sale it does not certify"
env.cr.commit()
print("XK-SEND-PASSED", company.metanow_fiscal_tenant)
