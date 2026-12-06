#!/bin/sh
# DEV-1731: install metanow_fiscalization into a disposable Odoo 20 and post one invoice through
# efis to the mock authority. Run by the odoo-install CI job, in docker:27 with a dind service.
#
# Needs: EFIS_IMAGE (the efis image this repository is tested against, pinned in .gitlab-ci.yml),
# ci/efis-compose.yml (efis's compose.yml from that same version, see contract/README.md),
# dist/odoo/addons (the unpacked zip from the package job), and optionally EFIS_ODOO_IMAGE
# (default odoo:20.0).
set -eu

MOCK_ENDPOINT="http://mock-cis:8080/FiscalizationService-v3"
MOCK_EINVOICE_ENDPOINT="http://mock-cis:8080/EinvoiceService-v1"
export EFIS_GATEWAY_ENDPOINT="$MOCK_ENDPOINT"
export EFIS_GATEWAY_SIGNER=mock
# DEV-2348: the e-invoice service is a different service of the authority, and without its
# address efis builds no e-invoice at all, so the module's e-invoice path could not be checked.
# The mock's, and sending switched on, so the authority's EIC comes back the way a customer's
# does. Both are the mock and nothing else: the case below refuses any other address.
export EFIS_EINVOICE_ENDPOINT="$MOCK_EINVOICE_ENDPOINT"
export EFIS_EINVOICE_SEND=true
# efis asks the authority for a business's purchase e-invoices every 15 minutes by default, which
# no job waits for: every minute here, so one arrives while the check is still running.
export EFIS_EINVOICE_SYNC_MINUTES=1
export EFIS_AUTHORITY_ENVIRONMENT=Test
# always in CI, where the image comes from the registry; a local run (DEV-2348) against a
# locally built efis:local sets this to missing.
export EFIS_PULL_POLICY="${EFIS_PULL_POLICY:-always}"
export ASPNETCORE_ENVIRONMENT=Production

# Never anywhere but the mock: this job has no business reaching the authority, test or production.
case "$EFIS_GATEWAY_ENDPOINT" in
  "$MOCK_ENDPOINT") ;;
  *) echo "odoo-install sends to the mock authority only." >&2; exit 1 ;;
esac
case "$EFIS_EINVOICE_ENDPOINT" in
  "$MOCK_EINVOICE_ENDPOINT") ;;
  *) echo "odoo-install sends e-invoices to the mock authority only." >&2; exit 1 ;;
esac

test -n "${EFIS_IMAGE:-}" || { echo "EFIS_IMAGE is required." >&2; exit 1; }
test -f dist/odoo/addons/metanow_fiscalization/__manifest__.py || { echo "dist/odoo/addons is missing; run odoo-package first." >&2; exit 1; }
test -f dist/odoo/addons/metanow_fiscalization_stock/__manifest__.py || { echo "The stock add-on is missing from dist/odoo/addons; run odoo-package first." >&2; exit 1; }
test -f dist/odoo/addons/metanow_fiscalization_pos/__manifest__.py || { echo "The Point of Sale add-on is missing from dist/odoo/addons; run odoo-package first." >&2; exit 1; }

random() { od -An -N24 -tx1 /dev/urandom | tr -d ' \n'; }
EFIS_POSTGRES_PASSWORD="$(random)"
EFIS_PROVISIONING_KEY="$(random)"
EFIS_ADMIN_EMAIL="admin-$(random | cut -c1-8)@example.invalid"
EFIS_ADMIN_PASSWORD="$(random)"
# DEV-1704: efis answers its webhook routes only with a key to derive the endpoints' secrets.
EFIS_WEBHOOKS_KEY="$(random)"
# efis MR !73: the api, the worker and the signer connect as efis_app, which db-roles creates with
# this password (at least 32 characters; random() gives 48).
EFIS_POSTGRES_APP_PASSWORD="$(random)"
# The SEF identifier this test deployment's Kosovo receipts print: a test value of the shape the
# Kosovo profile publishes (<SEF code>-<developer NUI>-<version>). Without one efis issues no
# Kosovo receipt, and it issues them from a Test deployment only, which this is.
EFIS_KOSOVO_SEF_IDENTIFIER="SEFTEST-900000000-0"
export EFIS_POSTGRES_PASSWORD EFIS_POSTGRES_APP_PASSWORD EFIS_KOSOVO_SEF_IDENTIFIER EFIS_PROVISIONING_KEY \
  EFIS_ADMIN_EMAIL EFIS_ADMIN_PASSWORD EFIS_WEBHOOKS_KEY

# One compose project per job. When the dind service does not come up, jobs fall back to the
# runner's shared daemon, and a fixed project name let two concurrent jobs recreate and tear down
# each other's containers (pipelines #5321 and #5322).
PROJECT="efis-odoo-ci-${CI_JOB_ID:-local-$$}"
compose() { docker compose -p "$PROJECT" --project-directory . -f ci/efis-compose.yml -f ci/compose.odoo.yml "$@"; }
trap 'compose --profile odoo logs --no-color migrate api worker mock-cis > odoo-install-efis.log 2>&1 || true; compose --profile odoo down -v --remove-orphans > /dev/null 2>&1 || true' EXIT

# db-roles runs efis's role script from an image of this repository (ci/Dockerfile.dbroles).
compose build db-roles
compose up -d api worker mock-cis
healthy() { [ "$(docker inspect -f '{{.State.Health.Status}}' "$(compose ps -q "$1")" 2>/dev/null)" = healthy ]; }
tries=0
until healthy api && healthy worker; do
  tries=$((tries + 1))
  [ "$tries" -le 60 ] || { echo "efis did not become healthy." >&2; exit 1; }
  sleep 5
done
compose --profile odoo build odoo driver

PAIRING="$(compose --profile odoo run --rm -T driver | tail -n 1)"
field() { printf '%s' "$PAIRING" | sed -n "s/.*\"$1\": *\"\\([^\"]*\\)\".*/\\1/p"; }

compose --profile odoo up -d --wait odoo-db
# The install output is kept as an artifact either way; set -e still fails the job on a bad install.
# DEV-2429, DEV-2437: the add-ons are installed too, over the main module, so a broken one fails here.
compose --profile odoo run --rm -T odoo odoo -d ci -i metanow_fiscalization,metanow_fiscalization_stock,metanow_fiscalization_pos --stop-after-init --no-http > odoo-install.log 2>&1 \
  || { tail -n 100 odoo-install.log >&2; exit 1; }
# DEV-2461: two of the module's fields with one label show as two identical columns.
if grep 'have the same label' odoo-install.log | grep -q 'metanow_fiscal'; then
  grep 'have the same label' odoo-install.log >&2; echo "Two of the module's fields share a label." >&2; exit 1
fi

compose --profile odoo run --rm -T \
  -e EFIS_BASE_URL=http://api:8080 \
  -e EFIS_PAIRING_CODE="$(field code)" \
  -e EFIS_TAX_ID="$(field taxId)" \
  -e EFIS_BUSINESS_UNIT_CODE="$(field businessUnitCode)" \
  -e EFIS_OPERATOR_CODE="$(field operatorCode)" \
  -e EFIS_SOFTWARE_CODE="$(field softwareCode)" \
  odoo odoo shell -d ci < ci/post_invoice.py | tee -a odoo-install.log

grep -q '^ODOO-INSTALL-PASSED' odoo-install.log || { echo "The invoice was not fiscalised through efis." >&2; exit 1; }

# DEV-1704: registering for efis's events, and the certificate's state, against the real efis.
compose --profile odoo run --rm -T odoo odoo shell -d ci < ci/webhook_check.py | tee -a odoo-install.log
grep -q '^ODOO-WEBHOOK-PASSED' odoo-install.log || { echo "The module did not register for efis's events." >&2; exit 1; }

# DEV-2348: a stock transfer through efis as a customer would do it: a transfer note issued,
# numbered, registered and printed, then the same transfer as a transport invoice, which this
# deployment does not issue. It runs before the uninstall below, which takes the add-ons with it.
compose --profile odoo run --rm -T \
  -e EFIS_BUSINESS_UNIT_CODE="$(field businessUnitCode)" \
  odoo odoo shell -d ci < ci/transport_check.py | tee -a odoo-install.log
grep -q '^ODOO-TRANSPORT-PASSED' odoo-install.log || { echo "The transfer note did not go through efis." >&2; exit 1; }

# DEV-2348: a till's cash through efis -- the day's opening float, cash in and out, one float a
# day per device, and a declared movement that is never deleted. Before the uninstall too, which
# takes the Point of Sale add-on with it.
compose --profile odoo run --rm -T \
  -e EFIS_DEVICE_CODE="$(field deviceCode)" \
  odoo odoo shell -d ci < ci/pos_check.py | tee -a odoo-install.log
grep -q '^ODOO-POS-PASSED' odoo-install.log || { echo "The till's cash did not go through efis." >&2; exit 1; }

# DEV-2443: uninstall through Odoo's dialog, install again, pair again, and restore from efis.
FISCALISED="$(sed -n 's/^ODOO-INSTALL-PASSED //p' odoo-install.log | tail -n 1)"
compose --profile odoo run --rm -T odoo odoo shell -d ci < ci/uninstall.py | tee -a odoo-install.log
grep -q '^ODOO-UNINSTALL-PASSED' odoo-install.log || { echo "The module was not uninstalled through the warning." >&2; exit 1; }
compose --profile odoo run --rm -T odoo odoo -d ci -i metanow_fiscalization --stop-after-init --no-http >> odoo-install.log 2>&1 \
  || { tail -n 100 odoo-install.log >&2; exit 1; }
compose --profile odoo run --rm -T \
  -e EFIS_BASE_URL=http://api:8080 \
  -e EFIS_PAIRING_CODE="$(field reinstallCode)" \
  -e EFIS_FISCALISED="$FISCALISED" \
  -e EFIS_BUSINESS_UNIT_CODE="$(field businessUnitCode)" \
  -e EFIS_OPERATOR_CODE="$(field operatorCode)" \
  -e EFIS_SOFTWARE_CODE="$(field softwareCode)" \
  odoo odoo shell -d ci < ci/restore_check.py | tee -a odoo-install.log
grep -q '^ODOO-RESTORE-PASSED' odoo-install.log || { echo "The fiscal data did not come back from efis." >&2; exit 1; }

# DEV-2348: the rest of an invoice's life with efis -- a refusal the person must act on, a credit
# note as a correction of the invoice it reverses, and the payments efis tracks. It runs last,
# after the restore above has read what one registered invoice comes back as, because a
# correction supersedes the invoice it corrects.
compose --profile odoo run --rm -T   -e EFIS_DEVICE_CODE="$(field deviceCode)"   odoo odoo shell -d ci < ci/invoice_check.py | tee -a odoo-install.log
grep -q '^ODOO-INVOICE-PASSED' odoo-install.log || { echo "An invoice's corrections or payments did not go through efis." >&2; exit 1; }

# DEV-2348: a purchase e-invoice arriving as a draft vendor bill the business answers (DEV-2433).
# A second Odoo company, paired to the second business the driver provisioned, issues it, so the
# e-invoice reaches the buyer the way a real one does. It runs after the stage above, which left
# the buying company sending e-invoices.
compose --profile odoo run --rm -T   -e EFIS_BASE_URL=http://api:8080   -e EFIS_SUPPLIER_PAIRING_CODE="$(field supplierCode)"   -e EFIS_SUPPLIER_TAX_ID="$(field supplierTaxId)"   -e EFIS_BUSINESS_UNIT_CODE="$(field businessUnitCode)"   -e EFIS_OPERATOR_CODE="$(field operatorCode)"   -e EFIS_SOFTWARE_CODE="$(field softwareCode)"   odoo odoo shell -d ci < ci/inbound_check.py | tee -a odoo-install.log
grep -q '^ODOO-INBOUND-PASSED' odoo-install.log || { echo "A purchase e-invoice did not arrive as a vendor bill." >&2; exit 1; }

# DEV-2586: the modules a Kosovo customer installs -- the same three as an Albanian one; the Point
# of Sale add-on holds the Kosovo till -- into a database of its own, so the Albanian company above
# is untouched. It is paired with efis's Kosovo business only at the end (ci/xk_send_check.py). Its views, access
# rules and the special block's form are checked by Odoo itself.
# DEV-2585: with Albanian and Serbian (Latin) loaded, so Odoo reads the add-on's i18n/ as it ships.
compose --profile odoo run --rm -T odoo odoo -d ci_xk \
  -i metanow_fiscalization,metanow_fiscalization_stock,metanow_fiscalization_pos --load-language=sq_AL,sr@latin \
  --stop-after-init --no-http >> odoo-install.log 2>&1 \
  || { tail -n 100 odoo-install.log >&2; echo "The Kosovo database did not install." >&2; exit 1; }

# DEV-2585: a user's language picks the till's text on every kind of term it has, and the printed
# receipt block is byte for byte the same in every language (ci/check_xk_languages.py).
compose --profile odoo run --rm -T odoo odoo shell -d ci_xk --no-http < ci/check_xk_languages.py \
  | tee -a odoo-install.log
grep -q '^XK-LANGUAGES-PASSED' odoo-install.log || { echo "The Kosovo till does not read in Albanian and Serbian." >&2; exit 1; }

# efis MR !73: one efis serves both countries, so the Kosovo database now sends too. It pairs with
# the Kosovo business the driver provisioned, reads its profile from this efis, and sends an
# invoice as a Kosovo receipt, which efis reads in full and refuses before numbering because the
# point of sale holds no ATK certificate (no authority is reachable from this job).
compose --profile odoo run --rm -T \
  -e EFIS_BASE_URL=http://api:8080 \
  -e EFIS_XK_PAIRING_CODE="$(field xkCode)" \
  -e EFIS_XK_TAX_ID="$(field xkTaxId)" \
  -e EFIS_XK_BUSINESS_UNIT_CODE="$(field xkBusinessUnitCode)" \
  -e EFIS_XK_DEVICE_CODE="$(field xkDeviceCode)" \
  -e EFIS_XK_OPERATOR_CODE="$(field xkOperatorCode)" \
  -e EFIS_XK_SOFTWARE_CODE="$(field xkSoftwareCode)" \
  odoo odoo shell -d ci_xk --no-http < ci/xk_send_check.py | tee -a odoo-install.log
grep -q '^XK-SEND-PASSED' odoo-install.log || { echo "The Kosovo database did not send through efis." >&2; exit 1; }
