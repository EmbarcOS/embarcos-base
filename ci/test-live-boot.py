#!/usr/bin/env python3
"""Check the shipped account/assets and real BIOS/UEFI persistent reboots.

No guest test service or modified boot command line is used. The test starts a
serial shell through the same tty1 autologin used on the Pi. It always boots
disposable copies, never a physical disk or the input.
"""

from __future__ import annotations

import argparse
import base64
import ctypes
import ctypes.util
import hashlib
import json
import lzma
import os
from pathlib import Path
import re
import select
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import uuid


REPO = Path(__file__).resolve().parents[1]
ASSETS = {
    ".gtkrc-2.0": ".gtkrc-2.0",
    ".xinitrc": ".xinitrc",
    ".config/gtk-3.0/settings.ini": "settings.ini",
    ".config/gtk-3.0/gtk.css": "gtk.css",
    ".config/gtk-4.0/settings.ini": "settings-gtk4.ini",
    ".config/openbox-budgie/rc.xml": "rc.xml",
    ".config/pcmanfm/default/pcmanfm.conf": "pcmanfm.conf",
    ".config/libfm/libfm.conf": "libfm.conf",
}
# These are the shared applications, not an alternative install manifest.
REQUIRED_PACKAGES = {
    "sudo", "polkitd", "pkexec", "plymouth", "plymouth-label",
    "initramfs-tools", "fonts-dejavu-core",
    "network-manager", "make", "avahi-daemon", "bridge-utils", "wakeonlan", "git",
    "xserver-xorg", "xinit", "xsettingsd", "arandr", "xserver-xorg-input-libinput",
    "xinput-calibrator", "xinput", "libinput-tools", "budgie-desktop",
    "budgie-weathershow-applet", "budgie-rotation-lock-applet", "wmctrl", "dialog",
    "openbox-budgie", "openbox-budgie-session", "lxterminal", "lxtask", "thunar", "network-manager-gnome",
    "chromium", "chromium-common", "chromium-sandbox",
    "gvfs-fuse", "gvfs-backends", "ayatana-indicator-bluetooth",
    "gnome-bluetooth-sendto", "gnome-weather", "lightdm",
    "lightdm-autologin-greeter", "geoclue-2-demo", "ibus",
    "linux-image-amd64", "live-boot", "live-config", "live-config-systemd",
}


def run(*args: str, **kwargs) -> subprocess.CompletedProcess:
    return subprocess.run(args, check=True, **kwargs)


def sparse_copy(image: Path, target: Path) -> None:
    """Expand the release image sparsely to keep CI disk use bounded."""
    opener = lzma.open if image.name.endswith(".xz") else open
    with opener(image, "rb") as source, target.open("xb") as destination:
        while chunk := source.read(1024 * 1024):
            if not chunk.strip(b"\0"):
                destination.seek(len(chunk), os.SEEK_CUR)
            else:
                destination.write(chunk)
        destination.truncate()


def inspect_live_filesystem(squashfs: Path, log) -> None:
    """Check the built filesystem, rather than just its requested settings."""
    stats = run("unsquashfs", "-s", str(squashfs), text=True,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout
    log.write(stats)
    assert re.search(r"(?m)^Compression xz$", stats), "Expected XZ SquashFS compression"
    assert re.search(r"(?m)^Block size 1048576$", stats), "Expected 1 MiB SquashFS blocks"
    assert re.search(r"(?m)^\s*Filters selected: x86$", stats), "Expected the x86 BCJ filter"
    # Only these small directories are extracted; the live image stays untouched.
    with tempfile.TemporaryDirectory(prefix="apt-cache-", dir=squashfs.parent) as temporary:
        cache = Path(temporary) / "root"
        run("unsquashfs", "-no-progress", "-no-xattrs", "-d", str(cache), str(squashfs),
            "var/lib/apt/lists", "var/cache/apt", stdout=log, stderr=log)
        leftovers = [str(path.relative_to(cache)) for path in cache.rglob("*")
                     if path.is_symlink() or (path.is_file() and
                        not (path.name == "lock" and path.stat().st_size == 0))]
        assert not leftovers, f"APT indexes or cache files remain in the image: {leftovers}"


def boot_file_paths(config: str) -> tuple[set[str], set[str]]:
    """Read the kernels and initrds referenced by Syslinux or GRUB."""
    kernels, initrds = set(), set()
    for line in config.splitlines():
        stripped = line.strip()
        if not re.match(r"(?i)^(linux(?:efi)?|kernel|initrd(?:efi)?|append)\s", stripped):
            continue
        words = shlex.split(stripped, comments=True)
        directive = words[0].lower()
        if directive in {"linux", "linuxefi", "kernel"}:
            if len(words) < 2 or not re.fullmatch(r"/live/vmlinuz[A-Za-z0-9._+-]*", words[1]):
                raise ValueError(f"Unexpected live boot kernel directive: {line}")
            kernels.add(words[1])
            continue
        if directive == "append":
            candidates = [path for word in words[1:] if word.startswith("initrd=")
                          for path in word.removeprefix("initrd=").split(",")]
        else:
            candidates = [path for word in words[1:] for path in word.split(",")]
        for path in candidates:
            if not re.fullmatch(r"/live/initrd[A-Za-z0-9._+-]*", path):
                raise ValueError(f"Unexpected live boot initramfs path: {path}")
            initrds.add(path)
    return kernels, initrds


def inspect_boot_files(image: Path, directory: Path, release: str, installed_kernel: bytes, log) -> int:
    """Verify the actual bootloader files against the signed Debian kernel and its ABI."""
    kernels, initrds = set(), set()
    for image_path in ("/isolinux/live.cfg", "/boot/grub/grub.cfg"):
        config = directory / Path(image_path).name
        run("xorriso", "-osirrox", "on", "-indev", str(image), "-extract",
            image_path, str(config), stdout=log, stderr=log)
        contents = config.read_text()
        boot_kernels, boot_initrds = boot_file_paths(contents)
        assert boot_kernels and boot_initrds, f"No live kernel or initramfs reference in {image_path}"
        lines = [line.split() for line in contents.splitlines()]
        assert any(words and words[0] in {"linux", "append"} and
                   {"boot=live", "persistence", "nomodeset", "module_blacklist=nouveau"} <= set(words)
                   for words in lines), f"Missing live recovery options in {image_path}"
        kernels.update(boot_kernels)
        initrds.update(boot_initrds)
    for image_path in sorted(kernels):
        kernel = directory / Path(image_path).name
        run("xorriso", "-osirrox", "on", "-indev", str(image), "-extract",
            image_path, str(kernel), stdout=log, stderr=log)
        assert kernel.read_bytes() == installed_kernel, f"{image_path} differs from Debian kernel {release}"
        kernel.unlink()
    for image_path in sorted(initrds):
        archive = directory / Path(image_path).name
        run("xorriso", "-osirrox", "on", "-indev", str(image), "-extract",
            image_path, str(archive), stdout=log, stderr=log)
        run(sys.executable, str(REPO / "ci/verify-plymouth-initramfs.py"),
            str(archive), "--kernel-release", release, stdout=log, stderr=log)
        archive.unlink()
    return len(initrds)


def inspect_image(image: Path, directory: Path, logs: Path) -> None:
    squashfs = directory / "filesystem.squashfs"

    def read(path: str) -> bytes:
        return run("unsquashfs", "-cat", str(squashfs), path,
                   stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout

    with (logs / "image-inspection.log").open("w") as log:
        run("xorriso", "-osirrox", "on", "-indev", str(image), "-extract",
            "/live/filesystem.squashfs", str(squashfs), stdout=log, stderr=log)
        inspect_live_filesystem(squashfs, log)
        for name, image_path, pattern in (
            ("isolinux.cfg", "/isolinux/isolinux.cfg", r"(?m)^timeout ([0-9]+)$"),
            ("grub-config.cfg", "/boot/grub/config.cfg", r"(?m)^set timeout=([0-9]+)$"),
        ):
            config = directory / name
            run("xorriso", "-osirrox", "on", "-indev", str(image), "-extract",
                image_path, str(config), stdout=log, stderr=log)
            values = re.findall(pattern, config.read_text())
            expected = "50" if name == "isolinux.cfg" else "5"
            assert values == [expected], f"Boot menu must start automatically: {image_path}"
        installed = set()
        for paragraph in read("var/lib/dpkg/status").decode().split("\n\n"):
            fields = dict(line.split(": ", 1) for line in paragraph.splitlines()
                          if ": " in line and not line.startswith(" "))
            if fields.get("Status") == "install ok installed" and "Package" in fields:
                installed.add(fields["Package"])
        releases = [match[1] for name in installed if
                    (match := re.fullmatch(r"linux-image-(\d+\.\d+\.\d+[A-Za-z0-9.+]*-amd64)", name))]
        assert len(releases) == 1, f"Expected one signed generic Debian amd64 kernel: {releases}"
        release = releases[0]
        initramfs_count = inspect_boot_files(image, directory, release, read(f"boot/vmlinuz-{release}"), log)

    passwd = [line.split(":") for line in read("etc/passwd").decode().splitlines()]
    users = [row for row in passwd if row[0] == "user"]
    assert len(users) == 1, "Expected exactly one permanent user account"
    assert users[0][2:4] == ["1000", "1000"], users
    assert users[0][5:] == ["/home/user", "/bin/bash"], users
    assert [row[0] for row in passwd if row[2] == "1000"] == ["user"]
    shadows = dict(line.split(":", 2)[:2] for line in read("etc/shadow").decode().splitlines())
    crypt_name = ctypes.util.find_library("crypt")
    if not crypt_name:
        raise RuntimeError("libcrypt is needed to verify the built account passwords")
    crypt = ctypes.CDLL(crypt_name).crypt
    crypt.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
    crypt.restype = ctypes.c_char_p
    for username in ("user", "root"):
        encoded = shadows[username].encode()
        assert crypt(b"changeme", encoded) == encoded, f"Wrong password for {username}"
    for destination, source in ASSETS.items():
        expected = (REPO / "install-scripts/6-desktop/files" / source).read_bytes()
        assert read(f"home/user/{destination}") == expected, f"Changed home asset: {destination}"
    theme = REPO / "install-scripts/2-baseSystem/files/embarcos"
    for source in theme.iterdir():
        if source.suffix in {".png", ".script", ".plymouth"}:
            assert read(f"usr/share/plymouth/themes/embarcos/{source.name}") == source.read_bytes(), \
                f"Changed installed theme asset: {source.name}"
    assert not (missing := REQUIRED_PACKAGES - installed), f"Missing packages: {sorted(missing)}"
    firmware = {line.split("#", 1)[0].strip() for line in
                (REPO / "live-build/config/package-lists/amd64.list.chroot").read_text().splitlines()}
    firmware = {name for name in firmware if name.startswith("firmware-") or
                name in {"intel-microcode", "amd64-microcode", "bluez-firmware"}}
    assert not (missing := firmware - installed), f"Missing selected PC firmware: {sorted(missing)}"
    unexpected = installed & {"firmware-marvell-prestera", "firmware-nvidia-tesla-535-gsp", "firmware-dahdi"}
    assert not unexpected, f"Automatic specialty firmware selection returned: {sorted(unexpected)}"
    squashfs.unlink()
    print(f"Verified Debian kernel {release}, {initramfs_count} matching live initramfs image(s), EmbarcOS theme, "
          f"1 MiB/x86 SquashFS, empty APT caches, automatic boot menus, user/root passwords, "
          f"UID 1000, {len(ASSETS)} home assets, {len(REQUIRED_PACKAGES)} required packages and "
          f"{len(firmware)} selected firmware packages", flush=True)


class QMP:
    def __init__(self, path: Path):
        self.socket = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.socket.settimeout(15)
        self.socket.connect(str(path))
        self.file = self.socket.makefile("rwb", buffering=0)
        greeting = json.loads(self.file.readline())
        if "QMP" not in greeting:
            raise RuntimeError(f"Unexpected QMP greeting: {greeting}")
        self.execute("qmp_capabilities")

    def execute(self, command: str, arguments: dict | None = None):
        self.file.write((json.dumps({"execute": command, "arguments": arguments or {}}) + "\n").encode())
        while line := self.file.readline():
            result = json.loads(line)
            if "error" in result:
                raise RuntimeError(f"QMP {command}: {result['error']}")
            if "return" in result:
                return result["return"]
        raise RuntimeError("QEMU closed QMP unexpectedly")

    def keys(self, *keys: str):
        # send-key releases each key later via QEMU's virtual-clock queue. A
        # host sleep cannot guarantee that Ctrl is up before text starts, and
        # Ctrl+E/C/H/O destroys the leading "echo" in our readiness probe.
        # qcode input events are delivered in order without that delay queue.
        events = [
            {"type": "key", "data": {"down": down, "key": {"type": "qcode", "data": key}}}
            for down, sequence in ((True, keys), (False, reversed(keys)))
            for key in sequence
        ]
        self.execute("input-send-event", {"events": events})
        time.sleep(0.006)

    def type(self, text: str, delay: float = 0.02):
        plain = {" ": "spc", "\n": "ret", "/": "slash", "=": "equal", "-": "minus",
                 ".": "dot", ":": "semicolon", ";": "semicolon", "'": "apostrophe", "|": "backslash",
                 ">": "dot", "&": "7", "_": "minus", "+": "equal"}
        shifted = {":", "|", ">", "&", "_", "+"}
        for char in text:
            key = char.lower() if char.isalnum() else plain[char]
            modifiers = ["shift"] if char.isupper() or char in shifted else []
            self.keys(*modifiers, key)
            time.sleep(delay)

    def close(self):
        self.file.close()
        self.socket.close()


def ovmf_paths() -> tuple[Path, Path]:
    if os.environ.get("OVMF_CODE") and os.environ.get("OVMF_VARS"):
        return Path(os.environ["OVMF_CODE"]), Path(os.environ["OVMF_VARS"])
    for code, variables in (
        ("/usr/share/OVMF/OVMF_CODE_4M.fd", "/usr/share/OVMF/OVMF_VARS_4M.fd"),
        ("/usr/share/OVMF/OVMF_CODE.fd", "/usr/share/OVMF/OVMF_VARS.fd"),
        ("/usr/share/edk2/ovmf/OVMF_CODE.fd", "/usr/share/edk2/ovmf/OVMF_VARS.fd"),
    ):
        if Path(code).is_file() and Path(variables).is_file():
            return Path(code), Path(variables)
    raise RuntimeError("OVMF firmware is required (or set OVMF_CODE and OVMF_VARS)")


def guest_script(token: str, boot: int) -> str:
    checks = f"""set -eu
trap 'echo EMBARCOS_FAILED_{token}' EXIT
test "$(id -un)" = user
test "$(id -u)" = 1000
test "$HOME" = /home/user
test -f "$HOME/.config/gtk-3.0/settings.ini"
test -f "$HOME/.xinitrc"
sudo -k
if sudo -n true 2>/dev/null; then
  echo 'Unexpected passwordless sudo'
  exit 1
fi
printf '%s\\n' changeme | sudo -Sk true
findmnt -n -o FSTYPE / | grep -qx overlay
"""
    if boot == 1:
        checks += f"""printf '%s\\n' {token} > "$HOME/.embarcos-ci-persistence"
printf '%s\\n' changeme | sudo -Sk sh -c 'printf "%s\\n" {token} > /etc/embarcos-ci-persistence'
sync
"""
    else:
        checks += f"""test "$(cat "$HOME/.embarcos-ci-persistence")" = {token}
test "$(cat /etc/embarcos-ci-persistence)" = {token}
"""
    return checks + f"""echo EMBARCOS_SUCCESS_{token}_{boot}
trap - EXIT
printf '%s\\n' changeme | sudo -Sk systemctl poweroff
"""


SERIAL_SHELL = "bash /dev/ttyS0 >/dev/ttyS0 2>&1\n"


def guest_command(script: str, token: str, boot: int) -> bytes:
    """Stage and verify the script before running it in the autologin session."""
    payload = base64.encodebytes(script.encode()).decode()
    digest = hashlib.sha256(script.encode()).hexdigest()
    return f"""script=$(mktemp) || exit 1
trap 'rm -f "$script"' EXIT
if base64 -d > "$script" <<'EMBARCOS_PAYLOAD' &&
{payload}EMBARCOS_PAYLOAD
    printf '%s  %s\\n' {digest} "$script" | sha256sum --status -c
then
    echo EMBARCOS_TRANSFERRED_{token}_{boot}
    bash "$script"
else
    echo EMBARCOS_TRANSFER_FAILED_{token}_{boot}
fi
echo EMBARCOS_FINISHED_{token}_{boot}
exit
""".encode()


def read_serial(uart: socket.socket, captured: bytearray, timeout: float) -> None:
    """Drain the socket while QEMU is producing output one UART byte at a time."""
    while select.select([uart], [], [], timeout)[0]:
        chunk = uart.recv(65536)
        if not chunk:
            break
        captured.extend(chunk)
        timeout = 0


def boot_once(image: Path, firmware: str, variables: Path | None, boot: int,
              token: str, logs: Path, timeout: int) -> None:
    prefix = f"{firmware}-boot{boot}"
    serial = logs / f"{prefix}-serial.log"
    qemu_log = logs / f"{prefix}-qemu.log"
    # UNIX socket path lengths are limited; do not put it in a long checkout path.
    with tempfile.TemporaryDirectory(prefix="embarcos-qmp-") as sockets:
        socket_path = Path(sockets) / "qmp.sock"
        serial_path = Path(sockets) / "serial.sock"
        accel = "kvm" if os.access("/dev/kvm", os.R_OK | os.W_OK) else "tcg"
        command = ["qemu-system-x86_64", "-accel", accel, "-m", "3072", "-smp", "2",
                   "-display", "none", "-vga", "std", "-no-reboot",
                   "-chardev", f"socket,id=serial,path={serial_path},server=on,wait=off,logfile={serial}",
                   "-serial", "chardev:serial",
                   "-qmp", f"unix:{socket_path},server=on,wait=off",
                   "-netdev", "user,id=net0", "-device", "virtio-net-pci,netdev=net0"]
        if firmware == "uefi":
            # Exercise the same xHCI/USB mass-storage path as a flashed stick.
            code, _ = ovmf_paths()
            command += ["-drive", f"if=pflash,format=raw,readonly=on,file={code}",
                        "-drive", f"if=pflash,format=raw,file={variables}",
                        "-drive", f"file={image},format=raw,if=none,id=live-usb,cache=writeback",
                        "-device", "qemu-xhci,id=xhci",
                        "-device", "usb-storage,bus=xhci.0,drive=live-usb,bootindex=1,removable=on"]
        else:
            command += ["-drive", f"file={image},format=raw,if=virtio,cache=writeback", "-boot", "order=c"]
        print(f"Booting {prefix} with {accel} from {'USB mass storage' if firmware == 'uefi' else 'virtio'}", flush=True)
        qmp = None
        with qemu_log.open("w") as output, socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as uart:
            process = subprocess.Popen(command, stdout=output, stderr=subprocess.STDOUT)
            try:
                deadline = time.monotonic() + timeout
                while not (socket_path.exists() and serial_path.exists()):
                    if process.poll() is not None or time.monotonic() > deadline:
                        raise RuntimeError(f"QEMU did not start: {qemu_log}")
                    time.sleep(0.2)
                qmp = QMP(socket_path)
                uart.settimeout(5)
                uart.connect(str(serial_path))
                captured = bytearray()
                # LightDM may switch VTs during startup. Retry only the short
                # bootstrap on tty1 and send the test over serial once ready.
                next_probe = time.monotonic() + 40
                next_ping = next_probe
                attempt = 0
                while True:
                    if process.poll() is not None or time.monotonic() > deadline:
                        raise RuntimeError(f"tty1 autologin did not become ready: {prefix}")
                    if attempt and probe.encode() in captured.splitlines():
                        break
                    if time.monotonic() >= next_probe:
                        attempt += 1
                        probe = f"EMBARCOS_READY_{token}_{boot}_{attempt}"
                        qmp.keys("ctrl", "alt", "f1")
                        time.sleep(1)
                        qmp.keys("ctrl", "c")
                        qmp.keys("ctrl", "u")
                        qmp.type(SERIAL_SHELL, delay=0.04)
                        next_probe = time.monotonic() + 15
                        next_ping = time.monotonic() + 1
                    if attempt and time.monotonic() >= next_ping:
                        uart.sendall(f"\nstty -F /dev/ttyS0 -echo && printf '\\n%s\\n' {probe}\n".encode())
                        next_ping = time.monotonic() + 3
                    read_serial(uart, captured, 0.25)
                print(f"Verified tty1 autologin: {prefix}", flush=True)
                success = f"EMBARCOS_SUCCESS_{token}_{boot}".encode()
                failure = f"EMBARCOS_FAILED_{token}".encode()
                finished = f"EMBARCOS_FINISHED_{token}_{boot}".encode()
                transferred = f"EMBARCOS_TRANSFERRED_{token}_{boot}".encode()
                transfer_failed = f"EMBARCOS_TRANSFER_FAILED_{token}_{boot}".encode()
                uart.sendall(guest_command(guest_script(token, boot), token, boot))
                while process.poll() is None:
                    read_serial(uart, captured, 1)
                    if transfer_failed in captured:
                        raise RuntimeError(f"Guest verification script failed its transfer checksum: {serial}")
                    if failure in captured or (finished in captured and success not in captured):
                        raise RuntimeError(f"Guest verification failed: {serial}")
                    if time.monotonic() > deadline:
                        raise RuntimeError(f"Boot/poweroff timed out: {prefix}")
                read_serial(uart, captured, 0)
                if process.returncode != 0 or transferred not in captured or success not in captured:
                    raise RuntimeError(f"Boot exited without verification: {prefix}; {serial}")
                print(f"Verified {prefix}: account, sudo, persistence and clean poweroff", flush=True)
            except Exception:
                if qmp is not None and process.poll() is None:
                    try:
                        qmp.execute("screendump", {"filename": str(logs / f"{prefix}-failure.ppm")})
                    except Exception:
                        pass
                raise
            finally:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
                if qmp is not None:
                    qmp.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", type=Path, help="Persistent .img or .img.xz release image")
    parser.add_argument("log_dir", type=Path, nargs="?", default=Path("boot-test-logs"))
    parser.add_argument("--timeout", type=int, default=600, help="Seconds allowed per boot")
    args = parser.parse_args()
    image = args.image.resolve(strict=True)
    if not image.is_file() or args.image.is_symlink():
        parser.error("The input must be a regular image file, not a device or symlink")
    if args.timeout < 60:
        parser.error("--timeout must be at least 60 seconds")
    for executable in ("qemu-system-x86_64", "xorriso", "unsquashfs", "unmkinitramfs"):
        if not shutil.which(executable):
            parser.error(f"Missing executable: {executable}")
    _, variables_template = ovmf_paths()
    logs = args.log_dir.resolve()
    logs.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="embarcos-boot-", dir=logs.parent) as scratch:
        directory = Path(scratch)
        for firmware in ("bios", "uefi"):
            working = directory / f"{firmware}.img"
            sparse_copy(image, working)
            if firmware == "bios":
                inspect_image(working, directory, logs)
            variables = directory / "OVMF_VARS.fd" if firmware == "uefi" else None
            if variables:
                shutil.copyfile(variables_template, variables)
            token = uuid.uuid4().hex
            for boot in (1, 2):
                boot_once(working, firmware, variables, boot, token, logs, args.timeout)
            working.unlink()
    print("PASS: BIOS and UEFI preserve both /etc and /home/user across clean reboots", flush=True)


if __name__ == "__main__":
    try:
        main()
    except (AssertionError, OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
