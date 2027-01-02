#!/usr/bin/env bash
# Publishes the image that the pipeline has tested, and signs it (specification
# 0007, HOST-18 and HOST-19): publish.sh LOCAL_IMAGE REGISTRY_IMAGE
# It pushes exactly that image and builds nothing. COSIGN: the program to sign
# and check with, which takes the identity of this workflow from GitHub.
set -euo pipefail

image=$1 repository=$2
cosign=${COSIGN:-cosign}
# What a server asks of an image.
mapfile -t proof <"$(dirname "$0")/../server/proof"

# Nothing but a small number goes into arithmetic, which would run commands.
build_of() {
  local build
  build=$(docker image inspect --format \
    '{{index .Config.Labels "io.github.moerwald.fitness-tracker.build"}}' "$1")
  [[ $build =~ ^[0-9]{1,9}$ ]] && echo "$((10#$build))"
}

# 0: the pipeline of main has signed it. 1: it has not. Anything else, such as
# no connection, ends the job: we do not know then.
signed_by_main() {
  local answer code _
  for _ in 1 2; do # a hiccup of the registry can look like "no signature"
    code=0
    answer=$(timeout 300 "$cosign" verify "${proof[@]}" "$1" 2>&1) || code=$?
    ((code)) || return 0
    ((code == 10 || code == 12)) ||
      grep -qE 'no signatures found|no matching (signatures|attestations)' <<<"$answer" || {
      echo "$answer" >&2
      echo "Is 'latest' signed? That could not be checked. Nothing was changed." >&2
      exit 1
    }
    sleep "${VERIFY_AGAIN_SECONDS:-20}"
  done
  return 1
}

build=$(build_of "$image") || {
  echo "The image has no build number." >&2
  exit 1
}

docker tag "$image" "$repository:build-$build"
pushed=$(timeout 600 docker push "$repository:build-$build")
echo "$pushed"
digest=$(grep -oE 'digest: sha256:[0-9a-f]{64}' <<<"$pushed" | cut -d' ' -f2)
# Before "latest", so that a server never finds an image without its signature.
timeout 300 "$cosign" sign --yes "$repository@$digest"

# Servers take "latest". It only moves forwards: a run of an older commit, such
# as one that is started again, must not replace a newer version. Only what main
# has signed counts as a version.
newest=0
if answer=$(timeout 600 docker pull "$repository:latest" 2>&1); then
  old=$repository@$(grep -oE '^Digest: sha256:[0-9a-f]{64}' <<<"$answer" | cut -d' ' -f2)
  if ! signed_by_main "$old" || ! newest=$(build_of "$old"); then
    echo "WARNING: 'latest' is not a version from main. It is ignored."
    newest=0
  fi
elif ! grep -qE 'manifest unknown|name unknown|not found' <<<"$answer"; then
  echo "$answer" >&2
  echo "Which version is the newest one? Nothing was changed." >&2
  exit 1
fi
if ((build >= newest)); then
  docker tag "$image" "$repository:latest"
  timeout 600 docker push --quiet "$repository:latest"
  echo "Published version $build."
else
  echo "Version $newest is published already: 'latest' stays there."
fi
