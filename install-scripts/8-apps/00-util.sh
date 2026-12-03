#!/bin/bash
set -euo pipefail

apt-get -y -q install eog i2c-tools dos2unix \
  traceroute telnet socat openvpn \
  gedit sysstat jq xmlstarlet uhubctl iotop libusb-1.0-0-dev \
  fontconfig gnome-disk-utility xfce4-screenshooter \
  hardinfo baobab \
  i2c-scan

if [ "${LMBUILD:-raspios}" = "raspios" ]; then
  apt-get -y -q install rpi-imager piclone realvnc-vnc-viewer
fi

apt-get -y -q remove htop
