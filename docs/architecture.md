# Architecture

Four Talos nodes in one chassis. Their names are `sled-0.holthome.net`
through `sled-3.holthome.net`. The index matches the old bare-metal
`node-0` through `node-3` addresses. `sled` is the hostname because these
are the chassis sleds. Control plane and worker are labels, so a later
machine that is not a sled does not have to join this series. `sled-0`
through `sled-2` are control planes with the control-plane taint removed,
so they run workloads. `sled-3` is a worker. All four are Ceph hosts. A
single chassis is one failure domain: a sled can fail, the chassis
cannot. Backups leave the chassis.
Workloads that must outlive it stay on Forge.

Flux syncs `kubernetes/apps` from this GitHub repository. The branch in
`flux-instance` is `rebuild` until cutover, then `main`.

## Platform

| Layer | Choice | Pin |
| --- | --- | --- |
| Node OS | Talos, Image Factory, UEFI, `nut-client`, `kata-containers` | v1.14.5 |
| Sandbox | Kata Containers RuntimeClasses `kata-qemu` (QEMU) and `kata` (Cloud Hypervisor) | Talos extension for v1.14.5 |
| UPS | `upsd` DaemonSet on every sled, Talos `upsmon` on localhost | instantlinux/nut-upsd 2.8.5-r1 |
| Kubernetes | Talos-managed | v1.37.1 |
| GitOps | Flux Operator and Flux instance | chart 0.62.1, Flux 2.10.0 |
| CNI | Cilium, kube-proxy replacement, BGP | 1.20.4 |
| Extra interfaces | Multus thin plugin in front of Cilium, NAD `vlan30` on `ens1f0.30` | chart 0.1.1 |
| Ingress | Envoy Gateway, `envoy-internal` and `envoy-external` | 1.9.3 |
| Gateway API | CRDs from the Envoy Gateway chart | 1.6.3 is the plan's standard channel |
| Certificates | cert-manager, Cloudflare DNS-01 wildcard | v1.21.3 |
| Public DNS | external-dns to Cloudflare, external gateway only | app v0.24.0, chart 1.23.0 |
| Internal DNS | external-dns plus MikroTik webhook | webhook v1.6.3 |
| Public reach | cloudflared tunnel to `envoy-external` | cloudflared 2026.10.3 |
| Tailnet reach | Tailscale operator, Connector `home` subnet router to `envoy-internal`, the router's DNS and Stalwart's mail address, no IngressClass (see [tailscale.md](platform/tailscale.md), ADR 0012) | chart 1.104.4 |
| Secrets | External Secrets, 1Password SDK | chart 2.14.0 |
| Block | Rook-Ceph, 3 replicas, host failure domain | 1.21.1 |
| Media | NFS static volumes, class `nfs-media` | no provisioner |
| Postgres | CloudNativePG, chart appVersion 1.30.1 | chart 0.29.1 |
| Postgres backup | Barman Cloud plugin | chart 0.9.0, app v0.16.0 |
| PVC backup | VolSync restic | chart 0.17.0 |
| Metrics | kube-prometheus-stack, in-cluster Alertmanager off | chart 92.14.0 |
| Dashboards and on-call | Grafana in namespace `grafana`, Grafana OnCall OSS beside it (see [grafana.md](platform/grafana.md)) | Grafana 12.3.11, OnCall v1.16.11 |
| Node features | Node Feature Discovery, master and worker | chart 0.20.1 |
| Node upgrades | tuppr | chart 0.5.10 |
| Image pull cache | spegel | 0.8.0 |
| Dependency updates | Renovate | 44.188.2 |
| Actions runners | ARC scale sets, one per private repo (see [actions-runners.md](platform/actions-runners.md)) | chart 0.15.1 |
| Dashboard | Headlamp, read-only, internal gateway | chart 0.46.0 |
| Matrix | Tuwunel, `ryanholt.net`, external gateway (see [matrix.md](apps/matrix.md)) | v1.9.4 |
| Mail | Stalwart: data on `postgres17`, blobs in Ceph RGW bucket `stalwart-blobs`, LoadBalancer `10.45.10.25` for SMTP and IMAP, internal gateway for the WebUI, accounts from Pocket ID, inbound from the internet through a Stalwart edge relay on Vultr over the tailnet, Bulwark webmail (see [mail.md](apps/mail.md), ADR 0013, 0014, 0015, 0017) | v1.1.0, Bulwark 1.21.1 |
| Home automation | EMQX (one node), zigbee2mqtt, Z-Wave JS UI (USB stick on one sled) and Home Assistant (`vlan30` `10.30.0.32`, recorder on `postgres17`, config from hass-config by git-sync); shipped at replicas 0, moving from Forge (see [home-automation.md](apps/home-automation.md), ADR 0018) | EMQX 6.3.3, zigbee2mqtt 2.14.2, Z-Wave JS UI 11.27.0, Home Assistant 2026.10.1 |
| AI gateway | LiteLLM, database on `postgres17`, internal gateway, one replica. Serves `litellm.<domain>`; takes `llm.<domain>` from Forge at cutover (see [litellm.md](apps/litellm.md), ADR 0006) | 1.111.1 |
| ESPHome | Dashboard and firmware builder (`vlan30` `10.30.0.34`, Forge-only LoadBalancer `10.45.10.34` for Forge's fleet collector, route limited to Pocket ID group `automation`); shipped at replicas 0, moving from Forge (see [esphome.md](apps/esphome.md), ADR 0020) | 2026.10.2 |
| Music | Music Assistant (`vlan30` `10.30.0.33`, Sonos discovery and the audio stream on VLAN 30, YouTube Music PO-token sidecar, SQLite library on Ceph RBD); shipped at replicas 0, moving from Forge (see [music-assistant.md](apps/music-assistant.md), ADR 0019) | 2.10.6 |
| Agents | Hermes Agent, one `hermes-<bot>` namespace per bot: agent pod (runc) plus screen pod (`kata-qemu`), Matrix `@chief` (see [hermes.md](apps/hermes.md)) | v0.23.0 |
| Website | `ryanholt.net` static site, nginx-unprivileged, external gateway (see [website.md](apps/website.md)) | 1.31.7 |
| Camera relay | go2rtc in `home-automation` on `vlan30` `10.30.0.35`: Scrypted RTSP to WebRTC for Home Assistant's camera cards, config from an ExternalSecret, no volume; shipped at replicas 0, moving from Forge (see [go2rtc.md](apps/go2rtc.md), ADR 0021) | 1.9.14 |
| Recipes | Cooklang (CookCLI `cook server`), moving off Forge: recipes from `carpenike/recipes` by git-sync, read-only, no volume; internal gateway with Pocket ID, `GET /api/recipes` open on the LAN for Whiskey (see [cooklang.md](apps/cooklang.md)) | 0.38.1 |
| Recipe sharing | cook-share: public read-only pages for single shared recipes at `recipes.${SECRET_DOMAIN}`, frozen snapshots in its own CloudNativePG instance, reader with no egress but its database, admin reachable only from homelab-mcp (see [cook-share.md](apps/cook-share.md)) | carpenike/mcp `cook-share/` |
| Food inventory | Grocy, moving off Forge, SQLite on Ceph RBD, internal gateway with a per-person Pocket ID identity header, one replica. Waits for the Forge copy before it starts (see [grocy.md](apps/grocy.md)) | LinuxServer.io `v4.7.1-ls352` |
| Car telemetry | TeslaMate, moved off Forge: database `teslamate` on `postgres17` (restored from Forge at cutover), MQTT to EMQX, internal gateway limited to Pocket ID `admins`, dashboards in Grafana (see [teslamate.md](apps/teslamate.md)) | 4.4.0 |
| Workout log | replog, moving off Forge, SQLite on Ceph RBD, public gateway, one replica. Merging does not move the name off Forge (see [replog.md](apps/replog.md)) | `sha-a5e98471d4748fb73ec12e3eb5580c68255d9f8e` |
| Trip planner | TREK (third-party), SQLite on Ceph RBD, public and internal gateways at `travel.<domain>` with its MCP server, its own Pocket ID client (group `family`), liketrek.com services off (see [trek.md](apps/trek.md)) | 5.2.2 |
| Device management | Fleet (third-party, osquery), MySQL 8.4 on Ceph RBD and Redis in namespace `fleet`; console on the internal gateway with Fleet's own login, only the agent paths on the external gateway (see [fleet.md](apps/fleet.md)) | 4.96.0 |
| To-do sync | SuperSync (third-party, Super Productivity's sync server), database `supersync` on `postgres17`, internal gateway with its own passkey login, no egress but the database, one replica (see [supersync.md](apps/supersync.md)) | 21.0.0 |
| MyFitnessPal linking | The homelab-mcp image serving only the `mfp_*` tools, each person on a login they link at `mfp.${SECRET_DOMAIN}/connect`; its own namespace, CloudNativePG instance and Pocket ID client, public, invited people only (see [mfp-connect.md](apps/mfp-connect.md)) | `sha-cf3c41e60aedfbf19e29e0f9e6ffa39a97313c79` |
| Eat On Target | Public MCP server and landing page at `eatontarget.app`, external gateway, no egress, 2 to 6 replicas (see [eat-on-target.md](apps/eat-on-target.md)) | `sha-4c70705800a410bedd5324fd88b24ffe0e7bf4aa` |

Chart tags that the plan did not name (spegel, CoreDNS, metrics-server,
reloader, echo, app-template, tuppr, kube-prometheus-stack, cloudflared)
are the current pins from onedr0p/cluster-template or the chart repo as of
27 Oct 2026. Renovate is expected to move them. The Actions runner
policy, the GitHub App, and each repository's `runs-on` name are in
[actions-runners.md](platform/actions-runners.md). Headlamp's URL, its Pocket ID login to
the API server, and who gets which rights are in
[headlamp.md](platform/headlamp.md).

## Networks

Pod CIDR `10.42.0.0/16` and service CIDR `10.43.0.0/16` are the
cluster-template defaults. They do not overlap the node LAN or the
LoadBalancer range.

Each sled has one 10G port on the one switch. Talos aliases that port to
`lan0` by its MAC. The node LAN is `10.20.0.0/16`,
gateway `10.20.0.1`. v1 already used that
prefix for kubelet `validSubnets`, etcd `advertisedSubnets`, and the BGP
peer (`10.20.0.1/32` in `CiliumBGPPeeringPolicy`). The four sleds reuse the
v1 bare-metal addresses `10.20.10.20` through `10.20.10.23`. The old VM
control plane at `10.20.0.20` is not carried forward. Static config uses a
`/16` mask so the gateway is on-link. v1 used DHCP and did not record the
mask.

Multus (chart 0.1.1) is the meta-plugin in front of Cilium. A pod opts in
to a second interface with the `k8s.v1.cni.cncf.io/networks` annotation.
The shared attachment is `NetworkAttachmentDefinition/vlan30` in
`kube-system`: macvlan, bridge mode, master `ens1f0.30`, static addresses
from `10.30.0.0/16`. VLAN 30 is the wireless client network. Talos adds
`ens1f0.30` on `lan0` with no address, so the sleds do not join that
VLAN themselves. The phones are on VLAN 30. Cameras are on VLAN 50
(`10.50.0.0/16`) and are reached by routed unicast. The VLAN 30 gateway
is `10.30.0.1`. Scrypted's address is `10.30.0.31/16`, which has to stay
outside the wireless DHCP pool `10.30.100.0/24`. The app is
`kubernetes/apps/scrypted`. ADR 0008 and [scrypted.md](apps/scrypted.md).
Home Assistant's address is `10.30.0.32/16` (ADR 0018). Music Assistant's
is `10.30.0.33/16` (ADR 0019), ESPHome's `10.30.0.34/16` (ADR 0020), and
go2rtc's `10.30.0.35/16`, its WebRTC candidate for the phones (ADR 0021).
Cilium `cni.exclusive` is false
and `devices` stays `ens1f0`. See [multus.md](platform/multus.md) and ADR 0007.

Cilium advertises LoadBalancer IPs only. The pool is `10.45.0.0/16`, the
same `CiliumLoadBalancerIPPool` block as v1. Envoy reuses the v1 gateway
addresses: internal `10.45.10.50`, external `10.45.10.51`. The API VIP
`10.20.10.10` is a Talos Layer 2 VIP, not a Cilium pool address. The v1
VIP was SOPS-encrypted, so this one is new and still needs a free-address
check.

BGP is iBGP. ASN 64512 is on the nodes and on the router at `10.20.0.1`.
RouterOS already peers `10.20.10.20` through `10.20.10.23` (`sled-0`
through `sled-3`). The LoadBalancer pool `10.45.0.0/16` is the range
those peers advertise.
Optional TCP MD5, if used later, belongs in 1Password.

## Names

Nodes and pods have no `holthome.net` search domain
(`talos/all/21-resolver.yaml`). Write internal names in full, for example
`forge.holthome.net`; a bare `forge` does not resolve. The zone is
DNSSEC-signed on Cloudflare, which answers a missing name with NOERROR and
no records, and musl (Alpine) stops a search list at that answer. With the
zone in every pod's search list, Alpine pods could not resolve
cross-namespace Service names or public names.

`holthome.net` is the cluster zone. Node names, `internal.holthome.net`,
`external.holthome.net`, and the Flux webhook live there. The MikroTik
release writes A records for HTTPRoutes on `envoy-internal` only, aimed at
`10.45.10.50`. Routes on `envoy-external`, including echo and the Flux
webhook, are Cloudflare proxied names aimed at `external.holthome.net`.
There is no public wildcard: a name with no route is NODATA at `1.1.1.1`.

Public apps also use these zones. Cloudflare DNS, the DNS-01 solver, the
external gateway certificates, and the tunnel ingress list each of them.
The home router does not:

- `warwed.com`
- `eatontarget.app`
- `ryanholt.net`
- `whiskeywhiskeywhiskey.org`
- `stefanieholt.com`

Each of those has an apex name and a wildcard certificate. The tunnel
sends them all to `envoy-external`, and checks the origin certificate as
`external.holthome.net`.

HTTPS on both gateways requires a Pocket ID login
(`https://id.holthome.net`) unless the HTTPRoute opts out. Echo is the
first route behind that login. `flux-webhook` is labeled public and
keeps its Receiver token. The client secret is Kustomization
`envoy-gateway-auth` in namespace `network`, which nothing else waits on. While that secret is
missing, Envoy Gateway answers the protected routes with 500. The label,
the path bypass, and the Pocket ID client settings are in
[gateway-auth.md](platform/gateway-auth.md).

## Data

Rook `useAllDevices` stays false. `devicePathFilter` matches the three
960GB OSD SSDs on `ata6`–`ata8` of `pci-0000:00:1f.2`. The Samsung 870 boot
disk is `ata5` and does not match. `wipeDevicesFromOtherClusters` stays
true; the v1 Ceph data on those disks is wiped on install.

STATE and EPHEMERAL are not encrypted. The planned LUKS2 `nodeID` key does
not work on these boards. The chassis has no TPM module (sled-1's Talos
dmesg on 27 Oct 2026 was `No TPM chip found` / `TPM device is not
available`), and Talos refuses to derive a `nodeID` key from the boards'
SMBIOS machine UUID. Secure Boot stays off. See `talos/README.md`.

Cluster `postgres17` in `cnpg-system` is the shared PostgreSQL 17 database
(`ghcr.io/cloudnative-pg/postgresql:17.9`, two instances, `ceph-block`).
LiteLLM's database is the first one on it. ADR 0006 and
[litellm.md](apps/litellm.md). `ScheduledBackup` `postgres17-daily` takes an
online volume snapshot through `csi-ceph-block`. Those snapshots stay on
Ceph. The copy that leaves the chassis is the Barman Cloud plugin to
Cloudflare R2: continuous WAL archiving plus a daily base backup
(`postgres17-r2-daily`), 30-day recovery window. See
[postgres17.md](platform/postgres17.md).

VolSync copies app volumes with restic to Garage on nas-1 (`<name>-nas1`), and a slower copy to Cloudflare R2 ([backups.md](platform/backups.md)). The
ReplicationSource for a volume is in that app's `backup/` folder: Grafana,
Grafana OnCall, homelab-mcp, Tuwunel and OpenProject. Hindsight's is in
its `app/` folder, and each Hermes bot gets one from the `hermes-bot`
component. They share 1Password items `volsync-nas1-template` and
`volsync-r2-template`, with one repository path per volume. VolSync waits on `snapshot-controller` in `kube-system` (chart 0.1.2, external
snapshotter v8.7.0). That chart also carries the VolumeSnapshot CRDs.
`ceph-block` has VolumeSnapshotClass `csi-ceph-block`.

Rook 1.21 installs the ceph-csi-operator and creates CephConnection only
when `csi.createCsiOperatorResources` is true. The RBD and CephFS Driver
CRs come from the `ceph-csi-drivers` chart, not from the operator chart.
The provisioner names are `rook-ceph.rbd.csi.ceph.com` and
`rook-ceph.cephfs.csi.ceph.com`.

The cluster values do not override `cephObjectStores`, so the
rook-ceph-cluster chart default applies: CephObjectStore
`ceph-objectstore` (metadata 3x replicated, data erasure coded 2+1, one
RGW instance on port 80) and bucket StorageClass `ceph-bucket`
(`reclaimPolicy: Delete`). Apps claim a bucket with an
ObjectBucketClaim. The first is Stalwart's `stalwart-blobs`
([mail.md](apps/mail.md)). RGW data stays on the chassis; each app copies its
own bucket off it.

Ceph itself is the rook-ceph-cluster chart default,
`quay.io/ceph/ceph:v20.2.4`. CSI CephX users are generation 2
`aes256k` keys (`spec.security.cephx.csi`, `keepPriorKeyCountMax: 0`).
`spec.security.cephx.allowedCiphers` is `aes256k` only, which stops the
mons authenticating or creating `aes` keys. That restriction lands only
after `ceph auth dump-keys` shows no `aes` key. Talos v1.14.5 is kernel
6.18.58 with the libceph aes256k backport from siderolabs/pkgs
`84c1b87`.

Prometheus Operator CRDs come from `prometheus-operator-crds` 32.0.2.
Bootstrap applies them once. The Flux HelmRelease of that chart is the
only day-2 owner (`install.crds` and `upgrade.crds` are `CreateReplace`).
kube-prometheus-stack does not manage CRDs. kube-prometheus-stack runs
Prometheus and not Alertmanager or Grafana. Grafana and Grafana OnCall run
in namespace `grafana` ([grafana.md](platform/grafana.md)).
Prometheus labels every series and alert `cluster=k8s-holthome` and sends
alerts to `https://am.holthome.net:443`. That name is Forge's Caddy vhost
(`hosts/forge/infrastructure/monitoring-ui.nix`). Its A record is
`10.20.0.30`, which is on `10.20.0.0/16`. The Alertmanager process listens
on `127.0.0.1:9093` only. Caddy requires a Pocket ID admin session for the
UI and every other path, but bypasses it for `POST /api/v2/alerts` from
the four sled addresses (`10.20.10.20/32` through `10.20.10.23/32`), so
the cluster's alerts are delivered. Pods reach Forge from those addresses
because Cilium masquerades traffic leaving the pod CIDR.

Prometheus selects every ServiceMonitor, PodMonitor, PrometheusRule,
Probe and ScrapeConfig in every namespace. No `release` label is needed.
Rook's ServiceMonitors set `cluster=rook-ceph` on Ceph series, which
overrides the external label. An alert relabel rule changes Ceph alerts
back to `cluster=k8s-holthome` before they are sent; the stored Ceph
series keep `cluster=rook-ceph`. Rook creates the Ceph alert rules
(`prometheus-ceph-rules` in `rook-ceph`). Monitors for Flux controllers
and Envoy Gateway live in
`observability/kube-prometheus-stack/app/monitors/`, so `flux-instance`
and `envoy-gateway` do not depend on the Prometheus CRDs. Node NIC alerts
(`NodeNicErrors`, `NodeNicLinkFlapped`) are in `rules/node-network.yaml`
next to them, because the chart's default network alerts did not fire on
the November 2026 sled-1 frame errors.

## What stays off the cluster

Plex, transcode, and Pocket ID stay on Forge. Home automation (Home
Assistant, zigbee2mqtt, Z-Wave JS UI with its USB stick, and EMQX) is
moving here, ADR 0018 and [home-automation.md](apps/home-automation.md).
Music Assistant, the ESPHome dashboard and go2rtc are moving with it, ADRs
0019, 0020 and 0021 ([music-assistant.md](apps/music-assistant.md),
[esphome.md](apps/esphome.md), [go2rtc.md](apps/go2rtc.md)).
Scrypted runs here and reaches the cameras on VLAN 50 from its
VLAN 30 address. ADR 0008. The NAS boxes serve files and backups. They
are not Kubernetes nodes. Garage on the backup NAS is a NixOS change,
not a manifest in this repo.

## Out of band

BMC hardware monitoring runs on Forge, outside this cluster. prometheus
`ipmi_exporter` there scrapes each sled BMC for temperatures, fans, PSU
status, and the hardware event log. Alerts land on Forge's Alertmanager.
There is no in-cluster exporter. The BMCs sit on an isolated management
network. The 27 Oct 2026 preflight mapped `10.9.18.20` through
`10.9.18.23` to `sled-0` through `sled-3`. The `/24` mask is inferred.
Credentials stay in 1Password. ADR 0004.

### Power

Shutdown and power-on are different jobs. ADR 0005.

Each sled runs `upsd` (`snmp-ups` against the APC card at `10.9.18.245`)
and its own `upsmon`, a secondary of `apc@127.0.0.1`. On low battery or
FSD, default `upsmon` runs `SHUTDOWNCMD /sbin/poweroff`. There is no
primary and no stagger. `sled-0` through `sled-3` shut themselves down
independently when each one sees the flag. Forge is not a client of this
`upsd`. If Forge shuts down on the same UPS, that is Forge's own config.

Until the DaemonSet is running, `upsmon` retries. The nodes still boot.

Power-on is Forge's job, after the UPS reports the battery has recovered.
Forge uses IPMI or Redfish, waits until the previous sled is on, then
starts the next:

1. `sled-0`, then `sled-1`, then `sled-2` (control planes, so etcd can form)
2. `sled-3` (worker) last

The waits live with Forge. The BMC user is 1Password item `bmc` in vault
`k8s-secrets`, fields `username` and `password`. Those values are not in
git.
