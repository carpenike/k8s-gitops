# Fleet

[Fleet](https://github.com/fleetdm/fleet) manages osquery across the
household's computers: inventory, live queries, policies, software and
vulnerability reports. It runs at `https://fleet.holthome.net`
(`fleet.${SECRET_DOMAIN}`). Manifests: `kubernetes/apps/fleet/`.

It follows Fleet's guide "Deploy Fleet on Kubernetes"
(`articles/deploy-fleet-on-kubernetes.md` upstream), Option B: MySQL and
Redis installed separately. The pieces are in app-template, like every
other app here, rather than Fleet's own chart. The guide calls that
chart's MySQL and Valkey sub-charts dev/test only, and runs the
migration as a Helm hook Job. The review was of tag `fleet-v4.96.0`.

## What runs here

| Pod | What | State |
| --- | --- | --- |
| `fleet` | `fleet serve` on 8080, plain HTTP behind Envoy. Init container `migrate` runs `fleet prepare db --no-prompt` before every start, which applies pending migrations and is a no-op otherwise | `/tmp` emptyDir (4Gi) for vulnerability feeds |
| `fleet-mysql` | MySQL 8.4 LTS, user and database `fleet`, binary log off | PVC `fleet-mysql` (10Gi, `ceph-block`), backed up |
| `fleet-redis` | Redis, no persistence | none |

Why MySQL and not `postgres17`: Fleet supports only MySQL (8.0.44 or
newer; tested on 8.4 and 9.5). Postgres and MariaDB are not supported.

Namespace `fleet` is Pod Security `restricted`. Fleet runs as 3333 with a
read-only root filesystem, as upstream's chart does. MySQL and Redis run as
999, the images' own users. Started as that user, the MySQL entrypoint
skips its chown.

Vulnerability processing runs inside the `fleet` process. Upstream says
it needs about 4Gi, so that is the memory limit.

osquery status and result logs go to stdout (`FLEET_OSQUERY_*_LOG_PLUGIN=stdout`),
not to files on a volume.

## Routes and sign-in

`fleet.holthome.net` has two HTTPRoutes:

| Route | Gateway | Paths | Label |
| --- | --- | --- | --- |
| `fleet` | `envoy-internal` | everything: console, REST API, agents on the LAN or Tailscale | `app` |
| `fleet-agent` | `envoy-external` (Cloudflare tunnel) | `/api/osquery/*`, `/api/v1/osquery/*`, `/api/fleet/orbit/*`, `/api/fleet/device/ping`, `/api/{v1,latest}/fleet/device/<token>/{desktop,ping}`; Apple MDM: `/mdm/apple/scep`, `/mdm/apple/mdm`, `/api/{v1,latest}/fleet/ota_enrollment`, `/api/{v1,latest}/fleet/enrollment_profiles/ota` | `public` |

Agent paths are public so laptops away from home still check in (Ryan,
12 Dec 2026). The Apple MDM paths are public for the same reason: an
enrolled iPhone calls `/mdm/apple/mdm` after every APNs push, wherever it
is. Devices at home can also arrive through the tunnel: the name's AAAA
records are Cloudflare's proxy addresses, so an IPv6 client goes out and
back in through `envoy-external`. That is how the first iPhone enrollment
got a 404 before these paths were added. The console stays on the LAN. The public paths are the ones
upstream lists for travelling hosts and Fleet Desktop, in "Which API
endpoints to expose to the public internet?". The **My device** page
(`/device/*`, `/api/*/fleet/device/*`) is not public, so it opens only on
the LAN. Each public path checks the host itself: enroll needs the enroll
secret, and the rest need the node key or device token from enrollment.

Pocket ID cannot front the console. Fleet's SSO is SAML only, and Pocket
ID is OIDC only. A gateway login in front of Fleet's own would be two
logins ([gateway-auth.md](../platform/gateway-auth.md)), and would also
block fleetd. So route `fleet` is labelled `app`: internal only, with
Fleet's own login, the one Ryan chose (12 Dec 2026). Fleet's email 2FA is
Premium only (`server/service/users.go` returns `ErrMissingLicense`), so on
the free tier the console's protection is that it is LAN-only, plus a
strong password.

If Cloudflare challenges or blocks the agents, add the `fleet-agent` paths to the
zone's skip rule for machine clients. That rule is kept in network-config.

## Email

Fleet sends invites and password resets through Stalwart
([mail.md](mail.md)), with its own account, the same way as a Hermes bot's
mailbox: account `fleet@holthome.net` (role User, no groups) with one app
password, kept in 1Password item `fleet` as `smtp_password`. Fleet stores
the SMTP settings in its database, not in this repo, so they are entered in
the console under Settings > Organization settings > SMTP options:

| Setting | Value |
| --- | --- |
| Sender address | `fleet@holthome.net`. Stalwart refuses any other `MAIL FROM` for this account |
| SMTP server | `mx.holthome.net`, port `465` |
| Use SSL/TLS | On. Fleet dials TLS from the start (`server/mail/mail.go`) |
| Use STARTTLS | Off |
| Verify SSL certificates | On |
| Authentication type | Username and password |
| SMTP username | `fleet@holthome.net` |
| SMTP password | The app password |
| Auth method | Plain |

The Fleet pod reaches Stalwart on 465 only: Fleet's egress policy names the
Stalwart pods, and Stalwart's policy admits the Fleet pod.

## Before merging

In 1Password vault `k8s-secrets`, create item `fleet` with three random
fields:

| Field | Use |
| --- | --- |
| `mysql_root_password` | MySQL root |
| `mysql_password` | MySQL user `fleet`. Fleet and MySQL's first start read it |
| `server_private_key` | `FLEET_SERVER_PRIVATE_KEY`, at least 32 bytes (`openssl rand -base64 32`). Fleet encrypts stored secrets with it, so do not change it later |

MySQL reads `MYSQL_*` only when its data directory is empty. A later
password change also needs `ALTER USER` in MySQL.

The VolSync backups reuse `volsync-r2-template` and
`volsync-nas1-template`. They need no new item.

## First start

Fleet's setup page makes the first visitor the admin. Open
`https://fleet.holthome.net` from the LAN right after the first deploy and
finish setup. Then:

1. Settings > Organization settings > Advanced: turn off usage statistics.
2. Settings: set up SMTP ([Email](#email)) for invites and password resets.
3. Hosts > Add hosts: build fleetd packages with
   `--fleet-url=https://fleet.holthome.net` and the enroll secret.

## Backups

ReplicationSources `fleet-mysql-nas1` (every 6 hours) and `fleet-mysql`
(R2, weekly) snapshot the MySQL volume ([backups.md](../platform/backups.md)).
A Ceph snapshot is crash-consistent, and InnoDB recovers from its redo log
on start.

## Upgrades

Renovate bumps the image tag. The `migrate` init container applies the new
version's migrations before the server starts. Read Fleet's release notes
before a major version: Fleet 5 removes some API paths and changes which
paths a proxy must allow (upstream `articles/upgrade-to-fleet-5.md`).
