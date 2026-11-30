"""Exercise regular-file safety and real ISO/partition/filesystem composition.

The small fixtures contain BIOS/UEFI boot records, not an operating system.
Actual boot and persistence-across-reboot coverage belongs to ci/test-live-boot.sh.
"""
import hashlib
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest
import zlib


ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / "live-build/make-persistent-image.sh"
ISOLINUX = Path(os.environ.get("ISOLINUX_DIR", "/usr/lib/ISOLINUX"))
TOOLS = ("xorriso", "mkfs.ext4", "debugfs", "e2fsck")
HAVE_TOOLS = all(shutil.which(tool) for tool in TOOLS) and all(
    (ISOLINUX / name).is_file() for name in ("isolinux.bin", "isohdpfx.bin"))


def command(*args):
    result = subprocess.run([str(arg) for arg in args], text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if result.returncode:
        raise AssertionError(f"Command failed ({result.returncode}): {args}\n{result.stdout}")
    return result.stdout


class PersistentImageTests(unittest.TestCase):
    def test_help_and_invalid_sizes(self):
        self.assertIn("without root or mounts", command(HELPER, "--help"))
        for value in ("0", "63", "1048577", "not-a-number"):
            with self.subTest(value=value):
                result = subprocess.run([str(HELPER), "missing.iso", "missing.img",
                                         "--size-mib", value], capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("--size-mib", result.stderr)

    def test_rejects_devices_symlinks_and_overwrites(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.iso"
            source.write_bytes(b"unchanged source")
            target = root / "existing.img"
            target.write_bytes(b"unchanged target")
            source_link = root / "source-link"
            source_link.symlink_to(source)
            target_link = root / "target-link"
            target_link.symlink_to(root / "does-not-exist")
            cases = ((source, source), (source, target), (source, target_link),
                     (source_link, root / "result.img"),
                     (Path("/dev/null"), root / "result.img"), (source, Path("/dev/null")))
            for input_path, output_path in cases:
                with self.subTest(input=input_path, output=output_path):
                    result = subprocess.run([str(HELPER), str(input_path), str(output_path)],
                                            capture_output=True, text=True)
                    self.assertNotEqual(result.returncode, 0)
            self.assertEqual(source.read_bytes(), b"unchanged source")
            self.assertEqual(target.read_bytes(), b"unchanged target")
            self.assertFalse((root / "result.img").exists())
            self.assertFalse((root / "does-not-exist").exists())

    @unittest.skipUnless(HAVE_TOOLS, "requires xorriso, e2fsprogs and isolinux")
    def test_rejects_nonbootable_iso_without_output(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            tree = root / "tree"
            tree.mkdir()
            (tree / "README").write_text("Not bootable.\n")
            source = root / "plain.iso"
            command("xorriso", "-as", "mkisofs", "-o", source, tree)
            result = subprocess.run([str(HELPER), str(source), str(root / "result.img"),
                                     "--size-mib", "64"], capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse((root / "result.img").exists())

    @unittest.skipUnless(HAVE_TOOLS, "requires xorriso, e2fsprogs and isolinux")
    def test_real_hybrid_images_keep_boot_and_full_root_persistence(self):
        for appended_efi in (False, True):
            with self.subTest(appended_efi=appended_efi), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                tree = root / "tree"
                (tree / "isolinux").mkdir(parents=True)
                (tree / "boot/grub").mkdir(parents=True)
                shutil.copyfile(ISOLINUX / "isolinux.bin", tree / "isolinux/isolinux.bin")
                marker = b"EmbarcOS fixture payload\n"
                (tree / "README").write_bytes(marker)
                efi = tree / "boot/grub/efi.img"
                efi.write_bytes(b"EFI structural fixture".ljust(1024 * 1024, b"\0"))
                source = root / "source.iso"
                boot = ["xorriso", "-as", "mkisofs", "-o", source,
                        "-isohybrid-mbr", ISOLINUX / "isohdpfx.bin",
                        "-c", "isolinux/boot.cat", "-b", "isolinux/isolinux.bin",
                        "-no-emul-boot", "-boot-load-size", "4", "-boot-info-table"]
                if appended_efi:
                    boot += ["-partition_offset", "16", "-append_partition", "2", "0xef", efi,
                             "-appended_part_as_gpt", "-eltorito-alt-boot", "-e",
                             "--interval:appended_partition_2:all::", "-no-emul-boot"]
                else:
                    boot += ["-eltorito-alt-boot", "-e", "boot/grub/efi.img",
                             "-no-emul-boot", "-isohybrid-gpt-basdat"]
                command(*boot, tree)
                original = hashlib.sha256(source.read_bytes()).hexdigest()
                image = root / "result.img"
                command(HELPER, source, image, "--size-mib", "64")
                self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(), original)
                report = command("xorriso", "-indev", image, "-report_el_torito", "plain")
                self.assertRegex(report, r"El Torito boot img\s*:\s+1\s+BIOS\s+y")
                self.assertRegex(report, r"El Torito boot img\s*:\s+2\s+UEFI\s+y")
                command("xorriso", "-osirrox", "on", "-indev", image,
                        "-extract", "/README", root / "extracted-readme")
                self.assertEqual((root / "extracted-readme").read_bytes(), marker)

                # Independently inspect the GPT and the appended filesystem, including
                # the backup header at the physical end rather than at the old ISO end.
                with image.open("rb") as stream:
                    stream.seek(512)
                    header = bytearray(stream.read(512))
                    self.assertEqual(header[:8], b"EFI PART")
                    backup_lba = struct.unpack_from("<Q", header, 32)[0]
                    self.assertEqual(backup_lba, image.stat().st_size // 512 - 1)
                    header_size, checksum = struct.unpack_from("<II", header, 12)
                    struct.pack_into("<I", header, 16, 0)
                    self.assertEqual(zlib.crc32(header[:header_size]), checksum)
                    table_lba, entries, entry_size, checksum = struct.unpack_from("<QIII", header, 72)
                    stream.seek(table_lba * 512)
                    table = stream.read(entries * entry_size)
                    self.assertEqual(zlib.crc32(table), checksum)
                    persistence = []
                    for offset in range(0, len(table), entry_size):
                        entry = table[offset:offset + entry_size]
                        if not any(entry[:16]):
                            continue
                        start, last = struct.unpack_from("<QQ", entry, 32)
                        stream.seek(start * 512 + 1024)
                        superblock = stream.read(1024)
                        if superblock[120:136].rstrip(b"\0") == b"persistence":
                            self.assertEqual(superblock[56:58], b"\x53\xef")
                            self.assertEqual((last - start + 1) * 512, 64 * 1024 * 1024)
                            persistence.append((start, last))
                    self.assertEqual(len(persistence), 1)
                    start, last = persistence[0]
                    stream.seek(start * 512)
                    extracted = root / "persistence.ext4"
                    extracted.write_bytes(stream.read((last - start + 1) * 512))
                    stream.seek(backup_lba * 512)
                    backup = bytearray(stream.read(512))
                    self.assertEqual(backup[:8], b"EFI PART")
                    self.assertEqual(struct.unpack_from("<QQ", backup, 24), (backup_lba, 1))
                    size, checksum = struct.unpack_from("<II", backup, 12)
                    struct.pack_into("<I", backup, 16, 0)
                    self.assertEqual(zlib.crc32(backup[:size]), checksum)
                config = command("debugfs", "-R", "cat /persistence.conf", extracted)
                self.assertIn("/ union\n", config)
                command("e2fsck", "-fn", extracted)


if __name__ == "__main__":
    unittest.main()
