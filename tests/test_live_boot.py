"""Regression checks for the QMP keyboard sequence used by real boot tests."""

import importlib.util
from pathlib import Path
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


if __name__ == "__main__":
    unittest.main()
