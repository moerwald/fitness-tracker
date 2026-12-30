#!/bin/sh
# Downloads one security scanner and checks it: get_scanner.sh trivy|gitleaks DIR
# Dependabot does not see these versions. Update version and checksum together,
# from the checksums file of the release.
set -eu

# The scanners get their configuration from ci/. Files that they would read on
# their own could switch a scan off, so none of them may exist.
for file in .gitleaks.toml .gitleaksignore .trivyignore* trivy.yaml trivy-secret.yaml; do
  if [ -e "$file" ]; then
    echo "$file is not allowed: it can switch off a security scan" >&2
    exit 1
  fi
done

case "$1" in
  trivy)
    url=https://github.com/aquasecurity/trivy/releases/download/v0.77.0/trivy_0.77.0_Linux-64bit.tar.gz
    sha256=c9504e6ff8184b91e8e7266c84ad8538f76347f1e5488e07cb083855883cd9a6
    ;;
  gitleaks)
    url=https://github.com/gitleaks/gitleaks/releases/download/v8.30.1/gitleaks_8.30.1_linux_x64.tar.gz
    sha256=551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb
    ;;
  *)
    echo "unknown scanner: $1" >&2
    exit 1
    ;;
esac

mkdir -p "$2"
curl --fail --silent --show-error --location --retry 3 --output "$2/$1.tar.gz" "$url"
echo "$sha256  $2/$1.tar.gz" | sha256sum --check --strict
tar -xzf "$2/$1.tar.gz" -C "$2" "$1"
