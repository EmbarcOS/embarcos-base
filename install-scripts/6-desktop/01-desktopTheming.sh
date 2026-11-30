#!/bin/bash -e

SKEL_DIR=/etc/skel

install -d -o 1000 -g 1000 -m 755 "$SKEL_DIR/.config/"
install -d -o 1000 -g 1000 -m 755 "$SKEL_DIR/.config/feh/"
install -d -o 1000 -g 1000 -m 755 "$SKEL_DIR/.config/gtk-3.0/"
install -d -o 1000 -g 1000 -m 755 "$SKEL_DIR/.config/gtk-4.0/"
install -d -o 1000 -g 1000 -m 755 "$SKEL_DIR/.config/openbox/"
install -d -o 1000 -g 1000 -m 755 "$SKEL_DIR/.config/pcmanfm/"
install -d -o 1000 -g 1000 -m 755 "$SKEL_DIR/.config/pcmanfm/default/"
install -d -o 1000 -g 1000 -m 755 "$SKEL_DIR/.config/libfm/"

install -o 1000 -g 1000 -m 644 -v "$FILE_FOLDER"/.gtkrc-2.0          "$SKEL_DIR/"
install -o 1000 -g 1000 -m 644 -v "$FILE_FOLDER"/settings.ini        "$SKEL_DIR/.config/gtk-3.0/"
install -o 1000 -g 1000 -m 644 -v "$FILE_FOLDER"/gtk.css             "$SKEL_DIR/.config/gtk-3.0/"
install -o 1000 -g 1000 -m 644 -v "$FILE_FOLDER"/settings-gtk4.ini   "$SKEL_DIR/.config/gtk-4.0/settings.ini"
install -o 1000 -g 1000 -m 644 -v "$FILE_FOLDER"/rc.xml              "$SKEL_DIR/.config/openbox/"
install -o 1000 -g 1000 -m 644 -v "$FILE_FOLDER"/pcmanfm.conf        "$SKEL_DIR/.config/pcmanfm/default/"
install -o 1000 -g 1000 -m 644 -v "$FILE_FOLDER"/libfm.conf          "$SKEL_DIR/.config/libfm/"
