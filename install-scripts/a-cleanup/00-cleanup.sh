#!/bin/bash
set -euo pipefail

SCRIPT_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
# shellcheck source=../lib/boot-theme.sh
source "$SCRIPT_DIR/../lib/boot-theme.sh"

rm -rf ~/.local/share/pnpm
rm -rf ~/.cache/pip
rm -rf ~/.npm
rm -rf ~/.wget*
rm -rf /usr/share/doc/python3-pyglet/examples/
rm -rf /usr/share/doc/tcllib/examples/
rm -rf /usr/share/doc/xmlstarlet/examples/
rm -rf /usr/share/doc/python3*/HISTORY.*
rm -rf /usr/share/doc/python3*/NEWS.*
rm -rf /usr/share/backgrounds/budgie/*

rm -f /opt/vc/src/hello_pi/hello_video/test.h264
rm -f /usr/lib/python3/dist-packages/scipy/io/tests/data/*.wav

find /usr/share/doc -name changelog\*.gz -exec rm -f {} \;
find /usr/share/doc -name NEWS\*.gz -exec rm -f {} \;

apt-get clean

npm cache clean --force || true
rm -rf ~/.local/share/pnpm

# remove python pip cache
rm -rf ~/.cache/pip

# remove all cache
rm -rf ~/.cache
rm -rf ~/.config
rm -rf ~/.npm
rm -rf ~/.wget*
rm -rf $(find /var/log/ -type f)

apt-get -y autoremove
apt-get clean

# clean up more
rm -rf /usr/share/doc/noaa-apt/docs/examples/argentina.wav*
rm -rf /usr/share/doc/nodejs/api/
rm -rf /usr/share/doc/nodejs/changelogs/
rm -rf /usr/share/doc/tcllib/html/
rm -rf /usr/share/doc/openjdk*/test*/*
rm -rf /usr/share/doc/python3*/HISTORY.*
rm -rf /usr/share/doc/python3*/NEWS.*
rm -rf /usr/share/backgrounds/budgie/*
if [ "${LMBUILD:-raspios}" = "raspios" ]; then
  rm -rf /var/lib/apt/lists/*
fi
rm -rf /usr/share/applications/*ts_calibrate*.desktop
rm -rf /usr/share/applications/*ts_test*.desktop
rm -f /2
find /usr/share/doc -name changelog\*.gz -exec rm -f {} \;
find /usr/share/doc -name NEWS\*.gz -exec rm -f {} \;

echo '/usr/lib /usr/share /usr/include /usr/bin /srv' | xargs -n 1 -P 4 hardlink -v -t

date --rfc-3339=seconds > /etc/os-img-build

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
