"""Exercise actual SquashFS settings, APT cleanup checks, and size reporting."""

import importlib.util
import json
import lzma
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("live_boot_size", ROOT / "ci/test-live-boot.py")
live_boot = importlib.util.module_from_spec(spec)
spec.loader.exec_module(live_boot)
HAVE_TOOLS = all(shutil.which(tool) for tool in ("mksquashfs", "unsquashfs"))


@unittest.skipUnless(HAVE_TOOLS, "requires squashfs-tools")
class LiveFilesystemSizeTests(unittest.TestCase):
    def make_filesystem(self, directory, *, options=None, retained=None):
        source = directory / "source"
        for path in ("var/lib/apt/lists/partial", "var/cache/apt/archives/partial"):
            (source / path).mkdir(parents=True)
        (source / "var/lib/apt/lists/lock").touch()
        (source / "payload").write_bytes(b"EmbarcOS compression fixture\n" * 1000)
        if retained:
            (source / retained).write_bytes(b"unwanted package data")
        if options is None:
            configured = subprocess.run(
                ["sh", "-c", '. "$1"; printf "%s" "$MKSQUASHFS_OPTIONS"',
                 "sh", str(ROOT / "live-build/config/all")],
                check=True, text=True, capture_output=True,
            ).stdout
            options = shlex.split(configured)
        filesystem = directory / "filesystem.squashfs"
        subprocess.run(["mksquashfs", str(source), str(filesystem), "-noappend",
                        "-comp", "xz", "-processors", "1", "-no-progress", *options],
                       check=True, capture_output=True)
        return filesystem

    def test_accepts_clean_image_and_rejects_old_compression_or_cached_packages(self):
        cases = (
            ({}, None),
            ({"options": ["-b", "128K"]}, "1 MiB SquashFS blocks"),
            ({"options": ["-b", "1M"]}, "x86 BCJ filter"),
            ({"retained": "var/lib/apt/lists/debian_Packages.lz4"}, "APT indexes or cache files"),
            ({"retained": "var/cache/apt/archives/unwanted package.deb"}, "APT indexes or cache files"),
        )
        for arguments, error in cases:
            with self.subTest(arguments=arguments), tempfile.TemporaryDirectory() as temporary:
                directory = Path(temporary)
                filesystem = self.make_filesystem(directory, **arguments)
                with (directory / "inspection.log").open("w") as log:
                    if error:
                        with self.assertRaisesRegex(AssertionError, error):
                            live_boot.inspect_live_filesystem(filesystem, log)
                    else:
                        live_boot.inspect_live_filesystem(filesystem, log)

    def test_report_uses_actual_file_sizes_and_compressor_metadata(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            filesystem = self.make_filesystem(directory)
            prefix = directory / "embarcos-fixture"
            raw = b"persistent fixture\n" + b"\0" * (1024 * 1024)
            compressed = lzma.compress(raw)
            iso = b"ISO size-report fixture"
            Path(str(prefix) + ".img.xz").write_bytes(compressed)
            Path(str(prefix) + ".iso").write_bytes(iso)
            result = subprocess.run(
                ["python3", str(ROOT / "live-build/report-image-sizes.py"), str(prefix),
                 str(filesystem), str(len(raw)), "256"],
                check=True, text=True, capture_output=True,
            )
            report = json.loads(result.stdout)
            self.assertEqual(report["schema_version"], 1)
            self.assertEqual(report["images"], [
                {"filename": prefix.name + ".img.xz", "bytes": len(compressed),
                 "uncompressed_bytes": len(raw)},
                {"filename": prefix.name + ".iso", "bytes": len(iso),
                 "uncompressed_bytes": len(iso)},
            ])
            self.assertEqual(report["squashfs"], {
                "bytes": filesystem.stat().st_size, "block_size_bytes": 1048576,
                "compression": "xz", "bcj_filter": "x86",
            })
            self.assertEqual(report["persistence_size_mib"], 256)


if __name__ == "__main__":
    unittest.main()
