# EmbarcOS Plymouth theme

This theme ports the Plymouth script from the `dreams` theme in
[`bareboat-necessities/lysmarine_gen`](https://github.com/bareboat-necessities/lysmarine_gen/tree/1cc537c657ea510c3704141c7b099cfadedcb1c0/install-scripts/2-baseSystem/files/dreams)
at commit `1cc537c657ea510c3704141c7b099cfadedcb1c0`.

The script retains the original copyright and GPL-3.0-or-later notice.
`COPYING` contains the GPL version 3. The unchanged `box.png`, `bullet.png`,
and `lock.png` come from that source theme. Original Dreams credits include
Dietmar Zeidler, Charlie Brej, Aurelien COUDERC, Valessio Brito,
Dreams-KSplash2 by rezz, and the MIB Ossigeno progress-bar theme.

`embarcos.png` is the approved EmbarcOS artwork: a white `Embarc` and orange
`OS` wordmark on navy. Its original 1672 x 941 PNG is preserved byte for byte:

```text
SHA-256 aa69af353870cc744930adcafe2d107ea2b0d7965a86185b96d734b29857b2d0
```

The picture is centered with aspect-preserving contain scaling. The surrounding
field uses its dominant navy, `#031526`. The two single-pixel progress colour
assets (`#ff8c0a` fill and `#203748` track) are scaled to a four-pixel-high bar.

The script displays boot progress, up to five status messages, and visible
password and question prompts. Password input uses masked bullets, bounded to
the available entry width. The unused/missing `logo.png` and `entry.png`
references from Dreams are removed. Progress is initialized explicitly and
never scales an image to zero width.

Runtime dependencies are Plymouth's `script` plugin and its text-label plugin,
provided by the existing `plymouth` and `plymouth-label` packages. Boot setup
selects `embarcos` before the final initramfs is generated. The distribution's
Plymouth service and EmbarcOS's LightDM handoff remain responsible for startup
and shutdown.

The repository's `ci/check-plymouth-theme.sh` runs this script through the
distribution's real Plymouth parser, PNG loader, text plugin, and compositor
using an in-memory display. It checks progress, prompts, message rollover and
removal, and return to normal at landscape and portrait resolutions, and
writes PPM previews for inspection. The image boot checks remain responsible
for the actual bootloader, initramfs, display driver, and LightDM transition.
