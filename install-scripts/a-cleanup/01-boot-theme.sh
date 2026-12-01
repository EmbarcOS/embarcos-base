#!/bin/bash
set -euo pipefail

SCRIPT_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
# shellcheck source=../lib/boot-theme.sh
source "$SCRIPT_DIR/../lib/boot-theme.sh"

# All packages and theme assets are now installed and cleanup is complete.
# Both builders run this shared final stage before packaging their images.
embarcos_rebuild_boot_theme / "${LMBUILD:-raspios}"

# Rebuilding initramfs frees old image blocks, so zero free space afterwards,
# immediately before the Pi builder shrinks and compresses its writable image.
# The live-build chroot becomes SquashFS: filling it would exhaust the host
# filesystem and cannot improve SquashFS compression.
if [ "${LMBUILD:-raspios}" = "raspios" ]; then
  cat /dev/zero > /zer0s || true
  rm -f /zer0s
fi
