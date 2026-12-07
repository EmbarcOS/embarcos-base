#!/bin/bash
# Report the compressed and expanded disk sizes and the SquashFS settings.
set -euo pipefail
export LC_ALL=C

(($# == 4)) || { echo 'Usage: report-image-sizes.sh PREFIX SQUASHFS IMAGE-BYTES PERSISTENCE-MIB' >&2; exit 1; }
image="$1.img.xz"
squashfs=$2
raw_bytes=$3
persistence_mib=$4
[[ $raw_bytes =~ ^(0|[1-9][0-9]*)$ && $persistence_mib =~ ^(0|[1-9][0-9]*)$ ]] ||
    { echo 'Image bytes and persistence size must be decimal integers' >&2; exit 1; }

stats=$(unsquashfs -s "$squashfs")
image_bytes=$(stat -c '%s' -- "$image")
squashfs_bytes=$(stat -c '%s' -- "$squashfs")
compression=$(awk '$1 == "Compression" {print $2; exit}' <<< "$stats")
block=$(awk '$1 == "Block" && $2 == "size" {print $3; exit}' <<< "$stats")
filter=$(sed -nE 's/^[[:blank:]]*Filters selected:[[:blank:]]*(.+)$/\1/p' <<< "$stats")
[[ -n $compression && $block =~ ^[1-9][0-9]*$ ]] ||
    { printf 'Missing SquashFS compression metadata\n%s\n' "$stats" >&2; exit 1; }

json_string() {
    local value=$1
    value=${value//\\/\\\\}
    value=${value//\"/\\\"}
    value=${value//$'\n'/\\n}
    value=${value//$'\r'/\\r}
    value=${value//$'\t'/\\t}
    printf '"%s"' "$value"
}

cat <<JSON
{
  "schema_version": 1,
  "images": [
    {
      "filename": $(json_string "${image##*/}"),
      "bytes": $image_bytes,
      "uncompressed_bytes": $raw_bytes
    }
  ],
  "squashfs": {
    "bytes": $squashfs_bytes,
    "block_size_bytes": $block,
    "compression": $(json_string "$compression"),
    "bcj_filter": $(json_string "${filter:-none}")
  },
  "persistence_size_mib": $persistence_mib
}
JSON
