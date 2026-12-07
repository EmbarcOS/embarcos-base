#!/usr/bin/env python3
"""Verify EmbarcOS in the initramfs actually shipped beside the boot kernel.

Run this on the initrd extracted from the image's /live directory, not a copy
under the SquashFS /boot directory. Debian's unmkinitramfs handles early
microcode archives and the initramfs compression format without booting it.
"""

from __future__ import annotations

import argparse
from collections import deque
import configparser
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import sys
import tempfile


REPO = Path(__file__).resolve().parents[1]
THEME_SOURCE = REPO / "install-scripts/2-baseSystem/files/embarcos"
THEME_PATH = "usr/share/plymouth/themes/embarcos"
# The two target image architectures, keyed by ELF class, byte order and
# e_machine. This is inspection only: never execute target binaries or ldd.
MULTIARCH = {(2, 1, 62): "x86_64-linux-gnu", (2, 1, 183): "aarch64-linux-gnu"}


class VerificationError(RuntimeError):
    """The shipped initramfs cannot display the expected EmbarcOS theme."""


def image_path(root: Path, name: str) -> Path:
    """Resolve archive symlinks inside the image, including absolute links.

    Path.resolve() would resolve /usr/share/fonts/Plymouth.ttf's absolute
    symlink against the build host, giving a false positive or false negative.
    """
    pending = deque(PurePosixPath(name).parts)
    parts: list[str] = []
    links = 0
    while pending:
        part = pending.popleft()
        if part in ("/", "", "."):
            continue
        if part == "..":
            if not parts:
                raise VerificationError(f"Path escapes the initramfs: {name}")
            parts.pop()
            continue
        candidate = root.joinpath(*parts, part)
        if candidate.is_symlink():
            links += 1
            if links > 40:
                raise VerificationError(f"Symlink loop in initramfs: {name}")
            target = PurePosixPath(os.readlink(candidate))
            if target.is_absolute():
                parts.clear()
            pending.extendleft(reversed(target.parts))
        else:
            parts.append(part)
    return root.joinpath(*parts)


def required_file(root: Path, name: str) -> Path:
    path = image_path(root, name)
    if not path.is_file() or path.stat().st_size == 0:
        raise VerificationError(f"Missing or empty initramfs file: /{name.lstrip('/')}")
    return path


def read_config(path: Path) -> configparser.ConfigParser:
    config = configparser.ConfigParser(interpolation=None)
    try:
        config.read_string(path.read_text())
    except (UnicodeError, configparser.Error) as error:
        raise VerificationError(f"Invalid Plymouth configuration {path.name}: {error}") from error
    return config


def selected_theme(root: Path) -> tuple[str, str]:
    # The per-machine configuration takes precedence over the vendor default.
    for name in ("etc/plymouth/plymouthd.conf", "usr/share/plymouth/plymouthd.defaults"):
        path = image_path(root, name)
        if path.is_file():
            config = read_config(path)
            theme = config.get("Daemon", "Theme", fallback="").strip()
            if theme:
                theme_dir = config.get("Daemon", "ThemeDir", fallback="").strip()
                if theme_dir and theme_dir.rstrip("/") != "/usr/share/plymouth/themes":
                    raise VerificationError(f"Unexpected Plymouth ThemeDir: {theme_dir}")
                return theme, name
    raise VerificationError("No selected Plymouth theme in initramfs configuration")


def elf_identity(root: Path, name: str, *, executable: bool = False) -> tuple[int, int, int]:
    path = required_file(root, name)
    with path.open("rb") as handle:
        header = handle.read(64)
    if (len(header) < 16 or header[:4] != b"\x7fELF" or header[4] not in (1, 2)
            or header[5] not in (1, 2) or header[6] != 1):
        raise VerificationError(f"Invalid ELF header: /{name}")
    elf_class, byte_order = header[4:6]
    endian = "little" if byte_order == 1 else "big"
    size, size_offset = (64, 52) if elf_class == 2 else (52, 40)
    if (len(header) < size or int.from_bytes(header[20:24], endian) != 1
            or int.from_bytes(header[size_offset:size_offset + 2], endian) != size):
        raise VerificationError(f"Invalid or truncated ELF header: /{name}")
    elf_type = int.from_bytes(header[16:18], endian)
    if elf_type not in ((2, 3) if executable else (3,)):
        raise VerificationError(f"Unexpected ELF type for Plymouth {'executable' if executable else 'plugin'}: /{name}")
    if executable and not path.stat().st_mode & 0o111:
        raise VerificationError(f"Plymouth binary is not executable: /{name}")
    return elf_class, byte_order, int.from_bytes(header[18:20], endian)


def matching_elf(root: Path, name: str, identity: tuple[int, int, int], *, executable: bool = False) -> None:
    if elf_identity(root, name, executable=executable) != identity:
        raise VerificationError(f"Plymouth ELF architecture differs from its daemon: /{name}")


def plugin_directory(root: Path, identity: tuple[int, int, int]) -> str:
    if identity not in MULTIARCH:
        raise VerificationError(f"Unsupported Plymouth daemon ELF architecture: {identity}")
    multiarch = MULTIARCH[identity]
    for name in (f"usr/lib/{multiarch}/plymouth", f"lib/{multiarch}/plymouth",
                 "usr/lib/plymouth", "lib/plymouth"):
        directory = image_path(root, name)
        if image_path(root, f"{name}/script.so").is_file():
            # All modules must share the same actual plugin directory. Files in
            # backup trees or another architecture's directory cannot satisfy it.
            return directory.relative_to(root).as_posix()
    raise VerificationError("Plymouth script.so is missing from a supported plugin directory")


def present_plugins(root: Path, directory: str, names: tuple[str, ...],
                    identity: tuple[int, int, int]) -> list[str]:
    result = []
    for filename in names:
        name = f"{directory}/{filename}"
        if image_path(root, name).is_file():
            matching_elf(root, name, identity)
            result.append(name)
    return result


def verify_extracted(root: Path, theme_dir: Path = THEME_SOURCE) -> dict:
    """Check one extracted main archive; early microcode is not a fallback."""
    root = Path(root).resolve()
    theme_dir = Path(theme_dir).resolve()
    expected = sorted(path for path in theme_dir.rglob("*")
                      if path.is_file() and path.suffix in {".plymouth", ".script", ".png"})
    required = {"embarcos.plymouth", "embarcos.script", "embarcos.png"}
    if not required.issubset({str(path.relative_to(theme_dir)) for path in expected}):
        raise VerificationError(f"Incomplete source theme: {theme_dir}")

    theme, config_name = selected_theme(root)
    if theme != "embarcos":
        raise VerificationError(f"Initramfs selects Plymouth theme {theme!r}, expected 'embarcos'")

    for source in expected:
        relative = source.relative_to(theme_dir).as_posix()
        packaged = required_file(root, f"{THEME_PATH}/{relative}")
        if packaged.read_bytes() != source.read_bytes():
            raise VerificationError(f"Stale or changed theme file in initramfs: {relative}")

    descriptor = read_config(required_file(root, f"{THEME_PATH}/embarcos.plymouth"))
    settings = (("Plymouth Theme", "ModuleName", "script"),
                ("script", "ImageDir", f"/{THEME_PATH}"),
                ("script", "ScriptFile", f"/{THEME_PATH}/embarcos.script"))
    for section, key, value in settings:
        if descriptor.get(section, key, fallback="").rstrip("/") != value:
            raise VerificationError(f"Unexpected theme descriptor setting: {section}.{key}")

    identity = elf_identity(root, "usr/sbin/plymouthd", executable=True)
    matching_elf(root, "usr/bin/plymouth", identity, executable=True)
    directory = plugin_directory(root, identity)
    scripts = [f"{directory}/script.so"]
    matching_elf(root, scripts[0], identity)
    renderers = present_plugins(root, directory,
                                ("renderers/drm.so", "renderers/frame-buffer.so"), identity)
    if not renderers:
        raise VerificationError("Plymouth graphics renderer is missing from its plugin directory")
    freetype = present_plugins(root, directory, ("label-freetype.so",), identity)
    pango = present_plugins(root, directory, ("label-pango.so",), identity)
    # label.so accommodates older plugin naming without assuming an architecture.
    labels = freetype + pango + present_plugins(root, directory, ("label.so",), identity)
    if not labels:
        raise VerificationError("Plymouth label plugin is missing; prompts would be invisible")
    if freetype:
        required_file(root, "usr/share/fonts/Plymouth.ttf")
    else:
        required_file(root, "etc/fonts/fonts.conf")
        font_dir = image_path(root, "usr/share/fonts")
        fonts = [path for path in font_dir.rglob("*") if path.suffix.lower() in {".ttf", ".otf"}]
        if not any((resolved := image_path(root, str(path.relative_to(root)))).is_file()
                   and resolved.stat().st_size > 0 for path in fonts):
            raise VerificationError("No font is packaged for Plymouth prompts")

    return {"theme": theme, "configuration": config_name,
            "theme_files": [path.relative_to(theme_dir).as_posix() for path in expected],
            "script_plugins": scripts, "label_plugins": labels,
            "graphics_renderers": renderers, "elf_architecture": MULTIARCH[identity]}


def verify_live_initramfs(root: Path, release: str) -> None:
    required_file(root, "scripts/live")
    modules = image_path(root, "lib/modules")
    releases = sorted(path.name for path in modules.iterdir() if path.is_dir()) if modules.is_dir() else []
    if releases != [release]:
        raise VerificationError(f"Expected initramfs modules for {release}, found {releases}")
    required_file(root, f"lib/modules/{release}/modules.dep")
    module_dir = modules / release
    available = {path.name.split(".ko", 1)[0].replace("-", "_")
                 for path in module_dir.rglob("*.ko*") if path.is_file()}
    builtins = module_dir / "modules.builtin"
    if builtins.is_file():
        available.update(Path(line).stem.replace("-", "_") for line in builtins.read_text().splitlines())
    required = {"xhci_pci", "usb_storage", "uas", "loop", "isofs", "squashfs", "overlay", "ext4"}
    if missing := required - available:
        raise VerificationError(f"Missing USB/live-root modules for {release}: {', '.join(sorted(missing))}")


def verify_initramfs(image: Path, theme_dir: Path = THEME_SOURCE, kernel_release: str | None = None) -> dict:
    """Extract and inspect a built initramfs without root or executing its code."""
    image = Path(image).resolve()
    if not image.is_file() or image.stat().st_size == 0:
        raise VerificationError(f"Initramfs is missing or empty: {image}")
    command = shutil.which("unmkinitramfs")
    if command is None:
        raise VerificationError("unmkinitramfs is required (install initramfs-tools-core)")
    with tempfile.TemporaryDirectory(prefix="embarcos-initramfs-") as temporary:
        extracted = Path(temporary) / "extracted"
        result = subprocess.run([command, str(image), str(extracted)],
                                text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if result.returncode:
            raise VerificationError(f"Cannot extract initramfs {image.name}: {result.stderr.strip()}")
        # unmkinitramfs separates microcode and main archives only when needed.
        root = extracted / "main" if (extracted / "main").is_dir() else extracted
        report = verify_extracted(root, theme_dir)
        if kernel_release is not None:
            verify_live_initramfs(root, kernel_release)
            report["kernel_release"] = kernel_release
    return {"initramfs": image.name, **report}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path, help="Bootloader's actual initramfs file")
    parser.add_argument("--theme-dir", type=Path, default=THEME_SOURCE)
    parser.add_argument("--kernel-release", help="Also verify the ABI and USB/live-root support for a PC image")
    arguments = parser.parse_args()
    try:
        report = verify_initramfs(arguments.image, arguments.theme_dir, arguments.kernel_release)
    except (VerificationError, OSError) as error:
        print(f"Plymouth initramfs verification failed: {error}", file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
