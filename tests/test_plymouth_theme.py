"""Asset and installation contracts for the shared Plymouth theme.

These checks catch the missing-image and mismatched-path faults in the source
theme without requiring a display or running the host's boot services. The
Plymouth script itself also needs the runtime preview/boot checks documented
for the image build.
"""

import configparser
import hashlib
from pathlib import Path
import re
import struct
import unittest
import zlib


ROOT = Path(__file__).resolve().parents[1]
THEME = ROOT / "install-scripts/2-baseSystem/files/embarcos"


def read_png(path):
    """Validate the PNG framing/checksums and decompress its image data."""
    data = path.read_bytes()
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError(f"Not a PNG: {path}")
    offset = 8
    header = None
    compressed = bytearray()
    ended = False
    while offset < len(data):
        if offset + 12 > len(data):
            raise ValueError(f"Truncated PNG chunk: {path}")
        size, kind = struct.unpack_from(">I4s", data, offset)
        end = offset + 12 + size
        if end > len(data):
            raise ValueError(f"Truncated PNG data: {path}")
        payload = data[offset + 8:offset + 8 + size]
        checksum, = struct.unpack_from(">I", data, offset + 8 + size)
        if zlib.crc32(kind + payload) != checksum:
            raise ValueError(f"PNG checksum mismatch: {path}")
        if kind == b"IHDR":
            if offset != 8 or size != 13:
                raise ValueError(f"Invalid PNG header: {path}")
            header = struct.unpack(">IIBBBBB", payload)
        elif kind == b"IDAT":
            compressed.extend(payload)
        elif kind == b"IEND":
            if size != 0 or end != len(data):
                raise ValueError(f"Invalid PNG end: {path}")
            ended = True
        offset = end
    if not header or not ended or not compressed or not all(header[:2]):
        raise ValueError(f"Incomplete PNG: {path}")
    zlib.decompress(compressed)
    return header


class PlymouthThemeTests(unittest.TestCase):
    def test_descriptor_resolves_to_the_installed_script_and_assets(self):
        descriptor = configparser.ConfigParser(interpolation=None)
        descriptor.read(THEME / "embarcos.plymouth")
        self.assertEqual(descriptor["Plymouth Theme"]["ModuleName"], "script")
        image_directory = Path(descriptor["script"]["ImageDir"])
        script_path = Path(descriptor["script"]["ScriptFile"])
        self.assertEqual(image_directory, Path("/usr/share/plymouth/themes") / THEME.name)
        self.assertEqual(script_path.parent, image_directory)
        script = (THEME / script_path.name).read_text()
        image_names = set(re.findall(r'\bImage\("([^"\n]+)"\)', script))
        self.assertIn("embarcos.png", image_names)
        self.assertGreater(len(image_names), 1)
        for name in image_names:
            with self.subTest(image=name):
                self.assertEqual(Path(name).name, name)
                self.assertTrue((THEME / name).is_file(), f"Missing Plymouth image: {name}")
                read_png(THEME / name)

    def test_approved_artwork_is_preserved_exactly(self):
        artwork = THEME / "embarcos.png"
        self.assertEqual(
            hashlib.sha256(artwork.read_bytes()).hexdigest(),
            "aa69af353870cc744930adcafe2d107ea2b0d7965a86185b96d734b29857b2d0",
        )
        width, height, depth, colour, *_ = read_png(artwork)
        self.assertEqual((width, height, depth, colour), (1672, 941, 8, 2))


if __name__ == "__main__":
    unittest.main()
