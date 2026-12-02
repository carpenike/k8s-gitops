# Eat On Target

The free, public, no-sign-in MCP server at `https://eatontarget.app/mcp`,
and its landing page at `https://eatontarget.app/`. Source, build spec
and image: `carpenike/eat-on-target`. Manifests:
`kubernetes/apps/eat-on-target/eat-on-target`.

| Name | Route | Answer |
| --- | --- | --- |
| `eatontarget.app`, GET and POST `/mcp` | `eat-on-target`, rule `mcp` | The MCP server (Streamable HTTP, stateless, JSON). A browser asking for HTML gets a short page with the address. |
| `eatontarget.app`, everything else | `eat-on-target`, rule `site` | The static pages, from nginx |
| `www.eatontarget.app` | `eat-on-target-www` | 301 to `https://eatontarget.app` |

Both routes are on `envoy-external` and labeled
`gateway.holthome.net/auth: public`. The service is public by design, so
nothing here sits behind Pocket ID. `cloudflare-dns` publishes the records
from the routes; the tunnel ingress list and the
`eatontarget-app-production` certificate already cover the apex and
`*.eatontarget.app`.

## What runs

- **eat-on-target**: the server. Uid 65532, read-only root, no
  capabilities, no service account token, no secrets. Probes hit
  `/healthz`, which skips the server's Host check. `EOT_ALLOWED_HOSTS`
  is the Host the server accepts (DNS-rebinding guard).
- **eat-on-target-site**: `nginx-unprivileged` (uid 101) serving the pages
  in `/app/site` of the same image. Init container `copy-site` copies them
  into an emptyDir at start, so the pages always match the server's commit
  and `/` keeps answering when the server is scaled to zero.

- **eat-on-target-check-chains**: a CronJob (spec 9.4), 09:17 on the 3rd
  of each month, New York time. Runs `python -m eat_on_target.check_chains`
  from the same image: fetches each chain's nutrition page once with an
  honest user agent, hashes the visible text, and opens an issue labeled
  `chain-check` on `carpenike/eat-on-target` when a page changed or could
  not be fetched. It keeps no state of its own: the newest `chain-check`
  issue holds last month's hash. No retries (`backoffLimit: 0`). Secret
  `eat-on-target-chain-check` (field `GITHUB_TOKEN` on 1Password item
  `eat-on-target`): a fine-grained token for that one repo with Issues
  read and write only. To run it now:
  `kubectl -n eat-on-target create job --from=cronjob/eat-on-target-check-chains check-now`.

- **eat-on-target-miss-retention**: a CronJob, 03:41 daily, New York
  time. Runs `python -m eat_on_target.miss_retention` as `eot_owner`: it
  creates the miss counter's tables and the server's grants on a fresh
  database, then rolls counts older than 30 days into `misses_total`. Run it
  once by hand after the first deploy so the tables exist:
  `kubectl -n eat-on-target create job --from=cronjob/eat-on-target-miss-retention first-run`.
- **eat-on-target-db**: CloudNativePG, one instance, 1Gi on `ceph-block`,
  database `misses`, no backups and no PDB (Ryan, 1 Dec 2026: the counts are
  disposable, and the public server should never reach postgres17). Roles
  `eot_owner` (owner, retention job) and `eot_writer` (the server: write
  misses, read totals). Passwords are fields `MISS_DB_OWNER_PASSWORD` and
  `MISS_DB_WRITER_PASSWORD` on 1Password item `eat-on-target`; Secrets
  `eat-on-target-db-owner` (with the retention job's `dsn`) and
  `eat-on-target-db-writer` feed CloudNativePG. The server reads only
  Secret `eat-on-target-miss-dsn` (key `EOT_MISS_DSN`, via an optional
  `envFrom`) and runs with the counter off while it is missing. `log_min_error_statement: panic` keeps statement text (menu
  strings) out of the database log.

The app pods pull `ghcr.io/carpenike/eat-on-target` with Secret `ghcr-pull`
(1Password item `ghcr-pull`, as for stemma) while the repository is
private. When the package goes public at launch, drop
`externalsecret-ghcr.yaml`, the `imagePullSecrets` entry and the health
check on it in `ks.yaml`.

## Network

Namespace `eat-on-target` is Pod Security `restricted` with a default-deny
Cilium policy. The only allow is ingress from the `envoy-external` proxies
on 8080. The site has no egress at all. The server and the retention job
(`miss-counter`) may resolve names in this namespace and reach
`eat-on-target-db` on 5432, and nothing else (spec section 3 rule 5). The
database pods (`eat-on-target-db`) take 5432 from those two and 8000 from
the CloudNativePG operator, and reach only the Kubernetes API.

The chain check pod alone has egress (`chain-check-egress`): DNS, and 443
to the eleven chains' nutrition hosts and `api.github.com`. If a chain moves
its page to another host, the check opens a "could not fetch" issue; add
the host here and update `nutrition_page` in the chain file.

To show that the server pod can reach nothing but its database:

```sh
kubectl -n eat-on-target exec deploy/eat-on-target -- \
  python -c "import socket; socket.create_connection(('1.1.1.1', 443), timeout=3)"
```

That times out. The same call from a pod in another namespace connects.

## Logs

No request bodies, IP addresses or header values are logged. The server
writes one line per call:

```text
eat_on_target method=tools/call tool=rank_menu items=4 status=ok ms=31.2 trace=c6dcadaeae4c4fa2
```

Its access log is off, and so is nginx's.

## Capacity

Ryan decided on 2026-12-01 that capacity comes from scaling out, not
from one replica. Measured on a dev box, one server process handles about
20 twelve-item `rank_menu` calls a second, or about 50 twelve-item
`find_dish_types` calls. At the 500m CPU limit a replica does roughly
half that. HPA `eat-on-target` runs 2 to 6 replicas and scales out at 300%
of the 100m request (60% of the limit). The Cloudflare rate limits keep
traffic under what six replicas can serve.

## Edge

Cloudflare settings for the zone, made in the dashboard rather than here:

- WAF managed rules on.
- On `/mcp`, only GET and POST; request bodies at most 32 KB.
- A global rate limit for the hostname, a tight per-IP limit, and a
  looser one for the published Anthropic and OpenAI egress ranges.
- Cache the static pages at the edge; never cache `/mcp`.

## Updating

The image workflow in `carpenike/eat-on-target` publishes
`sha-<commit>` on every push to `main`. Pin tag and digest together in
`helmrelease.yaml`; the server and the site move together because they
share the pin.
