"""Checks that do not need root, a chroot, or a full Debian image build."""

import hashlib
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "live-build/build.sh"
STOCK_MEDIA = ROOT / "live-build/stock-media.sh"


def run_media_function(name, *arguments):
    return subprocess.run(
        ["bash", "-c", 'source "$1"; shift; "$@"', "bash", str(STOCK_MEDIA), name,
         *map(str, arguments)], check=True, text=True, capture_output=True,
    ).stdout


class LiveBuildPreparationTests(unittest.TestCase):
    def run_build(self, *arguments):
        return subprocess.run(
            ["bash", str(BUILD), *map(str, arguments)],
            cwd=ROOT, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )

    def prepare(self, parent):
        work = parent / "work"
        result = self.run_build(
            "--prepare-only", "--work-dir", work, "--output-dir", parent / "out",
            "--version", "test-1", "--persistence-size-mib", "512",
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return work

    def test_prepare_copies_shared_stages_and_home_assets_unchanged(self):
        with tempfile.TemporaryDirectory() as temporary:
            parent = Path(temporary)
            work = self.prepare(parent)
            source = ROOT / "install-scripts"
            copied = work / "staging/install-scripts"
            files = [path for path in source.rglob("*") if path.is_file()]
            self.assertGreater(len(files), 20)
            for path in files:
                self.assertEqual(path.read_bytes(), (copied / path.relative_to(source)).read_bytes(), str(path))
            self.assertFalse((parent / "out").exists())
            self.assertFalse((work / "rootfs").exists())

    def test_boot_configuration_preserves_account_and_enables_persistence(self):
        for command in ("append", "linux /live/vmlinuz-6.12.117+deb13-amd64"):
            with self.subTest(command=command), tempfile.TemporaryDirectory() as temporary:
                menu = Path(temporary) / "live.cfg"
                menu.write_text(f"  {command} boot=live components quiet splash\n"
                                f"  {command} boot=live components nosplash\n")
                normal, recovery = run_media_function("customize_live", menu).splitlines()
                for line in (normal, recovery):
                    flags = line.split()
                    for flag in ("boot=live", "components", "persistence", "noeject", "username=user", "nottyautologin"):
                        self.assertIn(flag, flags)
                    disabled = next(flag.split("=", 1)[1] for flag in flags if flag.startswith("live-config.nocomponents="))
                    self.assertTrue({"user-setup", "sudo", "lightdm", "xinit", "policykit", "anacron"} <= set(disabled.split(",")))
                self.assertTrue(normal.startswith(f"  {command} boot=live components quiet splash"))
                self.assertNotIn("module_blacklist=nouveau", normal.split())
                self.assertIn("module_blacklist=nouveau", recovery.split())

    def test_records_requested_version_and_partition_size(self):
        with tempfile.TemporaryDirectory() as temporary:
            work = self.prepare(Path(temporary))
            metadata = dict(line.split("=", 1) for line in (work / "staging/embarcos-build").read_text().splitlines())
            self.assertEqual(metadata["version"], "test-1")
            self.assertEqual(metadata["persistence_size_mib"], "512")
            self.assertEqual(metadata["profile"], "debian-live")
            self.assertRegex(metadata["base_iso"], r"^debian-live-\d+\.\d+\.\d+-amd64-standard\.iso$")
            self.assertRegex(metadata["base_sha512"], r"^[a-f0-9]{128}$")

    def test_generated_boot_menus_start_without_keyboard_input(self):
        with tempfile.TemporaryDirectory() as temporary:
            binary = Path(temporary)
            (binary / "isolinux").mkdir(parents=True)
            (binary / "boot/grub").mkdir(parents=True)
            bios = binary / "isolinux/isolinux.cfg"
            uefi = binary / "boot/grub/config.cfg"
            bios.write_text("include menu.cfg\ndefault vesamenu.c32\nprompt 0\ntimeout 0\n")
            uefi.write_text("set default=0\nsource /boot/grub/theme.cfg\n")
            menu = binary / "isolinux/menu.cfg"
            menu.write_text("include live.cfg\ninclude install.cfg\nmenu begin utilities\n")
            (binary / "isolinux/live.cfg").write_text(
                "\tappend boot=live components quiet splash\n\tappend boot=live components nosplash\n")
            grub = binary / "boot/grub/grub.cfg"
            grub.write_text("\tlinux /live/vmlinuz boot=live components quiet splash\n"
                            "\tlinux /live/vmlinuz boot=live components nosplash\n"
                            "if true; then\n\nsource\t/boot/grub/install_start.cfg\nfi\n")
            run_media_function("customize_menus", binary)
            self.assertIn("timeout 50\n", bios.read_text())
            self.assertIn("include menu.cfg\n", bios.read_text())
            self.assertIn("set default=0\n", uefi.read_text())
            self.assertIn("source /boot/grub/theme.cfg\n", uefi.read_text())
            self.assertIn("set timeout=5\n", uefi.read_text())
            self.assertIn("if false; then\n\nsource\t/boot/grub/install_start.cfg", grub.read_text())
            self.assertNotIn("include install.cfg", menu.read_text())

    def test_updates_changed_media_checksums(self):
        with tempfile.TemporaryDirectory() as temporary:
            media = Path(temporary)
            (media / "boot.cfg").write_bytes(b"adjusted boot entry")
            (media / "package-list").write_bytes(b"new manifest")
            for algorithm in ("md5", "sha256"):
                with self.subTest(algorithm=algorithm):
                    checksum = "0" * (hashlib.new(algorithm).digest_size * 2)
                    manifest = media / f"{algorithm}sum.txt"
                    manifest.write_text(f"{checksum}  ./boot.cfg\n{checksum}  ./kernel\n{checksum}  ./pool/install.deb\n")
                    run_media_function("update_checksums", media, f"{algorithm}sum", "boot.cfg", "package-list")
                    boot_hash = hashlib.new(algorithm, b"adjusted boot entry").hexdigest()
                    package_hash = hashlib.new(algorithm, b"new manifest").hexdigest()
                    self.assertEqual(manifest.read_text().splitlines(), [
                        f"{boot_hash}  ./boot.cfg", f"{checksum}  ./kernel", f"{package_hash}  ./package-list",
                    ])

    def test_existing_work_directory_is_never_deleted(self):
        with tempfile.TemporaryDirectory() as temporary:
            work = Path(temporary) / "work"
            work.mkdir()
            sentinel = work / "keep-me"
            sentinel.write_text("existing data")
            result = self.run_build("--prepare-only", "--work-dir", work)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(sentinel.read_text(), "existing data")
            self.assertFalse((work / "config").exists())

    def test_invalid_arguments_fail_before_preparing_any_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            work = Path(temporary) / "work"
            for extra in (("--version", "../bad"), ("--version", ""),
                          ("--persistence-size-mib", "0"), ("--persistence-size-mib", "255"),
                          ("--persistence-size-mib", "9999999999999999999"),
                          ("--unknown",), ("--version",)):
                result = self.run_build("--prepare-only", "--work-dir", work, *extra)
                self.assertNotEqual(result.returncode, 0, repr(extra))
                self.assertFalse(work.exists())

    def test_source_tree_is_rejected_as_work_directory(self):
        before = (ROOT / "install-scripts/install.sh").read_bytes()
        for work in (ROOT, ROOT / "live-build/tmp", ROOT / "install-scripts/tmp"):
            result = self.run_build("--prepare-only", "--work-dir", work)
            self.assertNotEqual(result.returncode, 0)
        self.assertEqual((ROOT / "install-scripts/install.sh").read_bytes(), before)

    def test_default_pi_and_explicit_pc_profiles(self):
        common = ROOT / "install-scripts/lib/common.sh"
        environment = dict(os.environ)
        environment.pop("LMBUILD", None)
        command = ['bash', '-c', 'source "$1"; printf "%s:%s" "$LMBUILD" "$LMARCH"', 'bash', str(common)]
        default = subprocess.run(command, text=True, capture_output=True, env=environment)
        self.assertEqual(default.returncode, 0, default.stderr)
        self.assertEqual(default.stdout, "raspios:arm64")
        pc = subprocess.run(command, text=True, capture_output=True, env=dict(environment, LMBUILD="debian-live"))
        self.assertEqual(pc.returncode, 0, pc.stderr)
        self.assertEqual(pc.stdout, "debian-live:amd64")
        invalid = subprocess.run(command, text=True, capture_output=True, env=dict(environment, LMBUILD="unknown"))
        self.assertNotEqual(invalid.returncode, 0)


if __name__ == "__main__":
    unittest.main()
