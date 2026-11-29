#!/bin/bash
set -euo pipefail

export DEBIAN_FRONTEND=noninteractive
export TERM=dumb

apt-get update  -y -q
apt-get install -y -q wget gnupg ca-certificates

systemctl preset-all

