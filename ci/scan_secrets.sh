#!/bin/sh
# Looks for passwords, keys and tokens in the files and in the whole history
# (PIPELINE-10): scan_secrets.sh PATH_TO_GITLEAKS
set -eu
gitleaks=$1
options="--config ci/gitleaks.toml --ignore-gitleaks-allow --redact --verbose --no-banner"

"$gitleaks" dir $options .

# gitleaks reports success when git fails, so check what it has looked at.
if [ "$(git rev-parse --is-shallow-repository)" != false ]; then
  echo "The history is not complete." >&2
  exit 1
fi
log=$(mktemp)
# -m: also what a merge commit itself adds.
status=0
"$gitleaks" git $options --no-color --log-opts="--full-history -m HEAD" . >"$log" 2>&1 || status=$?
cat "$log"
if [ "$status" -ne 0 ]; then
  exit "$status"
fi
if grep -qE ' (ERR|FTL) ' "$log" || ! grep -qE ' [1-9][0-9]* commits scanned' "$log"; then
  echo "The history was not scanned." >&2
  exit 1
fi
