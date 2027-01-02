#!/bin/sh
# Downloads cosign, which checks where an image comes from (HOST-19), and checks
# the download: get_cosign.sh DIR. The pipeline signs with the same one.
# Dependabot does not see this version: update it and the checksum in
# server/cosign.sha256 by hand, from cosign_checksums.txt of the release.
set -eu
version=v3.1.7
here=$(dirname "$(readlink -f "$0")")
sum=$(cat "$here/cosign.sha256")

if echo "$sum  $1/cosign" | sha256sum --check --status 2>/dev/null; then
  exit 0
fi
mkdir -p "$1"
curl --fail --silent --show-error --location --retry 3 --max-time 300 \
  --output "$1/cosign.new" \
  "https://github.com/sigstore/cosign/releases/download/$version/cosign-linux-amd64"
echo "$sum  $1/cosign.new" | sha256sum --check --status || {
  rm -f "$1/cosign.new"
  echo "The download of cosign has the wrong checksum." >&2
  exit 1
}
chmod 755 "$1/cosign.new"
mv "$1/cosign.new" "$1/cosign"
