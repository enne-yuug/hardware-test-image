# CLAUDE.md

## libinput 1.33.0: not in this image, so not pinned here (15 Dec 2026)

wayland-lazy-setup and x11-lazy-setup pin libinput at 1.32.0-2
(`pinned-packages.txt`; see their CLAUDE.md). libinput 1.33.0-1, which reached
Arch on 15 Dec 2026, aborts in its touchpad tap-to-click code:

```
../libinput/src/evdev-mt-touchpad-tap.c:1367: tp_tap_handle_state:
Assertion `tp->tap.nfingers_down <= tp->nfingers_down' failed.
```

That aborts whatever has libinput loaded: on the ThinkPad it took down dwl and
the labwc login screen, closing every window.

This image doesn't contain libinput. On 15 Dec 2026, resolving
`packages.txt` together with releng's `packages.x86_64` pulled in no libinput.
Everything runs on the console, and the keyboard and pointer tests read evdev
directly (`evtest`). So there is nothing to pin here.

### Check at the start of every session here

1. **Is libinput still left out?** If `packages.txt` gained anything graphical
   (a compositor, X, a GUI test tool), check again:
   `pacman -Sp --print-format '%n' $(sed 's/#.*//' packages.txt /usr/share/archiso/configs/releng/packages.x86_64) | grep -x libinput`
2. **Is 1.33's crash fixed?**
   `curl -s https://archlinux.org/packages/extra/x86_64/libinput/json/ | jq -r '.pkgver + "-" + .pkgrel'`.
   - Still 1.33.0-*: not fixed.
   - Newer: wayland-lazy-setup's CLAUDE.md says how to tell whether it's fixed.
   - Fixed: delete this section.
3. **libinput now in the image and still broken:** hold it at 1.32.0-2 before
   mkarchiso. Add `IgnorePkg = libinput` under `[options]` in the profile's
   `pacman.conf`, and install
   `https://archive.archlinux.org/packages/l/libinput/libinput-1.32.0-2-x86_64.pkg.tar.zst`.
   mkarchiso installs only from the repos in the profile's pacman.conf, so
   put that package in a local repo (`repo-add`) listed there ahead of
   `[extra]`.
