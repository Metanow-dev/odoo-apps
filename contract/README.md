# The efis version this module is built against

The module talks to efis over efis's public API and nothing else. The files below are copies from
the efis repository (GitLab `efis/efis`), all taken at one efis commit, and they move together.
Since efis MR !73 one efis serves Albania and Kosovo and publishes one API, so there is one
OpenAPI copy for both countries.

| File | Copied from efis |
| --- | --- |
| `contract/efis-openapi-v1.json` | `spec/openapi/v1.json` |
| `ci/efis-compose.yml` | `compose.yml` |
| `ci/efis-postgres/app-role.sql` | `deploy/postgres/app-role.sql` (mounted into efis's db-roles service) |
| `ci/efis-postgres/apply-app-role.sh` | `deploy/postgres/apply-app-role.sh` |
| `contract/efis-profile-kosovo.json` | `spec/profiles/kosovo.json` (the Kosovo till's reference data) |
| `contract/efis-kosovo-receipt-layout.json` | `spec/kosovo/receipt-layout/receipt.json` (the printed receipt's words) |
| `contract/efis-ks-KosovoReceiptDraft.cs` | `src/Efis.Api/Documents/Kosovo/KosovoReceiptDraft.cs` (the refusal codes a receipt can get) |

`EFIS_IMAGE` in `.gitlab-ci.yml` names the efis image built from that same commit. efis builds one
image per country (`$CI_REGISTRY_IMAGE/al` and `/xk`, tagged with the commit). Both carry the
whole code base and serve both countries; the install job uses Albania's. The unit tests check
the module's requests against the OpenAPI copy, and the `install` job runs the module against
that image.

Current version: efis commit `45ba22a764c4d3f5ac61fefbd062508a9a316f06` (develop, 2026-12-05,
the merge of efis MR !73, `merge/one-codebase`).

To move to a newer efis: copy every file above from the efis commit or tag, set `EFIS_IMAGE` to
that commit's image, update the line above, and merge it like any other change. Never edit the
copies by hand; efis is their source.
