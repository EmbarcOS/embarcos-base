#!/usr/bin/env python3
"""Repack the published Debian Standard Live ISO with a new live filesystem."""

import argparse
import hashlib
from pathlib import Path
import re
import subprocess
import tempfile


LIVE_ARGUMENTS = (
    "persistence", "noeject", "username=user", "hostname=embarcos",
    "locales=en_US.UTF-8", "keyboard-layouts=us", "nottyautologin",
    "live-config.nocomponents=user-setup,sudo,lightdm,xinit,policykit,anacron",
)
MENUS = (
    "isolinux/isolinux.cfg", "isolinux/menu.cfg", "isolinux/live.cfg",
    "boot/grub/config.cfg", "boot/grub/grub.cfg",
)
FILESYSTEM = "live/filesystem.squashfs"
PACKAGES = "live/filesystem.packages"
CHECKSUMS = {"md5sum.txt": "md5", "sha256sum.txt": "sha256"}
INSTALLER_DIRS = ("dists", "firmware", "install", "pool", "pool-udeb")


def digest(path: Path, algorithm: str) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, algorithm).hexdigest()


def extract(iso: Path, destination: Path, names: tuple[str, ...]) -> None:
    command = ["xorriso", "-indev", str(iso), "-osirrox", "on"]
    for name in names:
        target = destination / name
        target.parent.mkdir(parents=True, exist_ok=True)
        command.extend(("-extract", f"/{name}", str(target)))
    subprocess.run(command, check=True)


def customize_live(text: str) -> str:
    pattern = re.compile(r"(?m)^(\s*(?:linux\s+/live/vmlinuz\S*|append)\s+[^\n]*\bboot=live\b[^\n]*)$")

    def append(match: re.Match) -> str:
        entry = match[1]
        options = list(LIVE_ARGUMENTS)
        if "nosplash" in entry.split():
            options.extend(("nomodeset", "module_blacklist=nouveau"))
        return entry + " " + " ".join(options)

    updated, count = pattern.subn(append, text)
    if count < 2:
        raise ValueError("Expected normal and fail-safe Debian live boot entries")
    return updated


def customize_menus(media: Path) -> None:
    for name in ("isolinux/live.cfg", "boot/grub/grub.cfg"):
        path = media / name
        text = customize_live(path.read_text())
        if name.endswith("grub.cfg"):
            # The Standard ISO also includes Debian's installer. Hide it in the
            # EmbarcOS live menus while retaining the stock bootloader files.
            text, count = re.subn(r"(?m)^if true; then(?=\s+source\s+/boot/grub/install_start\.cfg\b)",
                                  "if false; then", text)
            if count != 1:
                raise ValueError("Expected an installer section in the stock GRUB menu")
        path.write_text(text)
    isolinux = media / "isolinux/isolinux.cfg"
    text, count = re.subn(r"(?m)^timeout \d+$", "timeout 50", isolinux.read_text())
    if count != 1:
        raise ValueError("Expected one stock Syslinux timeout")
    isolinux.write_text(text)
    menu = media / "isolinux/menu.cfg"
    text, count = re.subn(r"(?im)^\s*include\s+install\.cfg[ \t]*\n", "\n", menu.read_text())
    if count != 1:
        raise ValueError("Expected an installer section in the stock Syslinux menu")
    menu.write_text(text)
    grub = media / "boot/grub/config.cfg"
    text = re.sub(r"(?m)^set timeout(?:_style)?=.*\n", "", grub.read_text())
    grub.write_text(text + "\nset timeout_style=menu\nset timeout=5\n")


def update_checksums(media: Path, names: tuple[str, ...], filename: str, algorithm: str) -> None:
    manifest = media / filename
    replacements = {name: digest(media / name, algorithm) for name in names}
    width = hashlib.new(algorithm).digest_size * 2
    lines = []
    for line in manifest.read_text().splitlines():
        match = re.fullmatch(rf"[a-f0-9]{{{width}}} [ *](?:\./)?(.+)", line)
        if not match:
            raise ValueError(f"Unexpected entry in stock ISO checksums: {line!r}")
        name = match[1]
        if name.partition("/")[0] in INSTALLER_DIRS:
            continue
        if name in replacements:
            line = replacements.pop(name) + line[width:]
        lines.append(line)
    lines.extend(f"{checksum}  ./{name}" for name, checksum in sorted(replacements.items()))
    manifest.write_text("\n".join(lines) + "\n")


def boot_hashes(iso: Path, work: Path, release: str) -> str:
    names = ("live/vmlinuz", f"live/vmlinuz-{release}", "live/initrd.img", f"live/initrd.img-{release}",
             "boot/grub/efi.img")
    with tempfile.TemporaryDirectory(dir=work) as temporary:
        root = Path(temporary)
        extract(iso, root, names)
        return "".join(f"{digest(root / name, 'sha256')}  /{name}\n" for name in names)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("extract", "boot-hashes", "repack"))
    parser.add_argument("iso", type=Path)
    parser.add_argument("work", type=Path)
    parser.add_argument("value", nargs="?", help="Kernel release for boot-hashes or output path for repack")
    args = parser.parse_args()
    if args.operation == "extract":
        extract(args.iso, args.work, (FILESYSTEM,))
    elif args.operation == "boot-hashes":
        if not args.value or not re.fullmatch(r"\d+\.\d+\.\d+[A-Za-z0-9.+]*-amd64", args.value):
            parser.error("boot-hashes requires a Debian amd64 kernel release")
        print(boot_hashes(args.iso, args.work, args.value), end="")
    else:
        if not args.value:
            parser.error("repack requires an output ISO path")
        extract(args.iso, args.work, (*MENUS, *CHECKSUMS))
        for name in (*MENUS, *CHECKSUMS):
            (args.work / name).chmod(0o644)
        customize_menus(args.work)
        names = (*MENUS, FILESYSTEM, PACKAGES)
        command = ["xorriso", "-abort_on", "FAILURE", "-indev", str(args.iso), "-outdev", args.value,
                   "-overwrite", "on"]
        for filename, algorithm in CHECKSUMS.items():
            update_checksums(args.work, names, filename, algorithm)
        command.extend(("-rm_r", *(f"/{name}" for name in INSTALLER_DIRS), "--"))
        for name in (*names, *CHECKSUMS):
            command.extend(("-map", str(args.work / name), f"/{name}"))
        command.extend(("-boot_image", "any", "replay", "-commit", "-end"))
        subprocess.run(command, check=True)


if __name__ == "__main__":
    main()
