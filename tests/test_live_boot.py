"""Regression checks for the QMP keyboard sequence used by real boot tests."""

import importlib.util
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch


spec = importlib.util.spec_from_file_location(
    "live_boot", Path(__file__).resolve().parents[1] / "ci/test-live-boot.py"
)
live_boot = importlib.util.module_from_spec(spec)
spec.loader.exec_module(live_boot)


class KeyboardRecorder(live_boot.QMP):
    """Receive qcodes without advancing QEMU's delayed key-release clock.

    Real QMP send-key returns before releasing keys. In particular, Ctrl+U
    with hold-time=30 can still hold Ctrl after the old 60 ms host sleep.
    Direct input-send-event down/up events do not require clock advancement.
    """

    def __init__(self):
        self.pressed = set()
        self.typed = ""

    def execute(self, command, arguments=None):
        if command == "send-key":
            # Key-up is deferred until the virtual clock advances.
            events = [{"type": "key", "data": {"down": True, "key": key}}
                      for key in arguments["keys"]]
        elif command == "input-send-event":
            events = arguments["events"]
        else:
            raise AssertionError(f"Unexpected QMP call: {command}")
        plain = {"spc": " ", "ret": "\n", "slash": "/", "equal": "=",
                 "minus": "-", "dot": ".", "semicolon": ";",
                 "apostrophe": "'", "backslash": "\\"}
        shifted = {"equal": "+", "minus": "_", "dot": ">",
                   "semicolon": ":", "backslash": "|"}
        for event in events:
            data = event["data"]
            key = data["key"]["data"]
            if not data["down"]:
                self.pressed.discard(key)
                continue
            self.pressed.add(key)
            if key in {"ctrl", "alt", "shift", "f1"}:
                continue
            if self.pressed & {"ctrl", "alt"}:
                continue  # Control chords do not type their literal letters.
            char = plain.get(key, key)
            if "shift" in self.pressed:
                char = shifted.get(key, char.upper())
            self.typed += char


class QMPKeyboardTests(unittest.TestCase):
    def test_console_chords_release_modifiers_before_probe_text(self):
        keyboard = KeyboardRecorder()
        probe = "echo EMBARCOS_READY_abc123_1 > /dev/ttyS0\n"
        with patch.object(live_boot.time, "sleep"):
            keyboard.keys("ctrl", "alt", "f1")
            keyboard.keys("ctrl", "u")
            keyboard.type(probe)
        self.assertEqual(keyboard.typed, probe)
        self.assertEqual(keyboard.pressed, set())


class StagingConsole:
    """Run the actual staging commands locally, dropping a payload character.

    Only staging commands are accepted: executing a guest script in this test
    would be a failure. Temporary guest paths are confined to the test directory.
    """

    def __init__(self, directory, serial, corrupt_attempts):
        self.directory = directory
        self.serial = serial
        self.corrupt_attempts = corrupt_attempts
        self.attempt = 0

    def keys(self, *keys):
        pass

    def type(self, text, delay=0.02):
        if text.startswith("echo ") and " > " in text:
            self.attempt += 1
            if self.attempt <= self.corrupt_attempts:
                text = text[:5] + text[6:]  # A missed key corrupts base64 input.
        if not text.startswith(("echo ", "base64 ", "sha256sum ")):
            raise AssertionError(f"Unverified script execution: {text}")
        command = text.replace("/tmp/embarcos-ci-", str(self.directory / "embarcos-ci-"))
        command = command.replace(" > /dev/ttyS0 2> /dev/ttyS0", "")
        result = subprocess.run(["bash", "-c", command], capture_output=True, text=True)
        if text.startswith("sha256sum "):
            output = result.stdout.replace(str(self.directory) + "/", "/tmp/")
            with self.serial.open("a") as log:
                log.write(output)


class GuestScriptTransferTests(unittest.TestCase):
    def test_corrupt_transfer_is_retried_before_execution(self):
        script = live_boot.guest_script("testtoken", 1)
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            serial = directory / "serial.log"
            serial.touch()
            console = StagingConsole(directory, serial, corrupt_attempts=1)
            with patch.object(live_boot.time, "sleep"):
                path = live_boot.stage_guest_script(console, script, serial, time.monotonic() + 60)
            self.assertEqual(console.attempt, 2)
            self.assertEqual(path, "/tmp/embarcos-ci-2.sh")
            self.assertEqual((directory / Path(path).name).read_text(), script)
            self.assertNotEqual((directory / "embarcos-ci-1.sh").read_bytes(), script.encode())

    def test_repeated_corruption_fails_without_executing_payload(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            serial = directory / "serial.log"
            serial.touch()
            console = StagingConsole(directory, serial, corrupt_attempts=3)
            with patch.object(live_boot.time, "sleep"):
                with self.assertRaisesRegex(RuntimeError, "transfer checksum after three attempts"):
                    live_boot.stage_guest_script(console, live_boot.guest_script("testtoken", 1),
                                                 serial, time.monotonic() + 60)
            self.assertEqual(console.attempt, 3)

    def test_both_boot_scripts_have_valid_shell_syntax(self):
        for boot in (1, 2):
            with self.subTest(boot=boot):
                result = subprocess.run(["bash", "-n"], input=live_boot.guest_script("testtoken", boot),
                                        text=True, capture_output=True)
                self.assertEqual(result.returncode, 0, result.stderr)


class BootInitramfsReferenceTests(unittest.TestCase):
    def test_reads_both_generated_bootloader_forms_and_ignores_examples(self):
        syslinux = """# initrd /live/initrd-old.img
label live
  kernel /live/vmlinuz
  initrd /live/initrd.img
  append boot=live quiet splash
label failsafe
  append initrd=/live/initrd.img boot=live nomodeset
"""
        grub = """# initrd /live/obsolete.img
menuentry 'EmbarcOS' {
  linux /live/vmlinuz boot=live quiet splash
  initrd '/live/initrd.img-6.12-amd64'
}
"""
        self.assertEqual(live_boot.boot_initramfs_paths(syslinux), {"/live/initrd.img"})
        self.assertEqual(live_boot.boot_initramfs_paths(grub), {"/live/initrd.img-6.12-amd64"})

    def test_rejects_unresolved_or_traversing_paths(self):
        for path in ("$initrd", "/live/initrd/../../other", "/boot/initrd.img"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                live_boot.boot_initramfs_paths(f"initrd {path}\n")


if __name__ == "__main__":
    unittest.main()
