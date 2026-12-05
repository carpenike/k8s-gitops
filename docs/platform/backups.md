# Backups: nas-1 first, R2 offsite

Every backup that leaves the chassis lands on nas-1 first. Cloudflare R2
keeps a slower copy for losing the house. Decided 30 Nov 2026, after an
unexpected R2 bill traced to the hourly Stalwart blob copy.

nas-1 runs Garage, an S3-compatible store, on its `backup` pool. It is a
NixOS service in the nix-config repository (`hosts/nas-1/services/garage.nix`),
not a manifest here. Caddy on nas-1 terminates TLS on the host's own name and
proxies to Garage. Path-style addressing, region `us-east-1`. Pods reach it at
`10.20.0.11:443`; each backup's CiliumNetworkPolicy allows that address.

| What | nas-1 (primary) | R2 (offsite) |
| --- | --- | --- |
| VolSync, hourly apps (Home Assistant, Zigbee2MQTT, Z-Wave JS UI) | ReplicationSource `<app>-nas1`, hourly; 24 hourly, 7 daily, 4 weekly | `<app>`, daily 04:xx UTC; 7 daily, 4 weekly |
| VolSync, every other app | `<name>-nas1`, its old schedule and retention | `<name>`, weekly on Sunday; 4 weekly (OpenProject also 3 monthly) |
| Stalwart blobs | CronJob `stalwart-blobs-nas1`, hourly at :40 | `stalwart-blobs-r2`, daily 04:40 UTC |
| postgres17 | Not moved yet: WAL and base backups still go to R2 ([postgres17.md](postgres17.md)) | |

## 1Password items

Each nas-1 copy reads its own item, with the same fields as its R2 twin:

| Item | Fields | Garage key | Bucket |
| --- | --- | --- | --- |
| `volsync-nas1-template` | `REPOSITORY_TEMPLATE` (`s3:https://<nas-1 host>/volsync`), `RESTIC_PASSWORD`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` | `k8s-volsync` | `volsync` |
| `stalwart-nas1` | `access_key_id`, `secret_access_key`, `endpoint_url` (`https://<nas-1 host>`), `bucket` (`stalwart`) | `k8s-stalwart` | `stalwart` |

Read a key's secret on nas-1 with
`sudo -u garage garage -c /etc/garage.toml key info <key> --show-secret`.
The host name stays out of this public repository.

## Restore

VolSync restores work the same against either copy: point a
ReplicationDestination at `<name>-volsync-nas1` (nas-1) or `<name>-volsync`
(R2). Prefer nas-1; it is closer and has the more recent snapshots.

## Checks after a change

```sh
kubectl get replicationsources -A
kubectl -n <ns> get replicationsource <name>-nas1 -o jsonpath='{.status.lastSyncTime} {.status.latestMoverStatus.result}{"\n"}'
kubectl -n mail get jobs --sort-by=.metadata.creationTimestamp | tail -3
```
