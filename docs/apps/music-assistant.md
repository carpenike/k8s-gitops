# Music Assistant

Music library and multi-room player server
([music-assistant.io](https://music-assistant.io)): Spotify and YouTube
Music providers, Sonos players, and the Music Assistant players in Home
Assistant. It ran on Forge as nixpkgs' `services.music-assistant`
(`hosts/forge/services/music-assistant.nix` in carpenike/nix-config). This
is the move onto the cluster. ADR 0019.

Manifests: `kubernetes/apps/home-automation/music-assistant/`. The network
follows Home Assistant in [home-automation.md](home-automation.md); the
copy follows the zigbee2mqtt cutover there.

## What Forge runs today

| | |
| --- | --- |
| Unit | `music-assistant.service`, upstream module, systemd `DynamicUser`, `HOME=/var/lib/music-assistant`, `--config /var/lib/music-assistant` |
| Version | nixpkgs-unstable `music-assistant` 2.10.6 (flake.lock rev `fe13242`); the workarounds page in nix-config still says 2.9.13, so check `/info` before the cutover |
| Providers | `providersBuiltins` plus `spotify`, `ytmusic`, `sonos`, configured in the UI; credentials stored encrypted in `settings.json` |
| Data | `/var/lib/music-assistant` on ZFS `tank/services/music-assistant` (root:root 0700 mountpoint, files owned by the dynamic uid): `settings.json`, the library database, `.cache/` (cache database, artwork) |
| Backups | Sanoid and syncoid to nas-1, Restic `music-assistant` daily, preseed restore unit |
| Web UI | `music.holthome.net`, Caddy with Pocket ID group `home`, then Music Assistant's own login, to `127.0.0.1:8095` |
| API | `8095`, opened only to the sleds (`10.20.10.20/30`) for Home Assistant; `preStart` pins `base_url` to `http://10.20.0.30:8095` |
| Stream | `8097/tcp`, open to the LAN; players fetch the rendered audio there |
| Discovery | mDNS and SSDP on Forge's interfaces, including VLAN 30 `wireless` at `10.30.0.30/16`; avahi is on, `igmp_max_memberships` 1024 |
| PO-token server | Container `bgutil-pot`, `brainicism/bgutil-ytdlp-pot-provider` 2.0.2, `127.0.0.1:4416`, `--init` |
| Clients | Home Assistant `music_assistant` config entry (`http://10.20.0.30:8095`, MA token); the `media_player.*_mass` entities; browsers |

Forge's multicast tuning (`igmp_max_memberships`, avahi) is host-level and
has no pod equivalent to carry. Music Assistant does its own mDNS in
Python; it never used Forge's avahi socket. `rp_filter` is off on Forge
for its two legs; the pod's `sbr` plus the connected route on `net1` does
the same job.

## What runs here

One replica, `Recreate`, shipped at `replicas: 0`. Image
`ghcr.io/music-assistant/server:2.10.6` by digest, run as `568`. The root
filesystem is writable: the YouTube Music provider pip-installs yt-dlp and
its bgutil plugin into `/app/venv` at start.

| Container | Job |
| --- | --- |
| `vlan30-route` (init) | Puts `10.30.0.0/16` back on `net1` with source `10.30.0.33` after `sbr` |
| `managed-settings` (init) | `managed-settings.py`: refuses an empty volume; pins `base_url` `http://10.30.0.33:8095`, `bind_port` `8095`, stream `publish_ip` `10.30.0.33`, and discovery `zeroconf_interfaces` `all` (the default listens for mDNS on `eth0` only and misses the speakers on `net1`) |
| `app` | Music Assistant, `/data` on PVC `music-assistant-data` (10Gi `ceph-block`) |
| `bgutil-pot` | PO-token server on `127.0.0.1:4416`, the URL already in the copied YouTube Music config |

`managed-settings` exits non-zero when `/data/settings.json` is missing,
so the pod stays in `Init` and `MusicAssistantDown` fires. A deliberate
fresh install creates `/data/.allow-empty` first.

## Network

- `net1` on `kube-system/vlan30` at `10.30.0.33/16`
  ([multus.md](../platform/multus.md)). The Sonos players are Wi-Fi
  clients on VLAN 30 since SonosNet was turned off; the two rack amps are
  wired. Player discovery (mDNS, SSDP), Sonos control and the `8097`
  stream use `net1`. So does Home Assistant, from its own `net1` at
  `10.30.0.32`.
- `eth0` (Cilium) carries the gateway, DNS, and everything to the
  internet. Policy `music-assistant` admits `8095` from `envoy-internal`
  only and allows egress to DNS and `world`.
- `net1` is outside Cilium: `8095` and `8097` there are open to VLAN 30.
  The API keeps Music Assistant's token login.
- No LoadBalancer.
- `music.${SECRET_DOMAIN}` is an HTTPRoute on `envoy-internal`, label
  `app` (Music Assistant's own login only;
  [gateway-auth.md](../platform/gateway-auth.md)).
- Home Assistant's sidebar panel opens `ha.${SECRET_DOMAIN}/music/`; the
  `home-assistant` HTTPRoute redirects that to `music.${SECRET_DOMAIN}`.

## 1Password

No new item. The provider credentials are inside the copied
`settings.json`. The backups use the existing `volsync-r2-template` and
`volsync-nas1-template` items, repository path
`<REPOSITORY_TEMPLATE>/music-assistant`.

## Before the cutover

- [ ] This PR merged. `kubectl -n home-automation get pvc music-assistant-data`
      is `Bound`, the Deployment is at 0, and `music-assistant-backup` is
      Ready
- [ ] Forge's running version matches the image: on Forge,
      `curl -s http://127.0.0.1:8095/info | jq -r .server_version` prints
      2.10.6. If not, change the image tag to Forge's version before going
      on
- [ ] Every Sonos player is on VLAN 30: in the MA UI, Settings, Players,
      each Sonos player's address is `10.30.x.x`, and on Forge
      `ip neigh show dev wireless` lists those addresses. A player outside
      VLAN 30 needs a routed path to `10.30.0.33:8097` first
- [ ] `zfs list tank/services/music-assistant` on Forge: used size is
      well under 10Gi
- [ ] Ryan's go. Music is down from step 1 to step 6, about 15 minutes

## Cutover

Every step that stops a Forge unit or copies data needs Ryan's go.

1. On Forge, stop Music Assistant and its PO-token server and keep them
   stopped (`systemctl mask --runtime` does not hold on NixOS units):

   ```sh
   sudo systemctl stop music-assistant podman-bgutil-pot
   for u in music-assistant podman-bgutil-pot; do
     sudo mkdir -p /run/systemd/system/$u.service.d
     printf '[Unit]\nConditionPathExists=/nonexistent\n' | \
       sudo tee /run/systemd/system/$u.service.d/99-cutover-block.conf
   done
   sudo systemctl daemon-reload
   systemctl is-active music-assistant   # inactive
   sudo zfs snapshot tank/services/music-assistant@precutover-$(date -u +%Y%m%dT%H%M%SZ)
   sudo tar -C /var/lib/music-assistant -czf \
     /var/backup/music-assistant-precutover-$(date -u +%Y%m%dT%H%M%SZ).tar.gz .
   ```

2. Checksums on Forge, from the stopped data directory:

   ```sh
   sudo sh -c 'cd /var/lib/music-assistant && find . -type f -print0 | sort -z | xargs -0 sha256sum' > /tmp/ma-forge.sha256
   wc -l /tmp/ma-forge.sha256
   sudo jq -r '.core.webserver.values.base_url, .core.streams.values.publish_ip // "auto"' /var/lib/music-assistant/settings.json
   ```

   The last command prints only the two addresses. `publish_ip` is most
   likely `auto`; `managed-settings` overwrites both.

3. Copy into `music-assistant-data` with a busybox pod as `568`, so the
   files are owned by the uid the app runs as:

   ```sh
   kubectl -n home-automation run ma-copy --image=busybox:1.38 \
     --restart=Never --overrides='{"spec":{
       "securityContext":{"runAsUser":568,"runAsGroup":568,"fsGroup":568},
       "containers":[{"name":"ma-copy","image":"busybox:1.38",
         "command":["sleep","3600"],
         "volumeMounts":[{"name":"data","mountPath":"/data"}]}],
       "volumes":[{"name":"data",
         "persistentVolumeClaim":{"claimName":"music-assistant-data"}}]}}'
   kubectl -n home-automation wait --for=condition=Ready pod/ma-copy
   ssh forge 'sudo tar -C /var/lib/music-assistant -cf - .' \
     | kubectl -n home-automation exec -i ma-copy -- tar -o -C /data -xf -
   kubectl -n home-automation exec ma-copy -- \
     sh -c 'cd /data && find . -type f -print0 | sort -z | xargs -0 sha256sum' > /tmp/ma-cluster.sha256
   scp forge:/tmp/ma-forge.sha256 /tmp/ma-forge.sha256
   diff /tmp/ma-forge.sha256 /tmp/ma-cluster.sha256 && echo MATCH
   kubectl -n home-automation exec ma-copy -- ls -la /data
   kubectl -n home-automation delete pod ma-copy
   ```

   Go on only on `MATCH`. The listing shows `settings.json`, the library
   database and `.cache/`, owned by `568`. Byte-identical files from a
   stopped server are the database check; there is no `sqlite3` in
   busybox.

4. Pull request: set `replicas: 1` in `helmrelease.yaml`. After it
   reconciles, `kubectl -n home-automation logs deploy/music-assistant -c managed-settings`
   names the keys it changed (`core.webserver.base_url`,
   `core.streams.publish_ip`), and the app log shows the providers
   loading.

5. Repoint Home Assistant's `music_assistant` config entry. Edit the URL in
   place; do not delete and re-add the entry, or the MA token and the
   entity ids go. In Home Assistant, Settings, Devices & services, Music
   Assistant, Reconfigure, URL `http://10.30.0.33:8095`. If the UI does not
   offer it, scale Home Assistant to 0, edit
   `.storage/core.config_entries` on `home-assistant-config` (entry with
   `"domain": "music_assistant"`, `data.url`), keep a copy as
   `core.config_entries.pre-ma`, and scale back to 1.

6. Point `music.${SECRET_DOMAIN}` at the cluster: delete any static
   router record for `music.holthome.net` that aims at Forge.
   `mikrotik-dns` only updates records it owns, so it publishes the
   route's address once that record is gone. Flush AdGuard's cache.

7. Check, in order:
   - MA UI at `music.${SECRET_DOMAIN}`: the existing login works; Settings,
     About shows 2.10.6; the library is all there
   - Settings, Players: every Sonos player is available
   - Settings, Music providers: Spotify and YouTube Music load. YouTube
     Music's PO-token server URL is `http://127.0.0.1:4416` and resolves a
     track
   - Play to one Sonos player and to a group from the MA UI, then from
     Home Assistant (`media_player.patio_mass`, `media_player.pavilion_mass`
     available)
   - Restart the pod once; Home Assistant reconnects on its own, which
     proves the advertised `base_url`

8. nix-config PR (prepared on branch `wt/music-assistant`): Music Assistant
   off on Forge, the `bgutil-pot` container and the `8095` sled rule gone,
   the Caddy vhost and Gatus check gone, the dataset kept for the rollback
   week. Merge and apply it on Forge, then remove the two runtime drop-ins:

   ```sh
   sudo rm -r /run/systemd/system/music-assistant.service.d \
     /run/systemd/system/podman-bgutil-pot.service.d
   sudo systemctl daemon-reload
   ```

## Rollback

Before step 8:

1. Set `replicas: 0` in a PR.
2. On Forge, remove the two drop-ins, `daemon-reload`, start
   `music-assistant` and `podman-bgutil-pot`. Forge's data is as it was at
   step 1, and Forge's `preStart` puts `base_url` back to
   `http://10.20.0.30:8095`.
3. Set Home Assistant's config entry back to `http://10.20.0.30:8095`, and
   put the router record for `music.holthome.net` back if it was removed.

After step 8, revert the nix-config PR first. After days in the cluster,
copy `/data` back onto Forge's dataset (owned by root; systemd's
`DynamicUser` chowns it on start), or Forge loses library and player
changes made since.

## Backup

VolSync `ReplicationSource` `music-assistant-nas1` (Garage on nas-1,
every 6 hours at minute 25) and `music-assistant` (R2, daily at 04:25
UTC), `copyMethod: Snapshot`, mover as `568`, keep 7 daily and 4 weekly.
Forge's objective was a daily RPO.

To restore: scale to 0, restore onto `music-assistant-data`, scale to 1.

## Monitoring

`MusicAssistantDown` (kube-state-metrics) fires when the Deployment should
run and has had no ready pod for 15 minutes, including a pod that
`managed-settings` keeps in `Init`. It replaces Forge's
`music-assistant-service-down` and `bgutil-pot-service-down`. Forge's
Gatus check went through Caddy and leaves with it.
