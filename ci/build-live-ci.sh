#!/usr/bin/env bash
# Build the PC image in native Debian; keep the Raspberry Pi builder unchanged.
set -euo pipefail

REPO_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
if [[ $(uname -m) != x86_64 ]]; then
  echo 'The Debian live builder needs a native x86_64 Docker host.' >&2
  exit 1
fi
command -v docker >/dev/null || { echo 'Docker is required.' >&2; exit 1; }

docker run --rm --privileged --platform linux/amd64 \
  --mount "type=bind,source=$REPO_DIR,target=/source" \
  --workdir /source \
  -e DEBIAN_FRONTEND=noninteractive \
  debian:trixie \
  bash -euc '
    apt-get update
    apt-get install -y --no-install-recommends \
      live-build debootstrap ca-certificates git rsync \
      xorriso isolinux syslinux-common syslinux-utils \
      grub-pc-bin grub-efi-amd64-bin grub-efi-amd64-signed shim-signed \
      squashfs-tools dosfstools mtools e2fsprogs xz-utils python3
    exec bash live-build/build.sh "$@"
  ' -- "$@"
