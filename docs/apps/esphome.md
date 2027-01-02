# ESPHome

The ESPHome dashboard and firmware builder: device YAML, compiles, OTA
updates and log streams for the ESP8266/ESP32 devices around the house. It
ran on Forge as a Podman container with host networking
(`hosts/forge/services/esphome.nix` and `modules/nixos/services/esphome`
in carpenike/nix-config). This is the move onto the cluster. ADR 0020.

Manifests: `kubernetes/apps/home-automation/esphome/`. The VLAN 30 setup
follows Home Assistant ([home-automation.md](home-automation.md)); the
login follows [grocy.md](grocy.md).

Home Assistant talks to every device directly over the native API (port
6053, encryption keys in its own config entries). It does not use the
dashboard. While the dashboard is down, the house keeps working; only YAML
edits, builds and OTA updates stop.

## What Forge runs today

| | |
| --- | --- |
| Image | `ghcr.io/home-operations/esphome:2026.10.2` (Device Builder dashboard), host networking |
| Hostname | `esphome.holthome.net`, internal only (Caddy vhost, no tunnel) |
| Login | caddy-security policy `lan-only`: Pocket ID login, and the `groups` claim must hold `automation`. The dashboard has no login of its own |
| Port | 6052 on Forge's host network, closed in Forge's firewall; Caddy and the collector use loopback |
| Devices | Wi-Fi clients on VLAN 30 (`10.30.0.0/16`). Forge reaches them from its own VLAN 30 leg `10.30.0.30` (`hosts/forge/core/networking.nix`): mDNS for discovery and online status, ICMP ping, OTA uploads, API log streams |
| Data | `/var/lib/esphome` on ZFS `tank/services/esphome`, owned `969:963` (`esphome`), mode 0770: the device YAMLs and anything they include, plus `secrets.yaml` |
| `secrets.yaml` | Not in the dataset's source of truth: sops key `esphome/secrets.yaml` in `hosts/forge/secrets.sops.yaml`, copied in by `esphome-sync-secrets.service` before each start |
| Cache | `/var/cache/esphome` mounted at `/cache`: PlatformIO, build trees and the dashboard's data dir (`ESPHOME_DATA_DIR=/cache/data` in that image). Never backed up |
| Resources | 6G memory limit, 512M reservation, 4 CPUs |
| Backups | Sanoid/syncoid to nas-1, Restic `service-esphome` daily, preseed restore |
| Monitoring | `esphome-service-down`; the `esphome-fleet-metrics` collector (every minute, reads `http://127.0.0.1:6052/devices`, then probes each node's API port by DNS name) with `ESPHomeFleetCollectorError` and `ESPHomeFleetCollectorStale`; Gatus TCP checks on the two garage freezer nodes |
| Editing | Ryan's account is in group `esphome` to edit the YAMLs over VS Code Remote SSH |

The device YAMLs are not in any git repository. They are runtime state on
the dataset. The only declarative parts are the container settings, the
Caddy vhost and `secrets.yaml` from sops.

Who calls it: people through Caddy, and the fleet collector on Forge.
What it calls: the devices on VLAN 30, PlatformIO's registry, the ESP-IDF
and Arduino toolchain downloads, PyPI and GitHub (for `external_components`
and remote `packages`).

## What runs here

One replica, `Recreate`, shipped at `replicas: 0`. Image
`ghcr.io/esphome/esphome` 2026.10.2 (the official image at Forge's
release), pinned by digest. Its entrypoint starts the Device Builder
dashboard with `--host eth0`.

| Volume | Size | Mounted at | Backed up |
| --- | --- | --- | --- |
| `esphome-config` | 5Gi `ceph-block` | `/config` | VolSync, nas-1 daily and R2 weekly |
| `esphome-cache` | 20Gi `ceph-block` | `/cache` (PlatformIO, toolchains, ccache, `ESPHOME_BUILD_PATH=/cache/build`) | No; a lost cache costs one slow first build per platform |
| Secret `esphome-secrets` | | `/config/secrets.yaml`, read-only | 1Password is the source |

The pod runs as Forge's ids, `969:963`, so the copied files keep their
owner. `HOME` is `/cache/home` (the uid has no passwd entry) and the root
filesystem is read-only. The dashboard's own state (`.esphome/` under
`/config`) starts empty: Forge kept it on the cache, which is not copied.
Each device's "last compiled" information comes back with its next build.

Resources: requests 100m CPU and 512Mi, limits 4 CPU and 6Gi, as on
Forge. A build is the only thing that uses the limit.

## Network

- `net1` on `kube-system/vlan30` at `10.30.0.34/16`
  ([multus.md](../platform/multus.md)). The init container `vlan30-route`
  puts `10.30.0.0/16` back on `net1` after `sbr`, so OTA uploads and log
  streams leave from `10.30.0.34`, not from a sled on VLAN 20. mDNS
  discovery and online status work there as they did on Forge's leg.
  `10.30.0.33` is Music Assistant's and `10.30.0.35` go2rtc's.
- The pod sets `net.ipv4.ping_group_range` to its gid, so the dashboard's
  ICMP fallback works without `NET_RAW`.
- The dashboard listens on `eth0` only. Cilium does not filter `net1`, and
  an unauthenticated dashboard on `10.30.0.34:6052` would be open to every
  wireless client. `curl http://10.30.0.34:6052/` from VLAN 30 must be
  refused.
- `esphome.${SECRET_DOMAIN}` on `envoy-internal`. SecurityPolicy `esphome`
  keeps the Pocket ID login and requires `groups` to hold `automation`, as
  Forge did. Websocket timeouts are off for long compiles.
- LoadBalancer `esphome-forge` at `10.45.10.34:6052` admits only Forge
  (`10.20.0.30`), for the fleet collector. nix-config points the collector
  there when the service is off on Forge.
- homelab-mcp's `esphome-guard` pod may connect to 6052, for the `esphome_*`
  tools ([homelab-mcp.md](homelab-mcp.md#esphome)). It can't install firmware
  or change a file.
- Egress is DNS and `world` (internet downloads, routed devices).

## 1Password

Vault `k8s-secrets`.

| Item | Fields | Used by |
| --- | --- | --- |
| `esphome` | `secrets_yaml` | The whole `secrets.yaml`, exactly Forge's sops value `esphome/secrets.yaml`, never printed. New item |
| `esphome-gitops` | `deploy_key` | The git-sync sidecar. An ed25519 key whose public half is a deploy key on `carpenike/esphome-config` with write access on |
| `pocket-id-gateway` | `client_id`, `client_secret` | Existing; copied into `esphome-oidc` for the route policy |
| `volsync-r2-template`, `volsync-nas1-template` | Existing fields | Backups, path `<REPOSITORY_TEMPLATE>/esphome` |

To fill `secrets_yaml` from a workstation that can decrypt Forge's sops
file, paste the output of
`sops -d --extract '["esphome"]["secrets.yaml"]' hosts/forge/secrets.sops.yaml`
into the field in the 1Password app, without echoing it into a terminal
log. A new `!secret` key later goes into this field, and the pod restarts
on the change (reloader).

## Editing device YAML

The dashboard's editor writes to `esphome-config`, which is backed up.
`secrets.yaml` is read-only there; change it in 1Password. For bulk edits,
`kubectl -n home-automation cp` or `exec` into the pod. VS Code over SSH
to Forge goes away. Changes can also come from GitHub, below.

## Sync with GitHub

`/config` is a git repository, and the dashboard commits every YAML edit to
it. The `git-sync` sidecar (`esphome/app/git-sync/sync.py`) keeps its `main`
level with `carpenike/esphome-config` (private) every minute:

- A dashboard commit is pushed.
- A pull request merged on GitHub is merged into `/config`. The dashboard
  then shows the new YAML. **Nothing is flashed**: press Install.
- Changes to different lines on both sides are merged.
- The same lines changed on both sides: nothing is touched on either side,
  and `ESPHomeGitSyncConflict` fires. An edit the dashboard has not
  committed yet is never overwritten.

This is not the read-only git-sync that hass-config uses, because the
dashboard writes to the files.

The repository must stay private. Every device YAML holds its API encryption
key, because the dashboard writes a new device's key into its file.
`secrets.yaml` is ignored and never pushed. A device YAML can hold C++ and
remote components that run at build time and on the device, so review a pull
request there like code. Its `main` takes changes by pull request only,
except from the sidecar's deploy key.

To resolve a conflict, read the file names in
`kubectl -n home-automation logs deploy/esphome -c git-sync`, then edit the
file in the dashboard so that the lines match GitHub's. The next run merges.
Make any further change after that.

The dashboard commits only the YAML it knows. `ESPHomeConfigUncommitted`
fires when something else in `/config` stays uncommitted for 6 hours.

## Before the cutover

- [ ] 1Password item `esphome`, field `secrets_yaml`, exists;
      `kubectl -n home-automation get externalsecret esphome-secrets` is
      `SecretSynced`, and `esphome-oidc`, `esphome-volsync`,
      `esphome-volsync-nas1` are too
- [ ] PVCs `esphome-config` and `esphome-cache` are `Bound` (they exist at
      `replicas: 0`)
- [ ] `10.30.0.34` answers nothing on VLAN 30 (`ping`, `arping` from a
      VLAN 30 host) and `10.45.10.34` is free in the pool
- [ ] Ryan's Pocket ID account is in group `automation`
- [ ] Home Assistant does not use the dashboard: there is no
      `esphome.dashboard` file in the HA pod's `/config/.storage`. If there
      is, its host must change to the cluster Service and the esphome
      policy must admit the Home Assistant pod on 6052
- [ ] On Forge, note how devices are addressed:
      `sudo grep -rlE 'use_address|manual_ip' /var/lib/esphome/*.yaml`.
      Devices without them are found by mDNS, which `net1` covers
- [ ] On Forge, `sudo du -sh /var/lib/esphome` is well under 5Gi
- [ ] Lower the DNS TTL for `esphome.` a day ahead

## Cutover

One sitting, with Ryan's go for each step that stops Forge's container,
copies data, changes DNS or merges nix-config. The dashboard is down from
step 1 to step 4, about fifteen minutes. Devices and Home Assistant are not
affected.

1. On Forge, stop ESPHome and keep it stopped. `systemctl mask --runtime`
   does not hold on NixOS; use a runtime drop-in:

   ```sh
   sudo systemctl stop podman-esphome
   sudo mkdir -p /run/systemd/system/podman-esphome.service.d
   printf '[Unit]\nConditionPathExists=/nonexistent\n' | \
     sudo tee /run/systemd/system/podman-esphome.service.d/99-cutover-block.conf
   sudo systemctl daemon-reload
   systemctl is-active podman-esphome   # inactive
   sudo zfs snapshot tank/services/esphome@pre-cluster
   ```

   Forge's fleet collector now fails (`ESPHomeFleetCollectorError` after
   two minutes) until step 6; expected.

2. Make the file list and checksums on Forge. `secrets.yaml` comes from
   1Password, and build and cache directories are rebuilt, so they stay
   behind:

   ```sh
   ssh forge "sudo sh -c 'cd /var/lib/esphome && \
     find . \( -path ./secrets.yaml -o -path ./.esphome/build \
       -o -path ./.esphome/platformio -o -path ./.esphome/cache \) -prune \
       -o -type f -print0 | sort -z > /tmp/esphome.files && \
     xargs -0 sha256sum < /tmp/esphome.files > /tmp/esphome.sha256 && \
     wc -l < /tmp/esphome.sha256'"
   ```

3. Copy into `esphome-config` with a pod that runs as the app's ids, then
   verify every checksum:

   ```sh
   kubectl -n home-automation run esphome-copy --image=busybox:1.38 \
     --restart=Never --overrides='{"spec":{
       "securityContext":{"runAsUser":969,"runAsGroup":963,"fsGroup":963},
       "containers":[{"name":"esphome-copy","image":"busybox:1.38",
         "command":["sleep","3600"],
         "volumeMounts":[{"name":"config","mountPath":"/config"}]}],
       "volumes":[{"name":"config",
         "persistentVolumeClaim":{"claimName":"esphome-config"}}]}}'
   kubectl -n home-automation wait --for=condition=Ready pod/esphome-copy
   ssh forge 'sudo tar -C /var/lib/esphome --null -T /tmp/esphome.files -cf -' \
     | kubectl -n home-automation exec -i esphome-copy -- tar -C /config -xf -
   ssh forge 'sudo cat /tmp/esphome.sha256' \
     | kubectl -n home-automation exec -i esphome-copy -- \
         sh -c 'cd /config && sha256sum -c - > /tmp/check; rc=$?; grep -v ": OK$" /tmp/check; echo "sha256sum exit $rc"'
   kubectl -n home-automation exec esphome-copy -- sh -c \
     'find /config -type f | wc -l; ls -la /config; test ! -e /config/secrets.yaml && echo no-secrets-ok'
   kubectl -n home-automation delete pod esphome-copy
   ```

   The check prints no failed file and `sha256sum exit 0`, the file count equals the `wc -l` from step 2, the files are owned by `969`,
   and there is no `secrets.yaml` on the volume.

4. Merge the pull request that sets `replicas: 1`. Check:

   ```sh
   kubectl -n home-automation logs deploy/esphome -c vlan30-route
   kubectl -n home-automation exec deploy/esphome -c app -- cat /config/secrets.yaml >/dev/null && echo secrets-ok
   kubectl -n home-automation get pod -l app.kubernetes.io/name=esphome -o wide
   ```

   The pod is ready and the init container exited 0.

5. Point `esphome.${SECRET_DOMAIN}` at the cluster: remove Forge's router
   record for it, and mikrotik-dns publishes the route's A record to
   `envoy-internal`. Sign in as Ryan: every device is listed and the ones
   that are powered show online within a minute (mDNS on `net1`). An
   account outside `automation` gets 403. From a VLAN 30 client,
   `curl -m 5 http://10.30.0.34:6052/` is refused.

6. Merge the nix-config change "hand ESPHome to the cluster and keep its
   data" and apply it on Forge. It removes the container, the Caddy vhost
   and the sops sync, keeps the dataset, sanoid and `service-esphome`
   Restic job for the rollback week, and points the fleet collector at
   `http://10.45.10.34:6052/devices`. Then, on Forge:

   ```sh
   curl -s http://10.45.10.34:6052/devices | head -c 300
   sudo systemctl start esphome-fleet-metrics
   grep esphome_fleet_collector_success /var/lib/node_exporter/textfile_collector/esphome_fleet_collector.prom
   ```

   The JSON lists the configured devices, the metric is `1`, the collector
   alerts resolve, and the two freezer Gatus checks stay green. Remove the
   runtime drop-in from step 1 once the container unit is gone.

7. With Ryan's go, build and flash one non-critical device from the
   dashboard (Install, Wirelessly). The first build downloads the
   toolchain into `esphome-cache` and takes several minutes; watch
   `kubectl top pod` stay under the 6Gi limit. Open that device's logs.
   Its entities in Home Assistant stay available throughout, apart from
   the reboot.

## Rollback

1. Set `replicas: 0` in a PR.
2. Revert the nix-config change and apply it on Forge (or, before it was
   merged, remove the runtime drop-in and `systemctl start podman-esphome`).
   The sops `secrets.yaml` is still in Forge's sops file.
3. Point `esphome.<domain>` back at Forge.
4. After days in the cluster, copy changed YAMLs back from `esphome-config`
   first, or Forge loses the edits made since.

After a week without rollback, a nix-config PR deletes the retained
dataset block in `hosts/forge/services/esphome.nix`.

## Backup

VolSync `ReplicationSource` `esphome-nas1` daily at 03:45 UTC to nas-1
(keep 7 daily, 4 weekly) and `esphome` weekly on Sunday to R2 (keep 4
weekly), `copyMethod: Snapshot`, of `esphome-config` only. The mover runs
as `969:963`. To restore: scale to 0, restore onto `esphome-config`, scale
to 1.

## Monitoring

`ESPHomeDown` (kube-state-metrics) fires when the Deployment should run
and has had no ready pod for 15 minutes. `ESPHomeGitSyncConflict`,
`ESPHomeGitSyncStalled` and `ESPHomeConfigUncommitted` cover the GitHub sync.
Device health stays on Forge: the fleet collector, its two alerts and the
freezer Gatus checks.

## Open issues

- The presence-bar ESPHome device lost its IP address after Home Assistant
  moved to the cluster (open, tracked separately). This move does not fix
  it; check whether the dashboard shows it online after the cutover.
- `readOnlyRootFilesystem` with the official image has not run a build
  yet. If the first compile in step 7 fails writing outside `/cache`,
  `/config` or `/tmp`, add an `emptyDir` for that path rather than making
  the root filesystem writable.
- A build can take 6Gi and 4 cores on whichever sled the pod lands on,
  with three sleds schedulable. Requests do not reserve that.
