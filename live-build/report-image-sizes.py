#!/usr/bin/env python3
"""Report the actual individual image sizes and SquashFS compression settings."""

import argparse
import json
from pathlib import Path
import re
import subprocess


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prefix", type=Path, help="Output filename without its format suffix")
    parser.add_argument("squashfs", type=Path)
    parser.add_argument("raw_image_bytes", type=int)
    parser.add_argument("persistence_size_mib", type=int)
    args = parser.parse_args()
    stats = subprocess.run(["unsquashfs", "-s", str(args.squashfs)],
                           check=True, capture_output=True, text=True).stdout

    def field(pattern):
        match = re.search(pattern, stats, re.MULTILINE)
        if not match:
            raise RuntimeError(f"Missing SquashFS metadata: {pattern}\n{stats}")
        return match[1]

    filters = re.search(r"^\s*Filters selected:\s*(.+)$", stats, re.MULTILINE)
    images = []
    for suffix in (".img.xz", ".iso"):
        path = Path(str(args.prefix) + suffix)
        size = path.stat().st_size
        images.append({"filename": path.name, "bytes": size,
                       "uncompressed_bytes": args.raw_image_bytes if suffix == ".img.xz" else size})
    report = {
        "schema_version": 1,
        "images": images,
        "squashfs": {
            "bytes": args.squashfs.stat().st_size,
            "block_size_bytes": int(field(r"^Block size ([0-9]+)$")),
            "compression": field(r"^Compression (\S+)$"),
            "bcj_filter": filters[1].strip() if filters else "none",
        },
        "persistence_size_mib": args.persistence_size_mib,
    }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
