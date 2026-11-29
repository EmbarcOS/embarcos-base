#!/bin/bash
set -euo pipefail

SKEL_DIR=/etc/skel

echo 'PATH="/usr/local/sbin:/usr/sbin:/sbin:/usr/local/bin:$PATH"' >> $SKEL_DIR/.profile  # Give user capability to halt and reboot
