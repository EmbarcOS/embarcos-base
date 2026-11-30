#!/bin/bash
set -euo pipefail

if [ "${LMBUILD:-raspios}" = "debian-live" ]; then
  # The shared cleanup stage uses hardlink, already present on Raspberry Pi OS.
  apt-get install -y -q hardlink
fi

