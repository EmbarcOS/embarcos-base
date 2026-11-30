#!/bin/bash
set -euo pipefail

apt-get -q -y install \
 xserver-xorg xinit \
 xsettingsd arandr \
 xserver-xorg-input-libinput xinput-calibrator xinput libinput-tools \
 budgie-desktop budgie-weathershow-applet budgie-rotation-lock-applet \
 wmctrl dialog openbox lxterminal lxtask thunar \
 network-manager-gnome system-config-printer \
 chromium chromium-common chromium-sandbox

if [ "${LMBUILD:-raspios}" = "raspios" ]; then
  apt-get -q -y install \
    xserver-xorg-video-fbturbo gldriver-test rpi-chromium-mods
fi
