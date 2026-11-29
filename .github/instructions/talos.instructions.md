---
description: Talos and topf rules
applyTo: "talos/**,cluster.example.toml"
---

# Talos

- `talos/topf.yaml` is the node inventory. Patches in `talos/all/` apply to every node. Patches in `talos/control-plane/` apply to control-plane nodes.
- Node addresses are the v1 bare-metal hosts on `10.20.0.0/16` (`10.20.10.20`–`10.20.10.23`). The API VIP `10.20.10.10` is new and must be confirmed free. Do not commit MACs, disk serials, or a Talos secrets bundle.
- `ens1f0.30` is the VLAN 30 subinterface and the Multus macvlan master. Leave it without an address. Do not assign the sleds an address on `10.30.0.0/16`.
- VLAN 30 must not install an IPv6 default route (`all/23-vlan30-ipv6-defrtr.yaml`). Keep `discard_unpacked_layers = false` (`all/40-cri-spegel.yaml`) so Spegel can serve layer blobs.
- Control-plane nodes are schedulable. Do not put the control-plane taint back.
- `schematicId` in `topf.yaml` is the Image Factory id for `talos/schematic.yaml`. Do not replace it with zeros.
- Do not run `topf secrets` and commit the result. The bundle is a cluster credential.
- Do not copy kernel arguments that disable CPU mitigations or AppArmor from the archived tree.
