{
    "name": "Fiskalizimi me efis",
    "summary": "Albania and Kosovo: fiscalise Odoo customer invoices with the tax authority (CIS in Albania, ATK in Kosovo) through efis.",
    "description": """
Fiscalisation (Fiskalizimi) of Odoo customer invoices in Albania and Kosovo, through efis, an
external service by Metanow (https://metanow.com). The same module serves both countries; the
country profile of the efis the company is paired with decides which rules a document follows.

The module sends each posted customer invoice to efis and stores what efis returns: the fiscal
number, the issuer security code, the registration code and the verification URL. In Albania efis
registers the invoice with the tax authority's central invoice system (CIS). In Kosovo efis issues
it to the Tax Administration of Kosovo (ATK) as a fiscal receipt (e-kupon) without a buyer, in
euros, and a credit note as a return or a cancellation of it; the receipt number, NUIKF and QR
code are stored on the invoice.
It does not sign, number or compute a security code, it holds no certificate or key, and it never
talks to the tax authority. It needs an efis account and pairs with efis using a single-use code
from the efis web app. Nothing is sent until an administrator turns fiscalisation on and pairs the
company.
""",
    "version": "19.0.1.3.0",
    "category": "Accounting/Localizations",
    "author": "Metanow",
    "website": "https://metanow.com",
    "support": "info@metanow.com",
    "license": "OPL-1",
    "depends": ["account"],
    "data": [
        "security/ir.model.access.csv",
        "data/ir_cron.xml",
        "views/account_move_views.xml",
        "views/account_move_reversal_views.xml",
        "views/res_config_settings_views.xml",
        "views/account_journal_views.xml",
        "views/account_tax_views.xml",
        "views/kosovo_views.xml",
        "views/res_partner_views.xml",
        "views/res_country_views.xml",
        "views/res_users_views.xml",
        "views/base_module_uninstall_views.xml",
        "report/report_invoice.xml",
        "views/fiscal_screen_views.xml",
    ],
    "images": [
        "static/description/cover.png",
        "static/description/how_it_works.png",
        "static/description/efis_home_screenshot.png",
        "static/description/efis_documents_screenshot.png",
        "static/description/efis_document_screenshot.png",
        "static/description/efis_pairing_screenshot.png",
    ],
    "installable": True,
    # An application, so a client finds it by searching Apps: Odoo opens that list with the
    # "Apps" filter on (application = True), and an add-on is reached only by clearing it. On
    # Metanow's platform the client installs the module themselves, so being findable is the
    # point. It adds no menu of its own, so nothing new appears on the home screen, and its
    # settings stay inside Invoicing's block. The two add-ons stay add-ons: a business looking
    # for invoice fiscalisation must not install Point of Sale or Inventory by accident.
    "application": True,
}
