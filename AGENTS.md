# Agent instructions

This file is the canonical instruction set for AI coding agents in this
repository. `CLAUDE.md` and `.github/copilot-instructions.md` point here.
Path-scoped supplements live in `.github/instructions/` and use `applyTo`,
the pattern described in hve-core's `.github/instructions/README.md`.

## How work is split

A person, or an agent acting as the spec writer, records the change in a
pull request and, when it is an architectural choice, in `docs/adr/`.
Copilot or Claude Code implements that spec in a pull request. Agents do
not apply manifests to a cluster, do not generate age or Talos secrets, and
do not check the human-review box in the pull request template. That split
matches the hve-core line "AI carries the rules, humans keep the judgment"
(`README.md` of microsoft/hve-core) and the research-plan-implement-review
sequence in hve-core `docs/rpi/README.md`.

## What this repo is

Public GitOps for a four-node Talos cluster: three schedulable control
planes and one worker. Flux runs via the Flux Operator. The desired state
is `kubernetes/apps`. `archive/talos-v1` is the previous tree, frozen. Do
not restore it onto this branch.

Read `docs/architecture.md` and `docs/deviations.md` before adding a
component. The component list and versions are in `docs/architecture.md`.
If the plan and this tree disagree, the plan wins and the tree should be
updated in a pull request.

## Hard rules

- The GitHub repository is public. Do not commit secrets, tokens, age
  private keys, Talos secret bundles, kubeconfigs, tunnel credentials, or
  internal hostnames. The node LAN `10.20.0.0/16` and the LoadBalancer
  range `10.45.0.0/16` are the recorded plan. The cluster zone is
  `holthome.net`. Public service zones are `warwed.com`, `eatontarget.app`,
  `ryanholt.net`, `whiskeywhiskeywhiskey.org`, and `stefanieholt.com`. MACs,
  the BMC map, and the boot-disk selector are the 27 Oct 2026 preflight.
  Passwords stay out of git. See `docs/architecture.md` and ADR 0004.
- SOPS personal access is the YubiKey fingerprint in `.sops.yaml`. Do not
  generate or commit an age private key. See `docs/platform/sops.md`.
- Site-specific values stay as the placeholders in `docs/history/placeholders.md`
  and `cluster.example.toml`.
- Do not generate an age key, a deploy key, or a webhook token and commit
  the result. Bootstrap commands in `bootstrap/README.md` are run by a
  person, on a workstation, with values that never enter git.
- Do not point Flux at a live cluster from CI. Workflows install nothing
  and use no GitHub secrets. Four exceptions: `hermes-screen-image.yaml`,
  `hermes-agent-image.yaml`, `hindsight-image.yaml` and
  `openproject-mcp-image.yaml` build `images/hermes-screen`,
  `images/hermes-agent`, `images/hindsight` and `images/openproject-mcp` and
  push them to `ghcr.io/carpenike` with the built-in `GITHUB_TOKEN`
  (`packages: write`). They deploy nothing; manifests pin the pushed
  digests.
- Pin image and chart tags. Renovate is the updater. Do not use `latest`.
- Cilium is the primary CNI. Multus is the meta-plugin in front of it
  for a second interface (ADR 0007). Do not add another primary CNI.
  One HTTP gateway (Envoy Gateway), one block store (Rook-Ceph), one
  secrets operator (External Secrets). Do not add the overlapping
  pieces called out in `docs/history/lessons-from-v1.md`.

## Layout

```text
kubernetes/apps/<namespace>/<app>/ks.yaml
kubernetes/apps/<namespace>/<app>/app/helmrelease.yaml
kubernetes/apps/<namespace>/<app>/app/ocirepository.yaml
talos/topf.yaml
talos/all/                 patches for every node
talos/control-plane/       patches for control-plane nodes
bootstrap/helmfile/        first install, before Flux syncs the repo
docs/architecture.md       what runs, and why it is shaped this way
docs/platform/             shared services: ingress login, secrets, Postgres
docs/apps/                 one guide per application
docs/adr/                  decisions
docs/history/              records of the build and the moves from Forge
kubernetes/examples/       not reconciled
```

`kubernetes/apps` has no root kustomization. The Flux instance sync path
is that directory, and kustomize-controller includes each child that has a
`kustomization.yaml`.

## Grok routines

When Ryan pastes a Grok bot's routine handoff (a public spec, a private
block, and what can't move), follow
`.github/instructions/hermes-routines.instructions.md`. The routine goes
into the bot's `routines.yaml`, and the private block goes to 1Password,
never into git. For Claude Code, `.claude/skills/graduate-grok-routine`
points to the same file; it holds no rules of its own.

## Checks

From a workstation with the tools in `mise.toml` installed:

```sh
bash scripts/validate.sh
```

CI runs the same steps in `.github/workflows/validate.yaml`: yamllint,
kubeconform, a check that any `*.sops.yaml` is encrypted, a doc link
check, helm template, gitleaks on the working tree, and
`renovate-config-validator` for Renovate 44.188.2.

`scripts/check-doc-links.sh` fails on a relative Markdown link or
`#anchor` that does not resolve, and on any `docs/<name>.md` path named in
a manifest, script or prompt that does not exist. Renaming a doc or a
heading means fixing every mention in the same pull request. A `docs/`
path that belongs to another repository goes in the `EXTERNAL_DOCS` list
at the top of that script.

kubeconform checks the HelmRelease objects, not their `spec.values`.
`scripts/helm-template.sh` builds each Flux Kustomization, applies its
postBuild substitution with the values in
`kubernetes/components/sops/cluster-secrets.yaml` (`flux envsubst
--strict`, so an undefined `${VAR}` fails), pulls each chart from its
OCIRepository or HelmRepository, and runs `helm template` on the values. A
value the chart's `values.schema.json` rejects fails here instead of at
`helm upgrade` in the cluster.

## What was adopted from hve-core

Adopted, and cited so it is not invented:

- Canonical-style repo instructions, here, with
  `.github/copilot-instructions.md` deferring to them. hve-core itself uses
  `.github/copilot-instructions.md` as the long file. This repo inverts
  that because `AGENTS.md` is the canonical file.
- `.github/instructions/*.instructions.md` with `applyTo` frontmatter
  (`.github/instructions/README.md`).
- ADR headings from MADR v4.0.0, which hve-core vendors in
  `.github/instructions/project-planning/adr-standards.instructions.md`.
  Records live in `docs/adr/` rather than hve-core's `docs/planning/adrs/`.
- Pull request template with a human review checkbox agents must not tick
  (priority rules in hve-core `.github/copilot-instructions.md`).
- gitleaks on the default ruleset (`.gitleaks.toml` extends the built-in
  rules, the same idea as hve-core's `.gitleaks.toml`). The workflow scans
  the working tree, not full history, because history is retained on
  purpose.
- The research, plan, implement, review sequence for non-trivial edits
  (`docs/rpi/README.md`), without the RPI agent or tracking folders.

Not adopted: the VS Code extension, `plugin.json`, skills, custom agents,
evals, PowerShell validators, Docusaurus, and `.copilot-tracking/`. hve-core
describes itself as a pattern source rather than a dependency. This repo
copies the patterns above and does not submodule it.
