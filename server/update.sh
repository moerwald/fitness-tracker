#!/usr/bin/env bash
# The newest version of main (HOST-7): fitness-tracker-update. The data is on a
# volume and is not touched. Until the app is rebuilt, the old one keeps running.
set -euo pipefail

REPO=$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)
# shellcheck source=server/common.sh
source "$REPO/server/common.sh"

main() {
  [[ $# == 0 ]] || die "This command takes no arguments."
  require_root
  cd "$REPO"
  local host version
  host=$(configured_host)
  [[ -n $host ]] || die "This server is not set up yet: run server/setup.sh. Nothing changed."

  say "Getting the newest version of main"
  local unchanged="Nothing changed, the app keeps running." changed ahead
  # Before the checkout: it must not mix with, or drop, work done on this server.
  changed=$(git status --porcelain --untracked-files=no) ||
    die "git cannot read $REPO (see above). $unchanged"
  [[ -z $changed ]] ||
    die "Files in $REPO were changed here (see 'git status'). Undo the changes first. $unchanged"
  git fetch --quiet origin main ||
    die "Could not get the code from GitHub (see above). $unchanged"
  local -a here=(HEAD)
  ! git show-ref --quiet --verify refs/heads/main || here+=(main)
  ahead=$(git rev-list "${here[@]}" --not origin/main) ||
    die "git cannot compare with origin/main (see above). $unchanged"
  [[ -z $ahead ]] ||
    die "$REPO has commits that are not in origin/main (see 'git log ${here[*]} --not origin/main'). $unchanged"
  git checkout --quiet -B main origin/main ||
    die "Could not switch to the newest code (see above). $unchanged"
  version=$(git log -1 --format='%h %s')

  say "Building $version"
  # --no-cache: also takes the security fixes of the system in the image.
  docker compose build --pull --no-cache || {
    # A full disk must not make the next try fail too. The images stay.
    docker builder prune --all --force >/dev/null || true
    die "The build failed. The OLD version keeps running, with your data."
  }

  say "Starting"
  docker compose up --detach ||
    die "Could not start the new version. Check it: docker compose ps; your data is kept."
  wait_for_app "$host" || {
    docker compose logs --tail 50 app
    die "The new version does not answer (log above). Your data is kept."
  }
  # Old images and the build cache would fill the disk.
  docker image prune --force >/dev/null || true
  docker builder prune --all --force >/dev/null || true
  say "Updated. The app runs $version and answers."
  backup_warning
}

# In one piece: the update replaces this file while it runs.
{
  main "$@"
  exit
}
