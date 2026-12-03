#!/bin/bash -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$SCRIPT_DIR/../lib/common.sh"

install  -v "$FILE_FOLDER"/Xwrapper.config "/etc/X11/"  # Needed to allow the service file start X

apt-get -q -y install \
 xserver-xorg xinit xsettingsd arandr v4l-utils xinit \
 xserver-xorg-input-libinput xinput-calibrator xinput libinput-tools \
 gstreamer1.0-tools gstreamer1.0-plugins-base gstreamer1.0-plugins-good \
 gstreamer1.0-plugins-bad gstreamer1.0-plugins-ugly gstreamer1.0-libav \
 gstreamer1.0-plugins-good gstreamer1.0-plugins-bad gstreamer1.0-alsa v4l-utils \
 gstreamer1.0-libav alsa-utils libavahi-compat-libdnssd-dev \
 budgie-desktop budgie-weathershow-applet budgie-rotation-lock-applet \
 wmctrl dialog lxterminal lxtask thunar file-roller \
 openbox-budgie openbox-budgie-session \
 network-manager-gnome system-config-printer \
 chromium chromium-common chromium-sandbox

if [ "${LMBUILD:-raspios}" = "raspios" ]; then
  apt-get -q -y install \
    xserver-xorg-video-fbturbo gldriver-test rpi-chromium-mods
fi

install -o 1000 -g 1000 -d /home/user/.local
install -o 1000 -g 1000 -d /home/user/.local/share
install -o 1000 -g 1000 -d /home/user/.local/share/desktop-directories
install -o 1000 -g 1000 -d /home/user/.local/share/applications
install -o 1000 -g 1000 -d /home/user/.local/share/icons
install -o 1000 -g 1000 -d /home/user/.local/share/sounds

# Budgie
install -d /etc/budgie-desktop
install -m 644 -v "$FILE_FOLDER"/panel.ini /etc/budgie-desktop/

# Openbox-Budgie
install -o 1000 -g 1000 -d /home/user/.config
install -o 1000 -g 1000 -d /home/user/.config/openbox-budgie
install -o 1000 -g 1000 -v "$FILE_FOLDER"/autostart /home/user/.config/openbox-budgie/

# Thunar file manager
install -o 1000 -g 1000 -d /home/user/.config/xfce4
install -o 1000 -g 1000 -d /home/user/.config/xfce4/xfconf
install -o 1000 -g 1000 -d /home/user/.config/xfce4/xfconf/xfce-perchannel-xml
install -o 1000 -g 1000 -v "$FILE_FOLDER"/thunar.xml /home/user/.config/xfce4/xfconf/xfce-perchannel-xml/

install -d /usr/local/share/applications
install -v "$FILE_FOLDER"/scale-up.desktop /usr/local/share/applications/
install -v "$FILE_FOLDER"/scale-down.desktop /usr/local/share/applications/

install -v -m 755 "$FILE_FOLDER"/scale-up /usr/local/bin/
install -v -m 755 "$FILE_FOLDER"/scale-down /usr/local/bin/

install -v -m 755 "$FILE_FOLDER"/twofing-detect.sh /usr/local/sbin/twofing-detect

# replace budgie-wm with openbox-budgie
sed -i 's/org.buddiesofbudgie.BudgieWm;//' /usr/share/gnome-session/sessions/org.buddiesofbudgie.BudgieDesktop.session
