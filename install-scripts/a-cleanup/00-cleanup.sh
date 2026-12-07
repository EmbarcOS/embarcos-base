#!/bin/bash
set -euo pipefail

SCRIPT_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
# shellcheck source=../lib/boot-theme.sh
source "$SCRIPT_DIR/../lib/boot-theme.sh"

# Clean up applications menu for budgie
overrideMenu() {
  category=$1
  desktopFile=$2
  if [ -f "$desktopFile" ]; then
    baseDesktopFile=$(basename "${desktopFile}")
    cp "$desktopFile" /home/user/.local/share/applications/"$baseDesktopFile"
    chown user:user /home/user/.local/share/applications/"$baseDesktopFile"
    sed -i "s/Categories=.*/Categories=$category/" /home/user/.local/share/applications/"$baseDesktopFile"
  fi
}

apt-get remove -y --purge greybird-gtk-theme murrine-themes gdb libsdl2-dev libicu-dev \
  libnorm-dev libavcodec-dev libfftw3-dev system-config-printer gnome-power-manager

apt-get remove -y --purge debian-faq lynx lynx-common
apt-get purge -y \
  '?and(?installed,?exact-name(live-task-localisation))' \
  '?and(?installed,?name(^task-),?reverse-recommends(?exact-name(live-task-localisation)))' \
  '?and(?installed,?name("^(aspell|hunspell|myspell|mythes|hyphen)-"))' \
  '?and(?installed,?name("^manpages-[a-z]{2}($|-)"))' \
  '?and(?installed,?name("^(debian-reference|maint-guide)-[a-z]{2}($|-)"))' \
  '?and(?installed,?name("^[iw](american|brazilian|british|bulgarian|catalan|danish|dutch|english|french|hungarian|italian|lithuanian|ngerman|norwegian|polish|portuguese|russian|spanish|swedish|swiss)($|-)"))' \
  '?and(?installed,?name("^(hspell|voikko-fi|mueller7-dict)$"))'
  

rm -f /usr/share/applications/thunar-bulk-rename.desktop

rm -f /usr/share/applications/org.buddiesofbudgie.BudgieScreenshot.desktop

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

# For systems with pipewire-pulse to make Mopidy sound work
if [ -f /usr/share/pipewire/pipewire-pulse.conf ]; then
  sed -i 's/#"tcp:4713"/"tcp:4713"/' /usr/share/pipewire/pipewire-pulse.conf
fi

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

rm -f /usr/share/hardinfo2/pixmaps/bg*.jpg

rm -f /etc/apt/sources.list.d/*.list-orig

# speed up boot without ethernet plugged
rm -rf /etc/systemd/system/dhcpcd.service.d/wait.conf
systemctl disable systemd-networkd-wait-online.service
#systemctl disable NetworkManager-wait-online.service
#systemctl mask plymouth-quit-wait.service
install -v -d "/etc/systemd/system/networking.service.d"
bash -c 'cat << EOF > /etc/systemd/system/networking.service.d/reduce-timeout.conf
[Service]
TimeoutStartSec=8
EOF'
install -v -d "/etc/systemd/system/nmbd.service.d"
bash -c 'cat << EOF > /etc/systemd/system/nmbd.service.d/reduce-timeout.conf
[Service]
TimeoutStartSec=15
RestartSec=60
Restart=always
EOF'

echo '/usr/lib /usr/share /usr/include /usr/bin /srv' | xargs -n 1 -P 4 hardlink -v -t

date --rfc-3339=seconds > /etc/os-img-build
fake-hwclock save || true

if [ "${LMBUILD:-raspios}" = "raspios" ]; then
  embarcos_rebuild_boot_theme / raspios
  # Rebuilding initramfs releases old blocks before the Pi image is compressed.
  cat /dev/zero > /zer0s || true
  rm -f /zer0s
fi
