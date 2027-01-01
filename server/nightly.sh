#!/usr/bin/env bash
# The nightly job (docs/plans/0007-hosting.plan.md), started by
# fitness-tracker-nightly.timer. By hand: systemctl start fitness-tracker-nightly
# So far it is the backup, which also tells the message service.
set -euo pipefail

REPO=$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)

# In one piece: a later update of the app replaces this file while it runs.
{
  "$REPO/server/backup.sh" now
  exit
}
