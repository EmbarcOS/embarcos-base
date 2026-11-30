#!/bin/bash
set -euo pipefail

apt-get -q -y install \
 xserver-xorg xserver-xorg-video-fbturbo xinit \
 gldriver-test xsettingsd arandr \
 xserver-xorg-input-libinput xinput-calibrator xinput libinput-tools \
 budgie-desktop budgie-weathershow-applet budgie-rotation-lock-applet \
 wmctrl dialog openbox lxterminal lxtask thunar \
 network-manager-gnome system-config-printer \
 chromium chromium-common chromium-sandbox rpi-chromium-mods
