#!/bin/bash -e

apt-get install -y onboard-cpp dconf-cli dbus-x11 at-spi2-core mousetweaks acpid

install -d "/usr/share/onboard-cpp/"
install -v "$FILE_FOLDER"/onboard-cpp.dconf "/usr/share/onboard-cpp/"
install -v "$FILE_FOLDER"/a11y.dconf "/usr/share/onboard-cpp/"

## Dconf injection on the first boot + self commenting sed replace.
install -d -o 1000 -g 1000 /home/user/.config/openbox-budgie/

install -d -o 1000 -g 1000 /home/user/.local/share/onboard-cpp/themes
sed -e "s#_font></#_font>Sans</#" -e "s#Granite#Charcoal#" /usr/share/onboard-cpp/themes/Droid.theme > /home/user/.local/share/onboard-cpp/themes/Droid.theme
install -v /home/user/.local/share/onboard-cpp/themes/Droid.theme "/usr/share/onboard-cpp/themes"

rm -rf ~/.cache/pip