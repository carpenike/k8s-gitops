# cook-share

Public, read-only pages for single Cooklang recipes that Ryan chose to
share, at `recipes.${SECRET_DOMAIN}/s/<token>`. The recipe server itself
([cooklang.md](cooklang.md)) stays internal. Code: `cook-share/` in
carpenike/mcp. Decided by Ryan on 2026-12-14 and 2026-12-15 (spec "Cooklang
recipe share service spec").

Manifests: `kubernetes/apps/cook-share/`.

## How a share works

1. Ryan asks Claude to share a recipe. The homelab-mcp tool
   `cooklang_preview_share_recipe` resolves it, builds an allowlisted
   snapshot (title, description, servings, times, ingredients, cookware,
   steps, tags; source only on request) and shows exactly what a recipient
   sees.
2. After Ryan agrees, `cooklang_share_recipe` posts the snapshot and the
   recipe's title photo to the admin API. cook-share stores the snapshot,
   the photo re-encoded to WebP without metadata, and the sha256 of a new
   256-bit token, and returns the link once.
3. A recipient opens the link. The reader looks up the hash and renders
   the frozen copy. Unknown, expired and revoked tokens get the same 404.

Edits to the recipe do not change a share until `cooklang_refresh_share`.
Default expiry is 30 days (1 to 365, or never). A lost link cannot be
recovered: revoke it and share again.

## Pieces

| | |
| --- | --- |
| Reader | Deployment `cook-share`, 2 replicas, `reader` mode, port 8080, Service `cook-share`. Route `recipes.${SECRET_DOMAIN}` on envoy-external, GET only, public (no Pocket ID). |
| Admin | Deployment `cook-share-admin`, 1 replica, `admin` mode, port 8081, Service `cook-share-admin`. No route; only homelab-mcp may connect. Runs the schema migration at start and purges rows 30 days after they end. |
| Database | CloudNativePG `cook-share-db`, one instance, 1Gi, no backups. Owner `cook_share_admin`; reader role `cook_share_reader` has SELECT and UPDATE of the two view-counter columns only. |
| Secrets | 1Password item `cook-share` (vault k8s-secrets): `DB_OWNER_PASSWORD`, `DB_READER_PASSWORD`, `ADMIN_TOKEN`. The reader's Secret holds only its DSN. |
| Rate limit | BackendTrafficPolicy `cook-share`, 300 requests a minute per Envoy proxy. Per-IP limits are at Cloudflare. |

## Network

Default deny. The reader accepts only the envoy-external proxies and
reaches only its database and in-namespace DNS, so it has no path to
Cooklang, homelab-mcp or the internet. The admin accepts only homelab-mcp.
Nothing in this namespace can reach the cooklang namespace, and cooklang's
policy does not admit it.

## Losing the database

Recipes live in carpenike/recipes, so nothing is lost but the links: every
sent link stops working, and each recipe can be shared again.

## Turning it off

Scale `cook-share` to 0 to stop every link at once, or remove
`cooklang_share` from homelab-mcp's `HOMELAB_MCP_TOOL_CATEGORIES` to stop
new shares.
