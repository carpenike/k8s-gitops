#!/usr/bin/env bash
# Fail if an ExternalSecret manifest under kubernetes/ uses a refresh timer
# instead of refreshPolicy: OnChange. A timer reads every field from
# 1Password on every tick, and 1Password limits the whole account to 1,000
# reads a day (docs/platform/external-secrets.md, "Rules"). Generator-backed
# ExternalSecrets that need a timer are set in a HelmRelease post-renderer,
# which this check does not read.

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
status=0

while IFS= read -r -d '' file; do
  if grep -qE '^kind: ExternalSecret$' "${file}" &&
    grep -nE '^  refreshInterval:' "${file}" >/dev/null; then
    grep -nE '^  refreshInterval:' "${file}" | while IFS= read -r line; do
      echo "${file#"${ROOT}"/}:${line%%:*}: use refreshPolicy: OnChange, not refreshInterval" >&2
    done
    status=1
  fi
done < <(find "${ROOT}/kubernetes" -name '*.yaml' -print0)

exit "${status}"
