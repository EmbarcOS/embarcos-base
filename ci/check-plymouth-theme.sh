#!/bin/bash
# Run the distribution's real Plymouth script renderer on a memory display.
set -euo pipefail

repo_dir=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
theme_dir="$repo_dir/install-scripts/2-baseSystem/files/embarcos"
output_dir=${1:-"$repo_dir/build/plymouth-preview"}
mkdir -p "$output_dir"
output_dir=$(cd "$output_dir" && pwd)
test_work=$(mktemp -d)
trap 'rm -rf "$test_work"' EXIT

compiler=${CC:-cc}
if [[ -n ${PLYMOUTH_TEST_PREFIX:-} ]]; then
    # An ordinary extraction of Debian's plymouth, plymouth-label and
    # libplymouth-dev packages works without installing host boot services.
    lib_dir="$PLYMOUTH_TEST_PREFIX/usr/lib/$($compiler -dumpmachine)"
    include_dir="$PLYMOUTH_TEST_PREFIX/usr/include/plymouth-1"
    plugin_dir="$lib_dir/plymouth"
    flags=("-I$PLYMOUTH_TEST_PREFIX/usr/include" "-I$include_dir/ply" "-I$include_dir/ply-splash-core"
           "-I$include_dir/ply-splash-graphics" "-L$lib_dir"
           -lply-splash-core -lply -lm -ldl)
    export LD_LIBRARY_PATH="$lib_dir${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
else
    # libplymouth-dev provides these pkg-config entries on Debian Trixie.
    read -r -a flags <<< "$(pkg-config --cflags --libs ply-splash-graphics) -ldl"
    plugin_dir=$(pkg-config --variable=pluginsdir ply-splash-graphics)
fi

"$compiler" -std=c11 -O2 -Wall -Wextra -Werror -rdynamic \
    "$repo_dir/ci/check-plymouth-theme.c" -o "$test_work/check-theme" "${flags[@]}"

# Keep every descriptor setting, rebasing only its installed file paths.
python3 - "$theme_dir" "$test_work/embarcos.plymouth" <<'PY'
import configparser
from pathlib import Path
import sys

theme = Path(sys.argv[1])
config = configparser.ConfigParser(interpolation=None)
config.optionxform = str
config.read(theme / "embarcos.plymouth")
config["script"]["ImageDir"] = str(theme)
config["script"]["ScriptFile"] = str(theme / Path(config["script"]["ScriptFile"]).name)
with open(sys.argv[2], "w") as stream:
    config.write(stream)
PY

for size in 800x480 1024x600 1920x1080 600x1024; do
    "$test_work/check-theme" "$test_work/embarcos.plymouth" "$plugin_dir" "$output_dir" \
        "${size%x*}" "${size#*x}" boot
done
"$test_work/check-theme" "$test_work/embarcos.plymouth" "$plugin_dir" "$output_dir" \
    800 480 shutdown
printf 'Plymouth runtime previews: %s\n' "$output_dir"
