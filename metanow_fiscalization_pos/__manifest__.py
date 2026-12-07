{
    "name": "Fiskalizimi POS me efis",
    "summary": "Albania and Kosovo Point of Sale through efis: fiscal receipts (e-kupon) registered with ATK in Kosovo, and the cash register's float and cash in and out in Albania.",
    "description": """
Odoo Point of Sale with efis, an external service by Metanow (https://metanow.com). An add-on to
the base module metanow_fiscalization, which pairs the company with efis.

What it does follows the country profile of the efis the company is paired with, never a country
set in Odoo:

Cash register. A point of sale that names its efis device declares the day's opening float when a
session is opened, and each cash in or out, to efis, which registers them with the tax authority.

Fiscal receipts. Where the country profile says a receipt reaches the authority before it is
printed (sendBeforePrint), each point-of-sale order is sent to efis, the till asks efis what it may
print, and prints what efis answered: the receipt number, the issuer security code, the
registration number and the QR code. When the authority cannot be reached, efis says so and the
receipt is printed marked offline, with the count of receipts still to be delivered. Receipts
written on paper while a point of sale did not work are entered afterwards and registered against
the device incident they were written under. Odoo units of measure, product categories, taxes and
payment methods are mapped to the codes efis's country profile lists; a sale whose unit,
category, tax or payment method is not mapped is refused before it is issued, never sent with a
guessed code.

It does not sign, number or compute a security code, it holds no certificate and no key, and it
never talks to the tax authority. It needs an efis account.
""",
    "version": "19.0.1.1.1",
    "category": "Sales/Point of Sale",
    "author": "Metanow",
    "website": "https://metanow.com",
    "support": "info@metanow.com",
    "license": "OPL-1",
    "depends": ["metanow_fiscalization", "point_of_sale"],
    "data": [
        # A model of its own needs its access rule loaded before any view names the model.
        "security/ir.model.access.csv",
        "data/ir_cron.xml",
        "data/ir_cron_receipt.xml",
        "views/pos_config_views.xml",
        "views/pos_session_views.xml",
        "views/pos_config_receipt_views.xml",
        "views/pos_order_views.xml",
        "views/res_users_views.xml",
        "views/mapping_views.xml",
        "views/special_block_views.xml",
        "report/pos_order_receipt.xml",
    ],
    # Odoo 19 renders the till's receipt in the browser (point_of_sale.OrderReceipt); the fiscal
    # block is added to it there. The 20.0 line inherits Odoo 20's server template instead.
    "assets": {
        "point_of_sale._assets_pos": [
            "metanow_fiscalization_pos/static/src/app/order_receipt.xml",
        ],
    },
    "images": ["static/description/cover.png", "static/description/overview_screenshot.png"],
    "installable": True,
    "application": False,
    # Not auto_install: a business turns Point of Sale fiscalisation on deliberately. Which of the
    # two halves applies is the paired efis's country profile's to say.
    "auto_install": False,
}
