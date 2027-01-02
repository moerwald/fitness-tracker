#!/usr/bin/env bash
# fitness-tracker-backup and fitness-tracker-restore on a server:
#   fitness-tracker-backup             one backup, at once
#   fitness-tracker-backup list        what the storage holds
#   fitness-tracker-backup configure   storage, public key, ping address
#   fitness-tracker-restore            put one back
# It takes no key and no address as an argument.
set -euo pipefail

REPO=$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)
# shellcheck source=server/common.sh
source "$REPO/server/common.sh"

main() {
  require_root
  cd "$REPO"
  local command=${1:-now}
  [[ ${0##*/} != fitness-tracker-restore ]] || command=restore
  [[ $# -le 1 ]] || die "Too many arguments."
  if [[ $command == restore ]]; then
    # Never at the same time as an update, and not on a half updated app.
    update_step recover || true
    lock_app
  fi
  # -B: no compiled files in the code folder.
  exec /usr/bin/python3 -B -m fitness_tracker.backup "$command" --docker
}

# In one piece: an update replaces this file while it runs.
{
  main "$@"
  exit
}
