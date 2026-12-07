#!/bin/bash
# Add an ext4 persistence partition to a Debian hybrid ISO using regular files.
set -euo pipefail
export LC_ALL=C

fail() { printf 'make-persistent-image: %s\n' "$*" >&2; exit 1; }

usage() {
    cat <<'HELP'
Usage: make-persistent-image.sh INPUT.iso OUTPUT.img [--size-mib SIZE]

Create a persistent, BIOS/UEFI bootable disk image without root or mounts.
The ext4 partition size must be 64–1048576 MiB (default: 4096).
HELP
}

size_mib=4096
paths=()
while (($#)); do
    case "$1" in
        -h|--help) usage; exit 0 ;;
        --size-mib)
            (($# >= 2)) || fail '--size-mib requires a value'
            size_mib=$2; shift 2 ;;
        --size-mib=*) size_mib=${1#*=}; shift ;;
        --) shift; paths+=("$@"); break ;;
        -*) fail "unknown option $1" ;;
        *) paths+=("$1"); shift ;;
    esac
done
((${#paths[@]} == 2)) || fail 'expected INPUT.iso and OUTPUT.img (see --help)'
[[ $size_mib =~ ^[0-9]{1,7}$ ]] &&
    ((10#$size_mib >= 64 && 10#$size_mib <= 1048576)) ||
    fail '--size-mib must be between 64 and 1048576'
persistence_bytes=$((10#$size_mib * 1024 * 1024))

[[ -f ${paths[0]} && ! -L ${paths[0]} ]] || fail 'input must be a regular file, not a symlink or a device'
source=$(realpath -- "${paths[0]}")
destination=$(realpath -ms -- "${paths[1]}")
[[ $source != "$destination" ]] || fail 'input and output must be different files'
[[ ! -e $destination && ! -L $destination ]] || fail 'output already exists; refusing to overwrite'
parent=$(dirname -- "$destination")
[[ -d $parent ]] || fail 'output parent directory does not exist'

for command in xorriso mkfs.ext4 od dd gzip; do
    command -v "$command" >/dev/null || fail "missing build tool: $command"
done

hex_bytes() {
    od -An -v -tx1 -j "$2" -N "$3" -- "$1" | tr -d '[:space:]'
}

read_uints() {
    local image=$1 offset=$2 width=$3 count=$4
    od -An -v --endian=little -t "u$width" -w"$((width * count))" \
        -j "$offset" -N "$((width * count))" -- "$image"
}

read_bytes() {
    dd if="$1" iflag=skip_bytes,count_bytes skip="$2" count="$3" status=none
}

# The gzip trailer stores the standard little-endian CRC32 used by GPT.
crc32() {
    gzip -n -1 -c | tail -c 8 | od -An --endian=little -tu4 -N4 | tr -d '[:space:]'
}

boot_report() {
    local report
    report=$(xorriso -no_rc -abort_on FAILURE -indev "stdio:$1" \
        -report_el_torito plain -report_system_area plain 2>&1) || fail "$report"
    grep -Eq 'El Torito boot img[[:space:]]*:[[:space:]]+[0-9]+[[:space:]]+BIOS[[:space:]]+y' <<< "$report" &&
    grep -Eq 'El Torito boot img[[:space:]]*:[[:space:]]+[0-9]+[[:space:]]+UEFI[[:space:]]+y' <<< "$report" &&
    [[ $report == *MBR* ]] || fail 'input and output must be hybrid images with BIOS and UEFI boot entries'
}

mbr_partitions() {
    local image=$1 sectors=$2 number offset start length type
    [[ $(hex_bytes "$image" 510 2) == 55aa && $(hex_bytes "$image" 0 440) =~ [1-9a-f] ]] ||
        fail 'missing hybrid boot code or MBR signature'
    for number in 1 2 3 4; do
        offset=$((446 + (number - 1) * 16))
        read -r start length <<< "$(read_uints "$image" "$((offset + 8))" 4 2)"
        ((length)) || continue
        ((start + length <= sectors)) || fail "MBR partition $number extends beyond the image"
        type=$(hex_bytes "$image" "$((offset + 4))" 1)
        printf 'MBR %s %s %s %s\n' "$number" "$start" "$length" "$type"
    done
}

validate_gpt_header() {
    local image=$1 lba=$2 sectors=$3 offset length stored_crc calculated_crc
    local current backup first last table_lba count entry_size table_crc size guid
    offset=$((lba * 512))
    [[ $(hex_bytes "$image" "$offset" 8) == 4546492050415254 ]] || fail 'missing GPT header'
    read -r length stored_crc <<< "$(read_uints "$image" "$((offset + 12))" 4 2)"
    ((length >= 92 && length <= 512)) || fail 'invalid GPT header length'
    calculated_crc=$(
        {
            read_bytes "$image" "$offset" 16
            printf '\0\0\0\0'
            read_bytes "$image" "$((offset + 20))" "$((length - 20))"
        } | crc32
    )
    [[ $stored_crc == "$calculated_crc" ]] || fail 'invalid GPT header checksum'
    read -r current backup first last <<< "$(read_uints "$image" "$((offset + 24))" 8 4)"
    read -r table_lba <<< "$(read_uints "$image" "$((offset + 72))" 8 1)"
    read -r count entry_size table_crc <<< "$(read_uints "$image" "$((offset + 80))" 4 3)"
    for value in "$current" "$backup" "$first" "$last" "$table_lba"; do
        [[ $value =~ ^[0-9]{1,10}$ ]] && ((value < sectors)) || fail 'invalid GPT header geometry'
    done
    ((current == lba && first > 0 && first <= last && count > 0 &&
        entry_size >= 128 && entry_size <= 4194304 && count <= 4194304 / entry_size)) ||
        fail 'invalid GPT header geometry'
    size=$((count * entry_size))
    ((table_lba * 512 + size <= sectors * 512)) || fail 'GPT table extends beyond the image'
    calculated_crc=$(read_bytes "$image" "$((table_lba * 512))" "$size" | crc32)
    [[ $table_crc == "$calculated_crc" ]] || fail 'invalid GPT partition-table checksum'
    guid=$(hex_bytes "$image" "$((offset + 56))" 16)
    printf '%s %s %s %s %s %s %s\n' "$backup" "$first" "$last" "$table_lba" "$count" "$entry_size" "$guid"
}

gpt_partitions() {
    local image=$1 sectors=$2 primary secondary backup first last table count entry_size guid
    local backref second_first second_last second_table second_count second_entry_size second_guid
    local number offset type start end
    [[ $(hex_bytes "$image" 512 8) == 4546492050415254 ]] || return 0
    primary=$(validate_gpt_header "$image" 1 "$sectors")
    read -r backup first last table count entry_size guid <<< "$primary"
    ((backup == sectors - 1)) || fail 'backup GPT is not at the end of the image'
    secondary=$(validate_gpt_header "$image" "$backup" "$sectors")
    read -r backref second_first second_last second_table second_count second_entry_size second_guid <<< "$secondary"
    ((backref == 1 && second_first == first && second_last == last &&
        second_count == count && second_entry_size == entry_size)) &&
        [[ $second_guid == "$guid" ]] &&
        cmp -s <(read_bytes "$image" "$((table * 512))" "$((count * entry_size))") \
               <(read_bytes "$image" "$((second_table * 512))" "$((count * entry_size))") ||
        fail 'primary and backup GPT tables disagree'
    for ((number = 1; number <= count; ++number)); do
        offset=$((table * 512 + (number - 1) * entry_size))
        type=$(hex_bytes "$image" "$offset" 16)
        [[ $type =~ [1-9a-f] ]] || continue
        read -r start end <<< "$(read_uints "$image" "$((offset + 32))" 8 2)"
        [[ $start =~ ^[0-9]{1,10}$ && $end =~ ^[0-9]{1,10}$ ]] &&
            ((start <= end && end < sectors)) || fail 'GPT partition extends beyond the image'
        printf 'GPT %s %s %s %s\n' "$number" "$start" "$((end - start + 1))" "$type"
    done
}

validate_image() {
    local image=$1 size mbr gpt table number start length type offset
    local persistence_start= persistence_length=
    size=$(stat -c '%s' -- "$image")
    ((size % 512 == 0)) || fail 'output is not sector aligned'
    mbr=$(mbr_partitions "$image" "$((size / 512))")
    gpt=$(gpt_partitions "$image" "$((size / 512))")
    while read -r table number start length type; do
        [[ -n $table ]] || continue
        offset=$((start * 512 + 1024))
        if [[ $(hex_bytes "$image" "$((offset + 56))" 2) == 53ef &&
              $(hex_bytes "$image" "$((offset + 120))" 16) == 70657273697374656e63650000000000 ]]; then
            [[ -z $persistence_start || ( $start == "$persistence_start" && $length == "$persistence_length" ) ]] ||
                fail 'expected exactly one ext4 partition labelled persistence'
            persistence_start=$start
            persistence_length=$length
        fi
    done <<< "$mbr"$'\n'"$gpt"
    [[ -n $persistence_start ]] || fail 'expected exactly one ext4 partition labelled persistence'
    ((persistence_length * 512 == persistence_bytes)) || fail 'persistence partition has an unexpected size'
    while read -r table number start length type; do
        [[ -n $table ]] || continue
        if [[ ( $start == "$persistence_start" && $length == "$persistence_length" ) ||
              ( $table == MBR && $type == ee ) ]]; then
            continue
        fi
        if ((persistence_start < start + length && start < persistence_start + persistence_length)); then
            fail "persistence overlaps $table partition $number"
        fi
    done <<< "$mbr"$'\n'"$gpt"
    printf '%s\n' "$persistence_start"
}

# Preserve errors from partition and header helpers called inside substitutions.
shopt -s inherit_errexit
source_bytes=$(stat -c '%s' -- "$source")
source_partitions=$(mbr_partitions "$source" "$((source_bytes / 512))")
if grep -q '^MBR 3 ' <<< "$source_partitions"; then
    fail 'input already uses MBR partition 3; refusing to replace it'
fi
boot_report "$source"
((source_bytes + persistence_bytes < 4294967296 * 512)) || fail 'combined image would exceed the MBR address range'

work=$(mktemp -d -- "$parent/.$(basename -- "$destination")-XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
mkdir -- "$work/seed"
printf '/ union\n' > "$work/seed/persistence.conf"
chmod 644 "$work/seed/persistence.conf"
filesystem="$work/persistence.ext4"
truncate -s "$persistence_bytes" -- "$filesystem"
mkfs.ext4 -q -F -L persistence -m 0 -E root_owner=0:0,lazy_itable_init=0,lazy_journal_init=0 \
    -d "$work/seed" "$filesystem"

# Replay both stock boot records and put the backup GPT at the disk end.
image="$work/image.img"
output=$(xorriso -no_rc -abort_on FAILURE -indev "stdio:$source" -outdev "stdio:$image" \
    -boot_image any replay -append_partition 3 0x83 "$filesystem" \
    -padding 0 -compliance no_emul_toc -commit -end 2>&1) || fail "$output"
boot_report "$image"
start=$(validate_image "$image")
# Hard-link on the same filesystem without overwriting any concurrent output.
ln -T -- "$image" "$destination"
printf 'Created %s: persistence starts at sector %s, %s MiB, full-root overlay (/ union).\n' \
    "$destination" "$start" "$((persistence_bytes / 1024 / 1024))"
