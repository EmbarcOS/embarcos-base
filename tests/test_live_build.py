"""Checks that do not need root, a chroot, or a full Debian image build."""

import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "live-build/build.sh"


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
            copied = work / "config/includes.chroot/install-scripts"
            files = [path for path in source.rglob("*") if path.is_file()]
            self.assertGreater(len(files), 20)
            for path in files:
                self.assertEqual(path.read_bytes(), (copied / path.relative_to(source)).read_bytes(), str(path))
            self.assertFalse((parent / "out").exists())
            self.assertFalse((work / "config/includes.chroot/etc/skel").exists())

    def test_boot_configuration_preserves_account_and_enables_persistence(self):
        with tempfile.TemporaryDirectory() as temporary:
            parent = Path(temporary)
            work = self.prepare(parent)
            bindir = parent / "bin"
            bindir.mkdir()
            fake = bindir / "lb"
            fake.write_text(
                "#!/usr/bin/env python3\nimport json, os, sys\n"
                "with open(os.environ['LB_CAPTURE'], 'w') as stream:\n"
                "    json.dump(sys.argv[1:], stream)\n"
            )
            fake.chmod(0o755)
            capture = parent / "arguments.json"
            environment = dict(os.environ, PATH=f"{bindir}:{os.environ['PATH']}", LB_CAPTURE=str(capture))
            subprocess.run([str(work / "auto/config")], cwd=work, env=environment, check=True)
            arguments = json.loads(capture.read_text())
            self.assertEqual(arguments[:2], ["config", "noauto"])
            options = dict(zip(arguments[2::2], arguments[3::2]))
            self.assertEqual(options["--architecture"], "amd64")
            self.assertEqual(options["--distribution"], "trixie")
            self.assertEqual(options["--debian-installer"], "none")
            self.assertEqual(set(options["--bootloaders"].split()), {"syslinux", "grub-efi"})
            for key in ("--bootappend-live", "--bootappend-live-failsafe"):
                flags = options[key].split()
                for flag in ("boot=live", "components", "persistence", "noeject", "username=user", "nottyautologin"):
                    self.assertIn(flag, flags)
                disabled = next(flag.split("=", 1)[1] for flag in flags if flag.startswith("live-config.nocomponents="))
                self.assertTrue({"user-setup", "sudo", "lightdm", "xinit", "policykit", "anacron"} <= set(disabled.split(",")))

    def test_records_requested_version_and_partition_size(self):
        with tempfile.TemporaryDirectory() as temporary:
            work = self.prepare(Path(temporary))
            metadata = dict(line.split("=", 1) for line in (work / "config/includes.chroot/etc/embarcos-build").read_text().splitlines())
            self.assertEqual(metadata["version"], "test-1")
            self.assertEqual(metadata["persistence_size_mib"], "512")
            self.assertEqual(metadata["profile"], "debian-live")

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
