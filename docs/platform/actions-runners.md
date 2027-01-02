# Actions runners

Self-hosted GitHub Actions runners for private repositories that run out
of GitHub-hosted minutes. The controller and the scale sets are
namespace `actions-runner-system`. Charts are
`ghcr.io/actions/actions-runner-controller-charts/gha-runner-scale-set-controller`
and `gha-runner-scale-set`, both tag `0.15.1`.

| Piece | Name | What it does |
| --- | --- | --- |
| Controller | HelmRelease `gha-runner-scale-set-controller` | Installs the scale-set CRDs and the controller. Service account `gha-rs-controller` |
| Scale set | HelmRelease `sam-tracker` | Repo `https://github.com/carpenike/sam-tracker`. `runs-on` name `sam-tracker-k8s`. `minRunners` 0, `maxRunners` 3 |
| Scale set | HelmRelease `sam-tracker-app-k8s` | Repo `https://github.com/carpenike/sam-tracker-app`. `runs-on` name `sam-tracker-app-k8s`. Same limits and mode as `sam-tracker` |
| Scale set | HelmRelease `va-acr-app-k8s` | Repo `https://github.com/carpenike/va-acr-app`. `runs-on` name `va-acr-app-k8s`. Runner `8` CPU / `8Gi` up to `16` CPU / `24Gi`, `maxRunners` 8, no container mode (see below) |
| Scale set | HelmRelease `atrium-k8s` | Repo `https://github.com/carpenike/atrium`. `runs-on` name `atrium-k8s`. Non-Nix jobs, shared limits |
| Scale set | HelmRelease `mcp-k8s` | Repo `https://github.com/carpenike/mcp`. `runs-on` name `mcp-k8s`. Non-Nix jobs. Runner `1` CPU / `2Gi` up to `4` CPU / `8Gi` |
| Scale set | HelmRelease `mcp-k8s-build` | Repo `https://github.com/carpenike/mcp`. `runs-on` name `mcp-k8s-build`. Nix and image jobs. Kata VM pods, privileged inside the guest (ADR 0011). Runner `2` CPU / `4Gi` up to `8` CPU / `16Gi`, `maxRunners` 2 |
| Scale set | HelmRelease `schoolhouse-k8s-build` | Repo `https://github.com/carpenike/schoolhouse`. `runs-on` name `schoolhouse-k8s-build`. The image build. Same Kata VM pods and limits as `mcp-k8s-build` |
| Scale set | HelmRelease `lading-k8s` | Repo `https://github.com/carpenike/lading`. `runs-on` name `lading-k8s`. Lint and tests. Shared limits, no Docker |
| Scale set | HelmRelease `lading-k8s-build` | Repo `https://github.com/carpenike/lading`. `runs-on` name `lading-k8s-build`. The image build. Same Kata VM pods and limits as `mcp-k8s-build` |
| Scale set | HelmRelease `esphome-config-k8s` | Repo `https://github.com/carpenike/esphome-config`. `runs-on` name `esphome-config-k8s`. `esphome config` only, no container mode. Same limits as `hass-config-k8s` |
| Scale set | HelmRelease `hass-config-k8s` | Repo `https://github.com/carpenike/hass-config`. `runs-on` name `hass-config-k8s`. `check_config` only, no container mode. Runner `500m` / `1Gi` up to `2` CPU / `4Gi` |
| Scale set | HelmRelease `network-config-k8s` | Repo `https://github.com/carpenike/network-config`. `runs-on` name `network-config-k8s`. Runner `250m` / `512Mi` up to `1` CPU / `2Gi` |
| Scale set | HelmRelease `schoolhouse-k8s` | Repo `https://github.com/carpenike/schoolhouse`. `runs-on` name `schoolhouse-k8s`. Shared limits |
| Scale set | HelmRelease `whiskey-k8s` | Repo `https://github.com/carpenike/whiskey-whiskey-whiskey`. `runs-on` name `whiskey-k8s`. Runner `1` CPU / `2Gi` up to `4` CPU / `8Gi` |
| Scale set | HelmRelease `stemma-k8s` | Repo `https://github.com/carpenike/stemma`. `runs-on` name `stemma-k8s`. dind for its `postgres:16` service container. Same limits as `sam-tracker` |
| Scale set | HelmRelease `stemma-k8s-build` | Repo `https://github.com/carpenike/stemma`. `runs-on` name `stemma-k8s-build`. The image build (`.github/workflows/image.yml`). Same Kata VM pods and limits as `mcp-k8s-build` |
| Secret | ExternalSecret `actions-runner-controller` | One GitHub App credential, read by every scale set |

Runners are ephemeral. A pod takes one job and is deleted. That is the
scale-set default. There is no idle pool: `minRunners` is 0.

All the scale sets are one Flux Kustomization. It depends on the controller
and on external-secrets. Nothing depends on it. A missing 1Password item
leaves that Kustomization unready and leaves the controller Ready.

The chart values that the scale sets share live in
`kubernetes/apps/actions-runner-system/gha-runner-scale-set/app/scale-set`.
The `*-k8s-build` overlays also include the `build` component: Kata VM
pods, a privileged runner and dind inside the guest, a `/nix` emptyDir, and
dind's layers on a memory-backed emptyDir (ADR 0011). The Docker socket
volume (`dind-sock`) is memory-backed too: Kata 4.x shares a default emptyDir
over virtio-fs as a separate mount per container, and a unix socket bound in
one is refused in the other. A tmpfs in the guest is one mount for both.
Each repository is a Kustomize overlay that sets the HelmRelease name,
`githubConfigUrl`, and `runnerScaleSetName`. The shared values set
`githubConfigSecret` to `actions-runner-controller`.

## Policy

Runners execute workflow code on the home network. They are for private
repositories that have used up GitHub-hosted minutes.

Do not register a public repository. A pull request from a fork of a
public repository runs the fork's workflow, and that code would run here.
`nix-config` stays on GitHub-hosted runners for that reason. A new private
repository gets its own scale set. It uses this GitHub App when the
installation includes that repository.

These repositories are on the personal account `carpenike`, not an
organization. Each scale set is repo-scoped, so one cannot serve several
repositories. Installation `175991169` must include a repository before
its scale set can register. `githubConfigUrl` is that repository's URL, as
in the table above.

## Network policy

CiliumNetworkPolicy `runner-egress` selects runner pods by the label
`actions-ephemeral-runner: "True"`, which ARC sets on runner pods only.
They may reach cluster DNS (`kube-dns`, port 53) and public IPv4. Egress
to `10.0.0.0/8`, `100.64.0.0/10`, `169.254.0.0/16`, `172.16.0.0/12`, and
`192.168.0.0/16` is denied. That covers the node LAN, the router's LAN
address, the LoadBalancer pool, the pod and service networks, and the
Kubernetes API. The cluster has IPv6 off.

Listeners and the controller are not selected, so they keep Kubernetes API
access. Service containers on a dind runner share the pod's network, so the
same egress rule applies to them.

A public address is still reachable. That includes this network's own
WAN address and anything published through it. If a job needs something on
the LAN, add a narrow rule to this policy for that address and port.

## Container mode

`containerMode.type` is `dind` on `sam-tracker`, `sam-tracker-app` and `stemma-k8s`.
`sam-tracker` `.github/workflows/tests.yml` starts a `postgres:17` service container,
and that needs a Docker daemon in the runner pod. `sam-tracker-app` uses
the same mode. `stemma` `.github/workflows/ci.yml` starts a `postgres:16`
service container the same way. The chart adds a privileged `docker:dind` sidecar
(on Kubernetes 1.29 and newer it is an init container with
`restartPolicy: Always`) and sets `DOCKER_HOST` on the runner. The
runner image stays `ghcr.io/actions/actions-runner:2.338.2`.

`va-acr-app`, `atrium-k8s`, `esphome-config-k8s`, `hass-config-k8s`, `mcp-k8s`,
`network-config-k8s`, `schoolhouse-k8s`, and `whiskey-k8s` have no container mode. Their overlays
remove `containerMode`, so the chart adds no dind sidecar and the runner
pod is not privileged. Their jobs start no service containers or Docker
builds. If one later needs Docker, set `containerMode.type: dind` in that
overlay.

`mcp-k8s-build` runs `mcp`'s Nix job and its image build. Every pod is a
Kata VM (`runtimeClassName: kata-qemu`). Its runner container and dind
sidecar are privileged, but only inside the guest: the `kata-qemu` handler
sets `privileged_without_host_devices = true`, so they get no host devices
and do not share the host kernel. ADR 0011 records the decision. No
`/dev/kvm` reaches the guest, so a NixOS VM test cannot run there. A
`/nix` emptyDir (`40Gi`) holds the job's Nix store.

The Nix jobs in `atrium` have no scale set yet. The same Kata pattern fits
them when they need one.

The runner image is not the GitHub-hosted Ubuntu image. It has
passwordless `sudo`, `git`, `curl`, `jq`, and the system `python3`, but
no `pip`, and Ubuntu's Python is externally managed. So a workflow that
runs `python3 -m pip install` on GitHub-hosted runners needs
`astral-sh/setup-uv` or a uv-managed Python instead, and `apt-get
install` needs `sudo apt-get update` first. The `va-acr-app` opt-in pull
request makes those two changes.

The tool cache is at `/opt/hostedtoolcache`, as on GitHub-hosted runners.
The shared `scale-set` component sets `RUNNER_TOOL_CACHE` to that path on
the runner container and mounts an `emptyDir` there. The default would be
`/home/runner/_work/_tool`. `actions/setup-python` interpreters have a
RUNPATH of `/opt/hostedtoolcache/Python/<version>/x64/lib`, so from any
other path they find `libpython` only through the `LD_LIBRARY_PATH` that
setup-python exports. A subprocess started with a minimal environment
then exits 127. `mcp` has several of those, in tests and in
`scripts/atrium_artifacts.py`.

The runner image ships `/home/runner` as mode `777`. The shared
component's runner command runs `chmod 0755 /home/runner` and then execs
`/home/runner/run.sh`. GitHub-hosted runners have no world-writable home.
`mcp`'s Hermes interoperability lane keeps private state under the job
workspace and refuses it when any ancestor is group- or world-writable
without the sticky bit.

Overlays that add runner environment variables append with
`path: .../containers/0/env/-`. An `add` on `.../env` would replace the
whole list and drop `RUNNER_TOOL_CACHE`.

`va-acr-app` runs `pytest -n auto`. pytest-xdist counts the node's CPUs,
not the pod's `16` CPU limit, so the overlay sets
`PYTEST_XDIST_AUTO_NUM_WORKERS=24` on the runner container: 1.5 workers per
CPU, because at one per CPU the tests left about 40% of the CPUs idle.
That repository's CI also sets the count from the pod's cgroup `cpu.max`.
`python-windows` in that repository runs on `windows-latest` and stays on
GitHub-hosted runners.

The namespace `actions-runner-system` is labeled
`pod-security.kubernetes.io/enforce: privileged`, and the same value for
audit and warn. Baseline is the cluster default. The dind sidecar is
why this namespace is privileged.

Requests and limits: `sam-tracker` and `sam-tracker-app` runner `500m` /
`1Gi` up to `2` CPU / `4Gi`. The memory limit is `4Gi` so the runner and a
Postgres service container fit. `va-acr-app-k8s` requests `8` CPU / `8Gi`
and limits `16` CPU / `24Gi`, for 24 pytest-xdist workers. The request
spreads concurrent test pods across the nodes. Memory peaked at 8.6 GiB with
12 workers and grows about 0.3 GiB per worker. The
others are in the table above, or use the `sam-tracker` values. The
listener is `50m` / `64Mi` up to `200m` / `256Mi`. The controller is
`50m` / `128Mi` up to `200m` / `256Mi`.

## GitHub App

Create the app on the `carpenike` account. Settings, Developer settings,
GitHub Apps, New GitHub App.

- GitHub App name: something you will recognize, for example `holthome-arc`
- Homepage URL: `https://github.com/carpenike/sam-tracker`
- Webhook: leave Active unchecked. The scale set polls GitHub. It does not receive webhooks
- Repository permissions: Administration, Read and write. Metadata, Read-only, which GitHub selects on its own
- Where can this GitHub App be installed: Only on this account
- Create the app
- On the app page, note the App ID
- Generate a private key and download the `.pem` file. That file is the whole private key, including the `BEGIN` and `END` lines
- Install App. Choose Only select repositories, and select the private repositories that will have a scale set
- After install, the browser URL is `https://github.com/settings/installations/<installation id>`. The number at the end is the installation ID. This cluster uses installation `175991169`

A PAT is not used.

## 1Password

Vault `k8s-secrets`, id `h3aojtbptukuxixo5ysdco7r6u`. Item
`actions-runner-controller`. The item is in the vault. An older 2023
duplicate was renamed, and the private key was rewrapped.

| 1Password field | Secret key | Value |
| --- | --- | --- |
| `github_app_id` | `github_app_id` | App ID, as digits |
| `github_app_installation_id` | `github_app_installation_id` | Installation ID, as digits |
| `github_app_private_key` | `github_app_private_key` | Entire PEM |

The ExternalSecret uses `remoteRef.key: actions-runner-controller/<field>`.
Both charts are pointed at the Secret by name (`githubConfigSecret:
actions-runner-controller`) and neither creates that Secret.

## Opting in

In `.github/workflows` on `sam-tracker`, set the job's runner:

```yaml
runs-on: sam-tracker-k8s
```

On `sam-tracker-app`:

```yaml
runs-on: sam-tracker-app-k8s
```

On any other repository, use its `runs-on` name from the table above,
for example:

```yaml
runs-on: va-acr-app-k8s
```

Jobs that omit it stay on GitHub-hosted runners. This repository does not
change those repositories' workflows.
