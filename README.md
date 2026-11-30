# EmbarcOS base images

EmbarcOS builds a Raspberry Pi OS Trixie arm64 image and a Debian Trixie amd64
live image for 64-bit Intel and AMD PCs. Both use the installation stages in
`install-scripts/` and the same desktop and home-directory files.

## PC image: flash, boot, and keep your changes

Use **`embarcos-trixie-amd64-VERSION.img.xz`** for a USB drive, external SSD,
or a virtual machine disk. It contains the live system, BIOS and UEFI boot
support, and a writable ext4 partition already configured for persistence.

1. Download the `.img.xz` image and its `.img.xz.sha256` checksum from a release
   or a successful **Build Debian live amd64** workflow artifact.
2. Check the downloaded file, for example on Linux:

   ```sh
   sha256sum -c embarcos-trixie-amd64-VERSION.img.xz.sha256
   ```

3. Write the image to the whole target USB drive or SSD using an image writer.
   Select a custom image and the intended target drive; writing replaces that
   drive's existing contents. If the writer does not accept `.xz`, decompress
   it first with `unxz -k embarcos-trixie-amd64-VERSION.img.xz`.
4. Select that drive in the PC's firmware boot menu. Its live boot menu selects
   the normal entry automatically after five seconds. The desktop starts with
   the existing default user, just like the Pi image.
5. Shut down normally before unplugging the drive so persistent changes are
   flushed to disk.

The account is created during the image build:

| Setting | Raspberry Pi and PC images |
| --- | --- |
| Default username | `user` |
| UID and primary GID | `1000` |
| Home directory | `/home/user` |
| Default user password | `changeme` |
| Default root password | `changeme` |
| Desktop setup | Existing shared desktop scripts and files |
| Sudo | Requires the user's password |

Run `passwd` and `sudo passwd root` after first boot to change the defaults.
Those changes persist on the `.img` image. There is no account creation wizard
or installer step. Raspberry Pi Imager's Pi-specific account customization is
not implemented for this PC live image.

### What persistence covers

The ext4 partition is labelled `persistence` and contains `persistence.conf`
with `/ union`. The boot menu enables Debian live-boot's persistence option.
This keeps changes to the home directory and system files, including installed
applications, passwords, networking settings, and desktop preferences, across
reboots.

The persistence partition is **4 GiB by default**. Its size is chosen when the
image is built; it does not expand automatically when flashed to a larger
drive. Choose a larger size for builds intended for many application installs.
An existing persistence partition should be backed up before repartitioning.
Reflashing a new image replaces the partition and its saved contents.

The live base is a compressed, read-only filesystem. The writable partition
stores changes on top of that base. The bootloader still loads the kernel and
initramfs from the live image, so a kernel package installed with APT into the
overlay does not replace the kernel used at boot. Rebuild/reflash the image
to update the boot kernel; back up saved data first.

This is a writable live system with the same account and shared desktop setup
as the Pi image. PC boot firmware and the live filesystem arrangement differ
from Raspberry Pi OS's boot partition and ordinary writable root filesystem.

### ISO and virtual machines

The build also supplies **`embarcos-trixie-amd64-VERSION.iso`**, useful for
optical-media boot and quick VM tests. Booting the ISO alone is temporary:
writes are lost at shutdown unless you supply a separate persistence volume.
Use the `.img` disk for persistence without additional setup.

For example, on an amd64 Linux host with QEMU:

```sh
unxz -k embarcos-trixie-amd64-VERSION.img.xz
qemu-system-x86_64 -enable-kvm -m 4096 -smp 2 \
  -drive file=embarcos-trixie-amd64-VERSION.img,format=raw,if=virtio \
  -nic user,model=virtio-net-pci
```

Attach the decompressed image as a **writable disk**, rather than a CD-ROM.
Other hypervisors can use their supported conversion/import process for raw
disk images. The image contains BIOS and UEFI loaders. CI checks both; Secure
Boot uses Debian's available signed loader support but is not tested by the
ordinary OVMF boot check.

## How the shared build works

The Raspberry Pi builder continues to use its existing flow under
`cross-build-release/`. With no profile set, the scripts select
`LMBUILD=raspios` and `LMARCH=arm64`.

The PC builder bootstraps Debian through `live-build`, copies the same
`install-scripts/` directory into its chroot, and runs:

```sh
export LMBUILD=debian-live
cd /install-scripts
bash ./install.sh 0 2 4 6 8 a
```

Application package declarations stay in the existing scripts. Inline
platform branches handle Raspberry Pi drivers, hardware groups and boot
configuration, Debian prerequisites, and the differing cleanup requirements.
The only separate package list is the PC kernel, live boot environment,
firmware, and bootstrap prerequisites.

The shared scripts create `user` and install files directly into `/home/user`.
Debian live-config's account, sudo, desktop and privilege-policy components
are disabled so they do not replace that setup at boot. The existing tty1
autologin override is retained, without adding live-config's extra tty
autologins.

## Build on an amd64 Linux host

### Docker (recommended)

With Docker available on the host:

```sh
ci/build-live-ci.sh --version local-1
```

The wrapper runs a privileged native Debian Trixie container for live-build's
chroot and mounts. It does not change Docker's daemon configuration or expose
its API over TCP. Outputs are written to `dist/` by default.

To build with 8 GiB of persistence:

```sh
ci/build-live-ci.sh --version local-8g --persistence-size-mib 8192
```

The persistence partition must be 256–131072 MiB. Ensure the destination drive
is large enough for the live base **plus** the chosen persistence partition.
Reserve sufficient host disk space for the chroot, ISO, raw image, and
compressed artifacts, and allow time for the desktop packages to download.

### Native Debian Trixie

On an amd64 Debian Trixie build machine, install the build dependencies listed
in `ci/build-live-ci.sh`, then run:

```sh
sudo bash live-build/build.sh --version local-1
```

The builder uses a new or empty working directory and refuses to delete an
existing one. For another build, select a new work directory:

```sh
sudo bash live-build/build.sh --version local-2 \
  --work-dir build/live-amd64-local-2 --output-dir dist
```

### Inspect the configuration without root

```sh
bash live-build/build.sh --prepare-only --work-dir /tmp/embarcos-config
```

This only copies configuration and the shared stages. It does not install
packages, invoke the stage scripts on the host, or build an image. Use a fresh
directory for an actual build afterward.

### Outputs

| File suffix | Contents |
| --- | --- |
| `.img.xz` | Compressed bootable disk image with configured persistence |
| `.iso` | Hybrid live ISO, without a persistence partition |
| `.img.xz.sha256`, `.iso.sha256` | Checksums for the corresponding artifacts |
| `.packages` | Installed package versions from live-build |
| `.build-info` | Version, distribution, architecture, source commit and persistence size |

## Validation and CI

Run the configuration and image-structure tests locally:

```sh
python3 -m unittest discover -s tests -v
```

The hybrid-image fixture test needs `xorriso`, `isolinux`, and `e2fsprogs`;
without these, it is skipped. The CI workflow installs those dependencies
before running the tests, then builds the complete image.

The boot check runs the generated disk through two boots with BIOS and two
with UEFI. It verifies the account, password-required sudo, and changes written
to `/etc` and `/home/user` surviving a clean shutdown. It also checks the
packaged accounts, home assets and shared applications in the squashfs.

```sh
ci/test-live-boot.sh dist/embarcos-trixie-amd64-VERSION.img.xz build/boot-logs
```

Build artifacts and boot logs are uploaded by CI. A `v*` tag publishes image
assets only after the image build and boot checks succeed. The existing
Raspberry Pi workflow remains separate.

References: [Debian Live persistence](https://live-team.pages.debian.net/live-manual/html/live-manual/customizing-run-time-behaviours.en.html#persistence)
and [live-build configuration](https://manpages.debian.org/trixie/live-build/lb_config.1.en.html).
