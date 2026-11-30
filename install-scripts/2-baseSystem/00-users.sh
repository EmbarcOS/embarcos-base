#!/bin/bash
set -euo pipefail

USER_HOME_DIR=/home/user

apt-get -y -q install sudo polkitd pkexec

## Force keyboard layout to be EN US by default.
sed -i "s/XKBLAYOUT=.*/XKBLAYOUT=\"us\"/g" /etc/default/keyboard

### Set root password.
echo 'root:changeme' | chpasswd

## Remove default user (if any)
oldUser=$(awk -F: '$3 == 1000 { print $1; exit }' /etc/passwd)
if [[ -n $oldUser ]]; then
	echo "Removing user $oldUser"
	userdel -r -f "$oldUser"
else
	echo "No default user found !"
fi

## Add default user
adduser --uid 1000 --home "$USER_HOME_DIR" --quiet --disabled-password --gecos "default-user" user
echo 'user:changeme' | chpasswd
echo "user ALL=(ALL:ALL) ALL" >> /etc/sudoers

# Some groups are pre-created by Raspberry Pi OS but not by Debian's minimal
# bootstrap. Keep the same useful groups on the PC image, before later stages
# install the services that normally create them.
if [ "${LMBUILD:-raspios}" = "debian-live" ]; then
  for group in netdev adm tty sudo video input audio dialout lp cdrom plugdev fax voice bluetooth games users; do
    if ! getent group "$group" >/dev/null; then
      groupadd --system "$group"
    fi
  done
fi

usermod -a -G netdev user
usermod -a -G adm user
usermod -a -G tty user
if [ "${LMBUILD:-raspios}" = "raspios" ]; then
  usermod -a -G i2c user
  usermod -a -G spi user
  usermod -a -G gpio user
fi
usermod -a -G sudo user
usermod -a -G video user
usermod -a -G input user     # for evdev-rce
usermod -a -G audio user
usermod -a -G dialout user
usermod -a -G lp user
usermod -a -G cdrom user
usermod -a -G plugdev user
usermod -a -G fax user
usermod -a -G voice user
usermod -a -G bluetooth user
usermod -a -G games user
usermod -a -G users user

## LIRC
groupadd -r lirc
useradd -r -g lirc -d /var/lib/lirc -s /usr/bin/nologin -c "LIRC daemon user" lirc
usermod -a -G input lirc

## Manage the permissions and privileges.
if [[ -d /etc/polkit-1 ]]; then
	echo "polkit found, adding rules"
	install -d "/etc/polkit-1/localauthority/50-local.d"
	install -v "$FILE_FOLDER"/mount.pkla  "/etc/polkit-1/localauthority/50-local.d/"
	install -v "$FILE_FOLDER"/all_all_users_to_shutdown_reboot.pkla "/etc/polkit-1/localauthority/50-local.d/"
	install -d "/etc/polkit-1/localauthority/10-vendor.d"
	install -v "$FILE_FOLDER"/org.freedesktop.NetworkManager.pkla  "/etc/polkit-1/localauthority/10-vendor.d/"
fi

# Trixie's polkit reads JavaScript rules; the original Pi .pkla files stay in
# place for Raspberry Pi OS. Mirror their mount, network and power policies.
if [ "${LMBUILD:-raspios}" = "debian-live" ]; then
  install -d -m0755 /etc/polkit-1/rules.d
  cat > /etc/polkit-1/rules.d/50-embarcos.rules <<'EOF'
polkit.addRule(function(action, subject) {
    if (action.id.indexOf("org.freedesktop.udisks2.") === 0 &&
        (subject.user === "user" || subject.isInGroup("plugdev"))) {
        return polkit.Result.YES;
    }
    if (action.id.indexOf("org.freedesktop.NetworkManager.") === 0 &&
        (subject.user === "user" || subject.isInGroup("netdev"))) {
        return subject.active ? polkit.Result.YES : polkit.Result.NO;
    }
    if (["org.freedesktop.login1.power-off",
         "org.freedesktop.login1.power-off-multiple-sessions",
         "org.freedesktop.login1.reboot",
         "org.freedesktop.login1.reboot-multiple-sessions"].indexOf(action.id) !== -1) {
        return polkit.Result.YES;
    }
});
EOF
  chmod 0644 /etc/polkit-1/rules.d/50-embarcos.rules
fi

if [[ -f /etc/sudoers.d/010_pi-nopasswd ]]; then # Remove no-pwd sudo to user pi.
	rm /etc/sudoers.d/010_pi-nopasswd
fi

echo 'PATH="/usr/local/sbin:/usr/sbin:/sbin:/usr/local/bin:$PATH"' >> "$USER_HOME_DIR"/.profile  # Give user capability to halt and reboot

if [ -f /root/.not_logged_in_yet ]; then # Disable first login script.
	rm /root/.not_logged_in_yet
fi

## Prevent the creation of useless home folders on first boot.
if [ -f /etc/xdg/user-dirs.defaults ]; then
  sed -i 's/^TEMPLATES=/#&/'   /etc/xdg/user-dirs.defaults
  sed -i 's/^PUBLICSHARE=/#&/' /etc/xdg/user-dirs.defaults
fi

ln -s /root /home/root
