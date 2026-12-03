#!/bin/bash -e

USER_HOME_DIR=/home/user

install -d -o 1000 -g 1000 -m 755 "$USER_HOME_DIR/.config/"
install -d -o 1000 -g 1000 -m 755 "$USER_HOME_DIR/.config/feh/"
install -d -o 1000 -g 1000 -m 755 "$USER_HOME_DIR/.config/gtk-3.0/"
install -d -o 1000 -g 1000 -m 755 "$USER_HOME_DIR/.config/gtk-4.0/"
install -d -o 1000 -g 1000 -m 755 "$USER_HOME_DIR/.config/openbox-budgie/"
install -d -o 1000 -g 1000 -m 755 "$USER_HOME_DIR/.config/pcmanfm/"
install -d -o 1000 -g 1000 -m 755 "$USER_HOME_DIR/.config/pcmanfm/default/"
install -d -o 1000 -g 1000 -m 755 "$USER_HOME_DIR/.config/libfm/"

install -o 1000 -g 1000 -m 644 -v "$FILE_FOLDER"/.gtkrc-2.0          "$USER_HOME_DIR/"
install -o 1000 -g 1000 -m 644 -v "$FILE_FOLDER"/settings.ini        "$USER_HOME_DIR/.config/gtk-3.0/"
install -o 1000 -g 1000 -m 644 -v "$FILE_FOLDER"/gtk.css             "$USER_HOME_DIR/.config/gtk-3.0/"
install -o 1000 -g 1000 -m 644 -v "$FILE_FOLDER"/settings-gtk4.ini   "$USER_HOME_DIR/.config/gtk-4.0/settings.ini"
install -o 1000 -g 1000 -m 644 -v "$FILE_FOLDER"/rc.xml              "$USER_HOME_DIR/.config/openbox-budgie/"
install -o 1000 -g 1000 -m 644 -v "$FILE_FOLDER"/pcmanfm.conf        "$USER_HOME_DIR/.config/pcmanfm/default/"
install -o 1000 -g 1000 -m 644 -v "$FILE_FOLDER"/libfm.conf          "$USER_HOME_DIR/.config/libfm/"
