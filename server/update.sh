#!/usr/bin/env bash
# fitness-tracker-update: the newest server files from main and the newest
# published version of the app, at once (HOST-20). fitness-tracker-version: what
# runs. The night does the second half only, without new files (HOST-21).
set -euo pipefail

REPO=$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)
# shellcheck source=server/common.sh
source "$REPO/server/common.sh"

# The code of main, into this folder. Only these scripts run from it.
get_code() {
  say "Getting the newest version of main"
  # Not under a running update, which reads these files.
  lock
  local unchanged="Nothing changed, the app keeps running." changed ahead
  # Before the checkout: it must not mix with, or drop, work done on this server.
  changed=$(git status --porcelain --untracked-files=no) ||
    die "git cannot read $REPO (see above). $unchanged"
  [[ -z $changed ]] ||
    die "Files in $REPO were changed here (see 'git status'). Undo the changes first. $unchanged"
  # Before the checkout moves: what an app built here was built from.
  if ! runs_published_image && [[ ! -f ${FITNESS_TRACKER_STATE_DIR:-/var/lib/fitness-tracker}/built ]]; then
    note_built
  fi
  timeout 300 git fetch --quiet origin main ||
    die "Could not get the code from GitHub (see above). $unchanged"
  local -a here=(HEAD)
  ! git show-ref --quiet --verify refs/heads/main || here+=(main)
  ahead=$(git rev-list "${here[@]}" --not origin/main) ||
    die "git cannot compare with origin/main (see above). $unchanged"
  [[ -z $ahead ]] ||
    die "$REPO has commits that are not in origin/main (see 'git log ${here[*]} --not origin/main'). $unchanged"
  git checkout --quiet -B main origin/main ||
    die "Could not switch to the newest code (see above). $unchanged"
  git log -1 --format='Server files from %h %s'
  unlock
}

main() {
  require_root
  cd "$REPO"
  if [[ ${0##*/} == fitness-tracker-version ]]; then
    update_step version
    return
  fi
  [[ $# == 0 ]] || die "This command takes no arguments."
  [[ -n $(configured_host) ]] ||
    die "This server is not set up yet: run server/setup.sh. Nothing changed."
  if [[ -z ${FITNESS_TRACKER_NEW_SCRIPTS:-} ]]; then
    get_code
    # Go on with the new scripts.
    FITNESS_TRACKER_NEW_SCRIPTS=1 exec bash "$REPO/server/update.sh"
  fi
  install_server_files
  update_step recover || true
  if backup_configured; then
    say "Backup"
    "$REPO/server/backup.sh" now || {
      ! update_pending ||
        die "The backup failed, and an update is not finished (see above). The app may be stopped."
      die "The backup failed (see above), so nothing was installed. The app keeps running."
    }
  else
    backup_warning
    echo "This update goes on without one. The night installs no update without a backup."
  fi
  say "The newest published version"
  update_step now || die "The update is not complete, see above."
  say "Done. fitness-tracker-version shows what runs."
}

# In one piece: the update replaces this file while it runs.
{
  main "$@"
  exit
}
