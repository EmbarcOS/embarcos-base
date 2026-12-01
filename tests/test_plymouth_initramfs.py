"""Exercise shipped-theme checks against filesystem and compressed cpio fixtures."""

import gzip
import importlib.util
import lzma
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


REPO = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("plymouth_initramfs", REPO / "ci/verify-plymouth-initramfs.py")
verifier = importlib.util.module_from_spec(spec)
spec.loader.exec_module(verifier)


def elf_header(machine=62, elf_class=2, byte_order=1, elf_type=3) -> bytes:
    """Minimal complete ELF header; test fixtures never execute these binaries."""
    size, size_offset = (64, 52) if elf_class == 2 else (52, 40)
    header = bytearray(size)
    header[:7] = b"\x7fELF" + bytes((elf_class, byte_order, 1))
    endian = "little" if byte_order == 1 else "big"
    header[16:18] = elf_type.to_bytes(2, endian)
    header[18:20] = machine.to_bytes(2, endian)
    header[20:24] = (1).to_bytes(4, endian)
    header[size_offset:size_offset + 2] = size.to_bytes(2, endian)
    return bytes(header)


def newc(root: Path) -> bytes:
    """Build a small genuine newc archive without needing privileged tools."""
    result = bytearray()
    paths = sorted(root.rglob("*"))
    for inode, path in enumerate([*paths, None], 1):
        if path is None:
            name, mode, data = "TRAILER!!!", 0, b""
        else:
            name = path.relative_to(root).as_posix()
            mode = path.lstat().st_mode
            if path.is_symlink():
                data = os.readlink(path).encode()
            elif path.is_file():
                data = path.read_bytes()
            else:
                data = b""
        name_bytes = name.encode() + b"\0"
        values = (inode, mode, 0, 0, 1, 0, len(data), 0, 0, 0, 0, len(name_bytes), 0)
        result += b"070701" + "".join(f"{value:08x}" for value in values).encode()
        result += name_bytes
        result += b"\0" * (-len(result) % 4)
        result += data
        result += b"\0" * (-len(result) % 4)
    result += b"\0" * (-len(result) % 512)
    return bytes(result)


class PlymouthInitramfsTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.directory = Path(self.temporary.name)
        self.root = self.directory / "root"
        self.source = self.directory / "source"
        self.source.mkdir()
        (self.source / "embarcos.plymouth").write_text(
            "[Plymouth Theme]\nName=EmbarcOS\nModuleName=script\n\n[script]\n"
            "ImageDir=/usr/share/plymouth/themes/embarcos\n"
            "ScriptFile=/usr/share/plymouth/themes/embarcos/embarcos.script\n")
        (self.source / "embarcos.script").write_text('image = Image("embarcos.png");\n')
        (self.source / "embarcos.png").write_bytes(b"\x89PNG\r\n\x1a\napproved-art-fixture")
        shutil.copytree(self.source, self.root / verifier.THEME_PATH)
        self.put("etc/plymouth/plymouthd.conf", b"[Daemon]\nTheme=embarcos\n")
        self.put("usr/share/plymouth/plymouthd.defaults", b"[Daemon]\nTheme=tribar\n")
        self.put("usr/sbin/plymouthd", elf_header()).chmod(0o755)
        self.put("usr/bin/plymouth", elf_header()).chmod(0o755)
        self.put("usr/lib/x86_64-linux-gnu/plymouth/script.so", elf_header())
        self.put("usr/lib/x86_64-linux-gnu/plymouth/label-pango.so", elf_header())
        self.put("usr/lib/x86_64-linux-gnu/plymouth/renderers/drm.so", elf_header())
        self.put("usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", b"font-fixture")
        self.put("etc/fonts/fonts.conf", b"<?xml version='1.0'?><fontconfig/>")

    def put(self, name, content):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return path

    def verify(self):
        return verifier.verify_extracted(self.root, self.source)

    def test_accepts_complete_multiarch_theme_with_machine_config_precedence(self):
        report = self.verify()
        self.assertEqual(report["theme"], "embarcos")
        self.assertEqual(report["configuration"], "etc/plymouth/plymouthd.conf")
        self.assertEqual(len(report["theme_files"]), 3)
        self.assertEqual(report["label_plugins"], ["usr/lib/x86_64-linux-gnu/plymouth/label-pango.so"])

    def test_rejects_stale_art_script_missing_asset_and_incorrect_selection(self):
        for name in ("embarcos.png", "embarcos.script"):
            path = self.root / verifier.THEME_PATH / name
            original = path.read_bytes()
            path.write_bytes(original + b"old")
            with self.subTest(name=name), self.assertRaisesRegex(verifier.VerificationError, "Stale or changed"):
                self.verify()
            path.write_bytes(original)
        asset = self.source / "entry.png"
        asset.write_bytes(b"new-required-dialog-asset")
        with self.assertRaisesRegex(verifier.VerificationError, "Missing.*entry.png"):
            self.verify()
        asset.unlink()
        self.put("etc/plymouth/plymouthd.conf", b"[Daemon]\nTheme=tribar\n")
        with self.assertRaisesRegex(verifier.VerificationError, "expected 'embarcos'"):
            self.verify()

    def test_requires_rendering_modules_and_prompt_font_support(self):
        paths = ("usr/sbin/plymouthd", "usr/bin/plymouth",
                 "usr/lib/x86_64-linux-gnu/plymouth/script.so",
                 "usr/lib/x86_64-linux-gnu/plymouth/label-pango.so",
                 "usr/lib/x86_64-linux-gnu/plymouth/renderers/drm.so",
                 "usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                 "etc/fonts/fonts.conf")
        for name in paths:
            path = self.root / name
            content = path.read_bytes()
            mode = path.stat().st_mode & 0o777
            path.unlink()
            with self.subTest(name=name), self.assertRaises(verifier.VerificationError):
                self.verify()
            path.write_bytes(content)
            path.chmod(mode)

    def test_rejects_misplaced_plugins_and_split_plugin_directories(self):
        for filename in ("script.so", "label-pango.so", "renderers/drm.so"):
            path = self.root / "usr/lib/x86_64-linux-gnu/plymouth" / filename
            misplaced = self.root / "usr/lib/stale-backup/plymouth" / filename
            misplaced.parent.mkdir(parents=True, exist_ok=True)
            path.rename(misplaced)
            with self.subTest(filename=filename), self.assertRaises(verifier.VerificationError):
                self.verify()
            misplaced.rename(path)
        # A label or renderer in the legacy directory cannot satisfy a script
        # plugin selected from the Debian multiarch directory.
        for filename in ("label-pango.so", "renderers/drm.so"):
            path = self.root / "usr/lib/x86_64-linux-gnu/plymouth" / filename
            other = self.root / "usr/lib/plymouth" / filename
            other.parent.mkdir(parents=True, exist_ok=True)
            path.rename(other)
            with self.subTest(filename=filename), self.assertRaises(verifier.VerificationError):
                self.verify()
            other.rename(path)

    def test_rejects_invalid_or_incompatible_elf_and_nonexecutable_programs(self):
        for name in ("usr/bin/plymouth", "usr/lib/x86_64-linux-gnu/plymouth/script.so",
                     "usr/lib/x86_64-linux-gnu/plymouth/label-pango.so",
                     "usr/lib/x86_64-linux-gnu/plymouth/renderers/drm.so"):
            path = self.root / name
            original = path.read_bytes()
            for content in (b"\x7fELF", elf_header(machine=183),
                            elf_header(machine=3, elf_class=1), elf_header(byte_order=2)):
                path.write_bytes(content)
                with self.subTest(name=name, content=content[:20]), self.assertRaises(verifier.VerificationError):
                    self.verify()
            path.write_bytes(original)
        for name in ("usr/bin/plymouth", "usr/sbin/plymouthd"):
            path = self.root / name
            path.chmod(0o644)
            with self.subTest(name=name), self.assertRaisesRegex(verifier.VerificationError, "not executable"):
                self.verify()
            path.chmod(0o755)

    def test_accepts_arm64_runtime_with_framebuffer_renderer(self):
        multiarch = self.root / "usr/lib/x86_64-linux-gnu"
        multiarch.rename(self.root / "usr/lib/aarch64-linux-gnu")
        renderer = self.root / "usr/lib/aarch64-linux-gnu/plymouth/renderers/drm.so"
        renderer.rename(renderer.with_name("frame-buffer.so"))
        for path in [self.root / "usr/sbin/plymouthd", self.root / "usr/bin/plymouth",
                     *(self.root / "usr/lib/aarch64-linux-gnu").rglob("*.so")]:
            path.write_bytes(elf_header(machine=183))
        report = self.verify()
        self.assertEqual(report["elf_architecture"], "aarch64-linux-gnu")
        self.assertEqual(report["graphics_renderers"],
                         ["usr/lib/aarch64-linux-gnu/plymouth/renderers/frame-buffer.so"])

    def test_resolves_absolute_font_links_inside_image_not_against_host(self):
        pango = self.root / "usr/lib/x86_64-linux-gnu/plymouth/label-pango.so"
        pango.rename(pango.with_name("label-freetype.so"))
        font = self.root / "usr/share/fonts/Plymouth.ttf"
        font.symlink_to("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
        self.verify()
        (self.root / "usr/share/fonts/truetype/dejavu/DejaVuSans.ttf").unlink()
        # The real host font must not make an absent packaged font pass.
        with self.assertRaisesRegex(verifier.VerificationError, "Missing.*Plymouth.ttf"):
            self.verify()

    def test_accepts_legacy_module_directory_and_vendor_config(self):
        multiarch = self.root / "usr/lib/x86_64-linux-gnu/plymouth"
        multiarch.rename(self.root / "usr/lib/plymouth")
        (self.root / "lib").symlink_to("usr/lib")
        (self.root / "etc/plymouth/plymouthd.conf").unlink()
        self.put("usr/share/plymouth/plymouthd.defaults", b"[Daemon]\nTheme=embarcos\n")
        report = self.verify()
        self.assertEqual(report["script_plugins"], ["usr/lib/plymouth/script.so"])

    def test_rejects_escaping_or_looping_symlinks(self):
        artwork = self.root / verifier.THEME_PATH / "embarcos.png"
        artwork.unlink()
        artwork.symlink_to("../../../../../../../../source/embarcos.png")
        with self.assertRaisesRegex(verifier.VerificationError, "escapes"):
            self.verify()
        artwork.unlink()
        artwork.symlink_to("embarcos.png")
        with self.assertRaisesRegex(verifier.VerificationError, "loop"):
            self.verify()

    @unittest.skipUnless(shutil.which("unmkinitramfs") and shutil.which("cpio"),
                         "requires initramfs-tools and cpio")
    def test_real_compressed_initramfs_and_early_microcode(self):
        archive = newc(self.root)
        early = self.directory / "early"
        (early / "kernel/x86/microcode").mkdir(parents=True)
        (early / "early_cpio").write_text("1")
        (early / "kernel/x86/microcode/GenuineIntel.bin").write_bytes(b"microcode-fixture")
        samples = {"gzip": gzip.compress(archive), "xz": lzma.compress(archive),
                   "microcode-gzip": newc(early) + gzip.compress(archive)}
        if shutil.which("zstd"):
            samples["zstd"] = subprocess.run(["zstd", "-q", "-c"], input=archive,
                                              check=True, stdout=subprocess.PIPE).stdout
        for name, data in samples.items():
            with self.subTest(format=name):
                image = self.directory / f"{name}.img"
                image.write_bytes(data)
                report = verifier.verify_initramfs(image, self.source)
                self.assertEqual(report["theme"], "embarcos")
        # The artifact checker must reject an obsolete logo even if the source
        # tree and the rest of the build's root filesystem contain the new one.
        (self.root / verifier.THEME_PATH / "embarcos.png").write_bytes(b"previous-release-logo")
        image = self.directory / "stale.img"
        image.write_bytes(newc(early) + gzip.compress(newc(self.root)))
        with self.assertRaisesRegex(verifier.VerificationError, "Stale or changed"):
            verifier.verify_initramfs(image, self.source)


if __name__ == "__main__":
    unittest.main()
