# TREK

[TREK](https://github.com/liketrek/TREK) is a self-hosted trip planner:
itineraries, maps, budgets, packing lists, bookings and shared trips.
It runs at `https://travel.holthome.net` (`travel.${SECRET_DOMAIN}`).
The name is on both gateways: public through the Cloudflare tunnel since
6 Dec 2026, and internal for the LAN. Manifests: `kubernetes/apps/trek/`.

It is third-party (AGPL-3.0, image `docker.io/mauriceboe/trek`), so
this page records what was checked in the upstream source before it was
deployed. The review was of tag `v5.2.2`, commit `a4446f16`.

## What runs here

- One replica, `Recreate`. Node on port 3000. SQLite at
  `/app/data/travel.db`.
- PVC `trek-data` (5Gi, `ceph-block`) at `/app/data`. It holds the
  database, the generated `.encryption_key` and `.jwt_secret`, in-app
  backups, and logs.
- PVC `trek-uploads` (10Gi, `ceph-block`) at `/app/uploads`. It holds
  files attached to trips.
- Namespace `trek` is Pod Security `restricted`. The pod runs as UID 1000
  (the image's `node` user) with no capabilities and a read-only root
  filesystem, with `/tmp` as an emptyDir. Upstream's own compose file
  runs the image the same way. Started as non-root, the entrypoint skips
  its chown and privilege drop (`server/scripts/entrypoint.sh`).
- There are two volumes rather than one with `subPath`s because kubelet
  creates subPath directories as root, and this pod cannot chown them.

## Sign-in

TREK has its own Pocket ID client, so HTTPRoute `trek` is labelled
`gateway.holthome.net/auth: native` ([gateway-auth.md](../platform/gateway-auth.md)).
The sign-in settings are:

- `OIDC_ONLY=true`: password login and password registration are off,
  and the admin panel cannot turn them back on.
- With `OIDC_ONLY` set, TREK seeds no `admin` account. **The first Pocket
  ID login becomes the TREK admin.** Ryan signs in first, right after
  the first deploy.
- After that, `OIDC_ADMIN_CLAIM=groups` and `OIDC_ADMIN_VALUE=admins`
  give admin to members of the Pocket ID group `admins`.
- TREK's own registration setting stays on, so a household member
  gets an account on their first login. Who may log in at all is set by
  the Pocket ID client's group restriction (below), not by TREK.

## Before merging

1. In Pocket ID (`https://id.holthome.net`), create a client:
   - Name `trek`, client id `trek`, confidential (public client off), PKCE on.
   - Callback URL `https://travel.holthome.net/api/auth/oidc/callback`.
   - Logout callback `https://travel.holthome.net/**`.
   - Allowed groups: `family`, the household group that replog uses.
     Done 2 Dec 2026 on Pocket ID 2.18, which returns the client secret
     once, in the create response.
2. In 1Password vault `k8s-secrets`, create item `trek` with field
   `oidc_client_secret`.

ExternalSecret `trek` reads the item once and again only when the
ExternalSecret changes (`refreshPolicy: OnChange`). There is
deliberately no `ENCRYPTION_KEY`: TREK generates one into
`/app/data/.encryption_key`, on the same backed-up volume as the
database it encrypts. If an environment key were set and ever differed
from that file, the server would refuse to start (`server/src/config.ts`).

The VolSync backups reuse `volsync-r2-template` and
`volsync-nas1-template`. They need no new item.

## Calls home and egress

Upstream defaults, and what is set here:

| Default | Setting | Why |
| --- | --- | --- |
| `TREK_SERVICES=auto` registers an installation key with `places`, `photon` and `valhalla.liketrek.com` 1 to 10 minutes after start, then daily (`server/src/nest/service-identity/`) | `off` | Nothing goes to liketrek.com. Address search falls back to Nominatim, and routing falls back to OSRM |
| `TREK_PLACES_ENABLED=true` sends place search to `places.liketrek.com` | `false` | Same reason |
| `TREK_PLACES_CONTRIBUTE` admin opt-in to send place edits upstream | `off` | Same reason |
| Plugins on, from a registry on `raw.githubusercontent.com` | `TREK_PLUGINS_ENABLED=false` | No code beyond the pinned image runs in the pod |

No analytics or telemetry SDK was found. The admin page checks GitHub
releases from the server. Renovate does the updating.

The pod's CiliumNetworkPolicy, inside the HelmRelease's `rawResources`,
allows these and nothing else:

- In: port 3000, from `envoy-external` and `envoy-internal`.
- Out: DNS, `id.holthome.net`, and the public internet on 80 and 443.
  Private, CGNAT and link-local ranges are excluded.

The first deploy allowed a named list of public APIs instead. That
broke features that fetch whatever host the user picks, so on 2 Dec
2026 the policy was widened. The broken features were:

- Unsplash cover search (`unsplash.com`, `api.unsplash.com`,
  `images.unsplash.com`).
- Link previews in trip chat.
- Enrichment of a place from its own website.

The cost of the wider policy is that liketrek.com is now blocked by
configuration (the table above), not by the network. Cilium cannot
deny a DNS name inside an allowed CIDR.

Unsplash works without a key: TREK falls back to Unsplash's web
endpoint. That endpoint refuses some datacenter addresses, but not a
home connection. A key from unsplash.com/developers (free, 50
requests an hour) uses the official API. Paste it in TREK's admin
panel (stored encrypted in the database), or set `UNSPLASH_ACCESS_KEY`
from item `trek`.

Features that need a key and have none configured: Google Places,
Mapbox, the AI parsers (OpenAI/Anthropic/Groq/OpenRouter), and ntfy.
Map tiles load in the browser, so they don't depend on the pod's
egress.

TREK's own SSRF guard (`server/src/utils/ssrfGuard.ts`) blocks loopback,
link-local, metadata and RFC-1918 addresses. `ALLOW_INTERNAL_NETWORK`
stays unset.

### Overpass

Place details for an OpenStreetMap place come from two sources. TREK
5.2.2 asks Nominatim's `/lookup` and a hard-coded `overpass-api.de` at
the same time, and waits for both. The Overpass call has a 10s abort,
and the browser gives up on the details request after 8s.

On 5 Dec 2026, overpass-api.de was overloaded: it returned 502s or
hung for 10s. Every place added to the map showed no details, while
the server finished the lookup about two seconds after the browser had
stopped waiting.

The fix is in the pod spec:

- `hostAliases` points `overpass-api.de` at `127.0.0.1`. A connection to
  it is refused at once, so the details come from Nominatim alone.
  Nominatim's extratags carry the website, phone, opening hours and
  wikidata.
- `OVERPASS_URL` lists upstream's other three mirrors for nearby search
  and the POI layer.

Remove both when upstream stops waiting on Overpass for details, or
when overpass-api.de is reliable again.

## Public exposure and MCP

Ryan asked on 6 Dec 2026 for TREK to be public, so his AI tools can use
TREK's MCP server. HTTPRoute `trek` is on `envoy-external` and
`envoy-internal`, labelled `native`, the same shape as replog and
homelab-mcp.

The gateway's own Pocket ID login can't stay on the public path. AI
clients call `/mcp`, `/oauth/*` and `/.well-known/*` with bearer tokens
that TREK issues, and they can't complete a browser login at Envoy.
TREK's own login is the gate instead:

- Sign-in is Pocket ID only (`OIDC_ONLY`). The `trek` client is limited
  to the `family` group, so a Pocket ID account outside it can't get in.
- An AI client gets a token only through TREK's OAuth 2.1 consent screen.
  That screen needs a signed-in TREK user, who picks the scopes. Revoke
  tokens and sessions under Admin, MCP Access.
- Clients that need no browser are machine clients (`client_credentials`,
  scoped). TREK still offers static API tokens (`trek_...`); avoid
  them. They have full access and never expire, and upstream has
  deprecated them.

These parts answer without a session, as the OAuth and MCP specs
require:

- `/.well-known/*` discovery.
- `/oauth/register` (dynamic client registration). A registered client
  still needs a family member's consent before it gets any token.
- `/mcp`, which returns 401 without a token, or 403 while the addon is
  off.
- The login page, `/api/health`, and any share or calendar-feed link a
  user creates. Those links carry their own random token. Turn them off
  per trip if a link should not be public.

Rate limits and audit entries are keyed on the client address. With
`TRUST_PROXY=1`, a request through the tunnel shows the cloudflared pod
address rather than the visitor's. Raising it to 2 would let a LAN
client forge `X-Forwarded-For`. It stays at 1.

Cloudflare refuses request bodies over 100 MB. A backup restore larger
than that has to be done from the LAN name. File uploads (50 MB) are
under the limit.

### Turning MCP on

1. In TREK, open Admin, then Addons, and enable `mcp`. `APP_URL` is already the
   public `https://travel.holthome.net`, so OAuth discovery advertises
   the right issuer.
2. In Claude, add a custom connector with URL
   `https://travel.holthome.net/mcp`. It finds the OAuth metadata, and
   you approve the scopes on TREK's consent screen.

## Other exposure

- Booking import runs KDE `kitinerary-extractor` on uploaded EML, PDF and
  pkpass files. That parser is the largest attack surface, and only
  signed-in users can reach it.
- The WebSocket at `/ws` (live collaboration) passes through the
  HTTPRoute with no extra setting.

## Backups

| ReplicationSource | Volume | Schedule (UTC) | Keeps |
| --- | --- | --- | --- |
| `trek-nas1` | `trek-data` | `:50` every 6 hours | 7 daily, 4 weekly |
| `trek-uploads-nas1` | `trek-uploads` | `:52` every 6 hours | 7 daily, 4 weekly |
| `trek` | `trek-data` | Sunday 04:55 | 4 weekly (R2) |
| `trek-uploads` | `trek-uploads` | Sunday 04:57 | 4 weekly (R2) |

Each source takes a Ceph RBD snapshot, and restic reads the snapshot
rather than the live files. The encryption key and the database are on
one volume, so they are always restored together. The general
procedure is in [backups.md](../platform/backups.md).

## Admin recovery

If the admin is locked out, run `node /app/server/reset-admin.js`
inside the pod. It ships in the image.

## Updates

Renovate tracks `docker.io/mauriceboe/trek`. The tags are plain semver
(`5.2.2`), and the image is pinned by digest. Before a major bump, read
the release notes for database migrations. A restore from `trek-nas1`
is the rollback path.
