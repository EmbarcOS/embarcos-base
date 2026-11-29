#!/bin/bash
set -euo pipefail

SKEL_DIR=/etc/skel

date --rfc-3339=seconds > $SKEL_DIR/.build-ts
