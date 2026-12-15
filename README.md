# hardware-test-image

A plain Arch live ISO for testing refurbished laptops before sale, and
nothing else. It boots to the console as root, with the test tools and two
scripts that work through the Laptop Test Guide (v3) and fill in the Laptop
Test Report:

- **`presale-auto`** needs nobody. It starts by itself on tty1 once per boot.
- **`presale-guided`** is the hands-on half: you plug things in, look and
  listen, and answer y/n.

Trying the laptop on day-to-day tasks is a different job, done on the full
desktop images (`~/proj/x11-lazy-setup`, `~/proj/wayland-lazy-setup`).

## Build

On an Arch x86_64 machine with `archiso`:

```sh
sudo ./build.sh                               # ISO in out/
sudo ./build.sh -o /run/media/$USER/Ventoy    # or straight onto the stick
run_archiso -i out/hardware-test-*.iso        # try it in QEMU (UEFI; -b for BIOS)
```

The ISO boots by BIOS or UEFI, from Ventoy too. ISOs are build output:
`out/` and `*.iso` are git-ignored.

### Wi-Fi without typing

`presale-auto` can only test Wi-Fi (8.1, B13) with a network the image
already knows. By default the build puts in the network this machine is
connected to: its SSID and password, read from NetworkManager, written
straight into the image and never into the repo. `sudo ./build.sh
--no-host-wifi` leaves it out. If it can't be read (wired only, a work
login that needs a username), the build warns and goes on without it.

For other networks, put NetworkManager keyfiles in `wifi/` (git-ignored, since
they hold the password) and rebuild:

```sh
mkdir -p wifi
nmcli --offline connection add type wifi con-name workshop ssid "Workshop" \
    wifi-sec.key-mgmt wpa-psk wifi-sec.psk "the password" > wifi/workshop.nmconnection
```

Without one, `presale-auto` leaves 8.1 open and `presale-guided` connects
with `nmtui`.

## Testing a laptop

1. **By hand first:** the cosmetic check (C), the exterior (1) and the BIOS
   (2). Run Memtest86+ from the boot menu (3.3, B8).
2. **Boot the stick** with the charger in, an Ethernet cable in if there's a
   port, and a second USB stick for the report (FAT32 or exFAT).
   `presale-auto` starts after a 10 s countdown (press Ctrl+C for a plain
   shell) and runs for about 30 minutes. It never asks anything.
3. **`presale-guided`**, in the same boot (results live in RAM until
   reboot). Have ready: the charger (and a 65 W USB-C one), earbuds, a USB
   stick or mouse, a USB-C stick or hub, a monitor with speakers and its
   HDMI / DisplayPort / VGA cables (and a USB-C adapter), an Ethernet cable,
   an SD card, a chip card, a disc and your phone.
4. **By hand at the end:** the operating system (13) and cleaning (14), then
   finish the report on the Mac. The final day-to-day check happens on the
   full desktop image.

```sh
presale-auto                 # everything that needs nobody (starts by itself)
presale-guided               # everything that needs you
presale-auto 10 11.3 B7      # just these sections / items
presale-guided 5 7.3 B4
presale-auto summary         # the results so far, both scripts', in report order
presale-auto pdf             # save the filled-in report on the second stick again
presale-auto pdf DIR         # ... or in DIR
presale-auto --list          # what each one can run (presale-guided --list too)
presale-auto --quick         # skip the long waits (idle, 10 min load, glmark2)
presale-auto --reset         # forget this boot's results
presale-guided 9 --no-pdf    # a run that doesn't save the report at the end
```

### Who does what

| | presale-auto | presale-guided |
|---|---|---|
| A | every detail but A10, A11, A13 | |
| 2 | hints for the BIOS checks (firmware, CMOS clock, AMT, what's switched off) | |
| 3 | 3.1 (specs, no confirmation: section A *is* the hardware), 3.2 | |
| 4 | 4.1 and B1–B3; 4.6, setting a leftover charge limit back to 100% | 4.2 charge light, 4.4 plug wiggle, 4.3 and B4 on battery, 4.5 USB-C |
| 5 | 5.7 and B12: GPU acceleration and glmark2 | 5.1–5.6: colours, backlight, brightness keys, lid flex, touch |
| 6 | | all: every key (from evdev), lights, keyboard backlight, touchpad, TrackPoint |
| 7 | | all: speakers, earbuds, microphone, mic mute, camera |
| 8 | 8.1 and B13 with a saved network; 8.3 and B14 if a cable is in; 8.2 if a scan finds something; 8.4 | whatever presale-auto left open, with your phone and nmtui |
| 9 | | all: every port, monitors (colour bars on each), display sound, readers |
| 10 | all: SMART, self-test, read speed, B5–B7; the wipe command (printed, never run) | |
| 11 | B9 idle, 10 min load on the charger: 11.1, 11.3, B10, B11 | 11.4 (2 min load on battery) and 11.2 (the fan, by ear) |
| 12 | 12.1, woken by the RTC alarm (twice on Libreboot: 15.5) | 12.2 the lid; 12.1 with the power button if the alarm can't be set |
| 15 | 15.1, 15.6 | |

Marks: ✓ passed (√ on the console), ✗ fault with a note (×), N/A not fitted
(found automatically), "by hand" for the Guide's own steps. Lines marked
INTERNAL (Lane A, the wipe commands) never go on the report.

There's no desktop on the image, so the scripts do a desktop's jobs. mpv
draws straight on the display (DRM): the colour screens on the panel, colour
bars on each external monitor, the webcam. glmark2 runs as `glmark2-drm`.
For 5.4 the brightness keys are read from evdev and stepped by the script
when the firmware doesn't step them itself. For 7.4 the mic mute key is read
the same way and the script mutes the mic. For 9.6 it switches the sound
card to the HDMI/DisplayPort profile with `pactl`, then back.

### The report

At the end of every run that finishes (not one stopped with Ctrl+C, and not
with `--no-pdf`), the results go into the Laptop Test Report itself:
`report/report-fillable.pdf`, the same file as `Laptop Test Report
(fillable).pdf` on the Mac's Desktop. Only its field values are set:

- A1–A9, A12 and A14 (the serial also goes in every page's footer)
- B1–B7 and B9–B14
- a ✓, ✗ or N/A with its note on every row the scripts marked. A note too
  long for its cell goes in "Notes and any faults found" on page 4.

Everything by hand (A10, A11, A13, B8, C, sections 1, 2, 13, 14, the
sign-off) is left blank to finish on the Mac.

It's saved as `Test Reports/SERIAL.pdf` on a second USB stick (any of FAT32,
exFAT, NTFS, ext4), never on the boot stick or an internal drive, and the
stick is unmounted when it's done. A whole run waits for the stick if it
isn't in: presale-auto for up to 10 minutes, presale-guided for 90 s. A
re-run of some sections doesn't wait; `pdf` saves it later.

presale-guided saves over what presale-auto saved in the same boot, so the
last save holds both. A report from an earlier boot is never replaced: that
boot's goes in as `SERIAL-2.pdf` (then `-3`, ...). This is the only thing
the scripts write to a disk. If the report changes, copy the new fillable
PDF over `report/report-fillable.pdf` and rebuild.

## How it's built

`build.sh` copies archiso's `releng` profile (boot loaders for BIOS and
UEFI, firmware, Memtest86+ in the boot menu, the usual live tools) and
changes it:

- It adds `packages.txt` to the package list. Every name is checked with
  `pacman -Si` first, so a typo stops the build before it starts.
- It puts the scripts, `lib/presale.py` and the report into the profile's
  overlay. Their modes go in `profiledef.sh`, since mkarchiso copies the
  overlay without them.
- It swaps systemd-networkd, iwd and systemd-resolved for NetworkManager,
  with the networks in `wifi/`.
- It enables Bluetooth.
- It makes the lid sleep (releng ignores it, which made 12.2 impossible).
  The power button is ignored, so pressing it to wake from sleep can't also
  switch the laptop off. Shut down with `poweroff`, or hold the button.
- It doesn't wait at boot for a TPM 2.0 (`systemd.tpm2_wait=no`: up to 90 s
  on a Libreboot X270) or for network time.
- It keeps kernel errors off the console (`loglevel=3`), so they don't print
  over the scripts. `dmesg` has them all.
- It sets the console font to Terminus `ter-v22b`.
- It adds a short motd, and the autostart in root's `~/.zlogin`.

The build needs a few GB of scratch space in `/var/tmp` and wipes it before
and after.

## Layout

```
build.sh                    the ISO (archiso releng + the tests)
packages.txt                what the image adds to releng
bin/presale-auto            the checks that need nobody
bin/presale-guided          the checks that need a person
lib/presale.py              everything both share: the report's rows, the checks, the pdf
report/report-fillable.pdf  the Laptop Test Report (fillable), unchanged
wifi/                       saved Wi-Fi networks for the image (git-ignored)
out/                        built ISOs (git-ignored)
```

The scripts also run from the repo (`bin/` finds `lib/` next to it) on any
Arch machine with the tools, as root or with passwordless sudo.
