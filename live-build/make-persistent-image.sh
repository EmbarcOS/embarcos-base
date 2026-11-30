#!/bin/bash
# Add an ext4 persistence partition to a Debian live-build hybrid ISO.
# All operations use ordinary files; this script never opens a disk device.
set -euo pipefail

exec python3 - "$@" <<'PY'
import argparse
import os
from pathlib import Path
import re
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import zlib


def fail(message):
    raise ValueError(message)


def run(command):
    result = subprocess.run(command, text=True, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT)
    if result.returncode:
        fail(f"{command[0]} failed ({result.returncode}):\n{result.stdout}")
    return result.stdout


def boot_report(path):
    report = run(["xorriso", "-no_rc", "-abort_on", "FAILURE", "-indev",
                  f"stdio:{path}", "-report_el_torito", "plain",
                  "-report_system_area", "plain"])
    platforms = set(re.findall(r"El Torito boot img\s*:\s+\d+\s+(BIOS|UEFI)\s+y", report))
    if platforms != {"BIOS", "UEFI"} or "MBR" not in report:
        fail("input and output must be hybrid images with BIOS and UEFI boot entries")
    return report


def mbr_partitions(stream, sectors):
    stream.seek(0)
    mbr = stream.read(512)
    if len(mbr) != 512 or mbr[510:512] != b"\x55\xaa" or not any(mbr[:440]):
        fail("missing hybrid boot code or MBR signature")
    parts = []
    for number in range(1, 5):
        entry = mbr[446 + (number - 1) * 16:446 + number * 16]
        start, length = struct.unpack_from("<II", entry, 8)
        if not length:
            continue
        if start + length > sectors:
            fail(f"MBR partition {number} extends beyond the image")
        parts.append(("MBR", number, start, length, entry[4]))
    return parts


def gpt_partitions(stream, sectors):
    stream.seek(512)
    if stream.read(8) != b"EFI PART":
        return []

    def header(lba):
        stream.seek(lba * 512)
        raw = bytearray(stream.read(512))
        if len(raw) != 512 or raw[:8] != b"EFI PART":
            fail("missing GPT header")
        length, crc = struct.unpack_from("<II", raw, 12)
        if not 92 <= length <= 512:
            fail("invalid GPT header length")
        struct.pack_into("<I", raw, 16, 0)
        if zlib.crc32(raw[:length]) != crc:
            fail("invalid GPT header checksum")
        current, backup, first, last = struct.unpack_from("<QQQQ", raw, 24)
        table_lba, count, entry_size, table_crc = struct.unpack_from("<QIII", raw, 72)
        if current != lba or entry_size < 128 or count * entry_size > 4 * 1024 * 1024:
            fail("invalid GPT header geometry")
        if not 0 < first <= last < sectors or table_lba * 512 + count * entry_size > sectors * 512:
            fail("GPT table extends beyond the image")
        stream.seek(table_lba * 512)
        table = stream.read(count * entry_size)
        if zlib.crc32(table) != table_crc:
            fail("invalid GPT partition-table checksum")
        return backup, first, last, bytes(raw[56:72]), entry_size, table

    primary = header(1)
    if primary[0] != sectors - 1:
        fail("backup GPT is not at the end of the image")
    backup = header(primary[0])
    if backup[0] != 1 or backup[1:] != primary[1:]:
        fail("primary and backup GPT tables disagree")
    parts = []
    for offset in range(0, len(primary[5]), primary[4]):
        entry = primary[5][offset:offset + primary[4]]
        if not any(entry[:16]):
            continue
        first, last = struct.unpack_from("<QQ", entry, 32)
        if last < first or last >= sectors:
            fail("GPT partition extends beyond the image")
        parts.append(("GPT", offset // primary[4] + 1, first, last - first + 1, entry[:16]))
    return parts


def validate_image(path, persistence_bytes):
    size = path.stat().st_size
    if size % 512:
        fail("output is not sector aligned")
    with path.open("rb") as stream:
        partitions = mbr_partitions(stream, size // 512)
        partitions += gpt_partitions(stream, size // 512)
        candidates = set()
        for _, _, start, length, _ in partitions:
            stream.seek(start * 512 + 1024)
            superblock = stream.read(1024)
            if (superblock[56:58] == b"\x53\xef"
                    and superblock[120:136].rstrip(b"\0") == b"persistence"):
                candidates.add((start, length))
        if len(candidates) != 1:
            fail("expected exactly one ext4 partition labelled persistence")
        start, length = candidates.pop()
        if length * 512 != persistence_bytes:
            fail("persistence partition has an unexpected size")
        for table, number, other_start, other_length, kind in partitions:
            if (other_start, other_length) == (start, length):
                continue
            # The protective MBR intentionally describes the entire GPT disk.
            if table == "MBR" and kind == 0xee:
                continue
            if start < other_start + other_length and other_start < start + length:
                fail(f"persistence overlaps {table} partition {number}")
        return start, length


def main():
    parser = argparse.ArgumentParser(
        description="Create a persistent, BIOS/UEFI bootable image from a Debian hybrid ISO. "
                    "Requires xorriso and e2fsprogs; works without root or mounts.")
    parser.add_argument("input_iso", type=Path, metavar="INPUT.iso")
    parser.add_argument("output_image", type=Path, metavar="OUTPUT.img")
    parser.add_argument("--size-mib", type=int, default=4096,
                        help="size of the new ext4 persistence partition (64..1048576; default: 4096)")
    args = parser.parse_args()
    if not 64 <= args.size_mib <= 1048576:
        parser.error("--size-mib must be between 64 and 1048576")
    source, destination = args.input_iso.absolute(), args.output_image.absolute()
    if source.is_symlink() or not source.is_file() or not stat.S_ISREG(source.stat().st_mode):
        fail("input must be a regular file, not a symlink or a device")
    if source == destination:
        fail("input and output must be different files")
    if os.path.lexists(destination):
        fail("output already exists; refusing to overwrite any file, symlink or device")
    if not destination.parent.is_dir():
        fail("output parent directory does not exist")
    for command in ("xorriso", "mkfs.ext4"):
        if not shutil.which(command):
            fail(f"missing build tool: {command}")
    with source.open("rb") as stream:
        source_partitions = mbr_partitions(stream, source.stat().st_size // 512)
    if any(part[1] == 3 for part in source_partitions):
        fail("input already uses MBR partition 3; refusing to replace it")
    boot_report(source)
    persistence_bytes = args.size_mib * 1024 * 1024
    if source.stat().st_size + persistence_bytes >= 2 ** 32 * 512:
        fail("combined image would exceed the MBR address range")
    with tempfile.TemporaryDirectory(prefix=f".{destination.name}-", dir=destination.parent) as temp:
        work = Path(temp)
        seed = work / "seed"
        seed.mkdir()
        config = seed / "persistence.conf"
        config.write_text("/ union\n", encoding="ascii")
        config.chmod(0o644)
        filesystem = work / "persistence.ext4"
        with filesystem.open("xb") as stream:
            stream.truncate(persistence_bytes)
        run(["mkfs.ext4", "-q", "-F", "-L", "persistence", "-m", "0",
             "-E", "root_owner=0:0,lazy_itable_init=0,lazy_journal_init=0",
             "-d", str(seed), str(filesystem)])
        image = work / "image.img"
        # Replay reconstructs the source's boot records and EFI partition. Disabling
        # CD padding and session-history emulation keeps the backup GPT at disk end.
        run(["xorriso", "-no_rc", "-abort_on", "FAILURE", "-indev", f"stdio:{source}",
             "-outdev", f"stdio:{image}", "-boot_image", "any", "replay",
             "-append_partition", "3", "0x83", str(filesystem),
             "-padding", "0", "-compliance", "no_emul_toc", "-commit", "-end"])
        boot_report(image)
        start, length = validate_image(image, persistence_bytes)
        # Atomic publication without an overwrite window, on the same filesystem.
        os.link(image, destination)
    print(f"Created {destination}: persistence starts at sector {start}, "
          f"{length * 512 // (1024 * 1024)} MiB, full-root overlay (/ union).")


try:
    main()
except (OSError, ValueError) as error:
    print(f"make-persistent-image: {error}", file=sys.stderr)
    sys.exit(1)
PY
