#!/bin/bash -e

install -v -m644 "$FILE_FOLDER"/startx.service "/etc/systemd/system/startx.service"

if [ "${LMBUILD:-raspios}" = "debian-live" ]; then
  # The Pi touchscreen helper is not part of the PC image. Keep the same
  # services and permanent user, with the hardware-only pre-start removed.
  sed -i '/^ExecStartPre=.*twofing-detect/d' \
    /etc/systemd/system/startx.service /etc/systemd/system/lightdm.service
  systemctl enable --force lightdm.service
fi

systemctl disable startx.service
systemctl set-default graphical.target


