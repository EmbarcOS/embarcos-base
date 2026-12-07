#!/bin/bash
# Repack Debian Standard Live with the customized filesystem and stock boot files.
set -euo pipefail
export LC_ALL=C

live_arguments='persistence noeject username=user hostname=embarcos locales=en_US.UTF-8 keyboard-layouts=us nottyautologin live-config.nocomponents=user-setup,sudo,lightdm,xinit,policykit,anacron'
menus=(isolinux/isolinux.cfg isolinux/menu.cfg isolinux/live.cfg boot/grub/config.cfg boot/grub/grub.cfg)
installer_dirs=(dists firmware install pool pool-udeb)
filesystem=live/filesystem.squashfs
packages=live/filesystem.packages

fail() { printf 'stock-media: %s\n' "$*" >&2; exit 1; }

extract_files() {
    local iso=$1 destination=$2 name
    shift 2
    local command=(xorriso -no_rc -indev "stdio:$iso" -osirrox on)
    for name in "$@"; do
        mkdir -p -- "$(dirname -- "$destination/$name")"
        command+=(-extract "/$name" "$destination/$name")
    done
    "${command[@]}"
}

customize_live() {
    awk -v options="$live_arguments" '
        /^[[:blank:]]*(linux[[:blank:]]+\/live\/vmlinuz[^[:blank:]]*|append)[[:blank:]]/ &&
        /(^|[[:blank:]])boot=live([[:blank:]]|$)/ {
            recovery = ($0 ~ /(^|[[:blank:]])nosplash([[:blank:]]|$)/)
            if (recovery) {
                ++failsafe
            } else {
                ++normal
            }
            $0 = $0 " " options (recovery ? " nomodeset module_blacklist=nouveau" : "")
        }
        { print }
        END { if (!normal || !failsafe) exit 1 }
    ' "$1"
}

customize_menus() {
    local media=$1 path grub isolinux menu temp
    path="$media/isolinux/live.cfg"
    grub="$media/boot/grub/grub.cfg"
    for path in "$path" "$grub"; do
        temp=$(customize_live "$path") || fail "expected normal and fail-safe live entries in $path"
        printf '%s\n' "$temp" > "$path"
    done

    # Disable the installer submenu without changing the stock bootloader code.
    grep -Eqx '[[:blank:]]*source[[:blank:]]+/boot/grub/install_start\.cfg' "$grub" ||
        fail 'expected the stock GRUB installer submenu'
    sed -zi -E 's/(^|\n)if true; then(\n[[:space:]]*source[[:blank:]]+\/boot\/grub\/install_start\.cfg)/\1if false; then\2/' "$grub"
    awk '/^if false; then$/ { disabled = 1; next }
         /^[[:blank:]]*$/ { next }
         disabled && /^[[:blank:]]*source[[:blank:]]+\/boot\/grub\/install_start\.cfg$/ { found = 1 }
         { disabled = 0 }
         END { exit !found }' "$grub" ||
        fail 'could not disable the GRUB installer submenu'

    isolinux="$media/isolinux/isolinux.cfg"
    menu="$media/isolinux/menu.cfg"
    [[ $(grep -Ec '^timeout [0-9]+$' "$isolinux") == 1 ]] || fail 'expected one Syslinux timeout'
    [[ $(grep -Eic '^[[:blank:]]*include[[:blank:]]+install\.cfg[[:blank:]]*$' "$menu") == 1 ]] ||
        fail 'expected one stock Syslinux installer include'
    sed -i -E 's/^timeout [0-9]+$/timeout 50/' "$isolinux"
    sed -i -E '/^[[:blank:]]*include[[:blank:]]+install\.cfg[[:blank:]]*$/Id' "$menu"
    grub="$media/boot/grub/config.cfg"
    sed -i -E '/^set timeout(_style)?=/d' "$grub"
    printf '\nset timeout_style=menu\nset timeout=5\n' >> "$grub"
}

update_checksums() {
    local media=$1 algorithm=$2 manifest="$1/$2.txt" name value width regex line
    shift 2
    local -a files=("$@")
    local -A replacements=()
    case "$algorithm" in
        md5sum) width=32 ;;
        sha256sum) width=64 ;;
        *) fail "unsupported checksum manifest $algorithm" ;;
    esac
    regex="^([a-f0-9]{$width}) ([ *])(\./)?(.+)$"
    for name in "${files[@]}"; do
        value=$("$algorithm" < "$media/$name")
        replacements["$name"]=${value%% *}
    done
    {
        while IFS= read -r line; do
            [[ $line =~ $regex ]] || fail "unexpected entry in $manifest: $line"
            name=${BASH_REMATCH[4]}
            case "${name%%/*}" in
                dists|firmware|install|pool|pool-udeb) continue ;;
            esac
            if [[ -n ${replacements[$name]:-} ]]; then
                line="${replacements[$name]}${line:width}"
                unset 'replacements[$name]'
            fi
            printf '%s\n' "$line"
        done < "$manifest"
        for name in "${files[@]}"; do
            if [[ -n ${replacements[$name]:-} ]]; then
                printf '%s  ./%s\n' "${replacements[$name]}" "$name"
            fi
        done
    } > "$manifest.tmp"
    mv -- "$manifest.tmp" "$manifest"
}

boot_hashes() (
    local iso=$1 work=$2 release=$3 staging name digest
    [[ $release =~ ^[0-9]+\.[0-9]+\.[0-9]+[A-Za-z0-9.+]*-amd64$ ]] ||
        fail 'expected a Debian amd64 kernel release'
    local files=(live/vmlinuz "live/vmlinuz-$release" live/initrd.img "live/initrd.img-$release" boot/grub/efi.img)
    staging=$(mktemp -d -- "$work/stock-boot-XXXXXXXX")
    trap 'rm -rf -- "$staging"' EXIT
    extract_files "$iso" "$staging" "${files[@]}" >&2
    for name in "${files[@]}"; do
        digest=$(sha256sum < "$staging/$name")
        printf '%s  /%s\n' "${digest%% *}" "$name"
    done
)

repack() {
    local iso=$1 media=$2 output=$3 name
    local files=("${menus[@]}" "$filesystem" "$packages")
    local manifest_files=(md5sum.txt sha256sum.txt)
    extract_files "$iso" "$media" "${menus[@]}" "${manifest_files[@]}"
    for name in "${menus[@]}" "${manifest_files[@]}"; do chmod 644 -- "$media/$name"; done
    customize_menus "$media"
    update_checksums "$media" md5sum "${files[@]}"
    update_checksums "$media" sha256sum "${files[@]}"
    local command=(xorriso -no_rc -abort_on FAILURE -indev "stdio:$iso" -outdev "stdio:$output" -overwrite on -rm_r)
    for name in "${installer_dirs[@]}"; do command+=("/$name"); done
    command+=(--)
    for name in "${files[@]}" "${manifest_files[@]}"; do command+=(-map "$media/$name" "/$name"); done
    "${command[@]}" -boot_image any replay -commit -end
}

main() {
    (($# >= 3 && $# <= 4)) ||
        fail 'usage: stock-media.sh {extract|boot-hashes|repack} SOURCE.iso WORK-DIR [KERNEL-RELEASE|OUTPUT.iso]'
    case "$1" in
        extract)
            (($# == 3)) || fail 'extract expects an ISO and a working directory'
            extract_files "$2" "$3" "$filesystem" ;;
        boot-hashes)
            (($# == 4)) || fail 'boot-hashes expects a kernel release'
            boot_hashes "$2" "$3" "$4" ;;
        repack)
            (($# == 4)) || fail 'repack requires an output ISO path'
            repack "$2" "$3" "$4" ;;
        *) fail "unknown operation $1" ;;
    esac
}

if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
    main "$@"
fi
