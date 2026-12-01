#!/bin/bash
set -euo pipefail

SCRIPT_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
REPO_DIR=$(cd -- "$SCRIPT_DIR/.." && pwd)
WORK_DIR="$REPO_DIR/build/live-amd64"
OUTPUT_DIR="$REPO_DIR/dist"
BUILD_VERSION=$(date -u +%Y-%m-%d-r%H%M)
PERSISTENCE_SIZE_MIB=4096
PREPARE_ONLY=false

usage() {
    cat <<'USAGE'
Usage: live-build/build.sh [options]

Build the EmbarcOS Debian Trixie amd64 live ISO and persistent USB/disk image.
The full build requires root on native Debian Trixie amd64. For a container
build, run ci/build-live-ci.sh from a Linux amd64 Docker host instead.

  --prepare-only              Copy the configuration and shared stages, without root
  --work-dir DIRECTORY        New or empty working directory (default: build/live-amd64)
  --output-dir DIRECTORY      Artifact directory (default: dist)
  --version VERSION           Artifact version (default: UTC date/time)
  --persistence-size-mib SIZE  Ext4 persistence partition, 256–131072 MiB (default: 4096)
  -h, --help                  Show this help

An existing nonempty work directory is never deleted or reused automatically.
USAGE
}

fail() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }
value_required() { [[ $# -ge 2 && -n "$2" ]] || fail "Missing value for $1"; }

while [[ $# -gt 0 ]]; do
    case "$1" in
        --prepare-only) PREPARE_ONLY=true; shift ;;
        --work-dir) value_required "$@"; WORK_DIR=$2; shift 2 ;;
        --output-dir) value_required "$@"; OUTPUT_DIR=$2; shift 2 ;;
        --version) value_required "$@"; BUILD_VERSION=$2; shift 2 ;;
        --persistence-size-mib) value_required "$@"; PERSISTENCE_SIZE_MIB=$2; shift 2 ;;
        -h|--help) usage; exit 0 ;;
        *) fail "Unknown option: $1" ;;
    esac
done

[[ "$BUILD_VERSION" =~ ^[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}$ ]] || fail 'Invalid version: use 1–64 letters, digits, dots, underscores or hyphens'
[[ "$PERSISTENCE_SIZE_MIB" =~ ^[1-9][0-9]{0,5}$ ]] || fail 'Invalid persistence size'
(( PERSISTENCE_SIZE_MIB >= 256 && PERSISTENCE_SIZE_MIB <= 131072 )) || fail 'Persistence size must be 256–131072 MiB'
WORK_DIR=$(realpath -m -- "$WORK_DIR")
OUTPUT_DIR=$(realpath -m -- "$OUTPUT_DIR")
[[ "$REPO_DIR" != "$WORK_DIR" && "$REPO_DIR" != "$WORK_DIR/"* ]] || fail 'Work directory cannot contain the source repository'
for source_dir in "$REPO_DIR/install-scripts" "$SCRIPT_DIR" "$REPO_DIR/.git"; do
    [[ "$WORK_DIR" != "$source_dir" && "$WORK_DIR" != "$source_dir/"* ]] || fail 'Work directory cannot be inside the source files'
done
[[ "$OUTPUT_DIR" != "$WORK_DIR" && "$OUTPUT_DIR" != "$WORK_DIR/"* ]] || fail 'Output directory must be outside the work directory'
if [[ -e "$WORK_DIR" ]]; then
    [[ -d "$WORK_DIR" ]] || fail 'Work directory is not a directory'
    [[ -z "$(find "$WORK_DIR" -mindepth 1 -maxdepth 1 -print -quit)" ]] || fail "Work directory is not empty: $WORK_DIR"
fi

if [[ "$PREPARE_ONLY" == false ]]; then
    [[ $EUID -eq 0 ]] || fail 'A full live-build needs root; use --prepare-only to inspect the configuration'
    [[ $(dpkg --print-architecture) == amd64 ]] || fail 'Build on native amd64'
    host_codename=$(. /etc/os-release; printf '%s' "${VERSION_CODENAME:-}")
    [[ "$host_codename" == trixie ]] || fail 'Build inside Debian Trixie (or use ci/build-live-ci.sh)'
    for command in lb xorriso mke2fs unsquashfs python3 xz sha256sum; do
        command -v "$command" >/dev/null || fail "Required command is missing: $command"
    done
fi

mkdir -p -- "$WORK_DIR"
cp -a -- "$SCRIPT_DIR/auto" "$WORK_DIR/auto"
cp -a -- "$SCRIPT_DIR/config" "$WORK_DIR/config"
mkdir -p -- "$WORK_DIR/config/includes.chroot/install-scripts" "$WORK_DIR/config/includes.chroot/etc"
cp -a -- "$REPO_DIR/install-scripts/." "$WORK_DIR/config/includes.chroot/install-scripts/"
chmod +x "$WORK_DIR/auto/config" "$WORK_DIR/config/hooks/live/0100-embarcos.hook.chroot"
source_commit=$(git -c safe.directory="$REPO_DIR" -C "$REPO_DIR" rev-parse HEAD 2>/dev/null || printf unknown)
cat > "$WORK_DIR/config/includes.chroot/etc/embarcos-build" <<BUILDINFO
version=$BUILD_VERSION
distribution=trixie
architecture=amd64
profile=debian-live
source_commit=$source_commit
persistence_size_mib=$PERSISTENCE_SIZE_MIB
BUILDINFO

printf 'Prepared configuration: %s\n' "$WORK_DIR"
if [[ "$PREPARE_ONLY" == true ]]; then
    exit 0
fi

artifact="embarcos-trixie-amd64-$BUILD_VERSION"
mkdir -p -- "$OUTPUT_DIR"
for suffix in iso img.xz iso.sha256 img.xz.sha256 packages build-info sizes.json; do
    [[ ! -e "$OUTPUT_DIR/$artifact.$suffix" && ! -L "$OUTPUT_DIR/$artifact.$suffix" ]] || fail "Output already exists: $artifact.$suffix"
done

cd -- "$WORK_DIR"
lb config
lb build 2>&1 | tee build.log

shopt -s nullglob
isos=("$WORK_DIR"/*.iso)
[[ ${#isos[@]} -eq 1 ]] || fail 'Expected exactly one live-build ISO'
package_manifests=("$WORK_DIR"/*.packages)
[[ ${#package_manifests[@]} -eq 1 ]] || fail 'Expected exactly one live-build package manifest'

bash "$SCRIPT_DIR/make-persistent-image.sh" "${isos[0]}" "$WORK_DIR/$artifact.img" --size-mib "$PERSISTENCE_SIZE_MIB"
raw_image_bytes=$(stat --format='%s' "$WORK_DIR/$artifact.img")
xz -T0 -6 "$WORK_DIR/$artifact.img"
cp -- "${isos[0]}" "$OUTPUT_DIR/$artifact.iso"
cp -- "$WORK_DIR/$artifact.img.xz" "$OUTPUT_DIR/$artifact.img.xz"
cp -- "${package_manifests[0]}" "$OUTPUT_DIR/$artifact.packages"
cp -- "$WORK_DIR/config/includes.chroot/etc/embarcos-build" "$OUTPUT_DIR/$artifact.build-info"
cd -- "$OUTPUT_DIR"
sha256sum "$artifact.iso" > "$artifact.iso.sha256"
sha256sum "$artifact.img.xz" > "$artifact.img.xz.sha256"
python3 "$SCRIPT_DIR/report-image-sizes.py" "$OUTPUT_DIR/$artifact" \
    "$WORK_DIR/binary/live/filesystem.squashfs" "$raw_image_bytes" "$PERSISTENCE_SIZE_MIB" \
    > "$artifact.sizes.json"
printf 'Built persistent image: %s/%s.img.xz\n' "$OUTPUT_DIR" "$artifact"
