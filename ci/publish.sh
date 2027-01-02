#!/usr/bin/env bash
# Publishes the image that the pipeline has tested, and signs it (specification
# 0007, HOST-18 and HOST-19): publish.sh LOCAL_IMAGE REGISTRY_IMAGE
# It pushes exactly that image and builds nothing. COSIGN: the program to sign
# with, which takes the identity of this workflow from GitHub.
set -euo pipefail

image=$1 repository=$2
cosign=${COSIGN:-cosign}

label() {
  docker image inspect --format "{{index .Config.Labels \"$2\"}}" "$1"
}

build_of() {
  label "$1" io.github.moerwald.fitness-tracker.build
}

build=$(build_of "$image")
[[ $build =~ ^[0-9]+$ ]] || {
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
# as one that is started again, must not replace a newer version.
newest=0
if answer=$(timeout 600 docker pull "$repository:latest" 2>&1); then
  newest=$(build_of "$repository:latest")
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
