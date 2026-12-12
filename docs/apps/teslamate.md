# TeslaMate

Tesla data logger ([teslamate-org/teslamate](https://github.com/teslamate-org/teslamate)):
it polls and streams the car's state from the Tesla API and records drives,
charges, positions, software updates and sleep into PostgreSQL. It
publishes the live state over MQTT, which Home Assistant reads, and Grafana
draws the history. It ran on Forge as a podman container
(`hosts/forge/services/teslamate.nix` and `modules/nixos/services/teslamate`
in carpenike/nix-config). This is the move onto the cluster.

Manifests: `kubernetes/apps/teslamate/`, the database in
`kubernetes/apps/cnpg-system/postgres17/app/`, the Grafana datasource and
dashboards in `kubernetes/apps/grafana/grafana/`. The layout follows
[grocy.md](grocy.md); the database restore follows the Home Assistant
recorder in [home-automation.md](home-automation.md).

The database is years of drive history that exists nowhere else. Every
step that touches it has a check, and Forge's copy is not changed by the
cutover.

## What Forge runs today

| | |
| --- | --- |
| Image | `teslamate/teslamate:4.4.0@sha256:c85b3d44…5d31`, podman, `127.0.0.1:4000` |
| Hostname | `teslamate.holthome.net`, internal only (Caddy vhost, caddy-security portal `pocketid`, policy `admins`; no Cloudflare tunnel) |
| Database | `teslamate` on Forge's local PostgreSQL 17, owner `teslamate`, reached as `host.containers.internal:5432` without TLS. Extensions `cube`, `earthdistance` (and `pgcrypto`, which TeslaMate does not use), recreated and re-owned to `teslamate` by Forge's provisioner. `schema_migrations` seeded with `20240929084639` so TeslaMate never runs its own `DROP EXTENSION cube CASCADE` |
| Grafana role | `teslamate_grafana`, member of Forge's shared `readonly` group. The datasource and dashboards wiring has been off since 2026-11-08, when Grafana moved here; the role still exists |
| MQTT | `host.containers.internal:1883`, user `teslamate`, topics `teslamate/#`. Since the EMQX cutover Forge's `:1883` is `mqtt-forward-cluster`, a socat relay to the cluster LoadBalancer `emqx-forge` (`10.45.10.30`) |
| Secrets (sops) | `teslamate/database_password`, `teslamate/encryption_key`, `teslamate/grafana_password`, `teslamate/mqtt_password` |
| Disk | ZFS `tank/services/teslamate` at `/var/lib/teslamate`: only `import/`, empty. Protection class `ephemeral` |
| Backups | The database: pgBackRest stanza `main` with the rest of Forge's PostgreSQL. The dataset: sanoid, syncoid, Restic (empty) |
| Alert | `teslamate-service-down` on `podman-teslamate` |

Nothing else on Forge calls TeslaMate. Home Assistant (already in the
cluster) reads its MQTT topics through EMQX, and does not change.

## What runs here

| | |
| --- | --- |
| Namespace | `teslamate`, Pod Security `restricted` |
| Controller | Deployment `teslamate`, `replicas: 0` until the cutover, `Recreate`. app-template 5.3.0 |
| Image | `docker.io/teslamate/teslamate:4.4.0`, the digest Forge runs. Never deploy an older TeslaMate than the one that last migrated the database |
| User | The image's `nonroot`, uid 10000, gid 10001. Read-only root filesystem; `emptyDir` at `/tmp` (`RELEASE_TMP`), `/opt/app/.srtm_cache` and `/opt/app/import` |
| Database | `postgres17-rw.cnpg-system.svc.cluster.local:5432`, database and role `teslamate`, `DATABASE_SSL=noverify` (TLS without CA check, as every postgres17 client here) |
| MQTT | `emqx.home-automation.svc.cluster.local:1883`, user `teslamate`. The broker's ACL is unchanged (`emqx/app/acl.conf`); its policy now admits this namespace |
| Route | `teslamate.${SECRET_DOMAIN}` on `envoy-internal`, SecurityPolicy `teslamate`: Pocket ID login, then the `groups` claim must hold `admins` (Forge's policy). Same shape as Grocy's, without the identity header |
| Network | In: 4000 from `envoy-internal` only. Out: DNS, postgres17, EMQX, and 443 to public addresses (Tesla's APIs, Nominatim, SRTM tiles, GitHub) |
| Storage | None. Nothing in the pod needs keeping |
| Backups | The database is in postgres17: Ceph snapshots and Barman to R2, 30-day point in time ([postgres17.md](../platform/postgres17.md)) |
| Alert | `TeslaMateDown` (kube-state-metrics; quiet at `replicas: 0`). TeslaMate has no `/metrics` |

No LoadBalancer and no VLAN 30 address: nothing outside the cluster
connects to TeslaMate, and it reaches the car through Tesla's cloud.

### Database

`postgres17` gets role `teslamate` (owner), role `teslamate_grafana`, and
Database `teslamate` with `cube` and `earthdistance` in `public`, created by
the operator as superuser.

- The `ghcr.io/cloudnative-pg/postgresql:17.9` image carries PostgreSQL's
  contrib modules, which include both. PostgreSQL 17 ships `cube` 1.5 and
  `earthdistance` 1.2. 1.2 writes its functions as SQL-standard bodies, so
  `ll_to_earth()` needs no `search_path`, and the geofence index
  (`earth_box(ll_to_earth(latitude, longitude), radius)`) restores under
  `pg_restore`'s empty `search_path`. Cutover step 0 checks the versions.
- The dump leaves the extensions out (`--exclude-extension`, PostgreSQL 17's
  `pg_dump`). The Home Assistant recorder showed the reason: a dump
  that carries `CREATE EXTENSION` and `COMMENT ON EXTENSION` fails when
  restored as a non-superuser owner, and with `--single-transaction`
  that would roll back the whole restore.
- `pgcrypto` is not created. TeslaMate 4.4.0 uses nothing from it; Forge's
  module listed it by default.
- On Forge the extensions are owned by `teslamate`. Here the superuser
  owns them. That matters only for a future TeslaMate migration that
  drops, recreates or updates an extension (as `20240929084639` and
  `20250407155134` did, both already applied in the copied
  `schema_migrations`). Read the release notes before an upgrade. If one
  does, run its statement with `kubectl cnpg psql postgres17 -n cnpg-system -- -d teslamate`
  and add its version to `schema_migrations`, the way Forge seeded
  `20240929084639`.
- `teslamate_grafana` gets `SELECT` on schema `public` only, granted by
  the owner after the restore (step 4). Schema `private` holds
  `private.tokens`, the encrypted Tesla API tokens, and Grafana never
  needs it.

### Grafana

- Datasource `TeslaMate`, uid `TeslaMate` (Forge's name and uid, which
  every upstream dashboard names), from ExternalSecret
  `grafana-datasource-teslamate`. It is a separate Secret, projected into
  the provisioning directory as optional, so a missing 1Password field
  leaves Grafana without that one datasource instead of holding up
  `grafana-datasources`.
- Dashboards: TeslaMate v4.4.0's `grafana/dashboards`, with `internal/`
  and `reports/` flattened into one folder, unchanged, in
  `kubernetes/apps/grafana/grafana/dashboards/teslamate/`. Provider
  `TeslaMate Dashboards`, folder `TeslaMate`, as Forge's module provisioned
  them. Two ConfigMaps (`grafana-dashboards-teslamate-1` and `-2`; one
  would come close to the 1 MiB object limit), projected into
  `/var/lib/grafana-dashboards/teslamate`. They have no Flux substitution
  (`grafana-dashboards` has no postBuild), which their `${base_url:raw}`
  and `${__from:date:seconds}` need.
- On a TeslaMate upgrade, copy the new release's `grafana/dashboards` over
  these files in the same PR as the image bump.

Until the restore, the dashboards load and show no data.

## 1Password

Vault `k8s-secrets`.

| Item | Field | Value | Read by |
| --- | --- | --- | --- |
| `teslamate` (new) | `encryption_key` | **Forge's sops `teslamate/encryption_key`, exactly.** TeslaMate encrypts the Tesla API tokens in `private.tokens` with it. A different value cannot decrypt the copied tokens: TeslaMate starts, shows its sign-in page, and logs nothing until someone signs in to Tesla again. No history is lost, but the gap lasts until then. Check the hash in step 0 | namespace `teslamate` |
| `teslamate` | `db_password` | New random value (role `teslamate`). Forge's is fine too; nothing on Forge connects here | `cnpg-system` (role), `teslamate` |
| `teslamate` | `grafana_password` | New random value (role `teslamate_grafana`) | `cnpg-system` (role), `grafana` (datasource) |
| `emqx` | `teslamate_password` | Exists already, Forge's `teslamate/mqtt_password` (home-automation.md) | namespace `teslamate` |
| `pocket-id-gateway` | `client_id`, `client_secret` | Exists | SecurityPolicy `teslamate` |

Until item `teslamate` exists, Kustomization `teslamate` stays unready and
postgres17 leaves the two roles and the database unapplied. Nothing else
is affected.

## Cutover

One sitting, with Ryan's go, while the car is parked. TeslaMate does not
backfill: from step 1 to step 6 nothing is logged, so a drive in that
window is lost. Plan for an hour. Run the shell blocks from a workstation
with `kubectl`, `op`, PostgreSQL 17 client tools and SSH to Forge.

Save the checks once, for both sides:

```sh
mkdir -p ~/teslamate-cutover && cd ~/teslamate-cutover
cat > counts.sql <<'SQL'
-- Exact row count of every table in public and private.
SELECT n.nspname || '.' || c.relname AS "table",
       (xpath('/row/n/text()',
              query_to_xml(format('SELECT count(*) AS n FROM %I.%I', n.nspname, c.relname),
                           false, true, '')))[1]::text::bigint AS rows
FROM pg_class c
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE c.relkind IN ('r', 'p') AND n.nspname IN ('public', 'private')
ORDER BY 1;
SQL
cat > newest.sql <<'SQL'
-- The newest record of each kind, and the migration level.
SELECT 'positions.date' AS what, max(date)::text FROM positions
UNION ALL SELECT 'positions.id', max(id)::text FROM positions
UNION ALL SELECT 'drives.start_date', max(start_date)::text FROM drives
UNION ALL SELECT 'drives.end_date', max(end_date)::text FROM drives
UNION ALL SELECT 'drives.id', max(id)::text FROM drives
UNION ALL SELECT 'charging_processes.start_date', max(start_date)::text FROM charging_processes
UNION ALL SELECT 'charges.date', max(date)::text FROM charges
UNION ALL SELECT 'states.start_date', max(start_date)::text FROM states
UNION ALL SELECT 'updates.start_date', max(start_date)::text FROM updates
UNION ALL SELECT 'schema_migrations.count', count(*)::text FROM schema_migrations
UNION ALL SELECT 'schema_migrations.max', max(version)::text FROM schema_migrations;
SQL
scp counts.sql newest.sql forge.holthome.net:
```

### 0. Before the window

1. 1Password item `teslamate` exists. Its `encryption_key` is Forge's,
   compared by hash; neither value is printed:

   ```sh
   ssh forge.holthome.net "sudo sed -n 's/^ENCRYPTION_KEY=//p' /run/teslamate/env | tr -d '\n' | sha256sum"
   printf %s "$(op read 'op://k8s-secrets/teslamate/encryption_key')" | sha256sum
   ```

   `/run/teslamate/env` is what the running container was started with, so
   it is the key the tokens are encrypted with now. The two hashes must be
   the same. If they differ, fix the 1Password field and compare again. Do
   not continue on a mismatch.
2. The ExternalSecrets are synced, and the cluster secret has the same key:

   ```sh
   kubectl -n teslamate get externalsecret
   kubectl -n cnpg-system get externalsecret teslamate-db teslamate-grafana-db
   kubectl -n grafana get externalsecret grafana-datasource-teslamate
   kubectl -n teslamate get secret teslamate -o jsonpath='{.data.ENCRYPTION_KEY}' | base64 -d | sha256sum
   ```

3. The database exists, empty, with the extensions, and the image has
   them at the expected versions:

   ```sh
   kubectl -n cnpg-system get database teslamate -o jsonpath='{.status.applied}{"\n"}'   # true
   kubectl cnpg psql postgres17 -n cnpg-system -- -d teslamate -Atc \
     "SELECT extname, extversion, extnamespace::regnamespace FROM pg_extension ORDER BY 1"
   # cube|1.5|public, earthdistance|1.2|public, plpgsql|1.0|pg_catalog
   kubectl cnpg psql postgres17 -n cnpg-system -- -d teslamate -Atc \
     "SELECT count(*) FROM pg_tables WHERE schemaname IN ('public', 'private')"
   # 0
   kubectl -n teslamate get deploy teslamate -o jsonpath='{.spec.replicas}{"\n"}'   # 0
   ```

   If a table exists, a TeslaMate pod started against the empty database
   and migrated it. Drop and recreate the schema before restoring
   (`DROP SCHEMA public CASCADE; DROP SCHEMA IF EXISTS private CASCADE; CREATE SCHEMA public;`
   as `teslamate`, then recreate the two extensions as superuser, or delete
   the Database object and let Flux create it again).
4. On Forge, the source's size, extensions and migration level:

   ```sh
   ssh forge.holthome.net
   pg_dump --version                         # 17.x, needed for --exclude-extension
   sudo -u postgres psql -d teslamate -Atc "SELECT pg_size_pretty(pg_database_size('teslamate'))"
   sudo -u postgres psql -d teslamate -Atc "SELECT extname, extversion FROM pg_extension ORDER BY 1"
   ```

   Expect `cube`, `earthdistance`, `pgcrypto`, `plpgsql`, and
   `pg_stat_statements` (Forge's server-wide statistics, which TeslaMate does
   not use; the dump excludes it like `pgcrypto`). Any other extension needs
   adding to Database `teslamate` first. postgres17's
   volume is 60 GiB (`kubectl cnpg status postgres17 -n cnpg-system`
   shows use); the database must fit with room for its WAL.
5. Lower the TTL of `teslamate.holthome.net` a day ahead.

### 1. Stop Forge's TeslaMate and keep it stopped

```sh
ssh forge.holthome.net
sudo systemctl stop podman-teslamate
sudo mkdir -p /run/systemd/system/podman-teslamate.service.d
printf '[Unit]\nConditionPathExists=/nonexistent\n' | \
  sudo tee /run/systemd/system/podman-teslamate.service.d/99-cutover-block.conf
sudo systemctl daemon-reload
systemctl is-active podman-teslamate                       # inactive
sudo -u postgres psql -Atc "SELECT count(*) FROM pg_stat_activity WHERE datname = 'teslamate' AND usename = 'teslamate'"   # 0
```

`systemctl mask --runtime` does not hold on NixOS (the unit is in
`/etc/systemd/system`); the drop-in does. From here Forge's database does
not change.

### 2. Dump on Forge, and record the source

Still on Forge. `psql` reads the SQL files on stdin, because the
`postgres` user cannot read your home directory:

```sh
mkdir -p ~/teslamate-cutover && cd ~/teslamate-cutover
sudo -u postgres pg_dump -h /run/postgresql -Fc --no-owner --no-acl \
  --exclude-extension=cube --exclude-extension=earthdistance --exclude-extension=pgcrypto \
  --exclude-extension=pg_stat_statements \
  teslamate > teslamate.dump
pg_restore --list teslamate.dump | grep -ci 'EXTENSION'     # 0
pg_restore --list teslamate.dump | grep -c 'TABLE DATA'
sudo -u postgres psql -d teslamate -X -A -F ' ' -t < ~/counts.sql > forge-counts.txt
sudo -u postgres psql -d teslamate -X -A -F ' ' -t < ~/newest.sql > forge-newest.txt
sudo -u postgres pg_dump -h /run/postgresql --schema-only --no-owner --no-acl \
  --exclude-extension=cube --exclude-extension=earthdistance --exclude-extension=pgcrypto \
  --exclude-extension=pg_stat_statements \
  teslamate > forge-schema.sql
sha256sum teslamate.dump | tee teslamate.dump.sha256
cat forge-newest.txt
```

Keep `~/teslamate-cutover` on Forge until the rollback week is over. Copy
it to the workstation and check it arrived whole:

```sh
cd ~/teslamate-cutover
scp 'forge.holthome.net:teslamate-cutover/*' .
sha256sum -c teslamate.dump.sha256
```

### 3. Restore into postgres17

```sh
kubectl -n cnpg-system port-forward svc/postgres17-rw 15432:5432 &
export PGHOST=127.0.0.1 PGPORT=15432 PGSSLMODE=require PGUSER=teslamate PGDATABASE=teslamate
export PGPASSWORD="$(op read 'op://k8s-secrets/teslamate/db_password')"
pg_restore --version                      # 17.x or newer
pg_restore --no-owner --no-acl --single-transaction --exit-on-error -d teslamate teslamate.dump
psql -X -c 'VACUUM ANALYZE'
```

`--single-transaction --exit-on-error`: any error rolls the whole restore
back and the database stays empty, so a failed attempt can simply be
rerun after the fix. `pg_restore` does not collect statistics; the
`ANALYZE` keeps Grafana's queries on `positions` fast.

### 4. Grants for Grafana

As the owner, same session:

```sh
psql -X <<'SQL'
GRANT USAGE ON SCHEMA public TO teslamate_grafana;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO teslamate_grafana;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO teslamate_grafana;
SQL
kubectl cnpg psql postgres17 -n cnpg-system -- -c \
  "ALTER ROLE teslamate_grafana SET default_transaction_read_only = on"
```

Nothing on schema `private`.

### 5. Compare with Forge

Same port-forward and variables:

```sh
psql -X -A -F ' ' -t -f counts.sql > cluster-counts.txt
psql -X -A -F ' ' -t -f newest.sql > cluster-newest.txt
diff forge-counts.txt cluster-counts.txt && echo "row counts match"
diff forge-newest.txt cluster-newest.txt && echo "newest records match"
pg_dump --schema-only --no-owner --no-acl \
  --exclude-extension=cube --exclude-extension=earthdistance \
  --exclude-extension=pg_stat_statements teslamate > cluster-schema.sql
diff forge-schema.sql cluster-schema.sql
```

Both data diffs must be empty: every table in `public` and `private`
(including `positions`, `drives`, `charging_processes`, `charges`,
`states`, `private.tokens`, `settings`, `geofences`, `schema_migrations`)
has the same exact row count, and the newest position, drive, charge,
state and update, and the migration level, are the same. Stop on any
difference; Forge is still intact.

The schema diff should show only the `pg_dump` version header. If Forge's
side lacks the geofence index on `earth_box(ll_to_earth(...))` (Forge's
provisioner drops `cube` with `CASCADE` when its config changes, which
also drops that index), create it here as the owner:
`CREATE INDEX IF NOT EXISTS geofences_earth_box_idx ON geofences (earth_box(ll_to_earth(latitude, longitude), radius));`.

Stop the port-forward.

### 6. Scale up

Merge the PR that sets `replicas: 1` in
`kubernetes/apps/teslamate/teslamate/app/helmrelease.yaml`. Then:

```sh
kubectl -n teslamate rollout status deploy/teslamate --timeout=10m
kubectl -n teslamate logs deploy/teslamate | head -50
```

The log shows the database wait ending, migrations already up to date (no
`== Running` lines: the copied `schema_migrations` is complete), the MQTT
connection, and the car's state. A migration that runs here means the
image is newer than Forge's; stop and read why.

Before DNS moves, open it through a port-forward:

```sh
kubectl -n teslamate port-forward svc/teslamate 4000:4000
```

`http://localhost:4000` must show the car. **If it shows TeslaMate's
sign-in page, the encryption key is wrong:** set `replicas: 0` again, fix
`teslamate/encryption_key`, and start again. Signing in there would work
but replaces the tokens; fix the key instead.

### 7. A new position arrives

Wake the car (open the Tesla app) or wait for its next drive. Then, with
the port-forward from step 3:

```sh
psql -X -Atc "SELECT max(date) FROM positions"
psql -X -Atc "SELECT count(*) FROM positions WHERE date > (SELECT '$(sed -n 's/^positions.date //p' forge-newest.txt)'::timestamp)"
```

The newest position is after Forge's (`forge-newest.txt`) and the count
is above 0. In EMQX's dashboard, client `teslamate` is connected from a pod
address, not through `emqx-forge`; in Home Assistant the TeslaMate MQTT
entities update.

### 8. Name and Grafana

1. Remove Forge's router record for `teslamate.holthome.net`. mikrotik-dns
   publishes the route's A record to `envoy-internal`. Open it in a
   browser: an admin gets TeslaMate after the Pocket ID login; another
   Pocket ID account gets 403. In TeslaMate, Settings, the web app and
   dashboards URLs (`base_url`, `grafana_url`, stored in the database) still
   point to `teslamate.` and `grafana.`, which have not changed.
2. If Grafana started before `grafana-datasource-teslamate` existed, it has
   no TeslaMate datasource yet:
   `kubectl -n grafana rollout restart deploy/grafana`. Then in Grafana,
   Connections, Data sources, TeslaMate: Save & test. Open folder
   TeslaMate, Overview and Drives: they show the history up to today.

### 9. Forge

Merge the nix-config PR "hand TeslaMate to the cluster and keep its data"
and apply it on Forge. It disables the container, the Caddy vhost and the
alert, keeps the dataset protected for the rollback week, and leaves the
`teslamate` database and roles in Forge's PostgreSQL (the provisioner never
drops one) under pgBackRest. Then remove the drop-in:

```sh
sudo rm -r /run/systemd/system/podman-teslamate.service.d && sudo systemctl daemon-reload
```

## Rollback

Before step 8: set `replicas: 0`, remove the drop-in on Forge
(`sudo rm -r /run/systemd/system/podman-teslamate.service.d && sudo systemctl daemon-reload`)
and `sudo systemctl start podman-teslamate`. Forge's database is as it was
at step 1. Positions the cluster logged after step 6 stay only in
postgres17.

After step 8, also put the router record back, and after step 9 revert
the nix-config PR first. If the cluster has logged for days, carry that
back before starting Forge, or those days are lost there: dump postgres17's
`teslamate` with the same `pg_dump` flags, and on Forge restore it into
an emptied database (`DROP SCHEMA public CASCADE; DROP SCHEMA IF EXISTS private CASCADE; CREATE SCHEMA public;`
as `postgres`, rerun `postgresql-provision-databases` so the extensions and
grants come back, then `pg_restore --no-owner --no-acl --single-transaction`
as `teslamate`), and compare with `counts.sql` and `newest.sql` as above.

## After the move

- Keep Forge's `teslamate` database for a week after the cutover, then
  drop it in a follow-up (`retired-to-cluster.nix` style).
- MQTT relay: TeslaMate was the last Forge-hosted client of
  `mqtt-forward-cluster`. Home Assistant, zigbee2mqtt, Z-Wave JS UI,
  Frigate and Scrypted are already disabled on Forge, and no enabled
  Forge service (music-assistant, esphome, go2rtc) points at
  `127.0.0.1:1883`. One client still uses the relay: the cluster
  Scrypted's `mqtt-forward` sidecar dials `10.20.0.30:1883`
  (`kubernetes/apps/scrypted/scrypted/app/helmrelease.yaml`). Point it at
  `emqx.home-automation.svc.cluster.local:1883` first, and check EMQX's
  client list for any LAN device still connecting through Forge (its peer
  address is Forge's or a node's). Then `mqtt-forward-cluster` on Forge
  and LoadBalancer `emqx-forge` (`10.45.10.30`), with its policy rule, can
  go. Not part of this change.

## Upgrades

Renovate bumps the image. In the same PR, copy that release's
`grafana/dashboards` (with `internal/` and `reports/` flattened) into
`kubernetes/apps/grafana/grafana/dashboards/teslamate/` and update the two
ConfigMap lists if a file was added. Read the release's migrations for any
`EXTENSION` statement (see [Database](#database)). The upgrade migrates on
start; CloudNativePG's backups are the way back.
