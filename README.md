# Fiskalizimi me efis / Fiscalisation with efis

The Odoo module `metanow_fiscalization`. It sends each posted customer invoice to efis and stores
what efis returns. It does not sign, number or compute a security code, holds no certificate or
key, and never talks to the tax authority. The user guide is efis's `docs/guide/odoo.md`.

This repository is separate from efis on purpose. efis is certified, and a certified version is
expensive to change, so it moves rarely. The module follows Odoo, which ships a new series every
year. The two meet only at efis's public API (`contract/README.md`).

| Path | What it is |
| --- | --- |
| `metanow_fiscalization/` | The module. The Odoo Apps store reads this folder. |
| `metanow_fiscalization_pos/` | The Point of Sale add-on (DEV-2437): the cash register's opening float and cash in and out, declared through efis. It depends on `point_of_sale`. The store reads this folder too. |
| `metanow_fiscalization_stock/` | The stock add-on (DEV-2429): warehouse transfer notes for stock transfers. It depends on `stock`, so the main module never makes a customer install Inventory. The store reads this folder too. |
| `tests/` | Unit tests. They need no Odoo and no network. |
| `tools/package.py` | Builds the reproducible zip. |
| `ci/` | The install check: the module in a disposable Odoo beside efis and its mock authority. |
| `contract/` | Copies from the efis version the module is tested against. |

## Branches and releases

One series per branch line. A branch states its series in three places that must agree: `ODOO_SERIES`
in `.gitlab-ci.yml`, `SERIES` in `tests/test_module.py`, and the `version` in each module's
`__manifest__.py`. The release job moves the series branch of that name, which GitHub mirrors and
what the Odoo Apps store reads.

**This branch is the Odoo 19 line.** Odoo 19 is the older series, so its work does not pass through
`develop`: `release/19.0` is both its trunk and the branch that releases it. Merge requests for Odoo
19 target it, and every push to it runs the tests, builds the zips, installs them into Odoo 19
beside efis, and releases whatever has a new version. Its series branch is `19.0`.

Odoo 19 is maintained because Metanow's platform runs it (`metanow/odoo-platform`: one Odoo 19
release, one database per client, a shared module pool, where a client installs the module instead
of downloading it), and so do self-hosted customers who have not moved to Odoo 20.

The **Odoo 20 line** is `develop` (day-to-day work) and `main` (releases), series branch `20.0`.
The two lines are separate code: a fix both need is made once and cherry-picked, and every place
where they differ carries a comment saying so. Today that is three places, all of them Odoo's doing:
`ir.config_parameter.get_param` (Odoo 20 reads parameters by type), the Point of Sale session's cash
lines (`statement_line_ids` in 19, `bank_statement_line_ids` through an `account.bank.statement` in
20, which also drops `try_cash_in_out`'s `extras`), and the session form's balance fields
(`cash_register_balance_*` in 19, `opening_balance`/`closing_balance` in 20).

A release publishes each module's zip, its SHA-256 and its `manifest.json` to this project's
package registry (Deploy > Package registry, `metanow_fiscalization/<version>` and
`metanow_fiscalization_stock/<version>` and `metanow_fiscalization_pos/<version>`), then moves the
series branch. Bump `version` in the `__manifest__.py` of each module that changed first: a version
is released once. A module whose zip is the released one, byte for byte, is left as it is; one that
changed under a released version stops the release, and so does a release in which no module has a
new version.

Never commit to a series branch (`19.0`, `20.0`), here or on GitHub; the release push is not forced,
so a stray commit there stops the next release.

When Odoo 21 comes, it is the `develop`/`main` line's turn: branch `release/20.0` from `main` if
20.0 will still need fixes, then set `ODOO_SERIES`, `EFIS_ODOO_IMAGE`, `SERIES` and the manifests to
21.0 on `develop`. This branch is unaffected; it ends when Odoo 19 does.

## Working on it

```sh
python -m unittest discover -s tests -t tests      # Python 3.13, no Odoo needed
python tools/package.py --out dist/odoo            # prints the zip and its SHA-256
python tools/package.py --module metanow_fiscalization_stock --out dist/odoo-stock
python tools/package.py --module metanow_fiscalization_pos --out dist/odoo-pos
```

The install check needs Docker and the efis image: see `ci/odoo-install.sh`.

## Setting up (once)

1. **Job token.** In efis/efis, Settings › CI/CD › Job token permissions, add `efis/odoo-apps`, so
   the install job can pull the efis image.
2. **Release token.** In this project, Settings › Access tokens: role Maintainer, scope
   `write_repository`. Add it here as the CI/CD variable `ODOO_APPS_PUSH_TOKEN`, protected and
   masked.
3. **GitHub mirror.** Create `Metanow-dev/odoo-apps` on GitHub, empty. Here, Settings › Repository ›
   Mirroring repositories: push to `ssh://git@github.com/Metanow-dev/odoo-apps.git`, SSH public key
   authentication. Add the key GitLab shows to the GitHub repository's Deploy keys with write access.
4. **Odoo Apps store.** Register `ssh://git@github.com/Metanow-dev/odoo-apps.git#19.0` at
   apps.odoo.com/apps/upload. Each series is its own entry there: `#20.0` is registered the
   same way from the Odoo 20 line.
