#!/bin/bash
set -euo pipefail

apt-get install -y -q --no-install-recommends \
  plymouth plymouth-label

## Force keyboard layout to be EN US by default.
sed -i "s/XKBLAYOUT=.*/XKBLAYOUT=\"us\"/g" /etc/default/keyboard

## Override default tty1 behaviour to make it more discrete during boot
install -v -d "/etc/systemd/system/getty@tty1.service.d"
install -v -m0644 "$FILE_FOLDER/skip-prompt.conf" "/etc/systemd/system/getty@tty1.service.d/skip-prompt.conf"

# RaspiOS
if [ -f /boot/config.txt ]; then
  cat "$FILE_FOLDER/appendToConfig.txt" >> "$(realpath /boot/config.txt)"
fi

## RaspiOS cmdline tweaks
if [ -f /boot/cmdline.txt ]; then
  sed -i '$s/$/\ console=tty1\ loglevel=1\ splash\ logo.nologo\ cfg80211.ieee80211_regdom=US\ vt.global_cursor_default=1\ plymouth.ignore-serial-consoles\ console=tty3/' \
    "$(realpath /boot/cmdline.txt)"

  sed -i 's#console=serial0,115200 ##'      "$(realpath /boot/cmdline.txt)"
  sed -i 's#console=/dev/serial0,115200 ##' "$(realpath /boot/cmdline.txt)"
  sed -i 's#console=serial0,9600 ##'        "$(realpath /boot/cmdline.txt)"
  sed -i 's#console=/dev/serial0,9600 ##'   "$(realpath /boot/cmdline.txt)"

  # setterm requires a real terminal; CI often has none. Also TERM may be unset.
  if is_tty && command -v setterm >/dev/null 2>&1; then
    setterm -cursor on >> /etc/issue || true
  else
    echo "[skip] setterm -cursor on (no tty or setterm missing)"
  fi

  echo 'i2c_dev' | tee -a /etc/modules >/dev/null
fi

# Swap
if [ -f /etc/dphys-swapfile ]; then
  sed -i 's/CONF_SWAPSIZE=100$/CONF_SWAPSIZE=2048/' /etc/dphys-swapfile || true
fi
