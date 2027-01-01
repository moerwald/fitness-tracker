# shellcheck shell=bash
# What setup.sh and update.sh share.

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
