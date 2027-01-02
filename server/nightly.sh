#!/usr/bin/env bash
# The nightly job (docs/plans/0007-hosting.plan.md), started by
# fitness-tracker-nightly.timer. By hand: systemctl start fitness-tracker-nightly
# First the backup, then the update: no backup, no update (HOST-19).
set -euo pipefail

REPO=$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)
# shellcheck source=server/common.sh
source "$REPO/server/common.sh"

night() {
  # An interrupted update may have left the app stopped.
  update_step recover || true
  local code=0
  "$REPO/server/backup.sh" now || code=$?
  if ((code)); then
    echo "No backup, so no update in this night."
    update_step clean || true # old kept data goes all the same
    return "$code"
  fi
  update_step night
}

# In one piece: a later update of the app replaces this file while it runs.
{
  night
  exit
}
