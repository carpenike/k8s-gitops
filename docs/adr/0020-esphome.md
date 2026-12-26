---
status: proposed
date: 2026-11-30
decision-makers: Ryan Holt
---

# ESPHome dashboard on the Talos cluster

## Context and Problem Statement

The ESPHome dashboard and firmware builder runs on Forge as a Podman
container with host networking (`hosts/forge/services/esphome.nix` in
carpenike/nix-config). Host networking gives it Forge's VLAN 30 leg,
`10.30.0.30`, which is how it sees the devices' mDNS announcements and
pushes OTA updates to them. The ESP devices are Wi-Fi clients on VLAN 30
(`10.30.0.0/16`), and there is no mDNS reflector (ADR 0007).

The owner decided on 2026-11-25 that most services leave Forge and that
Forge keeps only iGPU workloads and monitoring (ADR 0018). Home Assistant
already runs in the cluster and talks to the devices directly over the
native API (port 6053); it does not use the dashboard. The dashboard is
for editing device YAML and building and flashing firmware.

## Decision Drivers

- Device discovery and online status come from mDNS on VLAN 30
- OTA uploads and log streams are unicast to devices on VLAN 30
- The dashboard has no login of its own and can flash every device
- Firmware builds need several GB of RAM and several cores for minutes
- Forge keeps monitoring, including the ESPHome fleet collector, which
  reads the dashboard's device inventory
- No secret or site value in this public repository

## Considered Options

- Leave ESPHome on Forge
- Cluster pod on `eth0` only, reaching devices by routed unicast
- Cluster pod with a Multus `vlan30` interface, like Home Assistant

## Decision Outcome

Chosen option: "Cluster pod with a Multus `vlan30` interface", because
mDNS discovery needs L2 on VLAN 30 and the pattern already exists for
Scrypted and Home Assistant.

- Namespace `home-automation`, one `app-template` release, `replicas: 0`
  until the cutover, `Recreate`. Image `ghcr.io/esphome/esphome` 2026.10.2,
  the release Forge runs, pinned by digest.
- `net1` on `kube-system/vlan30` at `10.30.0.34/16`, outside the DHCP pool.
  `.33` is reserved for Music Assistant (ADR 0019) and `.35` for go2rtc.
  An init container puts the connected route back on `net1` after `sbr`.
- The dashboard binds `eth0` only (`--host eth0`), so it is not reachable
  from wireless clients on the VLAN 30 address. Cilium does not see `net1`.
- `esphome.${SECRET_DOMAIN}` on `envoy-internal` with a route
  SecurityPolicy that keeps the Pocket ID login and requires the `groups`
  claim `automation`, which is what Forge's caddy-security policy required.
- LoadBalancer `esphome-forge` at `10.45.10.34`, port 6052, admits only
  Forge (`10.20.0.30`), for the fleet collector's `GET /devices`.
- `secrets.yaml` from 1Password item `esphome`, mounted read-only.
  Device YAMLs stay runtime state on `esphome-config`, copied from Forge.
- Build cache on its own 20Gi volume, not backed up; requests sized for
  idle (100m, 512Mi), limits as on Forge (4 CPU, 6Gi).

### Consequences

- Good, because Forge stops running another general service
- Good, because the dashboard keeps L2 mDNS and on-link OTA to the devices
- Bad, because a firmware build can take 6Gi and 4 cores on a sled while
  the cluster runs on three sleds; requests do not reserve that headroom
- Bad, because the collector on Forge now depends on a cluster
  LoadBalancer that exposes the unauthenticated dashboard to Forge's
  address
- Bad, because YAML edits move from VS Code over SSH on Forge to the
  dashboard's editor (or `kubectl exec`) until the YAMLs are in git

## Pros and Cons of the Options

### Leave ESPHome on Forge

- Good, because nothing moves
- Bad, because it is against the 2026-11-25 direction for Forge

### Cluster pod on eth0 only

- Good, because it needs no VLAN 30 address
- Bad, because mDNS discovery and status do not cross the router, so the
  dashboard would show every device offline unless each YAML pins an address
- Bad, because OTA traffic would be masqueraded to the sled address

### Cluster pod with vlan30

- Good, because it matches ADR 0007, 0008 and 0018
- Bad, because it uses one more static VLAN 30 address
