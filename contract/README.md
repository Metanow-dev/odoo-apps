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
| `contract/efis-ks-KosovoReceiptDraft.cs` | `src/Efis.Country.Kosovo.Api/Documents/KosovoReceiptDraft.cs` (the refusal codes a receipt can get) |

`EFIS_IMAGE` in `.gitlab-ci.yml` names the efis image built from that same commit. efis builds one
image per country (`$CI_REGISTRY_IMAGE/al` and `/xk`, tagged with the commit). Both carry the
whole code base and serve both countries; the install job uses Albania's. The unit tests check
the module's requests against the OpenAPI copy, and the `install` job runs the module against
that image.

Current version: **local, not yet in efis** -- efis branch `gleni/efis-step1` at `5f50e07a`
(eFis step 1, 10 Dec 2026, on top of develop `eb46ba46`). It adds what this module's step-2 and
step-3 changes call: `POST /v1/client-systems/current/revoke` (a paired system disconnects itself),
`authorityEnvironment` on `GET /v1/tenants/{id}/health` (test or production, for the TEST mark),
the Kosovo receipt layout's `test` notices, offline notices and no-coverage confirmations from the
paired credential naming the person, the books check asked by the business's own system, and
`GET /v1/transport-invoices/{id}/pdf`. Only the OpenAPI copy changed from `085ff223`. **`EFIS_IMAGE`
still names `ffdbe148`**: no image exists for the step-1 branch until it is merged, so before this
module merges, move the pin to the efis commit the step-1 branch lands as, with its image.

To move to a newer efis: copy every file above from the efis commit or tag, set `EFIS_IMAGE` to
that commit's image, update the line above, and merge it like any other change. Never edit the
copies by hand; efis is their source.
