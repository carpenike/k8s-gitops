# Talos

`topf` renders machine config from `topf.yaml` plus the patches in `all/`
and `control-plane/`. Files ending in `.tpl` are Go templates; topf renders
those per node.

## First boot

Redfish virtual media is unlicensed on these sleds, so the first boot is a
USB stick or the iKVM virtual drive loaded with the metal ISO for schematic
`546ddf49f4f92f44c15fbeff45e07c984cf7626a2d5d080fb14d0727ecf78ba4`
(`talos/schematic.yaml`: `siderolabs/intel-ucode`, `siderolabs/nut-client`,
and `siderolabs/kata-containers`).

```text
factory.talos.dev/metal-iso/546ddf49f4f92f44c15fbeff45e07c984cf7626a2d5d080fb14d0727ecf78ba4:v1.14.5
```

The ISO installs onto the Samsung SSD 870 (500GB class). The three 960GB
SSDs are Ceph disks and are not install targets. The boot WWIDs for all four sleds are
in `topf.yaml`.

## Disk encryption

`encryptDisk` is `false` for all four sleds. The planned LUKS2 `nodeID` key
does not work on these boards. There is no TPM (`No TPM chip found` on
sled-1, 27 Oct 2026). Worse, the SMBIOS machine UUID is
`00000000-0000-0000-0000-<BMC-MAC-ish>` (for example
`00000000-0000-0000-0000-0cc47ac6b500`), and Talos refuses to derive a
`nodeID` key from it: `machine UUID ... entropy check failed`. STATE then
never formats and the node never leaves boot. Encrypting needs a different
key provider (KMS, or a static key kept out of git), which is a decision for
the owner. Switching later means reinstalling. `all/60-encryption.yaml.tpl`
stays in the tree and is skipped while `encryptDisk` is false.

## NUT

Each sled runs `upsd` in the `nut-upsd` DaemonSet and polls the APC card
at `10.9.18.245` with `snmp-ups`. `upsmon` on that same host is a
secondary of `apc@127.0.0.1`. The UPS name is `apc`. The password is the
SOPS secret `nut-credentials`, not an environment variable and not a
1Password item.

`topf apply` from `talos/` resolves `data.upsmonPassword` in `topf.yaml`.
That needs `sops` and `vals` on PATH, and either `age.key` or the YubiKey.
Until the DaemonSet is up, `upsmon` retries the connection. That gap is
accepted. ADR 0005. The every-node patch is `all/80-nut-client.yaml.tpl`.

## Talos API for tuppr

`control-plane/10-talos-api.yaml` grants `os:admin` to Kubernetes service
accounts in `system-upgrade`. tuppr's chart asks for that role. Apply that
document to each control plane (`sled-0`, `sled-1`, `sled-2`). Workers do
not serve the aggregated API.

## VLAN 30

`all/20-network.yaml.tpl` adds `VLANConfig` `ens1f0.30` on the `lan0`
alias (kernel parent `ens1f0`). VLAN id 30, no address. That is the
wireless client network `10.30.0.0/16`, and it is the macvlan master for
`NetworkAttachmentDefinition/vlan30`. The port's untagged network stays
the server LAN. See `docs/platform/multus.md`.

`all/23-vlan30-ipv6-defrtr.yaml` sets
`net/ipv6/conf/ens1f0.30/accept_ra_defrtr=0` so VLAN 30 still gets IPv6
RAs and SLAAC, but does not install an IPv6 default route. IPv6 egress
stays on `lan0`. VLAN 30 IPv4 and Multus are unchanged. This repo does
not change the router or the switch. After apply, an existing RA default
on `ens1f0.30` may linger until it expires and should be dropped on the
node if it is still there.

The owner applies this machine config to each sled. If `ens1f0.30` does
not come up, reboot that sled. Each sled's switch port has to carry VLAN
30 tagged. Leave the native VLAN on the server LAN.

## Schematic changes

`schematicId` is the Image Factory id baked into `machine.install.image`
by `all/00-install.yaml.tpl`. tuppr's `TalosUpgrade` (chart 0.5.10) rolls
a node only when its running Talos version differs from
`spec.talos.version`. On that roll it keeps the schematic already
running on the node. Changing this id in git does not reboot anything,
and the next version bump will not pick up a new extension.

Adding or removing an extension is a same-version upgrade, one node at
a time, and each one reboots:

```text
talosctl upgrade --nodes <sled> --image factory.talos.dev/metal-installer/546ddf49f4f92f44c15fbeff45e07c984cf7626a2d5d080fb14d0727ecf78ba4:v1.14.5
```

`topf apply` updates the install image in machine config and does not
boot it. Leave that image and the running schematic in agreement before
the next tuppr version upgrade. tuppr refuses the roll when they differ.

## Spegel and containerd layers

`all/40-cri-spegel.yaml` is a `CRICustomizationConfig` named `spegel`
that sets `discard_unpacked_layers = false` on
`io.containerd.cri.v1.images`. Talos defaults that to true, which
discards compressed layer blobs after unpack and leaves Spegel unable
to serve them. Applying or updating the document restarts CRI; a node
reboot is not required. Images already on a node before the change do
not grow those blobs back until they are pulled again.

## Apply

`scripts/bootstrap-cluster.sh` is the install sequence. It refuses to run
without `--yes`. Do not run it from CI. `topf secrets` writes
`talos/secrets.sops.yaml`, which is gitignored. Encrypt that bundle with
sops. The age recipient is already in `.sops.yaml`. Do not commit `age.key`.
