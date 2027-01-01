#!/usr/bin/env bash
# Sets up a server for the app (docs/specs/0007-hosting.spec.md, README). Run it
# as root on Ubuntu LTS. A second run is safe: each step looks at what is there.
# It takes no arguments. The only keys it asks for are those of the backup, which
# are typed without being shown.
#
# The firewall is closed only after a login with SSH through Tailscale was seen.
# Until then nobody can lose the way into the server. The backup comes after it.
set -euo pipefail

REPO=$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)
# shellcheck source=server/common.sh
source "$REPO/server/common.sh"

SSH_CONFIG=/etc/ssh/sshd_config.d/00-fitness-tracker.conf
SSH_PROOF=/tmp/fitness-tracker-ssh-test
FIREWALL_LOG=/var/log/fitness-tracker-firewall.log
# The account that logs in with SSH: with sudo, not root.
LOGIN_USER=${SUDO_USER:-root}

# Runs apt-get or dpkg. A new server may still be installing its own updates,
# and "apt-get update" and "dpkg" do not wait for their lock by themselves. Any
# other error stops at once.
when_free() {
  local log start=$SECONDS waiting=''
  log=$(mktemp)
  until DEBIAN_FRONTEND=noninteractive LC_ALL=C.UTF-8 "$@" 2>&1 | tee "$log"; do
    grep -qE 'Could not get lock|(frontend|database) lock was locked|database is locked' "$log" ||
      die "'$*' failed, see above."
    ((SECONDS - start < ${LOCK_WAIT_SECONDS:-600})) ||
      die "Another program still holds the lock of apt. Run this again later."
    [[ -n $waiting ]] || echo "Waiting for Ubuntu's own updates to finish (at most 10 minutes) ..."
    waiting=1
    sleep 2
  done
  rm -f "$log"
}

apt() {
  when_free apt-get "$@"
}

# Downloads to a file of its own first, so that an interrupted run leaves no
# half file behind.
download() {
  curl --fail --silent --show-error --location --retry 3 --output "$2.new" "$1"
  chmod 644 "$2.new"
  mv "$2.new" "$2"
}

check_system() {
  require_root
  local ID='' VERSION='' VERSION_ID='' VERSION_CODENAME=''
  # shellcheck source=/dev/null
  source /etc/os-release
  { [[ $ID == ubuntu && $VERSION == *LTS* ]] && dpkg --compare-versions "$VERSION_ID" ge 24.04; } ||
    die "This script is for Ubuntu LTS, 24.04 or newer. Nothing changed."
  CODENAME=$VERSION_CODENAME

  # Ubuntu's own Docker packages are in the way of Docker's. Their removal is
  # left to the user. dpkg-query fails for a package that it does not know.
  local conflicting
  conflicting=$(dpkg-query -W -f '${db:Status-Status} ${Package}\n' docker.io docker-compose \
    docker-compose-v2 docker-doc docker-buildx podman-docker 2>/dev/null |
    awk '$1 == "installed" { printf " %s", $2 }') || true
  [[ -z $conflicting ]] ||
    die "Docker packages of Ubuntu are installed. Remove them first (images and volumes stay): apt-get remove$conflicting . Then run this again. Nothing changed."
}

# Prints the lines of "Match" blocks that allow logins without a key. The test
# mode of sshd (-T) shows one user and address only. A block wins over the global,
# also "Match all". $1: a file, $2: not empty inside a block. An included file
# continues the block in which it is included.
match_passwords() {
  local file=$1 inside=$2 line key value pattern path
  local -a patterns
  [[ -f $file ]] || return 0
  while read -r line || [[ -n $line ]]; do
    line=${line//[$'\r"']/}
    read -r key value <<<"${line/=/ }"
    case ${key,,} in
      match) inside=1 ;;
      include)
        read -ra patterns <<<"$value"
        for pattern in "${patterns[@]}"; do
          [[ $pattern == /* ]] || pattern=/etc/ssh/$pattern
          for path in $pattern; do
            match_passwords "$path" "$inside"
          done
        done
        ;;
      passwordauthentication | kbdinteractiveauthentication | challengeresponseauthentication)
        [[ -z $inside || ${value,,} != yes* ]] || echo "$file: $line"
        ;;
    esac
  done <"$file"
}

require_no_password_exceptions() {
  local found
  found=$(match_passwords /etc/ssh/sshd_config '')
  [[ -z $found ]] ||
    die "A 'Match' block allows passwords for some users or addresses:
$found
Remove these lines, then run this again. SSH was not changed."
}

# Without a key, switching off passwords would lock the user out. A key with a
# forced command (some providers put one into root's file) gives no login.
require_ssh_key() {
  local home file
  home=$(getent passwd "$LOGIN_USER" | cut -d: -f6)
  file=$home/.ssh/authorized_keys
  { [[ -s $file ]] &&
    grep -Ev '^[[:space:]]*(#|$)|command=' "$file" | ssh-keygen -l -f - >/dev/null 2>&1; } ||
    die "There is no SSH key for $LOGIN_USER in $file. Add your public key there, check that you can log in with it, and run this again. SSH was not changed."
  # sshd ignores a key that others could have written (StrictModes).
  [[ -z $(find "$home" "$home/.ssh" "$file" -maxdepth 0 -perm /022) ]] ||
    die "sshd ignores $file, because others can write it or a folder above it. Fix: chmod go-w $home $home/.ssh $file . SSH was not changed."
}

install_packages() {
  say "Packages of Ubuntu"
  when_free dpkg --configure -a # after an interrupted run
  apt update -q
  apt install -y -q age ca-certificates curl git openssh-server python3 ufw \
    unattended-upgrades update-notifier-common
}

# As in https://docs.docker.com/engine/install/ubuntu/
install_docker() {
  say "Docker with Compose, from Docker's repository"
  install -m 0755 -d /etc/apt/keyrings
  download https://download.docker.com/linux/ubuntu/gpg /etc/apt/keyrings/docker.asc
  cat >/etc/apt/sources.list.d/docker.sources <<END
Types: deb
URIs: https://download.docker.com/linux/ubuntu
Suites: $CODENAME
Components: stable
Architectures: $(dpkg --print-architecture)
Signed-By: /etc/apt/keyrings/docker.asc
END
  apt update -q
  apt install -y -q docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
  systemctl enable --now docker
}

# As Tailscale's install script does for Ubuntu (scripts/installer.sh).
install_tailscale() {
  say "Tailscale, from its repository"
  local from=https://pkgs.tailscale.com/stable/ubuntu/$CODENAME
  install -m 0755 -d /usr/share/keyrings
  download "$from.noarmor.gpg" /usr/share/keyrings/tailscale-archive-keyring.gpg
  download "$from.tailscale-keyring.list" /etc/apt/sources.list.d/tailscale.list
  apt update -q
  apt install -y -q tailscale tailscale-archive-keyring
  systemctl enable --now tailscaled
}

# HOST-6 and HOST-8.
updates_and_logs() {
  say "Automatic security updates and limits for the logs"
  cat >/etc/apt/apt.conf.d/52fitness-tracker <<'END'
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
// Besides the security updates of Ubuntu: Tailscale and Docker. An update of
// Docker stops the app for a short time; its restart policy starts it again.
Unattended-Upgrade::Origins-Pattern:: "site=pkgs.tailscale.com";
Unattended-Upgrade::Origins-Pattern:: "site=download.docker.com";
// No question about a changed configuration file: keep ours, else the new one.
// Without this, unattended-upgrades would leave such a package out.
DPkg::Options { "--force-confdef"; "--force-confold"; };
// If an update needs a restart: at night (time of the server, UTC).
Unattended-Upgrade::Automatic-Reboot "true";
Unattended-Upgrade::Automatic-Reboot-Time "02:30";
END
  systemctl enable --now apt-daily.timer apt-daily-upgrade.timer unattended-upgrades
  install -m 0755 -d /etc/systemd/journald.conf.d
  printf '[Journal]\nSystemMaxUse=200M\n' >/etc/systemd/journald.conf.d/50-fitness-tracker.conf
  systemctl restart systemd-journald
}

# What sshd really does, after all its files: "yes" or "no" for a setting.
ssh_setting() {
  /usr/sbin/sshd -T -C "user=$LOGIN_USER,host=client,addr=192.0.2.1" |
    awk -v name="$1" '$1 == name { print $2 }'
}

# HOST-5: only with a key. The file is read first, and the first value counts,
# so it wins over a file of the provider such as 50-cloud-init.conf.
ssh_only_with_key() {
  say "SSH only with a key"
  require_ssh_key
  require_no_password_exceptions
  printf 'PasswordAuthentication no\nKbdInteractiveAuthentication no\n' >"$SSH_CONFIG"
  mkdir -p /run/sshd # sshd -t wants it, also while sshd does not run
  # Empty answers, if sshd cannot read its configuration at all.
  if [[ $(ssh_setting passwordauthentication) != no ||
      $(ssh_setting kbdinteractiveauthentication) != no ||
      $(ssh_setting pubkeyauthentication) != yes ]]; then
    rm -f "$SSH_CONFIG"
    die "The SSH settings of this server do not allow 'only with a key' (see /etc/ssh/sshd_config and sshd_config.d). SSH was not changed."
  fi
  # Running sessions stay. If sshd does not run, the next login starts it.
  systemctl try-reload-or-restart ssh
}

# One value of "tailscale status --json", as text. Empty if it is not there.
tailscale_status() {
  tailscale status --json | python3 -I -c '
import json, sys
value = json.load(sys.stdin)
for key in sys.argv[1].split("."):
    value = (value or {}).get(key)
print("\n".join(value) if isinstance(value, list) else value or "")' "$1"
}

join_tailscale() {
  say "Tailscale"
  if [[ $(tailscale_status BackendState) != Running ]]; then
    echo "Open the link below in a browser and add this server to your network."
    tailscale up --qr # the code helps at the console of the provider
  fi
  [[ $(tailscale_status BackendState) == Running ]] ||
    die "Tailscale is not connected. Approve this server on the page Machines of Tailscale, if it waits there, and run this again."
  NAME=$(tailscale_status Self.DNSName)
  NAME=${NAME%.}
  [[ $NAME == *.* ]] ||
    die "This server has no name in your network. Switch on MagicDNS on the page DNS of Tailscale, then run this again."
  grep -qxF "$NAME" <<<"$(tailscale_status CertDomains)" ||
    die "HTTPS is not switched on: page DNS of Tailscale, 'HTTPS Certificates'. Then run this again."
  echo "The address of the app: https://$NAME"
}

# HOST-6. Only their website can switch the expiry off.
key_expiry_warning() {
  local expiry
  expiry=$(tailscale_status Self.KeyExpiry)
  [[ -n $expiry ]] || return 0
  cat <<END

WARNING: the access of this server to Tailscale ends on $expiry.
Then the app and SSH through Tailscale are gone. Switch this off now:
https://login.tailscale.com/admin/machines -> this server -> "..." -> "Disable key expiry"
END
  return 1
}

start_app() {
  say "The app (the first build takes some minutes)"
  cd "$REPO"
  # Keeps other lines of .env. No secret is in it.
  local rest=''
  [[ ! -f .env ]] || rest=$(grep -v '^FITNESS_TRACKER_HOST=' .env || true)
  printf '%s\n' ${rest:+"$rest"} "FITNESS_TRACKER_HOST=$NAME" >.env
  docker compose up --build --detach
  wait_for_app "$NAME" || {
    docker compose logs --tail 50 app
    die "The app does not answer. The firewall was not changed."
  }
}

serve_https() {
  say "HTTPS with Tailscale Serve"
  # Only for your own devices. Never "funnel", which would make the app public;
  # "serve" also switches a funnel on this port off.
  tailscale serve --bg http://127.0.0.1:8000
}

# Funnel makes what Tailscale serves public on the internet, on any port.
funnel_warning() {
  local public
  public=$(tailscale serve status --json | python3 -I -c '
import json, sys

def public(config):
    config = config or {}
    yield from (name for name, on in (config.get("AllowFunnel") or {}).items() if on)
    for other in (config.get("Foreground") or {}).values():
        yield from public(other)

print(" ".join(public(json.load(sys.stdin))))')
  [[ -z $public ]] || cat <<END

WARNING: Tailscale Funnel is on, so this is PUBLIC on the internet: $public
Switch it off with 'tailscale funnel reset', then run this script again.
END
}

install_commands() {
  ln -sfn "$REPO/server/update.sh" /usr/local/bin/fitness-tracker-update
  ln -sfn "$REPO/server/backup.sh" /usr/local/bin/fitness-tracker-backup
  ln -sfn "$REPO/server/backup.sh" /usr/local/bin/fitness-tracker-restore
  cat >/usr/local/bin/fitness-tracker-ssh-test <<END
#!/bin/sh
# Run through SSH, to show server/setup.sh how this login came in.
printf '%s\n' "\$SSH_CONNECTION" >$SSH_PROOF && echo "OK. Now answer in the window of the setup."
END
  chmod 755 /usr/local/bin/fitness-tracker-ssh-test
}

# HOST-12: every night, also if nothing is configured yet, so that a server
# without a backup shows a failed job.
install_nightly_job() {
  say "The nightly job"
  local unit
  for unit in fitness-tracker-nightly.service fitness-tracker-nightly.timer; do
    sed "s|@REPO@|$REPO|" "$REPO/server/$unit" >"/etc/systemd/system/$unit"
    chmod 644 "/etc/systemd/system/$unit"
  done
  systemctl daemon-reload
  systemctl enable --now fitness-tracker-nightly.timer
}

# Asks for the values if there are none, then makes a real backup, which also
# pings the message service. Sets BACKUP: "done", "none" or "failed". The app
# works without.
set_up_backup() {
  say "Backup"
  if ! backup_configured; then
    cat <<'END'
The backup needs: two buckets at Backblaze, a storage key, the public key of your
key pair and a ping address (README, Backup).
END
    local answer
    printf '\nSet up the backup now? [yes/no] '
    read -r answer || answer=no
    [[ $answer == yes ]] || return 0
    "$REPO/server/backup.sh" configure || {
      BACKUP=failed
      return 0
    }
  fi
  echo "A first backup as a test:"
  if "$REPO/server/backup.sh" now; then
    BACKUP="done"
  else
    BACKUP=failed
  fi
}

# Closed: nothing comes in, except through Tailscale.
firewall_closed() {
  local status
  status=$(ufw status verbose)
  [[ $status == *"Status: active"* && $status == *"deny (incoming)"* ]] &&
    [[ $(ufw show added | grep '^ufw ') == "ufw allow in on tailscale0" ]]
}

# Whether the login of fitness-tracker-ssh-test came from another device and
# arrived at an address of this server in Tailscale. SSH_CONNECTION holds the
# client's address and port, then the server's.
seen_ssh_through_tailscale() {
  local client='' server='' ours
  [[ -f $SSH_PROOF ]] || return 1
  read -r client _ server _ <"$SSH_PROOF" || return 1
  ours=$(tailscale_status Self.TailscaleIPs)
  if [[ -z $server ]] || ! grep -qxF "$server" <<<"$ours"; then
    return 1
  fi
  # Not from this server to itself, which proves nothing about the way in.
  ! grep -qxF "$client" <<<"$ours
127.0.0.1
::1
$(hostname -I | tr ' ' '\n')"
}

# The output goes to a file: writing to a window that is closed would end the
# script half way.
firewall() {
  ufw "$@" >>"$FIREWALL_LOG" 2>&1 || {
    cat "$FIREWALL_LOG" >&2 || true
    die "'ufw $*' failed, see $FIREWALL_LOG."
  }
}

# HOST-2 and HOST-5. Sets OPEN=1 if the server stays open. Call it plainly: after
# "||" or "if", bash would go on after a failed ufw command.
close_firewall() {
  say "Firewall"
  if firewall_closed; then
    echo "The server is already closed for the internet."
    return 0
  fi
  ip link show tailscale0 >/dev/null 2>&1 ||
    die "There is no network interface tailscale0. The firewall was not changed."
  rm -f "$SSH_PROOF"
  cat <<END
Now close the server for the internet. Keep this window open.

1. On your computer, with Tailscale on, open a second terminal and run:

       ssh $LOGIN_USER@$NAME fitness-tracker-ssh-test

2. It must answer "OK". Then type yes here. Anything else leaves the firewall
   as it is.
END
  local answer
  while true; do
    printf '\nClose the server for the internet? [yes/no] '
    read -r answer || answer=no
    if [[ $answer != yes ]]; then
      echo
      echo "The server is NOT closed. Everything else is set up. Run this script again"
      echo "when SSH through Tailscale works."
      OPEN=1
      return 0
    fi
    # "yes" stands, also if the connection of this window breaks now.
    trap '' HUP INT PIPE
    seen_ssh_through_tailscale && break
    trap - HUP INT PIPE
    echo "I have seen no login through Tailscale yet. Run the command of step 1 first,"
    echo "on your computer and not on this server."
  done
  : >"$FIREWALL_LOG"
  firewall default deny incoming
  firewall default allow outgoing
  firewall logging off # strangers knocking would only fill the disk
  firewall allow in on tailscale0
  local rule
  for rule in OpenSSH 22/tcp 22; do # fails if there is no such rule
    ufw delete allow "$rule" >>"$FIREWALL_LOG" 2>&1 || true
  done
  firewall --force enable
  cat "$FIREWALL_LOG" || true
  trap - HUP INT PIPE
  if firewall_closed; then
    echo "Closed. From now on use: ssh $LOGIN_USER@$NAME"
  else
    echo "WARNING: the server is NOT fully closed: the firewall has other rules."
    echo "Look at them with 'ufw status verbose', delete them, and run this again."
    OPEN=1
  fi
}

main() {
  [[ $# == 0 ]] || die "This script takes no arguments."
  # Everything that can refuse comes before the first change.
  check_system
  require_ssh_key
  require_no_password_exceptions
  install_packages
  install_docker
  install_tailscale
  updates_and_logs
  ssh_only_with_key
  join_tailscale
  if ! key_expiry_warning; then
    printf '\nSwitch it off, then press Enter. '
    read -r _ || true
  fi
  start_app
  serve_https
  install_commands
  install_nightly_job
  OPEN=0
  close_firewall
  BACKUP=none
  set_up_backup
  say "Done"
  echo "The app: https://$NAME"
  echo "Set the password, if you have none yet:"
  echo "  cd $REPO && docker compose exec app python -m fitness_tracker.set_password"
  echo "Update later: fitness-tracker-update"
  echo "Backup at once: fitness-tracker-backup, put one back: fitness-tracker-restore"
  key_expiry_warning || true
  funnel_warning
  backup_warning
  if [[ $BACKUP == failed ]]; then
    printf '\nWARNING: THE BACKUP DOES NOT WORK YET, see above. Correct the values with\n'
    printf '  fitness-tracker-backup configure\nthen try it: fitness-tracker-backup\n'
    return 1
  fi
  return "$OPEN"
}

# In one piece: bash reads the whole script before it starts.
{
  main "$@"
  exit
}
