#!/bin/bash
set -euo pipefail

apt-get install -y -q --no-install-recommends \
  plymouth plymouth-label

## Override default tty1 behaviour to make it more discrete during boot
install -v -d "/etc/systemd/system/getty@tty1.service.d"
install -v -m0644 "$FILE_FOLDER/skip-prompt.conf" "/etc/systemd/system/getty@tty1.service.d/skip-prompt.conf"

# RaspiOS
if [ -f /boot/config.txt ]; then
  cat "$FILE_FOLDER/appendToConfig.txt" >> "$(realpath /boot/config.txt)"
fi
