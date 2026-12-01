#!/bin/bash
set -euo pipefail

export DEBIAN_FRONTEND=noninteractive
export NEEDRESTART_MODE=a
export TERM="${TERM:-dumb}"

apt-get install -y -q --no-install-recommends \
  plymouth plymouth-label libblockdev-mdraid3

# Override default tty1 behaviour to make it more discrete during boot
install -v -d "/etc/systemd/system/getty@tty1.service.d"
install -v -m0644 "$FILE_FOLDER/skip-prompt.conf" "/etc/systemd/system/getty@tty1.service.d/skip-prompt.conf"

# RaspiOS
if [ "${LMBUILD:-raspios}" = "raspios" ] && [ -f /boot/config.txt ]; then
  cat "$FILE_FOLDER/appendToConfig.txt" >> "$(realpath /boot/config.txt)"
fi

# RaspiOS cmdline tweaks
if [ "${LMBUILD:-raspios}" = "raspios" ] && [ -f /boot/cmdline.txt ]; then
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

# Theming of the boot process
install -v "$FILE_FOLDER/ascii_logo.txt" "/etc/motd"
cp -r "$FILE_FOLDER/dreams" "/usr/share/plymouth/themes/"

# Setting default theme may call update-initramfs under the hood in some setups.
run_if_exists plymouth-set-default-theme dreams || true

# Intercept keystrokes during boot (we disable)
systemctl_safe disable triggerhappy.service
systemctl_safe disable triggerhappy.socket

install -v -m0644 "$FILE_FOLDER/plymouth-start.service" "/etc/systemd/system/"

install -v -d "/etc/systemd/system/console-setup.service.d"
cat > /etc/systemd/system/console-setup.service.d/override.conf <<'EOF'
[Unit]
After=systemd-tmpfiles-setup.service
EOF

# Swap
if [ -f /etc/dphys-swapfile ]; then
  sed -i 's/CONF_SWAPSIZE=100$/CONF_SWAPSIZE=2048/' /etc/dphys-swapfile || true
fi
