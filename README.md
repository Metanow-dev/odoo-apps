# Fiskalizimi me efis / Fiscalisation with efis

The Odoo module `metanow_fiscalization`. It sends each posted customer invoice to efis and stores
what efis returns. It does not sign, number or compute a security code, holds no certificate or
key, and never talks to the tax authority. The user guide is efis's `docs/guide/odoo.md`.

One module set serves every country efis serves. The country is never configured in a module: it
follows from which efis the company is paired with, and what a module does follows the country
profile that efis serves (its flags, such as `sendBeforePrint`, and its lists of VAT rates, units,
ID types and payment types). An Albanian and a Kosovo customer install the same modules.

This repository is separate from efis on purpose. efis is certified, and a certified version is
expensive to change, so it moves rarely. The module follows Odoo, which ships a new series every
year. The two meet only at efis's public API (`contract/README.md`).

| Path | What it is |
| --- | --- |
| `metanow_fiscalization/` | The module. Once efis has numbered an invoice, the invoice prints and is sent as efis's own PDF. Where the profile sends documents to the authority before they are printed (Kosovo), it issues the company's invoices as receipts without a buyer and credit notes as returns or cancellations of them, with the unit, category and VAT mappings they need; those Kosovo texts are English with Albanian and Serbian (Latin) catalogues in `i18n/`. The Odoo Apps store reads this folder. |
| `metanow_fiscalization_pos/` | The Point of Sale add-on. The cash register's opening float and cash in and out, declared through efis (DEV-2437, Albania). Where the profile sends a receipt to the authority before it is printed, the till's fiscal receipt: send, ask what may be printed, print efis's answer, paper receipts from the special block (DEV-2586, Kosovo). The till uses the base module's unit, category and VAT mappings and adds the payment-type mapping. It depends on `point_of_sale` and ships Albanian and Serbian (Latin) catalogues. The store reads this folder too. |
| `metanow_fiscalization_stock/` | The stock add-on (DEV-2429): Albania's warehouse transfer notes for stock transfers. Where the profile sends documents before they are printed (Kosovo) it offers none. It depends on `stock`, so the main module never makes a customer install Inventory. The store reads this folder too. |
| `tests/` | Unit tests. They need no Odoo and no network. |
| `tools/package.py` | Builds the reproducible zip. |
| `ci/` | The install check: the module in a disposable Odoo beside efis and its mock authority. |
| `contract/` | Copies from the efis version the module is tested against. |

## Known limits

- A Kosovo invoice (a receipt) prints as efis's PDF in the Kosovo receipt layout (efis MR !76),
  once efis's print decision allows it. efis still stores its audit copy of a Kosovo document in
  Albania's invoice layout, so that copy's checksum does not match the receipt PDF Odoo prints.
  The module checks no checksum of the PDF; this is efis's to close.
- A Kosovo credit note restored after a reinstall gets its number, NUIKF, transaction number and
  QR back, but not whether it was a return or a cancellation (efis's answers do not say). It prints
  as efis's PDF, which states it; only the kind on Odoo's form stays empty.
- The Kosovo SEF identifier is read from efis's business profile (efis MR !76) and shown
  read-only. Where efis names none, it is typed in Settings as before.
- A transport invoice has no efis PDF route yet; a transfer note has (A4 and slip).

## Branches and releases

- **`develop`**: day-to-day work. Merge requests target it. Its pipeline runs the tests, builds the
  zip and installs it into Odoo beside efis.
- **`main`**: releases. Merge `develop` into `main` to release. Bump `version` in the
  `__manifest__.py` of each module that changed first: a version is released once. A module whose
  zip is the released one, byte for byte, is left as it is; one that changed under a released
  version stops the release.
- **`20.0`**: written only by the release job on `main`. It is what GitHub mirrors and what the Odoo
  Apps store reads. Never commit to it, here or on GitHub; the release push is not forced, so a
  stray commit there stops the next release.

A release publishes each module's zip, its SHA-256 and its `manifest.json` to this project's
package registry (Deploy › Package registry, `metanow_fiscalization/<version>` and
`metanow_fiscalization_stock/<version>` and `metanow_fiscalization_pos/<version>`), then moves `20.0`.

## Supported Odoo versions

| Odoo | Branch line | Series branch (GitHub, Apps store) |
| --- | --- | --- |
| 20 | `develop` / `main` (this branch) | `20.0` |
| 19 | `release/19.0` | `19.0` |

The two lines are separate code (Odoo changed models and views between them), so the Odoo 19 line
is built, tested and released from `release/19.0` and not from here. The Kosovo till is on the Odoo
20 line only until it is ported there.

## Installing

Every module depends on Odoo Community modules only (`account`, and `stock` or `point_of_sale` for
the add-ons), so the same zips install on Community, Enterprise and Odoo.sh. Install the main module
first, then the add-ons the business needs, then pair the company with efis (Settings, Fiscalisation
with efis) using the single-use code from the efis web app. Nothing is sent before that.

**Odoo Community, self-hosted.** Either install from the Odoo Apps store (Apps, search "efis"), or
download each module's zip from the package registry (or the efis web app's Plugins page, which
shows its SHA-256), unpack it into a folder on the server's `--addons-path`, restart Odoo, and in
Apps choose Update Apps List, then install. With developer mode on, Apps > Import Module takes the
zip directly.

**Odoo Enterprise, on-premise.** The same as Community: the Apps store, or the zips unpacked into
an addons path next to the Enterprise addons. Nothing in the modules needs Enterprise, and nothing
in them breaks it.

**Odoo.sh.** Add the GitHub mirror as a submodule of the Odoo.sh project's repository, on the series
branch of the project's Odoo version, and push; Odoo.sh adds submodule folders to the addons path:

```sh
git submodule add -b 20.0 https://github.com/Metanow-dev/odoo-apps.git metanow-odoo-apps
git commit -m "Add the efis modules" && git push
```

If the mirror is private, give Odoo.sh read access first: copy the public key from the
project's Settings > Submodules and add it as a deploy key of the GitHub repository, then use the
`git@github.com:Metanow-dev/odoo-apps.git` address. Then install the modules from Apps in the build. To take a new release, update the submodule
(`git submodule update --remote metanow-odoo-apps`) and push. The Apps store is the other way in on
Odoo.sh, as on any Odoo.

**Moving from the Kosovo add-on.** Kosovo customers who installed `metanow_fiscalization_xk` from
the Kosovo efis repository install `metanow_fiscalization_pos` instead: the till is the same code,
with the same fields, XML IDs and translations, now in the Point of Sale add-on. The module must be
renamed in the database, not uninstalled, or Odoo drops its fields and the receipts' fiscal data
with them. Ask Metanow for the rename before upgrading.

When Odoo 21 comes, first branch `release/20.0` from `main` if 20.0 will still need fixes. Then, on
`develop`, set `ODOO_SERIES` and `EFIS_ODOO_IMAGE` in `.gitlab-ci.yml` to 21.0 and the manifest's
version to `21.0.1.0.0`. The first release from `main` then creates branch `21.0`, which is
registered on the store as a new series.

## Working on it

```sh
python -m unittest discover -s tests -t tests      # Python 3.13, no Odoo needed
python tools/package.py --out dist/odoo            # prints the zip and its SHA-256
python tools/package.py --module metanow_fiscalization_stock --out dist/odoo-stock
python tools/package.py --module metanow_fiscalization_pos --out dist/odoo-pos
```

The install check needs Docker and the efis image: see `ci/odoo-install.sh`. It installs the
modules into an Albanian database paired with efis, and into a Kosovo database that loads the
Albanian and Serbian (Latin) catalogues. It runs on Odoo 20 Community (`odoo:20.0`); there is no
Enterprise job, since that needs an Enterprise image and a licence the pipeline does not have.

## Setting up (once)

1. **Job token.** In efis/efis, Settings › CI/CD › Job token permissions, add `efis/odoo-apps`, so
   the install job can pull the efis image.
2. **Release token.** In this project, Settings › Access tokens: role Maintainer, scope
   `write_repository`. Add it here as the CI/CD variable `ODOO_APPS_PUSH_TOKEN`, protected and
   masked.
3. **GitHub mirror.** Create `Metanow-dev/odoo-apps` on GitHub, empty. Here, Settings › Repository ›
   Mirroring repositories: push to `ssh://git@github.com/Metanow-dev/odoo-apps.git`, SSH public key
   authentication. Add the key GitLab shows to the GitHub repository's Deploy keys with write access.
4. **Odoo Apps store.** Register `ssh://git@github.com/Metanow-dev/odoo-apps.git#20.0` at
   apps.odoo.com/apps/upload.
