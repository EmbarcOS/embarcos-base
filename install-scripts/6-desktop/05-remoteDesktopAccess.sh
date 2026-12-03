#!/bin/bash -e

apt-get clean

x11vnc=0
if [ $x11vnc == 1 ]; then
  apt-get -y -q install x11vnc

  install -v -m 644 "$FILE_FOLDER"/vnc.service "/etc/systemd/system/vnc.service"
  install -v -d -o 1000 -g 1000 "/home/user/.vnc"
  install -v -o 1000 -g 1000 "$FILE_FOLDER"/passwd "/home/user/.vnc/passwd"

  ## NOTE: The password file have been generated with the command
  ## x11vnc -storepasswd SECRETPASSWORD /home/user/.vnc/passwd
else
  if [ "${LMBUILD:-raspios}" = "raspios" ]; then
    apt-get -y -q install realvnc-vnc-server
  fi
fi

if [ $x11vnc == 1 ]; then
  systemctl enable vnc
else
  if [ "${LMBUILD:-raspios}" = "raspios" ]; then
    systemctl enable vncserver-x11-serviced.service
  fi
fi
