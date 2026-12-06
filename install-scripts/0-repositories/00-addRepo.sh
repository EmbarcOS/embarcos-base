#!/bin/bash
set -euo pipefail

export DEBIAN_FRONTEND=noninteractive
export TERM=dumb

install -m 0644 "$FILE_FOLDER"/embarcos-archive-key.asc /etc/apt/keyrings/embarcos-archive-key.asc

tee /etc/apt/sources.list.d/embarcos.sources >/dev/null <<EOF
Types: deb
URIs: https://github.com/EmbarcOS/embarcos-repo-deb/releases/download/trixie
Suites: ./
Architectures: $LMARCH
Signed-By: /etc/apt/keyrings/embarcos-archive-key.asc
EOF

apt-get update  -y -q
apt-get install -y -q wget gnupg ca-certificates
apt-get upgrade  -y -q


# Raspberry Pi OS already provides these. A Debian live root starts minimal;
# keep its repositories managed by live-build and prepare the same defaults.
if [ "${LMBUILD:-raspios}" = "debian-live" ]; then
  apt-get install -y -q locales keyboard-configuration
  sed -i 's/^# *en_US.UTF-8 UTF-8/en_US.UTF-8 UTF-8/' /etc/locale.gen
  locale-gen en_US.UTF-8
  update-locale LANG=en_US.UTF-8
fi

systemctl preset-all




