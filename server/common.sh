# shellcheck shell=bash
# What the scripts of a server share.

say() { printf '\n== %s\n' "$*"; }
die() {
  printf '\nSTOPPED: %s\n' "$*" >&2
  exit 1
}

require_root() {
  [[ $(id -u) == 0 ]] || die "Run this as root. Nothing changed."
}

# The value of FITNESS_TRACKER_HOST in .env, which compose.yaml reads.
configured_host() {
  [[ -f $REPO/.env ]] || return 0
  sed -n 's/^FITNESS_TRACKER_HOST=//p' "$REPO/.env" | tail -n 1
}

# Asks the app under the name of the server's address, as Tailscale Serve does.
# An app with another setting refuses that name.
wait_for_app() {
  local host=$1 page _
  for _ in $(seq "${APP_WAIT_SECONDS:-60}"); do
    if page=$(curl --fail --silent --noproxy '*' --max-time 5 \
      --header "Host: $host" http://127.0.0.1:8000/) &&
      [[ $page == *Fitness-Tracker* ]]; then
      return 0
    fi
    sleep 1
  done
  return 1
}

# As in fitness_tracker/backup.py.
backup_configured() {
  [[ -f ${FITNESS_TRACKER_BACKUP_CONFIG:-/etc/fitness-tracker/backup.json} ]]
}

# Held by whatever replaces the app or its data: as in fitness_tracker/update.py.
FT_LOCK=${FITNESS_TRACKER_LOCK:-/run/fitness-tracker.lock}
FT_LIB=/usr/local/lib/fitness-tracker

# The update of the app (fitness_tracker/update.py): night, now, recover, ...
update_step() (
  cd "$REPO" || exit 1
  # -B: no compiled files in the code folder.
  exec /usr/bin/python3 -B -m fitness_tracker.update "$@"
)

# Waits for a running update, then keeps others out until this script ends or
# runs "unlock".
lock() {
  exec 9>>"$FT_LOCK"
  flock -w 900 9 || die "An update or a restore is running. Try again later."
}

unlock() { exec 9>&-; }

update_pending() {
  [[ -e ${FITNESS_TRACKER_STATE_DIR:-/var/lib/fitness-tracker}/update.json ]]
}

# Before the app or its data is replaced. An update that is not finished would
# later put back older data over what comes now.
lock_app() {
  lock
  ! update_pending ||
    die "An update is not finished and could not be now (journalctl -u fitness-tracker-recover). Try again later."
}

# The number of commits that the app is built from, so that a night never puts an
# older published version in its place.
note_built() {
  local count state=${FITNESS_TRACKER_STATE_DIR:-/var/lib/fitness-tracker}
  count=$(git -C "$REPO" rev-list --count HEAD 2>/dev/null) || return 0
  install -m 700 -d "$state"
  echo "$count" >"$state/built"
}

# The app runs a published version that this server has installed.
runs_published_image() {
  grep -q '^FITNESS_TRACKER_IMAGE=' "$REPO/.env" 2>/dev/null
}

# What a server needs besides the code: cosign, the commands and the jobs.
install_server_files() {
  # Without it no update is installed, and the rest works.
  "$REPO/server/get_cosign.sh" "$FT_LIB" ||
    printf 'WARNING: cosign is missing, so no update gets installed. Run this again later.\n'
  ln -sfn "$REPO/server/update.sh" /usr/local/bin/fitness-tracker-update
  ln -sfn "$REPO/server/update.sh" /usr/local/bin/fitness-tracker-version
  ln -sfn "$REPO/server/backup.sh" /usr/local/bin/fitness-tracker-backup
  ln -sfn "$REPO/server/backup.sh" /usr/local/bin/fitness-tracker-restore
  local unit
  for unit in "$REPO"/server/*.service "$REPO"/server/*.timer; do
    sed "s|@REPO@|$REPO|" "$unit" >"/etc/systemd/system/${unit##*/}"
    chmod 644 "/etc/systemd/system/${unit##*/}"
  done
  systemctl daemon-reload
  systemctl enable --now fitness-tracker-nightly.timer fitness-tracker-recover.timer
}

backup_warning() {
  ! backup_configured || return 0
  printf '\nWARNING: NO BACKUP is configured. If this server breaks, the data is lost.\n'
  printf 'Run server/setup.sh again to set it up (README, Backup).\n'
}
