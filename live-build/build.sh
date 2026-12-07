#!/bin/bash
set -euo pipefail

SCRIPT_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
REPO_DIR=$(cd -- "$SCRIPT_DIR/.." && pwd)
WORK_DIR="$REPO_DIR/build/live-amd64"
OUTPUT_DIR="$REPO_DIR/dist"
BUILD_VERSION=$(date -u +%Y-%m-%d-r%H%M)
PERSISTENCE_SIZE_MIB=4096
PREPARE_ONLY=false
BASE_ISO=
source "$SCRIPT_DIR/stock-base.conf"

usage() {
    cat <<'USAGE'
Usage: live-build/build.sh [options]

Customize the official Debian Standard Live ISO and build a persistent USB image.
The full build requires root on native Debian Trixie amd64. For a container
build, run ci/build-live-ci.sh from a Linux amd64 Docker host instead.

  --prepare-only              Copy the shared stages and build metadata, without root
  --base-iso PATH             Use a local copy of the pinned Debian Standard Live ISO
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
        --base-iso) value_required "$@"; BASE_ISO=$2; shift 2 ;;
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
    [[ $EUID -eq 0 ]] || fail 'Customizing the stock live filesystem requires root'
    [[ $(dpkg --print-architecture) == amd64 ]] || fail 'Build on native amd64'
    host_codename=$(. /etc/os-release; printf '%s' "${VERSION_CODENAME:-}")
    [[ "$host_codename" == trixie ]] || fail 'Build inside Debian Trixie (or use ci/build-live-ci.sh)'
    for command in curl xorriso mke2fs unsquashfs mksquashfs python3 xz sha256sum sha512sum mount chroot; do
        command -v "$command" >/dev/null || fail "Required command is missing: $command"
    done
    if [[ -n "$BASE_ISO" ]]; then
        BASE_ISO=$(realpath -e -- "$BASE_ISO")
        [[ -f "$BASE_ISO" ]] || fail 'The base ISO must be a regular file'
    fi
fi

mkdir -p -- "$WORK_DIR/staging/install-scripts"
cp -a -- "$REPO_DIR/install-scripts/." "$WORK_DIR/staging/install-scripts/"
source_commit=$(git -c safe.directory="$REPO_DIR" -C "$REPO_DIR" rev-parse HEAD 2>/dev/null || printf unknown)
cat > "$WORK_DIR/staging/embarcos-build" <<BUILDINFO
version=$BUILD_VERSION
distribution=trixie
architecture=amd64
profile=debian-live
source_commit=$source_commit
persistence_size_mib=$PERSISTENCE_SIZE_MIB
base_iso=$base_name
base_sha512=$base_sha512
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

exec > >(tee "$WORK_DIR/build.log") 2>&1
if [[ -z "$BASE_ISO" ]]; then
    BASE_ISO="$WORK_DIR/$base_name"
    for url in "$base_url" "$base_url" "$base_archive_url"; do
        if curl --fail --location --silent --show-error --continue-at - --max-time 900 \
            --output "$BASE_ISO.part" "$url"; then
            mv -- "$BASE_ISO.part" "$BASE_ISO"
            break
        fi
    done
fi
[[ -f "$BASE_ISO" ]] || fail "Could not download $base_name"
printf '%s  %s\n' "$base_sha512" "$BASE_ISO" | sha512sum -c -

media="$WORK_DIR/media"
root="$WORK_DIR/rootfs"
squashfs="$media/live/filesystem.squashfs"
packages="$media/live/filesystem.packages"
stock_media="$SCRIPT_DIR/stock-media.py"
python3 "$stock_media" extract "$BASE_ISO" "$media"
unsquashfs -no-progress -d "$root" "$squashfs"
rm -- "$squashfs"

installed_packages() {
    chroot "$root" dpkg-query -W -f='${db:Status-Status}\t${binary:Package}\t${Version}\n' |
        awk -F '\t' '$1 == "installed" { print $2 "\t" $3 }' | LC_ALL=C sort
}

boot_packages() {
    installed_packages | awk '$1 ~ /^(linux-image-|firmware-|initramfs-tools|live-boot|intel-microcode$|amd64-microcode$|bluez-firmware$)/'
}

hardware_hash() (
    cd -- "$root"
    export LC_ALL=C
    {
        find usr/lib/modules usr/lib/firmware -type f -print0 | sort -z | xargs -0r sha256sum
        find usr/lib/modules usr/lib/firmware -type l -printf '%p\t%l\n' | sort
    } | sha256sum
)

release=$(installed_packages | sed -nE 's/^linux-image-([0-9]+\.[0-9]+\.[0-9]+[A-Za-z0-9.+]*-amd64)[[:blank:]].*/\1/p')
[[ "$release" =~ ^[0-9]+\.[0-9]+\.[0-9]+[A-Za-z0-9.+]*-amd64$ ]] || fail 'Expected one stock Debian amd64 kernel'
printf 'base_kernel=%s\n' "$release" >> "$WORK_DIR/staging/embarcos-build"
install -m 644 "$WORK_DIR/staging/embarcos-build" "$root/etc/embarcos-build"
python3 "$stock_media" boot-hashes "$BASE_ISO" "$media" "$release" > "$WORK_DIR/stock-boot.sha256"
install -m 644 "$WORK_DIR/stock-boot.sha256" "$root/etc/embarcos-stock-boot.sha256"
boot_packages > "$WORK_DIR/stock-boot.packages"
hardware_hash > "$WORK_DIR/stock-hardware.sha256"

customize_root() (
    # Keep build-time mounts and resolver/service policy out of the image.
    saved="$WORK_DIR/staging/stock-config"
    mkdir -- "$saved"
    staged=()
    cleanup() {
        for directory in sys proc dev; do
            if mountpoint -q "$root/$directory"; then umount -R "$root/$directory"; fi
        done
        for file in "${staged[@]}"; do
            if [[ -e "$saved/$file" || -L "$saved/$file" ]]; then
                mv -fT -- "$saved/$file" "$root/$file"
            else
                rm -f -- "$root/$file"
            fi
        done
    }
    trap cleanup EXIT
    for file in etc/resolv.conf usr/sbin/policy-rc.d etc/initramfs-tools/update-initramfs.conf; do
        mkdir -p -- "$saved/${file%/*}"
        if [[ -e "$root/$file" || -L "$root/$file" ]]; then
            mv -- "$root/$file" "$saved/$file"
        fi
        staged+=("$file")
    done
    cp -L -- /etc/resolv.conf "$root/etc/resolv.conf"
    printf '#!/bin/sh\nexit 101\n' > "$root/usr/sbin/policy-rc.d"
    chmod 755 "$root/usr/sbin/policy-rc.d"
    printf 'update_initramfs=no\n' > "$root/etc/initramfs-tools/update-initramfs.conf"
    mount --rbind /dev "$root/dev"
    mount --make-rslave "$root/dev"
    mount -t proc proc "$root/proc"
    mount -t sysfs sysfs "$root/sys"

    # The stock ISO sources include its mounted USB as a local archive. Use the
    # official online archives for installing and updating EmbarcOS packages.
    rm -- "$root/etc/apt/sources.list"
    cat > "$root/etc/apt/sources.list.d/debian.sources" <<'SOURCES'
Types: deb
URIs: https://deb.debian.org/debian
Suites: trixie trixie-updates
Components: main contrib non-free non-free-firmware
Signed-By: /usr/share/keyrings/debian-archive-keyring.gpg

Types: deb
URIs: https://security.debian.org/debian-security
Suites: trixie-security
Components: main contrib non-free non-free-firmware
Signed-By: /usr/share/keyrings/debian-archive-keyring.gpg
SOURCES

    # Refresh applications while keeping the exact stock kernel and firmware.
    chroot "$root" apt-mark showhold | LC_ALL=C sort > "$saved/holds"
    cut -f1 "$WORK_DIR/stock-boot.packages" > "$saved/boot-packages"
    comm -23 "$saved/boot-packages" "$saved/holds" > "$saved/new-holds"
    xargs -r chroot "$root" apt-mark hold < "$saved/new-holds"
    cp -a -- "$WORK_DIR/staging/install-scripts" "$root/install-scripts"
    chroot "$root" env LMBUILD=debian-live bash -ec 'cd /install-scripts && bash ./install.sh 0 2 4 6 8 a'
    xargs -r chroot "$root" apt-mark unhold < "$saved/new-holds"
    rm -rf -- "$root/install-scripts"
    find "$root/var/lib/apt/lists" "$root/var/cache/apt" -mindepth 1 -delete
)

customize_root
diff -u "$WORK_DIR/stock-boot.packages" <(boot_packages)
diff -u "$WORK_DIR/stock-hardware.sha256" <(hardware_hash)
installed_packages > "$packages"
mksquashfs "$root" "$squashfs" -noappend -comp xz -b 1M -Xbcj x86 -no-progress
rm -rf -- "$root"

iso="$OUTPUT_DIR/$artifact.iso"
python3 "$stock_media" repack "$BASE_ISO" "$media" "$iso"
python3 "$stock_media" boot-hashes "$iso" "$media" "$release" > "$WORK_DIR/repacked-boot.sha256"
diff -u "$WORK_DIR/stock-boot.sha256" "$WORK_DIR/repacked-boot.sha256"
if [[ "$BASE_ISO" == "$WORK_DIR/$base_name" ]]; then rm -- "$BASE_ISO"; fi

bash "$SCRIPT_DIR/make-persistent-image.sh" "$iso" "$WORK_DIR/$artifact.img" --size-mib "$PERSISTENCE_SIZE_MIB"
raw_image_bytes=$(stat --format='%s' "$WORK_DIR/$artifact.img")
xz -T0 -6 "$WORK_DIR/$artifact.img"
cp -- "$WORK_DIR/$artifact.img.xz" "$OUTPUT_DIR/$artifact.img.xz"
cp -- "$packages" "$OUTPUT_DIR/$artifact.packages"
cp -- "$WORK_DIR/staging/embarcos-build" "$OUTPUT_DIR/$artifact.build-info"
cd -- "$OUTPUT_DIR"
sha256sum "$artifact.iso" > "$artifact.iso.sha256"
sha256sum "$artifact.img.xz" > "$artifact.img.xz.sha256"
python3 "$SCRIPT_DIR/report-image-sizes.py" "$OUTPUT_DIR/$artifact" \
    "$squashfs" "$raw_image_bytes" "$PERSISTENCE_SIZE_MIB" \
    > "$artifact.sizes.json"
printf 'Built persistent image: %s/%s.img.xz\n' "$OUTPUT_DIR" "$artifact"
