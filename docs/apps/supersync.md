# SuperSync

Sync server for [Super Productivity](https://github.com/super-productivity/super-productivity),
a to-do and time-tracking app. The apps work on their own and keep their
data on the device; SuperSync keeps several devices in step. Code:
`packages/super-sync-server` in that repository. Upstream calls it beta,
with limited support for self-hosting.

Manifests: `kubernetes/apps/supersync/`, and the role and database in
`kubernetes/apps/cnpg-system/postgres17/app/`.

| | |
| --- | --- |
| URL | `https://supersync.${SECRET_DOMAIN}`, `envoy-internal` only (LAN and tailnet) |
| Image | `ghcr.io/super-productivity/supersync`, a release tag by digest. `latest` follows the development branch; do not use it |
| Database | `supersync` on postgres17, owner `supersync`. Migrations run in init container `migrate` before each start |
| Storage | None. Everything is in postgres17, with its snapshots and R2 backups ([postgres17.md](../platform/postgres17.md)) |
| 1Password | Item `supersync` in `k8s-secrets`: `db_password`, `jwt_secret` |
| Network | In: 1900 from `envoy-internal`. Out: DNS and postgres17, nothing else |
| Alert | `SuperSyncDown` (kube-state-metrics; there is no `/metrics`) |

The web app is not deployed. It keeps its data in each browser, and the
desktop and phone apps sync without it. Upstream's `-bundle` image tags
serve it at `/app/` if it is wanted later.

## Sign-in, and why not Pocket ID

SuperSync signs people in with its own passkeys. Pocket ID can't replace
that:

- It has no OIDC client and no trusted-header sign-in (checked in the
  v21.0.0 source). The OAuth code it contains makes SuperSync a provider
  for AI assistants, not a client of one.
- A Pocket ID login at the gateway would break the apps. They call
  `/api/sync` with a bearer token and cannot follow a login redirect.
  Exempting `/api` would leave only the sign-in page behind Pocket ID, and
  that page already asks for a passkey, so it would be two logins for one
  app ([gateway-auth.md](../platform/gateway-auth.md), "One login per
  route").

The route is labelled `gateway.holthome.net/auth: app`, like OpenProject's.

No SMTP is configured, which makes this a private install: nobody can
register. The owner uses a setup code from the log and invites anyone else.
Do not set `SMTP_HOST` without `ALLOWED_EMAILS`; that opens registration.

## Before the merge

1. **Hostname.** Passkeys are bound to it. Changing it later invalidates
   every passkey.
2. **1Password.** Create item `supersync` in vault `k8s-secrets` with two
   strong random values, `db_password` and `jwt_secret` (32 characters or
   more). Without the item, this app waits and nothing else is affected.

## First run

1. Read the setup code. It works once, for 60 minutes; restart the pod for
   a new one.

   ```sh
   kubectl -n supersync logs deploy/supersync | grep -A 8 'OWNER SETUP'
   ```

2. Open the URL from the LAN, enter the code and a name, and save the
   passkey. This is the owner account.
3. In each app, choose SuperSync in the sync settings, enter the server URL,
   and approve the device in the browser page that opens.
4. Set the encryption password in the first app and save it in 1Password.
   The server never sees it. A lost password cannot be recovered from the
   server.

## Operating it

- **Away from home.** The phone syncs over Tailscale
  ([tailscale.md](../platform/tailscale.md)). Without it the app works
  offline and catches up later.
- **Someone else.** The owner creates an invite link under Account Settings.
  It makes one account and expires after 7 days.
- **Lost passkey.** This prints a one-time recovery link:

  ```sh
  kubectl -n supersync exec deploy/supersync -- node dist/scripts/passkey-recovery-link.js <name>
  ```

- **Lost device.** Use "Sign out other devices" in the app. Changing
  `jwt_secret` signs out every device of every account.
- **Upgrades.** Renovate bumps the tag. Migrations only go forward, so a
  rollback needs a database restore.
- **Tokens in URLs.** Released apps open the live-update socket with the
  sync token in the query string. The gateways log no query strings
  ([gateway-auth.md](../platform/gateway-auth.md), "Access log").
- **Rate limits.** The server counts per client address. Traffic through
  the LoadBalancer can arrive with a node's address, so several devices may
  share one allowance (500 requests in 15 minutes).
