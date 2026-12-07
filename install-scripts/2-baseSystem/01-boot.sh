#!/bin/bash
set -euo pipefail

export DEBIAN_FRONTEND=noninteractive
export NEEDRESTART_MODE=a
export TERM="${TERM:-dumb}"

SCRIPT_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
# shellcheck source=../lib/boot-theme.sh
source "$SCRIPT_DIR/../lib/boot-theme.sh"

boot_packages=(fonts-dejavu-core libblockdev-mdraid3 hardlink)
if [ "${LMBUILD:-raspios}" = "raspios" ]; then
  boot_packages=(plymouth plymouth-label initramfs-tools "${boot_packages[@]}")
fi
apt-get install -y -q --no-install-recommends "${boot_packages[@]}"

# Override default tty1 behaviour to make it more discrete during boot
install -v -d "/etc/systemd/system/getty@tty1.service.d"
install -v -m0644 "$FILE_FOLDER/skip-prompt.conf" "/etc/systemd/system/getty@tty1.service.d/skip-prompt.conf"

if [ "${LMBUILD:-raspios}" = "raspios" ]; then
  embarcos_install_boot_theme "$FILE_FOLDER/embarcos" /
  embarcos_configure_pi_boot / "$FILE_FOLDER/appendToConfig.txt"
  install -v -m0644 "$FILE_FOLDER/plymouth-start.service" "/etc/systemd/system/"

  # setterm requires a real terminal; CI often has none. Also TERM may be unset.
  if [ -t 1 ] && command -v setterm >/dev/null 2>&1; then
    setterm -cursor on >> /etc/issue || true
  else
    echo "[skip] setterm -cursor on (no tty or setterm missing)"
  fi

  grep -qxF i2c_dev /etc/modules || echo i2c_dev >> /etc/modules
fi

# Console greeting; Plymouth startup uses the distribution's service unit.
install -v "$FILE_FOLDER/ascii_logo.txt" "/etc/motd"

# Disable boot-time key interception when the optional service is installed.
for unit in triggerhappy.service triggerhappy.socket; do
  if [ -f "/usr/lib/systemd/system/$unit" ] || [ -f "/lib/systemd/system/$unit" ] || \
     [ -f "/etc/systemd/system/$unit" ]; then
    systemctl disable "$unit"
  fi
done

install -v -d "/etc/systemd/system/console-setup.service.d"
cat > /etc/systemd/system/console-setup.service.d/override.conf <<'EOF'
[Unit]
After=systemd-tmpfiles-setup.service
EOF

# Swap
if [ -f /etc/dphys-swapfile ]; then
  sed -i 's/CONF_SWAPSIZE=100$/CONF_SWAPSIZE=2048/' /etc/dphys-swapfile || true
fi
