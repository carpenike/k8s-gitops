# stemma

The family history site ([carpenike/stemma](https://github.com/carpenike/stemma)).
Every fact links to its evidence and grade. The data includes living
people's names, so the whole namespace is treated as owner-tier. The
[spec](https://github.com/carpenike/stemma/blob/main/docs/spec.md) and the
[deploy notes](https://github.com/carpenike/stemma/blob/main/docs/deploy.md),
which list what the app expects from a deployment, are in that repository.

## What runs

Namespace `stemma`, chart `app-template` 5.3.0, image
`ghcr.io/carpenike/stemma`, pinned by tag and digest to stemma main `3063c82` (#10). The image is built by
the stemma repository's `.github/workflows/image.yml` on the
`stemma-k8s-build` runners ([actions-runners.md](../platform/actions-runners.md)).

| Controller | Kind | What it does | Secret |
| --- | --- | --- | --- |
| `stemma` | Deployment, 1 replica | Init container `migrate` (`stemma migrate`), then the api. The owner host (review queue) on 8081 is the only port in the Service | `stemma-migrator` (init only); `stemma-api`: seven DSNs, Pocket ID client secret, cookie secret |
| `worker` | Deployment, 1 replica | Waits for `kubectl exec`. Imports and Pass B run here | `stemma-worker`: seven DSNs; `litellm`: the LiteLLM virtual key as `ANTHROPIC_API_KEY` |
| `web` | Deployment, 1 replica | `STEMMA_SERVE=public`: the public host on 8080. Signed out, the prebuilt pages from `stemma-public-site`; signed in, the live pages at household or family tier | `stemma-web`: four DSNs (public, household, family, auth), Pocket ID client secret, cookie secret |
| `export` | CronJob, hourly at :17 | `stemma export-public`: rebuilds the public site into `stemma-public-site` through the public role. Refuses the whole run, writing nothing, if a page would name a living person or carry a raw note | `stemma-worker` |

`stemma` and `worker` mount Rook's `stemma-originals` Secret for that bucket.
They read `stemma-derived`'s keys as `DERIVED_S3_ACCESS_KEY_ID` and
`DERIVED_S3_SECRET_ACCESS_KEY`.
`web`, `export` and `worker` read `stemma-public-site`'s keys as
`SITE_S3_ACCESS_KEY_ID` and `SITE_S3_SECRET_ACCESS_KEY`. `web` never gets
the originals or derived keys, the owner role or MCP.

| Storage | What |
| --- | --- |
| Database `stemma` on postgres17 | Every fact. Roles in [postgres17.md](../platform/postgres17.md#stemma) |
| ObjectBucketClaim `stemma-originals` (`ceph-bucket`) | Every imported file, keyed by content hash. Flux never prunes it |
| ObjectBucketClaim `stemma-public-site` (`ceph-bucket`) | The prebuilt public site. Rebuilt by every export, so it may be pruned |
| ObjectBucketClaim `stemma-derived` (`ceph-bucket`) | Small pictures for the owner's Artifacts gallery, made from the originals. Rebuildable, so it may be pruned |
| PVC `stemma-intake` (`ceph-filesystem`, RWX, 20Gi) | The intake folder, mounted at `/intake` in the worker only. Nothing permanent |

## Network

- HTTPRoute `stemma` on `envoy-internal`, host `stemma.<cluster zone>`,
  to Service `stemma-app` port 8081. Label `gateway.holthome.net/auth: native`: Stemma has its
  own Pocket ID client, `stemma`, so its login is the only one
  ([gateway-auth.md](../platform/gateway-auth.md)). Only the Pocket ID group
  `stemma-owner` can sign in to this host.
- HTTPRoute `stemma-public` on `envoy-external`, host `family.<cluster zone>`
  (Ryan, 1 Dec 2026), to `stemma-web` port 8080. Cloudflare DNS publishes a
  proxied name and the tunnel carries it. Label `native`: the same Pocket ID
  client signs family members in (`stemma-owner` and `stemma-family`, at the
  family tier); the client has this host's callback too.
- The MCP port (8082) is not routed.
- Default deny (`ciliumnetworkpolicy.yaml`). The api's policy,
  `stemma-api`, is in the HelmRelease (`rawResources`) because its
  `toFQDNs` name uses `${SECRET_DOMAIN}`: it takes 8081 from
  `envoy-internal` only and reaches DNS, postgres17, the Ceph object
  gateway, and Pocket ID on 443. The public workload's policy,
  `stemma-web`, is there too: 8080 from `envoy-external` only, and the
  same egress. The export CronJob (`stemma-export`) takes nothing in and
  reaches DNS, postgres17 and the object gateway. The worker takes nothing in and reaches the same, plus LiteLLM
  on 4000. Only the worker reaches a model API, as the spec requires, and
  only through LiteLLM.

## Model access

Pass B goes through LiteLLM's Anthropic pass-through
(`ANTHROPIC_BASE_URL=http://litellm.litellm.svc.cluster.local:4000/anthropic`),
which forwards the request unchanged, betas and `fallbacks` included. Its key
is a LiteLLM virtual key, alias `stemma`, team `stemma`, made by the key
provisioner (Kustomization `stemma-litellm` in `ks.yaml`;
[litellm.md](litellm.md#virtual-keys-for-cluster-apps)). The key allows
`claude-opus-5-5` only, the model `src/passb/claude.ts` asks for, with a
budget of USD 100 per 30 days. When Stemma changes model, change `MODELS`
there too. Change the budget in `ks.yaml`, not in the LiteLLM UI.

## 1Password

Item `stemma` in vault `k8s-secrets`:

| Field | What |
| --- | --- |
| `migrator_password` … `auth_password` | One random password per database role ([postgres17.md](../platform/postgres17.md#stemma)) |
| `oidc_client_secret` | Secret of Pocket ID client `stemma`. Written by `scripts/pocketid-stemma-setup.sh mint-secret` in network-config |
| `cookie_secret` | A random string of at least 32 characters. Signs the sign-in cookie and the five-minute image URLs |

Pocket ID (`id.<cluster zone>`) has client `stemma` (confidential, PKCE,
callback `https://stemma.<cluster zone>/auth/callback`) restricted to groups
`stemma-owner` (owner) and `stemma-family` (family, used once the public host
exists). network-config's `scripts/pocketid-stemma-setup.sh` creates them.
The api reaches Pocket ID on 443 (`toFQDNs`); nothing else leaves the
cluster from it. The old `owner_token_sha256` and `owner_token` fields are
no longer read and can be deleted.

The image is private; `ghcr-pull` reads the existing `ghcr-pull` item.

## First run

From a workstation with cluster access:

```sh
# Copy the GEDCOM and the file bundles into the intake folder.
pod=$(kubectl -n stemma get pod -l app.kubernetes.io/controller=worker -o name | head -1)
kubectl -n stemma cp ./tree.ged "${pod#pod/}:/intake/tree.ged"
kubectl -n stemma cp ./bundles "${pod#pod/}:/intake/bundles"

kubectl -n stemma exec deploy/stemma-worker -- stemma import-gedcom /intake/tree.ged
kubectl -n stemma exec deploy/stemma-worker -- stemma import-files /intake/bundles
kubectl -n stemma exec deploy/stemma-worker -- stemma make-thumbs
kubectl -n stemma exec deploy/stemma-worker -- stemma pass-b I231
```

`make-thumbs` makes the gallery's pictures ahead of time. Run it after each
file import; without it the first visit makes them, more slowly.

Each command prints counts only, never names. Then sign in at the owner
host with Pocket ID and review the proposals.

The direct line and quest routes read from a home person. Set it once, as
the `stemma_owner` role, with the person's GEDCOM id:

```sql
insert into site_setting (key, value) values ('home_person', '<GEDCOM id>');
```

Migration `0004_quests` (stemma #7) runs in the `migrate` init container.

## Not done yet

- The spec's owner host is tailnet only. Here it is on `envoy-internal`,
  which the LAN reaches too.
- The bucket is not versioned or object-locked. Stemma never overwrites a
  key, but the bucket does not enforce it.
- No nightly database dump to a `backups` bucket yet; postgres17's own
  backups cover the database.
- The intake sync from OneDrive is not built. The intake folder is filled by
  hand.
