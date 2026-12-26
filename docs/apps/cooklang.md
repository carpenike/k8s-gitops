# Cooklang

The household recipe server, CookCLI's `cook server`
([cooklang/cookcli](https://github.com/cooklang/cookcli)). People browse it
at `cook.${SECRET_DOMAIN}`, and the homelab-mcp `cooklang_*` tools read it.
It ran on Forge as `modules.services.cooklang`
(`hosts/forge/services/cooklang.nix` in carpenike/nix-config). This is the
move onto the cluster, decided by Ryan on 2026-12-14 together with the
public recipe share service (cook-share), which comes later.

Manifests: `kubernetes/apps/cooklang/`.

## What Forge runs today

| | |
| --- | --- |
| Hostname | `cook.holthome.net`, internal only (Caddy vhost, no Cloudflare tunnel, no login) |
| Server | CookCLI 0.38.1 on `127.0.0.1:9085`, recipes on ZFS `/data/cooklang/recipes` |
| Sync | Resilio Sync (folder `cooklang`, to Ryan's iPhone) and a 15-minute job that commits and pushes the folder to `carpenike/recipes` with a write deploy key |
| Writers | The web editor, Resilio, and the homelab-mcp `cooklang_create_recipe`, `cooklang_update_recipe`, `cooklang_delete_recipe` tools through `PUT`/`DELETE /api/recipes` |
| Readers | homelab-mcp, Whiskey (`GET /api/recipes`, server-side, hourly), Marginalia (lineage, on request) |

## Recipes come from git

The model is Home Assistant's config ([home-automation.md](home-automation.md)):
`carpenike/recipes` `main` is the source of truth, and the pod only pulls.

- Init container `git-clone` clones the repo once with a read-only deploy
  key, so the server starts with recipes.
- Sidecar `git-sync` pulls every 60 seconds into `/git` and swaps the
  `/git/recipes` link to the new checkout atomically.
- The server reads `/git/recipes`, mounted read-only. The image's entrypoint
  refuses a read-only `/recipes`, so the HelmRelease runs `cook` directly.

Consequences:

- The web editor and `PUT`/`DELETE /api/recipes` fail. The web UI is for
  reading. Edit recipes by committing to `carpenike/recipes`.
- The homelab-mcp writers must commit to the repo instead of calling
  `PUT` before `HOMELAB_MCP_COOKLANG_BASE_URL` moves here. carpenike/mcp
  #242 adds that (`HOMELAB_MCP_COOKLANG_WRITE_MODE=git`, a fine-grained
  GitHub token with contents write on `carpenike/recipes` only); turning it
  on is its own k8s-gitops pin bump.
- Container `validator` is a second `cook server` over an empty, writable
  scratch tree on 9081 (Service `cooklang-validate`). The git-mode writers
  PUT a draft there to run the real parser before committing, then delete
  it (`HOMELAB_MCP_COOKLANG_VALIDATE_BASE_URL`). It never sees the recipes.
- Resilio is retired (Ryan, 2026-12-14). The iPhone reads the web app or
  edits through git.
- No volume, so no VolSync: GitHub and every clone are the copies.

## Access

| Path | Login |
| --- | --- |
| `https://cook.${SECRET_DOMAIN}/` on `envoy-internal` | Gateway Pocket ID login. On Forge it had none |
| `GET /api/recipes` (exact) on the same host | None. Whiskey fetches it server-side and cannot sign in. It is the recipe tree, which the LAN could read on Forge anyway. HTTPRoute rule `recipe-index`, SecurityPolicy `cooklang-recipe-index` |
| `http://cooklang.cooklang.svc.cluster.local` | Cluster only. CiliumNetworkPolicy `cooklang` admits the envoy-internal proxies and namespace `homelab-mcp` on 9080, nothing else |
| `http://cooklang-validate.cooklang.svc.cluster.local` | Namespace `homelab-mcp` only, on 9081. No route: it accepts writes |

There is no `envoy-external` route and there must never be one. Public
sharing goes through cook-share, which holds copies and has no path to this
server.

CookCLI answers only `localhost`, IP addresses and the hosts of its
`--cors-origin` flags. Both names above are passed. Do not add
`--no-csrf-check`.

Marginalia's lineage lookups on Forge read single recipes and will meet
the login after the name moves. They are metadata-only and on request;
they come back when Marginalia moves or gets its own bypass.

## Before merge

Ryan, on a workstation:

1. Make sure `carpenike/recipes` has everything Forge has. Forge's git job
   excludes `config/pantry.conf` and `.shopping-list`; commit
   `config/pantry.conf` by hand if it matters:

   ```sh
   ssh forge 'sudo systemctl start cooklang-git-sync && sudo -u cooklang git -C /data/cooklang/recipes status --short'
   ```

2. Add a deploy key to `carpenike/recipes` with write access OFF, and store
   the private half in 1Password item `cooklang-gitops`, field
   `deploy_key`, vault `k8s-secrets`:

   ```sh
   ssh-keygen -t ed25519 -N '' -C 'k8s-cooklang-git-sync' -f /tmp/cooklang-ro
   gh repo deploy-key add /tmp/cooklang-ro.pub --repo carpenike/recipes --title 'k8s git-sync (read-only)'
   # paste /tmp/cooklang-ro into 1Password, then
   rm /tmp/cooklang-ro /tmp/cooklang-ro.pub
   ```

Until the item exists, ExternalSecret `cooklang-deploy-key` is unready,
the Kustomization waits, and nothing else is affected.

## Cutover

1. Merge. The pod clones the repo and serves it; the name still points at
   Forge, so nothing changes for anyone.
2. Check the server from inside the cluster:

   ```sh
   kubectl -n cooklang logs deploy/cooklang -c git-sync --tail=20
   kubectl -n homelab-mcp exec deploy/homelab-mcp -c app -- \
     python -c "import httpx;print(httpx.get('http://cooklang.cooklang.svc.cluster.local/api/recipes').status_code)"
   ```

   Push a test commit to `carpenike/recipes` and confirm it shows within a
   minute.
3. Ship the homelab-mcp release whose writers commit to git, then point
   `HOMELAB_MCP_COOKLANG_BASE_URL` at
   `http://cooklang.cooklang.svc.cluster.local`.
4. On Forge, stop `cooklang`, `cooklang-git-sync` and Resilio. Remove
   Forge's router record for `cook.${SECRET_DOMAIN}`; mikrotik-dns
   publishes the route's record to `envoy-internal`. Check the site in a
   browser (Pocket ID login) and Whiskey's "Full recipe" links.
5. After 30 days, a nix-config PR disables the Forge module and Resilio,
   and Ryan removes Forge's write deploy key from `carpenike/recipes`.

Rollback before step 4: point `HOMELAB_MCP_COOKLANG_BASE_URL` back at
`https://cook.${SECRET_DOMAIN}`. After step 4, also restore the router
record and start the Forge units; run Forge's git job with a pull first,
since commits made in git since then are not on Forge.
