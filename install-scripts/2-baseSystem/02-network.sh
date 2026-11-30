#!/bin/bash -e

# Network manager
apt-get install -y -q network-manager make avahi-daemon bridge-utils wakeonlan

# Resolve <host>.local
install -v "$FILE_FOLDER"/hostname "/etc/"
cat "$FILE_FOLDER"/hosts >> /etc/hosts
sed -i '/raspberrypi/d' /etc/hosts

# Access Point management
install -m0600 -v "$FILE_FOLDER"/bbn-hotspot.nmconnection "/etc/NetworkManager/system-connections/"
systemctl disable dnsmasq || true

sed -i 's/\[main\]$/[main]\ndns=dnsmasq/' /etc/NetworkManager/NetworkManager.conf

echo 'ap_scan=1' >> /etc/wpa_supplicant/wpa_supplicant.conf
echo 'country=US' >> /etc/wpa_supplicant/wpa_supplicant.conf
echo 'options cfg80211 ieee80211_regdom=US' > /etc/modprobe.d/cfg80211.conf
