"""Regression checks for the console transport used by real boot tests."""

import importlib.util
from pathlib import Path
import socket
import subprocess
import tempfile
import unittest
from unittest.mock import patch


spec = importlib.util.spec_from_file_location(
    "live_boot", Path(__file__).resolve().parents[1] / "ci/test-live-boot.py"
)
live_boot = importlib.util.module_from_spec(spec)
spec.loader.exec_module(live_boot)
theme_spec = importlib.util.spec_from_file_location(
    "initramfs_verifier", Path(__file__).resolve().parents[1] / "ci/verify-plymouth-initramfs.py"
)
initramfs_verifier = importlib.util.module_from_spec(theme_spec)
theme_spec.loader.exec_module(initramfs_verifier)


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
        shifted = {"equal": "+", "minus": "_", "dot": ">", "7": "&",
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
        with patch.object(live_boot.time, "sleep"):
            keyboard.keys("ctrl", "alt", "f1")
            keyboard.keys("ctrl", "c")
            keyboard.keys("ctrl", "u")
            keyboard.type(live_boot.SERIAL_SHELL)
        self.assertEqual(keyboard.typed, live_boot.SERIAL_SHELL)
        self.assertEqual(keyboard.pressed, set())


class GuestScriptTransferTests(unittest.TestCase):
    def test_uart_output_is_drained_through_disconnect(self):
        receiver, sender = socket.socketpair()
        captured = bytearray()
        with receiver, sender:
            sender.sendall(b"guest booted\r\n")
            live_boot.read_serial(receiver, captured, 0)
            sender.sendall(b"guest finished\r\n")
            sender.shutdown(socket.SHUT_WR)
            live_boot.read_serial(receiver, captured, 0)
        self.assertEqual(captured.splitlines(), [b"guest booted", b"guest finished"])

    def test_serial_command_executes_verified_payload(self):
        command = live_boot.guest_command("echo hello\n", "testtoken", 2)
        result = subprocess.run(["bash"], input=command, capture_output=True, check=True, timeout=5)
        self.assertEqual(result.stdout.splitlines(), [
            b"EMBARCOS_TRANSFERRED_testtoken_2", b"hello", b"EMBARCOS_FINISHED_testtoken_2",
        ])

    def test_serial_command_rejects_valid_base64_with_wrong_checksum(self):
        command = live_boot.guest_command("echo hello\n", "testtoken", 2)
        command = command.replace(b"ZWNobyBoZWxsbwo=", b"ZWNobyB3b3JsZAo=")
        result = subprocess.run(["bash"], input=command, capture_output=True, check=True, timeout=5)
        self.assertEqual(result.stdout.splitlines(), [
            b"EMBARCOS_TRANSFER_FAILED_testtoken_2", b"EMBARCOS_FINISHED_testtoken_2",
        ])

    def test_both_boot_scripts_have_valid_shell_syntax(self):
        for boot in (1, 2):
            with self.subTest(boot=boot):
                result = subprocess.run(["bash", "-n"], input=live_boot.guest_script("testtoken", boot),
                                        text=True, capture_output=True)
                self.assertEqual(result.returncode, 0, result.stderr)


class BootFileReferenceTests(unittest.TestCase):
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
        self.assertEqual(live_boot.boot_file_paths(syslinux), ({"/live/vmlinuz"}, {"/live/initrd.img"}))
        self.assertEqual(live_boot.boot_file_paths(grub), ({"/live/vmlinuz"}, {"/live/initrd.img-6.12-amd64"}))

    def test_rejects_unresolved_or_traversing_paths(self):
        for line in ("initrd $initrd", "initrd /live/initrd/../../other", "initrd /boot/initrd.img",
                     "linux /live/vmlinuz/../../other", "linux /boot/vmlinuz"):
            with self.subTest(line=line), self.assertRaises(ValueError):
                live_boot.boot_file_paths(line)


class LiveInitramfsTests(unittest.TestCase):
    def test_requires_matching_usb_and_live_root_modules(self):
        release = "6.12.118+deb13-amd64"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            scripts = root / "scripts"
            scripts.mkdir()
            (scripts / "live").write_text("#!/bin/sh\n")
            modules = root / "lib/modules" / release
            modules.mkdir(parents=True)
            (modules / "modules.dep").write_text("kernel/usb-storage.ko.xz:\n")
            for name in ("usb-storage", "uas", "xhci-pci", "loop", "isofs", "squashfs", "overlay"):
                (modules / f"{name}.ko.xz").touch()
            (modules / "modules.builtin").write_text("kernel/fs/ext4/ext4.ko\n")
            initramfs_verifier.verify_live_initramfs(root, release)
            with self.assertRaisesRegex(initramfs_verifier.VerificationError, "Expected initramfs modules"):
                initramfs_verifier.verify_live_initramfs(root, "6.12.117+deb13-amd64")
            (modules / "usb-storage.ko.xz").unlink()
            with self.assertRaisesRegex(initramfs_verifier.VerificationError, "usb_storage"):
                initramfs_verifier.verify_live_initramfs(root, release)


if __name__ == "__main__":
    unittest.main()
