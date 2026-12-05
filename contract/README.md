# The efis version this module is built against

The module talks to efis over efis's public API and nothing else. Two files here are copies from
the efis repository (GitLab `efis/efis`), taken at one efis version, and must move together:

| File | Copied from efis |
| --- | --- |
| `contract/efis-openapi-v1.json` | `spec/openapi/v1.json` |
| `ci/efis-compose.yml` | `compose.yml` |

`EFIS_IMAGE` in `.gitlab-ci.yml` names the efis image of that same version. The unit tests check
the module's requests against the OpenAPI copy, and the `install` job runs the module against
that image.

Current version: efis commit `fe095180feb4401f04f6c531fe687637a79e8b08` (develop, 2026-11-19).

To move to a newer efis: copy both files from the efis commit or tag, set `EFIS_IMAGE` to that
commit's image, update the line above, and merge it to develop like any other change. Never edit
the copies by hand; efis is their source.

## The Kosovo till's copies

The Kosovo till (in `metanow_fiscalization_pos`, formerly the add-on `metanow_fiscalization_xk`)
was built in the Kosovo fork of efis (`dev/efis-ks`), whose API publishes routes and schemas the
copy above does not yet have (`/v1/documents/{id}/print-decision`, `/v1/documents/{id}/copies`,
`/v1/device-incidents`, the special block). Its tests read these copies, taken from that fork, and must move together:

| File | Copied from efis (`dev/efis-ks`) |
| --- | --- |
| `contract/efis-ks-openapi-v1.json` | `spec/openapi/v1.json` |
| `contract/efis-profile-kosovo.json` | `spec/profiles/kosovo.json` |
| `contract/efis-kosovo-receipt-layout.json` | `spec/kosovo/receipt-layout/receipt.json` |
| `contract/efis-ks-KosovoReceiptDraft.cs` | `src/Efis.Api/Documents/Kosovo/KosovoReceiptDraft.cs` (the refusal codes a receipt can get) |

Current version: efis commit `64c3537924449bc5ca31138b073757a02614950a` (`dev/efis-ks`, 2026-12-04).

The install job installs the modules into a Kosovo database too but sends nothing from it, so that
does not depend on which efis `EFIS_IMAGE` names. When one efis publishes both countries' API, its
`spec/openapi/v1.json` replaces both OpenAPI copies, and `contract/efis-ks-openapi-v1.json` goes.
Never edit the copies by hand; efis is their source.
