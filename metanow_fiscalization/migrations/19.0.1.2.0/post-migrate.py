# efis MR !76: the country profile names the national currency (nationalCurrency), which the
# Albanian builder now reads instead of stating ALL, and the business profile carries the Kosovo
# SEF identifier. A profile stored before the upgrade names no currency, so every company that has
# one is marked stale: the health job reads the profile again, and with it the SEF identifier,
# without anyone pressing Check the configuration. Until it has, an invoice is refused with a
# message saying to run the check; nothing is guessed. Nothing is sent to efis here.
from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    companies = env["res.company"].search([("metanow_fiscal_profile", "!=", False)])
    companies.write({"metanow_fiscal_profile_stale": True})
    cron = env.ref("metanow_fiscalization.ir_cron_metanow_fiscal_health", raise_if_not_found=False)
    if companies and cron:
        cron._trigger()
