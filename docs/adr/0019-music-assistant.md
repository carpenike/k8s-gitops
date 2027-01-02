---
status: proposed
date: 2026-11-30
decision-makers: Ryan Holt
---

# Music Assistant on the Talos cluster

## Context and Problem Statement

Music Assistant runs on Forge as nixpkgs' `services.music-assistant`, a
native unit with host networking. It finds players by mDNS and SSDP,
drives the Sonos speakers, and serves the rendered audio on `8097`. Home
Assistant's `music_assistant` integration uses its API on `8095`. Since
ADR 0018, Home Assistant runs in the cluster and reaches Forge's `8095`
through a firewall rule that admits the sled addresses.

The owner decided on 2026-11-25 that Forge keeps only iGPU workloads and
monitoring. Music Assistant uses neither. Forge chose a native unit partly
because a bridged container would need host or macvlan networking for
discovery. The cluster has that macvlan: ADR 0007's `vlan30` attachment.

Forge reaches the speakers from its VLAN 30 leg (`10.30.0.30/16` on
`wireless`). The Sonos players are wireless clients on VLAN 30 since
SonosNet was turned off on 2026-11-25. The two rack amps are wired and
were the SonosNet bridge for the same household, so they are expected on
the same L2 network; the cutover pre-checks confirm it from Forge's
neighbour table. Home Assistant has `net1` on VLAN 30 at `10.30.0.32`.

## Decision Drivers

- Players discover the server and fetch audio on VLAN 30, without
  `hostNetwork`
- The URL the server advertises is one Home Assistant can reach without
  the gateway login (Home Assistant reconnects to it)
- One server identity: the copied `settings.json` keeps the `server_id`
  Home Assistant's config entry is bound to
- The same release Forge runs, so the library database needs no migration
  at cutover
- No secret in this repository. Provider credentials stay inside
  Music Assistant's own encrypted settings

## Considered Options

- Leave Music Assistant on Forge
- `hostNetwork` on a sled
- Multus `vlan30` at `10.30.0.33/16`, a Ceph volume for `/data`
- Cilium only, with a LoadBalancer for `8095` and `8097`

## Decision Outcome

Chosen option: "Multus `vlan30` at `10.30.0.33/16`, a Ceph volume for
`/data`", because it is the pattern Home Assistant and Scrypted already
use, and it puts the server on the speakers' L2 network as Forge's VLAN 30
leg did.

Namespace `home-automation`, next to Home Assistant, one `app-template`
release, `replicas: 0`, `Recreate`. Image
`ghcr.io/music-assistant/server` 2.10.6 by digest: the release
nixpkgs-unstable builds at the revision Forge's flake pins. The image
keeps data in `/data` and the cache in `/data/.cache`, the same layout as
Forge's `/var/lib/music-assistant`. It runs as `568`; the image supports
non-root. The YouTube Music PO-token server
(`brainicism/bgutil-ytdlp-pot-provider` 2.0.2, Forge's digest) is a
sidecar on `127.0.0.1:4416`, the address the copied provider config
already holds.

The address is `10.30.0.33/16`, the next one after Scrypted (`.31`) and
Home Assistant (`.32`), outside the DHCP pool `10.30.100.0/24`. An init
container puts `10.30.0.0/16` back on `net1` after `sbr`, as for Home
Assistant. A second init container, from the Music Assistant image, does
what Forge's `preStart` did: it pins `core.webserver.base_url` to
`http://10.30.0.33:8095` and `bind_port` to `8095`, and pins
`core.streams.publish_ip` to `10.30.0.33`, so stream URLs name the VLAN 30
address and not the pod address. It also refuses to start without a
`settings.json`, so an empty volume cannot come up as a new server.

Home Assistant's config entry moves from `http://10.20.0.30:8095` to
`http://10.30.0.33:8095`. Both pods are on VLAN 30, so that traffic is
on-link between the two macvlan interfaces. The web UI is
`music.${SECRET_DOMAIN}` on `envoy-internal`, label `app`: Music
Assistant's own login is the only one.

No LoadBalancer. Every player and Home Assistant is on VLAN 30.

### Consequences

- Good, because Forge stops running Music Assistant and its PO-token
  container, and the `8095` firewall opening for the sleds goes away
- Good, because discovery and streaming stay on the speakers' VLAN, as on
  Forge
- Bad, because `8095` and `8097` on `net1` are outside Cilium. Anything on
  VLAN 30 (wireless clients) can reach them. On Forge, `8097` was open to
  the LAN and `8095` only to the sleds. The API keeps Music Assistant's
  token login
- Bad, because the web UI loses Forge's second gate (Pocket ID group
  `home` in front of Music Assistant's login). The route is internal only
- Bad, because a player on a VLAN other than 30 would need routed access to
  `10.30.0.33:8097`, which this record does not add
- Bad, because a chassis failure now takes music down with the rest of the
  house's automation

## Pros and Cons of the Options

### Leave Music Assistant on Forge

- Good, because nothing moves
- Bad, because the owner is retiring Forge's general services, and Home
  Assistant would keep a dependency on Forge

### hostNetwork

- Good, because it needs no second interface
- Bad, because the sled address is on VLAN 20, and the speakers are on
  VLAN 30, with no mDNS reflector between them

### Multus vlan30

- Good, because it is the attachment and route fix Home Assistant and
  Scrypted already run
- Good, because the stream publish address can be pinned to one VLAN 30
  address
- Bad, because the replica count is a manual edit at cutover

### Cilium only with a LoadBalancer

- Good, because Cilium policy would filter `8095` and `8097`
- Bad, because a LoadBalancer address is on VLAN 20 and multicast
  discovery does not cross to VLAN 30
