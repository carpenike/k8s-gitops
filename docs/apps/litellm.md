# LiteLLM

The proxy that fronts cloud models. ADR 0006. This cluster serves
`https://litellm.holthome.net` on `envoy-internal` (`10.45.10.50`), and
`mikrotik-dns` publishes that name. Forge still serves
`https://llm.holthome.net` until the cutover below moves that name here.
The route has no parent on `envoy-external`, so Cloudflare publishes
neither name.

## What Forge runs today

Read from `carpenike/nix-config` `main` on 2026-11-30.
`hosts/forge/services/litellm.nix` with the factory module
`modules/nixos/services/litellm/default.nix`. Atrium was retired on
2026-11-08 and its code removed on 2026-11-17. `hosts/forge/atrium/` and
`hosts/forge/services/atrium-models.nix` no longer exist, and no admission
callback is loaded.

- Unit `podman-litellm.service` on the default Podman bridge. The
  container listens on `4000` and is published on `127.0.0.1:4100`,
  because `4000` on Forge is TeslaMate. Caddy's `llm.holthome.net` vhost
  is LAN-only and adds no login. The vhost also makes Forge's static
  router record for `llm`.
- Image `ghcr.io/berriai/litellm:v1.100.1` at digest
  `sha256:a3715fa7ad8387941ab697259bd2881d68931657247a41984f90fae6d11c62bf`,
  pinned in the host file. nix-config #1476 moved the module default to
  `1.110.3`, but the host file overrides it, so Forge still runs v1.100.1.
- Database `litellm` on Forge's local PostgreSQL 17, role `litellm`.
- Dataset `tank/services/litellm` at `/var/lib/litellm`. Snapshots,
  syncoid and Restic job `service-litellm` cover it. The rows that matter
  are in PostgreSQL (pgBackRest). The dataset holds the generated salt key.
- `copilot/*` and `copilot-oai/*` use `http://host.containers.internal:4141`.
  copilot-api stays on Forge at `https://copilot.holthome.net`.
- Admin UI SSO is Pocket ID client `litellm`, callback
  `https://llm.holthome.net/sso/callback`, `PROXY_ADMIN_ID=ryan`.

### Forge and the cluster compared

| Setting | Forge | Cluster |
| --- | --- | --- |
| Image | v1.100.1 | 1.111.1 |
| Azure models | `gpt-4o`, `gpt-5`, `gpt-5-chat`, `gpt-5-codex`, `gpt-5-pro`, `gpt-5.1`, `gpt-5.1-codex`, `o3-mini`, `text-embedding-3-small` on the retired `ryholt-simplechat-aifoundry` | `gpt-6.1-sol`, `gpt-6.1-terra`, `gpt-6-astra`, `gpt-6-luna`, `decision-1`, three `gpt-image-*` (below) |
| `anthropic/*`, `gemini/*`, `openai/*`, `claude-opus`, `claude-sonnet`, `claude-haiku` | same | same |
| `copilot/*`, `copilot-oai/*` | `host.containers.internal:4141` | `https://copilot.holthome.net` |
| `num_retries` | 2 | 0 |
| fallbacks | `max_fallbacks = 0` | `max_fallbacks: 0` and empty lists |
| `callbacks` | none | `prometheus` |
| `turn_off_message_logging` | unset | true |
| `user_api_key_cache_ttl` | default, 60 | 3600 |
| `store_model_in_db`, `proxy_batch_write_at`, `disable_error_logs`, pool limit 10, `request_timeout` 600, `drop_params`, `json_logs` | same | same |
| Master key | sops `litellm/master_key` | 1Password `litellm` `master_key` |
| Salt key | file `/var/lib/litellm/secrets/salt-key` | 1Password `litellm` `salt_key` |
| Memory | 2G, reservation 1G | limit 2Gi, request 1Gi |

The restored database moves forward. A dump from v1.100.1 restores
into the cluster, and 1.111.1 runs its Prisma migrations on start. The
reverse does not work: a cluster database cannot go back to v1.100.1.
Rollback to Forge uses Forge's own database, which the cutover leaves
alone.

A Forge key restricted to one of the old Azure names cannot call that
name here. Those names already fail on Forge, because the old resource
answers 401.

### Clients of `llm.holthome.net`

Checked on 2026-11-30 in nix-config `main`, k8s-gitops `rebuild` and
hass-config `main`.

| Client | Where | What it uses | Change |
| --- | --- | --- | --- |
| Cluster apps: Hermes bots, Hindsight, Stemma, the key provisioner | `kubernetes/components/hermes-bot/app/helmrelease.yaml`, `kubernetes/apps/hermes-memory/hindsight/app/helmrelease.yaml`, `kubernetes/apps/stemma/stemma/app/helmrelease.yaml`, `kubernetes/apps/litellm/key-provisioner/template/job.yaml` | `http://litellm.litellm.svc.cluster.local:4000` | none; their keys are re-issued in step 7 |
| Forge gatus and homepage | `hosts/forge/services/litellm.nix` | `127.0.0.1:4100` | removed with the Forge module |
| Forge hermes-agent | `hosts/forge/services/hermes-agent.nix` | Anthropic directly | none |
| paperless-ai | `hosts/forge/services/paperless-ai.nix` | Anthropic directly | none |
| Open WebUI | `hosts/forge/services/open-webui.nix` | disabled | none |
| mx-edge, rymac, other hosts | nix-config | nothing found | none |
| Home Assistant | hass-config | no URL in the repo; `conversation.extended_openai_conversation`, `conversation.witty_and_insulting` and the LLM Vision provider are UI config entries | check in step 1 |
| Claude Code and SDKs on workstations | outside the repos | `ANTHROPIC_BASE_URL=https://llm.holthome.net` or `base_url=https://llm.holthome.net/v1` | none; the name moves |

Nothing in the three repositories calls `llm.holthome.net` by name. The
cutover moves the name rather than the clients. That covers clients that
are not in any repository, and the rollback is one DNS record.

## What this cluster runs

Namespace `litellm`, chart `app-template` 5.3.0, image
`ghcr.io/berriai/litellm:1.111.1`. The route serves `litellm.holthome.net`
and `llm.holthome.net`. The second name reaches this proxy only after the
cutover deletes Forge's router record.

The model list started as Forge's, with one address change: `copilot/*` and
`copilot-oai/*` use `https://copilot.holthome.net` and
`https://copilot.holthome.net/v1`. `host.containers.internal` does not
exist here. copilot-api's Caddy vhost is the LAN path, and it already
requires the bearer key.

The Azure models differ from Forge. Forge's names (`gpt-4o`, `gpt-5*`,
`o3-mini`, `text-embedding-3-small`) were deployments on the retired
resource `ryholt-simplechat-aifoundry`, which rejected its key with a 401,
and they are gone here. `gpt-6.1-sol`, `gpt-6.1-terra`, `gpt-6-astra`, and
`gpt-6-luna` are deployments on Azure resource `ryholt-foundry` (project
`proj-default`), called on the v1 API with `AZURE_FOUNDRY_API_KEY`. No
Azure embedding model is served. They are routed by bare deployment name,
`azure/<name>`:

- **Reasoning handling:** LiteLLM treats any name containing `gpt-6` as a
  reasoning model (`GPT_REASONING_SERIES_MARKERS` in
  `llms/openai/chat/gpt_5_transformation.py`), so no prefix is needed.
- **Tools go through the Responses API.** A chat request with function
  tools (every Hermes turn) is bridged to Azure's `/v1/responses`
  (`responses_api_bridge_check` in `main.py`), because Chat Completions
  rejects function tools while reasoning is on.
- **Why not `azure/gpt5_series/`:** the first config used that prefix.
  The Responses transformation (`llms/azure/responses/transformation.py`,
  `get_stripped_model_name`) strips only `responses/`, `o_series/` and
  `azure_ai/`. So Azure was asked for the deployment
  `gpt5_series/gpt-6.1-terra` and answered `DeploymentNotFound` for every
  request with tools, and for every direct `/v1/responses` call. Plain chat
  worked. The prefix also hid the models from the price table, so their
  spend read as $0.
- **Prices:** the proxy downloads LiteLLM's current price table at
  startup. On 4 Nov 2026 it had `gpt-6.1-terra` ($1/$5 per M input/output
  tokens), `gpt-6.1-sol` ($2/$10), `gpt-6-astra` ($10/$50) and
  `gpt-6-luna` ($0.10/$0.50) under their `azure/<name>` keys. So no price
  is set here. The table bundled in the v1.106.6 image lacks terra: if the
  download fails at startup, terra's spend reads $0 until the next restart.

These deployments are paid from Azure credits that reset monthly, so
workloads prefer them over the pay-as-you-go routes.

`decision-1` is the `Decision-1` deployment of `Microsoft-Decision-1` on the
same resource, routed as `azure_ai/Decision-1` against
`https://ryholt-foundry.services.ai.azure.com`. It answers only on
`/v1/decisions` and `/v1/systemone`, not chat. `model_info.base_model`
points cost tracking at `azure_ai/Microsoft-Decision-1`, because Azure does
not let a deployment carry that name.

`gpt-image-2`, `gpt-image-2.5-sunburst`, and `gpt-image-2.5-flare` are
deployments on a second resource, `ryholt-foundry-eastus2-resource` (project
`ryholt-foundry-eastus2`), called on the v1 API with its own key,
`AZURE_FOUNDRY_EASTUS2_API_KEY`. They answer only on
`/v1/images/generations` and `/v1/images/edits`, and the v1.106.6 cost map
prices all three under their `azure/` names.

The route label is `gateway.holthome.net/auth: native`. A gateway Pocket ID
redirect would reject bearer keys. The label covers the whole host,
including `/sso/callback`, because the UI has its own Pocket ID client.
`ReferenceGrant` `litellm-gateway-auth` lets `pocket-id-exempt` select the
route.

Probes:

| Probe | Path | Auth |
| --- | --- | --- |
| startup, liveness, readiness | `GET /health/liveliness` | none; 503 only during graceful shutdown |

`GET /health/readiness` answers 503 while the database is down, so it is
not the readiness probe (see "Key cache" below).

`GET /health/liveness` is an alias of `liveliness`. `GET /health` is the
model check. It needs a key and spends tokens. It is not a probe.

### Key cache

`general_settings.user_api_key_cache_ttl` is 3600. It is how long a
verified virtual key stays in memory, along with the team, user and budget
objects cached with it. At the default of 60 seconds every active key went
back to Postgres each minute. When postgres17 stalled, auth failed with
`All connection attempts failed` or `key lookup did not answer within
10s`. The proxy answered 503, Hermes classed that as "provider overloaded"
and moved the turn to its fallback model, `claude-sonnet`. On 2026-11-18
that was 69 Sonnet calls from Hank between 05:09 and 05:24 UTC, while
Azure itself returned no error in the 30 days of LiteLLM metrics.

The cost is staleness. A change made straight in the database waits up to
an hour. `/key/update`, `/key/delete` and `/key/regenerate`, which the key
provisioner uses, clear the entry at once, because there is one replica.
Spend counters are cached separately and keep their own short TTL.

The readiness probe is `/health/liveliness` for the same reason. The
`/health/readiness` probe answered 503 while the database was down, and
with one replica that left the Service with no endpoint, even though cached
keys could still be served. That happened at 11-15 01:05 and 11-17 03:49
UTC, the starts of two fallback bursts. `/health/liveliness` still answers
503 once graceful shutdown begins, so rollouts drain as before. Recovering
the database connection does not depend on the probe: the Prisma engine
watchdog, auth and the DB exception handler each call
`attempt_db_reconnect`.

What is lost is a cluster signal for "LiteLLM cannot reach its database".
The postgres17 alerts in [postgres17.md](../platform/postgres17.md) cover the
database itself, and the spend-tracking errors show in the proxy log.

The `prometheus` callback serves `/metrics`. It needs the master key. The ServiceMonitor is labeled
`release: kube-prometheus-stack` and sends `LITELLM_MASTER_KEY`.

Resources match the cap Forge raised after Prisma OOM under 1G: request
1Gi, limit 2Gi and 1 CPU. Startup is allowed 300 seconds.

One replica. A second replica races Prisma migrations.

The process runs as root with every capability dropped. Forge's module
sets `runAsRoot` because Prisma writes into the image tree at startup.
The namespace stays on the cluster baseline policy.

## Database

Cluster `postgres17` in `cnpg-system`, image
`ghcr.io/cloudnative-pg/postgresql:17.9`, two instances, 20Gi on
`ceph-block`. Bootstrap database `app` is unused by LiteLLM. Database
`litellm` is owned by role `litellm`. The role password is ExternalSecret
`litellm-db`.

`ScheduledBackup` `postgres17-daily` takes an online volume snapshot at
03:00 UTC through `csi-ceph-block`. Snapshots accumulate on Ceph. The
off-chassis copy is Barman Cloud to R2: WAL continuously, a base backup
daily at 08:30 UTC, 30 days kept. Backups, alerts and the restore drill are
in [postgres17.md](../platform/postgres17.md).

## 1Password

Vault `k8s-secrets`, item `litellm`. The cluster token is read-only, so
create the item before expecting the ExternalSecrets to become Ready.
One line per field, no surrounding quotes.

| Field | Source on Forge | Kubernetes use |
| --- | --- | --- |
| `master_key` | sops `litellm/master_key` | `LITELLM_MASTER_KEY` |
| `salt_key` | file below | `LITELLM_SALT_KEY` |
| `database_password` | sops `litellm/database_password` | CNPG role and `DATABASE_URL` |
| `anthropic_api_key` | `ANTHROPIC_API_KEY` in sops `litellm/provider-keys` | same env name |
| `openai_api_key` | `OPENAI_API_KEY` in that file | same env name |
| `google_api_key` | `GOOGLE_API_KEY` in that file | same env name |
| `azure_foundry_api_key` | Key 1 of Azure resource `ryholt-foundry` | `AZURE_FOUNDRY_API_KEY` |
| `azure_foundry_eastus2_api_key` | Key 1 of Azure resource `ryholt-foundry-eastus2-resource` | `AZURE_FOUNDRY_EASTUS2_API_KEY` |
| `copilot_api_key` | first line of `/var/lib/copilot-api/api-key` | `COPILOT_API_KEY` |
| `oidc_client_secret` | sops `litellm/oidc-client-secret` | `GENERIC_CLIENT_SECRET` |

`GENERIC_CLIENT_ID` is the literal `litellm` and is not a field.

The salt key is not in sops. The module generates it once when
`saltKeyFile` is unset, which it is. The file is
`/var/lib/litellm/secrets/salt-key` (the oneshot writes
`<dataDir>/secrets/salt-key`, and the dataset is `/var/lib/litellm`).
Read it on Forge. If `systemctl cat litellm-env` shows another path, use
that file. Copy the existing value. LiteLLM cannot rotate a salt key after
credentials are stored. A new salt makes the restored rows unreadable.

On the Pocket ID client `litellm`, add callback
`https://litellm.holthome.net/sso/callback`. Leave the existing
`https://llm.holthome.net/sso/callback` in place while Forge still serves
that name.

## Cutover

This moves the name `llm.holthome.net` from Forge to this proxy and
replaces the cluster's database with a fresh copy of Forge's. Clients
keep their URL and their keys. The window, from stopping Forge to the
DNS flip, is about fifteen minutes. In that window `llm.holthome.net`
answers 502, and the cluster apps' keys stop working between step 5 and
step 7.

Two pull requests take part:

- this repository: the `llm.${SECRET_DOMAIN}` hostname on the HTTPRoute
  and this runbook. Merge it before the window. `mikrotik-dns` does not
  take over the router's static `llm` record, so the hostname is inert
  until step 8.
- nix-config: "hand LiteLLM to the cluster and keep its data". Merge and
  deploy it only in step 10.

Run the commands from a workstation with `kubectl`, `flux`, `op` (1Password
CLI) and SSH to Forge. Secrets stay in shell variables, never in files or
in a terminal log.

### 1. Before the window

1. Confirm the item. Vault `k8s-secrets`, item `litellm`, has every field
   in the 1Password table above, and `litellm-env` is Ready:

   ```sh
   kubectl -n litellm get externalsecret litellm-env
   ```

2. Compare the keys with Forge without printing them. Each pair of hashes
   must match. The module strips the newline when it reads the salt file,
   so both sides strip it here:

   ```sh
   ssh forge 'sudo tr -d "\n" < /var/lib/litellm/secrets/salt-key | sha256sum'
   op read 'op://k8s-secrets/litellm/salt_key' | tr -d '\n' | sha256sum

   ssh forge 'sudo tr -d "\n" < /run/secrets/litellm/master_key | sha256sum'
   op read 'op://k8s-secrets/litellm/master_key' | tr -d '\n' | sha256sum
   ```

   If `systemctl cat litellm-env` on Forge names another salt path, hash
   that file. A salt mismatch makes every credential the restored rows
   store unreadable: fix the 1Password field and wait for the
   ExternalSecret before going on. A master key mismatch does not break
   virtual keys (they are stored as hashes), but scripts that send Forge's
   master key would fail; make the field match.

3. Pick a test key. In Forge's Admin UI (`https://llm.holthome.net/ui`),
   generate a key with alias `cutover-forge-test`, duration `1d`, models
   `claude-haiku`. Keep its value in a shell variable `FORGE_TEST`. It is
   created before the dump, so the dump carries it.

4. Check Home Assistant's LLM config entries (Settings, Devices and
   services: Extended OpenAI Conversation, the `witty_and_insulting`
   agent's integration, LLM Vision). If any base URL is
   `https://llm.holthome.net`, Home Assistant becomes a client of this
   gateway. Its network policy allows `world` and no cluster pods, and the
   envoy-internal address is a cluster endpoint, so that call would be
   dropped after step 8. Change that entry's base URL to
   `http://litellm.litellm.svc.cluster.local:4000/v1` and add an egress
   rule to `kubernetes/apps/home-automation/home-assistant/app/ciliumnetworkpolicy.yaml`
   before the window:

   ```yaml
   - toEndpoints:
       - matchLabels:
           k8s:io.kubernetes.pod.namespace: litellm
           app.kubernetes.io/name: litellm
     toPorts:
       - ports:
           - port: "4000"
             protocol: TCP
   ```

   If no entry uses it, skip this.

5. Merge this repository's pull request. Then check that the router still
   holds one `llm` record, Forge's, and that `mikrotik-dns` did not add a
   second:

   ```sh
   # On the router
   /ip dns static print where name="llm.holthome.net"
   ```

   Through the gateway, the new name already reaches the cluster:

   ```sh
   curl -fsS --resolve llm.holthome.net:443:10.45.10.50 \
     https://llm.holthome.net/health/liveliness
   ```

6. Silence `litellm-service-down` on Forge's Alertmanager for an hour.

### 2. Stop Forge

`systemctl mask --runtime` does not hold a NixOS unit. Block it with a
drop-in, then stop it. PostgreSQL stays up.

```sh
ssh forge
sudo mkdir -p /run/systemd/system/podman-litellm.service.d
printf '[Unit]\nConditionPathExists=/nonexistent\n' | \
  sudo tee /run/systemd/system/podman-litellm.service.d/99-cutover-block.conf
sudo systemctl daemon-reload
sudo systemctl stop podman-litellm.service
sudo zfs snapshot tank/services/litellm@pre-cluster
exit
```

From here `llm.holthome.net` answers 502. No more writes reach Forge's
database.

### 3. Stop the cluster proxy

```sh
flux suspend helmrelease litellm -n litellm
kubectl -n litellm scale deploy/litellm --replicas=0
kubectl -n litellm wait --for=delete pod -l app.kubernetes.io/name=litellm --timeout=120s
```

### 4. Dump both databases

Forge's is the one that is restored. The cluster's is kept as the record
of what ran here (its spend logs and the cluster app keys), and as the
way back if step 6 fails.

```sh
ssh forge 'sudo -u postgres pg_dump -Fc --no-owner --no-privileges -d litellm' \
  > litellm-forge.dump
ssh forge 'sudo -u postgres psql -d litellm -Atc "SELECT count(*) FROM \"LiteLLM_VerificationToken\""'

primary=$(kubectl -n cnpg-system get pods -l cnpg.io/cluster=postgres17,cnpg.io/instanceRole=primary -o jsonpath='{.items[0].metadata.name}')
kubectl -n cnpg-system exec "$primary" -- pg_dump -U postgres -Fc -d litellm > litellm-cluster.dump
```

Note the token count. Keep both dumps on the workstation until the
rollback window ends, then delete them: they hold key hashes and
encrypted credentials.

### 5. Restore Forge's database into postgres17

```sh
kubectl -n cnpg-system cp litellm-forge.dump "$primary":/tmp/litellm.dump
kubectl -n cnpg-system exec "$primary" -- psql -U postgres -d litellm -v ON_ERROR_STOP=1 -c \
  'DROP SCHEMA public CASCADE; CREATE SCHEMA public AUTHORIZATION litellm;'
kubectl -n cnpg-system exec "$primary" -- pg_restore -U postgres --no-owner --no-privileges \
  --role=litellm --exit-on-error -d litellm /tmp/litellm.dump
kubectl -n cnpg-system exec "$primary" -- rm -f /tmp/litellm.dump
kubectl -n cnpg-system exec "$primary" -- psql -U postgres -d litellm -Atc \
  'SELECT count(*) FROM "LiteLLM_VerificationToken"'
```

The count matches Forge's. `pg_restore` may warn about
`transaction_timeout` or a comment on the `postgres` role. A warning that
does not abort is noise from the version gap. `--exit-on-error` fails
the command on a real error.

### 6. Start the proxy and prove the keys

```sh
flux resume helmrelease litellm -n litellm
kubectl -n litellm rollout status deploy/litellm --timeout=10m
kubectl -n litellm logs deploy/litellm | grep -iE 'migrat|decrypt|error' | head -50
curl -fsS https://litellm.holthome.net/health/readiness
```

The start runs Prisma's migrations from v1.100.1 to 1.111.1. Readiness
JSON has `"db": "connected"`. A log line about decrypting a credential
means the salt does not match: go back to step 1.2, or roll back.

Then the Forge key, against the cluster:

```sh
curl -fsS https://litellm.holthome.net/key/info -H "Authorization: Bearer $FORGE_TEST"
curl -fsS https://litellm.holthome.net/v1/chat/completions \
  -H "Authorization: Bearer $FORGE_TEST" -H 'Content-Type: application/json' \
  -d '{"model":"claude-haiku","max_tokens":5,"messages":[{"role":"user","content":"ping"}]}'
```

A 200 from `/key/info` proves the restored key table. The completion
proves the provider keys. Also check, with the master key in `$MASTER`
(`op read 'op://k8s-secrets/litellm/master_key'`):

```sh
curl -fsS https://litellm.holthome.net/model/info -H "Authorization: Bearer $MASTER" \
  | jq -r '.data[] | "\(.model_name)\t\(.litellm_params.api_base // "")\t\(.model_info.db_model // false)"'
curl -fsS https://litellm.holthome.net/v1/chat/completions \
  -H "Authorization: Bearer $FORGE_TEST" -H 'Content-Type: application/json' \
  -d '{"model":"copilot/claude-haiku-4.5","max_tokens":5,"messages":[{"role":"user","content":"ping"}]}'
```

A model with `db_model` true came from Forge's database (added in the
Admin UI), not from this file. Delete any that points at
`ryholt-simplechat-aifoundry`. The copilot call proves a pod reaches
`https://copilot.holthome.net`; use any id from copilot-api's
`/v1/models` if that one is gone.

### 7. Re-issue the cluster apps' keys

The restore replaced the keys the provisioner issued here, so Hermes,
Hindsight and Stemma hold keys this database does not know. The
provisioner's own recovery handles that: with an unknown key in the
Secret it generates a new one and patches the Secret, and Reloader
restarts the consumers. The Jobs are immutable, so delete them and let
Flux recreate them:

The consumers are each bot's `provision` Kustomization (namespace
`hermes-<bot>`), `hindsight-litellm` and `stemma-litellm`.

```sh
kubectl -n litellm get jobs -l app.kubernetes.io/name=litellm-key-provisioner
kubectl -n litellm delete job -l app.kubernetes.io/name=litellm-key-provisioner
flux get kustomizations -A --no-header |
  awk '$2 == "provision" || $2 ~ /-litellm$/ {print $1, $2}' |
  while read -r ns name; do flux reconcile kustomization "$name" -n "$ns"; done
kubectl -n litellm get jobs -l app.kubernetes.io/name=litellm-key-provisioner
```

The second listing has the same Jobs as the first, each Complete. `kubectl -n hermes-chief logs deploy/hermes-chief`
(and Hank, Hindsight, Stemma) shows no 401 after the restart.

### 8. Move the name

Delete Forge's static record on the router, then flush the cache:

```sh
# On the router
/ip dns static remove [find name="llm.holthome.net" and !comment~"k8s"]
/ip dns cache flush
```

Within a minute `mikrotik-dns` writes `llm` as an A record for
`10.45.10.50`, with its `k8s.` TXT record:

```sh
dig +short llm.holthome.net @10.20.0.1
curl -fsS https://llm.holthome.net/key/info -H "Authorization: Bearer $FORGE_TEST"
```

Clients that cached the old answer keep trying Forge until their cache
expires. Forge answers 502 for them meanwhile.

Sign in at `https://llm.holthome.net/ui`. The UI's SSO callback is
`https://litellm.holthome.net/sso/callback` (`PROXY_BASE_URL`), already on
the Pocket ID client, so the browser lands on that name.

### 9. Clean up the test key

```sh
curl -fsS https://litellm.holthome.net/key/delete -H "Authorization: Bearer $MASTER" \
  -H 'Content-Type: application/json' -d '{"key_aliases":["cutover-forge-test"]}'
unset MASTER FORGE_TEST
```

### 10. Retire Forge's proxy

Merge and deploy the nix-config change. It disables
`modules.services.litellm`, which takes away the container, the Caddy
vhost (and with it `llm` from `allCaddyDnsRecords`), the sops secrets, the
alert, the gatus check and the homepage tile. It keeps the dataset,
sanoid/syncoid and Restic job `service-litellm` under the same names, and
the PostgreSQL provisioner never drops a database, so Forge's `litellm`
database stays under pgBackRest. Then remove the drop-in:

```sh
ssh forge 'sudo rm -r /run/systemd/system/podman-litellm.service.d && sudo systemctl daemon-reload'
```

Remove `https://llm.holthome.net/sso/callback` from the Pocket ID client
after the rollback week.

### Rollback

Before step 8, nothing has moved. Remove the drop-in on Forge and
`systemctl start podman-litellm.service`. To put the cluster back as it
was, restore `litellm-cluster.dump` the way step 5 restores Forge's, then
re-run step 7 if the provisioner already ran.

After step 8, before step 10:

1. On Forge, remove the drop-in and start `podman-litellm.service`.
2. Stop `mikrotik-dns` so it does not write the record back:

   ```sh
   flux suspend helmrelease mikrotik-dns -n network
   kubectl -n network scale deploy/mikrotik-dns --replicas=0
   ```

3. On the router, remove the `llm` A record and its `k8s.` TXT record,
   add Forge's static record back, and flush the cache.
4. Remove `llm.${SECRET_DOMAIN}` from the HTTPRoute in a pull request.
   After it is synced, `flux resume helmrelease mikrotik-dns -n network`.
   The record is no longer desired, so `mikrotik-dns` leaves Forge's
   alone.

After step 10, revert the nix-config change first; the dataset and the
database are where they were. Forge's database is as it was at step 2.
Keys created and spend recorded on the cluster after the cutover are not
in it.

## Virtual keys for cluster apps

`kubernetes/apps/litellm/key-provisioner`. A consumer adds a Flux
Kustomization on `template/` with `postBuild.substitute` (`KEY_ALIAS`,
`TEAM_ALIAS`, `MODELS`, `BUDGET` as `<USD>/<duration>` such as `25/30d`,
`TARGET_NAMESPACE`, `SECRET_NAME`, and optionally `SECRET_KEY_NAME`,
default `LITELLM_API_KEY`). The hermes-bot component is the first
consumer (`kubernetes/components/hermes-bot/provision`, [hermes.md](hermes.md)),
and writes the key as `OPENAI_API_KEY`.
The Job runs in `litellm` with `LITELLM_MASTER_KEY` from `litellm-env`, so
the master key never leaves this namespace. It:

0. refuses unless the Secret carries `app.kubernetes.io/name:
   litellm-key-provisioner` and `app.kubernetes.io/instance: <KEY_ALIAS>`;
1. finds the team by alias, or creates it (no model list on the team);
2. if the consumer's Secret holds a key that `/key/info` knows under the
   alias, updates its models and budget (`/key/update`) and stops;
3. otherwise deletes any key with the alias (`/key/delete`), generates a
   new one (`/key/generate`), and patches it into the Secret under
   `SECRET_KEY_NAME`.

LiteLLM stores keys hashed, so a lost Secret means a new key, not a read
back. Flux creates the Secret empty (`ssa: IfNotPresent`); the Job's Role
has `get` and `patch` on that one name in the consumer's namespace. Its
egress is DNS, the LiteLLM pod, and the Kubernetes API. Keys carry
`metadata.managed_by: k8s-gitops`. Change models or budget in the
consumer's Kustomization, not in the Admin UI: the next time the Job
runs, it sets them back.

Tested against v1.106.6 with Postgres: first run, re-run, a budget
change applied in place, and a lost Secret replaced with exactly one key
left under the alias.
