"""The Laptop Test Guide (v3) checks that a script can do, shared by
presale-auto and presale-guided.

Made for the hardware test image (a plain Arch console, logged in as root),
where both scripts are in /usr/local/bin and this file in
/usr/local/lib/presale-test. Run as another user, root-only steps go through
`sudo -n`.

presale-auto needs nobody: it reads the specs, battery, drives and GPU, runs
the load and sleep tests and whatever network tests it can on its own.
presale-guided does the rest, the checks that need a person (plug this in,
look at that, listen) and asks y/n. Both print a summary in the Laptop Test
Report's order (A, B, 1-15) and save the filled-in report on a second USB
stick. Results are kept in /tmp/presale-test (RAM) only, so the two scripts
add to one report, `summary` can reprint it and re-running one section keeps
the others. The only thing ever written to a disk is the filled-in report,
and only onto a second USB stick (never the boot stick or an internal drive)
or a folder you name.

Marks: ✓ passed, ✗ fault (with a note for the Notes column), N/A not
fitted (found automatically), "by hand" = the Guide's own steps. Lines marked
INTERNAL never go on the report (Lane A/B, wipe commands, ...).
"""

import argparse
import array
import json
import math
import os
import queue
import re
import select
import shutil
import signal
import struct
import subprocess
import sys
import termios
import threading
import time
import tty
import wave
from datetime import date, datetime

STATE_DIR = "/tmp/presale-test"
STATE = os.path.join(STATE_DIR, "results.json")
MODE = "auto"  # or "guided": which script is running
QUICK = False

# ------------------------------------------------------------ the report

DETAILS = [  # A: Laptop details
    ("A1", "Make and model"), ("A2", "Machine type"), ("A3", "Serial number"),
    ("A4", "Processor"), ("A5", "Memory (RAM)"), ("A6", "Storage"),
    ("A7", "Screen"), ("A8", "Graphics"), ("A9", "Wi-Fi / Bluetooth card"),
    ("A10", "Keyboard layout"), ("A11", "Operating system"),
    ("A12", "Firmware version"), ("A13", "Charger included"),
    ("A14", "Date tested"),
]
MEASUREMENTS = [  # B: Measurements (label, unit printed on the report)
    ("B1", "Battery health", "% of new"), ("B2", "Battery charge cycles", "cycles"),
    ("B3", "Second battery health (if fitted)", "% of new"),
    ("B4", "Battery runtime, light use (est.)", "hours"),
    ("B5", "Drive power-on hours", "hours"), ("B6", "Drive life used", "%"),
    ("B7", "Drive read speed", "MB/s"), ("B8", "Memory test: passes / errors", ""),
    ("B9", "CPU temperature at idle", "°C"),
    ("B10", "CPU peak temp, 10 min full load", "°C"),
    ("B11", "CPU clock speed held under load", "GHz"),
    ("B12", "Graphics score (glmark2)", "score"),
    ("B13", "Wi-Fi download / upload", "Mbit/s"), ("B14", "Ethernet link speed", "Mbit/s"),
]
SECTIONS = [  # numbered rows, word for word as on the report
    ("1", "Exterior and build", [
        "Model and serial number on the bottom label match this report",
        "No cracks in the lid, base, hinge covers or screw posts",
        "All screws and rubber feet present",
        "Hinges firm; screen holds at any angle without creaking",
        "No signs of liquid damage",
        "Battery not swollen; palm rest and touchpad sit flat",
        "Ports and charging socket undamaged and secure",
        "Charger (if included) is the right wattage; cable undamaged"]),
    ("2", "Start-up and firmware settings", [
        "Starts with no error codes or warning beeps",
        "No BIOS, power-on or hard drive passwords set",
        "Manufacturer firmware and EC updated to the latest release",
        "Clock keeps time with all power removed (CMOS battery good)",
        "No anti-theft tracking active (Computrace / Absolute)",
        "No remote management set up (Intel AMT)",
        "All built-in hardware enabled in the firmware settings"]),
    ("3", "Processor and memory", [
        "Processor, memory and storage match the details above",
        "Full amount of memory detected",
        "Memory test completed with no errors"]),
    ("4", "Battery and charging", [
        "Battery recognised",
        "Charges from the mains charger; charge light works",
        "Runs on battery without shutting down",
        "Charging stays steady when the plug is moved",
        "Charges over USB-C (if fitted)",
        "No charge limit left set; charges to 100%"]),
    ("5", "Screen and graphics", [
        "No dead or stuck pixels",
        "No lines, bright spots or patches",
        "Backlight even; only minor bleed on a black screen",
        "Brightness adjusts from minimum to maximum without flicker",
        "No flicker or blackout when the lid is moved",
        "Touchscreen responds across the whole screen (if fitted)",
        "Graphics acceleration works; graphics stress test passed"]),
    ("6", "Keyboard and pointing", [
        "Every key types correctly; no sticky or repeating keys",
        "Function keys work (volume, mute, brightness and others)",
        "Status lights work (power, charge, Caps Lock, mute)",
        "Keyboard backlight lights evenly at every level (if fitted)",
        "Touchpad: smooth pointer, scrolling and both buttons",
        "TrackPoint and its three buttons; no drift (if fitted)"]),
    ("7", "Sound and camera", [
        "Left and right speakers clear at high volume",
        "Headphone jack plays on both sides",
        "Built-in microphone records clearly",
        "Microphone mute key works",
        "Webcam gives a clear, focused picture",
        "Camera light and privacy shutter work (if fitted)"]),
    ("8", "Wireless and network", [
        "Wi-Fi connects and loads web pages",
        "Bluetooth finds nearby devices",
        "Ethernet port connects at full speed (if fitted)",
        "Mobile broadband card detected (if fitted)"]),
    ("9", "Ports and extras", [
        "Every USB-A port detects a device",
        "USB-C / Thunderbolt: data, charging and video (if fitted)",
        "HDMI output (if fitted)",
        "DisplayPort / Mini DisplayPort output (if fitted)",
        "VGA output (if fitted)",
        "Sound through an external display",
        "SD card reader (if fitted)",
        "Fingerprint reader (if fitted)",
        "Smart card reader (if fitted)",
        "Optical drive reads a disc (if fitted)",
        "Docking connector (if fitted)"]),
    ("10", "Storage", [
        "Drive health check (SMART) passed",
        "Drive self-test passed",
        "Read speed normal for the drive type",
        "Previous data securely erased before setup"]),
    ("11", "Cooling and stability", [
        "10 minutes at full processor load with no errors or crashes",
        "Fan speeds up and down smoothly; no grinding or rattle",
        "Holds its clock speed under load (no heavy throttling)",
        "Stays stable at full load on battery power"]),
    ("12", "Sleep and lid", [
        "Sleeps and wakes; everything works after waking",
        "Closing and opening the lid sleeps and wakes it"]),
    ("13", "Operating system (if one is supplied)", [
        "Operating system installed and starts without a USB stick",
        "Windows activated",
        "Starts at the first-time setup screen; no previous accounts",
        "Not enrolled in company device management (Autopilot / Intune)",
        "Secure Boot and TPM 2.0 turned on",
        "Drivers and updates installed; no device errors",
        "Fingerprint or face sign-in works (if fitted)"]),
    ("14", "Cleaning and servicing", [
        "Cleaned: keyboard, palm rest, lid and screen",
        "Vents and fan cleared of dust",
        "Thermal paste renewed",
        "Old asset tags and sticker residue removed"]),
    ("15", "Libreboot firmware (if applicable: Libreboot laptops only)", [
        "Libreboot installed in place of the factory BIOS (version in notes)",
        "Every test on this report was run with Libreboot installed",
        "Boot menu starts both the internal drive and a USB stick",
        "Charging, fan, brightness, volume and Fn keys all work",
        "Sleep and wake tested twice under Libreboot",
        "Wi-Fi card runs without proprietary firmware (ath9k)",
        "Copy of the original factory firmware included"]),
]
TITLES = {f"{s}.{i + 1}": t for s, _, rows in SECTIONS for i, t in enumerate(rows)}


def rows(section):
    return [f"{section}.{i + 1}" for i in range(len(dict((s, r) for s, _, r in SECTIONS)[section]))]


# Which script does which row. 8.1-8.3 and 12.1 are in both: presale-auto
# does them when it can on its own (a saved Wi-Fi network, a cable already
# in, a wake-up alarm), presale-guided whatever is still open.
ITEMS = {
    "auto": {"3.1", "3.2", "3.3", "4.1", "4.6", "5.7", "8.1", "8.2", "8.3", "8.4",
             "10.1", "10.2", "10.3", "10.4", "11.1", "11.3", "12.1", *rows("15")},
    "guided": {"4.2", "4.3", "4.4", "4.5", *rows("5")[:6], *rows("6"), *rows("7"),
               "8.1", "8.2", "8.3", *rows("9"), "11.2", "11.4", "12.1", "12.2"},
}
# B measurements: the row they're taken with, in each script
B_HOME = {
    "auto": {"B1": "4.1", "B2": "4.1", "B3": "4.1", "B5": "10.1", "B6": "10.1", "B7": "10.3",
             "B9": "B9", "B10": "11.1", "B11": "11.3", "B12": "5.7", "B13": "8.1", "B14": "8.3"},
    "guided": {"B4": "4.3", "B13": "8.1", "B14": "8.3"},
}
BY_HAND = {"C": "C. Cosmetic condition", "1": "1. Exterior and build",
           "13": "13. Operating system", "14": "14. Cleaning and servicing"}

# ------------------------------------------------------------ state

S = {"marks": {}, "details": {}, "measures": {}, "internal": []}


def load():
    global S
    try:
        with open(STATE) as f:
            S = json.load(f)
    except (OSError, ValueError):
        pass


def save():
    os.makedirs(STATE_DIR, exist_ok=True)
    tmp = STATE + ".new"
    with open(tmp, "w") as f:
        json.dump(S, f, indent=1)
    os.replace(tmp, STATE)


# ------------------------------------------------------------ output

TTY = sys.stdout.isatty()


class ConsoleGlyphs:
    """The Linux console's font (Terminus) has no ✓ or ✗: √ and × instead."""

    MAP = str.maketrans({"✓": "√", "✗": "×"})

    def __init__(self, f):
        self.f = f

    def write(self, text):
        return self.f.write(text.translate(self.MAP))

    def __getattr__(self, name):
        return getattr(self.f, name)


if os.environ.get("TERM") == "linux":
    sys.stdout = ConsoleGlyphs(sys.stdout)


def c(code, s):
    return f"\033[{code}m{s}\033[0m" if TTY else s


def head(text):
    print("\n" + c("1;34", f"== {text} =="))


def say(text=""):
    print(text, flush=True)


def info(text):
    print(c("2", "   " + text), flush=True)


def internal(text):
    print(c("35", "   INTERNAL: " + text), flush=True)
    if text not in S["internal"]:
        S["internal"].append(text)
        save()


SYMBOL = {"pass": c("1;32", "✓"), "fail": c("1;31", "✗"), "na": c("33", "N/A"),
          "hand": c("2", "by hand")}


def pad(s, width):
    """s padded to width visible characters (colour codes don't count)."""
    return s + " " * max(0, width - len(re.sub(r"\033\[[\d;]*m", "", s)))


def mark(item, result, note=""):
    """Record a row: result is pass, fail, na or hand."""
    S["marks"][item] = {"r": result, "note": note}
    save()
    print(f"   {item:<5} {pad(SYMBOL[result], 8)} {TITLES[item]}" + (f"  — {note}" if note else ""),
          flush=True)


def detail(key, value):
    S["details"][key] = value
    save()
    label = dict(DETAILS)[key]
    print(f"   {key:<4} {label:<24} {value}", flush=True)


def measure(key, value):
    S["measures"][key] = value
    save()
    label, unit = {k: (lbl, u) for k, lbl, u in MEASUREMENTS}[key]
    print(f"   {key:<4} {label:<36} {value} {unit}".rstrip(), flush=True)


# ------------------------------------------------------------ input (presale-guided only)

def ask(question, default=None):
    """y/n question: True, False; Enter takes the default (None = must answer)."""
    assert MODE == "guided", "presale-auto never asks"
    hint = {True: "[Y/n]", False: "[y/N]", None: "[y/n]"}[default]
    while True:
        try:
            a = input(c("1;33", f"   ? {question} {hint} ")).strip().lower()
        except EOFError:
            return default
        if not a and default is not None:
            return default
        if a in ("y", "yes"):
            return True
        if a in ("n", "no"):
            return False


def ask_mark(item, question, fail_note):
    """Ask y/n; y = ✓, n = ✗ with a note (typed, or fail_note)."""
    if ask(question):
        mark(item, "pass")
        return True
    note = input(c("1;33", f"   note for {item} [{fail_note}]: ")).strip() or fail_note
    mark(item, "fail", note)
    return False


def ask_number(question, default):
    while True:
        a = input(c("1;33", f"   ? {question} [{default}] ")).strip()
        if not a:
            return default
        if a.isdigit():
            return int(a)


def wait_enter(msg):
    try:
        input(c("1;33", f"   > {msg} (Enter) "))
    except EOFError:
        pass


def enter_pressed(timeout):
    """True if Enter was pressed within timeout seconds (stdin line)."""
    try:
        r, _, _ = select.select([sys.stdin], [], [], timeout)
    except (ValueError, OSError):  # no stdin
        time.sleep(timeout)
        return False
    if r:
        return sys.stdin.readline() != ""
    return False


def wait_for(cond, seconds, msg=None):
    """Poll cond() every 0.5 s for up to seconds; Enter gives up early. The
    msg tells the person what to do: presale-auto waits without one."""
    if msg:
        say(c("1;33", f"   > {msg} (waiting up to {seconds} s; Enter to give up)"))
    end = time.time() + seconds
    while time.time() < end:
        if cond():
            return True
        if enter_pressed(0.5):
            return bool(cond())
    return bool(cond())


# ------------------------------------------------------------ system

def have(tool):
    return shutil.which(tool) is not None


def as_root(cmd):
    return cmd if os.geteuid() == 0 else ["sudo", "-n"] + cmd


def run(cmd, root=False, timeout=60, check_tool=True):
    """(returncode, stdout+stderr) of cmd (a list); 127 if the tool is missing."""
    if check_tool and not have(cmd[0]):
        return 127, f"{cmd[0]}: not installed"
    if root:
        cmd = as_root(cmd)
    try:
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           text=True, errors="replace", timeout=timeout)
        return p.returncode, p.stdout
    except subprocess.TimeoutExpired as e:
        o = e.stdout or ""
        return 124, o if isinstance(o, str) else o.decode(errors="replace")


def out(cmd, root=False, timeout=60):
    return run(cmd, root, timeout)[1].strip()


def interactive(cmd, root=False):
    """Run cmd on this terminal (nmtui, fprintd-enroll, ...); its return code."""
    try:
        return subprocess.call(as_root(cmd) if root else cmd)
    except FileNotFoundError:
        return 127


def background(cmd):
    """Start a program without waiting for it."""
    try:
        return subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except FileNotFoundError:
        return None


def run_live(cmd, root=False, prefix="   | ", stop=None):
    """Run cmd showing its output as it comes; (returncode, all output).
    A line matching stop (a regex) ends it there."""
    try:
        p = subprocess.Popen(as_root(cmd) if root else cmd, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True, errors="replace")
    except FileNotFoundError:
        return 127, f"{cmd[0]}: not installed"
    lines = []
    for line in p.stdout:
        lines.append(line)
        print(c("2", prefix + line.rstrip()), flush=True)
        if stop and re.search(stop, line):
            p.kill()
            break
    return p.wait(), "".join(lines)


def read(path, default=None):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return default


def write_root(path, value):
    return run(["sh", "-c", f"echo {value} > {path}"], root=True)[0] == 0


def glob_names(d):
    return sorted(os.listdir(d)) if os.path.isdir(d) else []


def dmi(key):
    v = out(["dmidecode", "-s", key], root=True)
    return "" if v.startswith(("sudo", "dmidecode:")) or "Not Specified" in v else v


def vendor():
    return (read("/sys/class/dmi/id/sys_vendor", "") or "").strip()


def is_libreboot():
    return "coreboot" in (read("/sys/class/dmi/id/bios_vendor", "") or "").lower()


def lspci_blocks():
    """lspci -k as a list of (header line, {key: value}) blocks."""
    blocks = []
    for line in out(["lspci", "-k"]).splitlines():
        if line and not line[0].isspace():
            blocks.append((line, {}))
        elif blocks and ":" in line:
            k, v = line.strip().split(":", 1)
            blocks[-1][1][k.strip()] = v.strip()
    return blocks


# ------------------------------------------------------------ power

PS = "/sys/class/power_supply"


def batteries():
    return sorted(n for n in os.listdir(PS) if read(f"{PS}/{n}/type") == "Battery"
                  and read(f"{PS}/{n}/scope", "") != "Device") if os.path.isdir(PS) else []


def ac_online():
    """True/False, or None if there is no mains or USB supply to ask."""
    seen = False
    for n in glob_names(PS):
        if read(f"{PS}/{n}/type", "") in ("Mains", "USB", "USB_C", "USB_PD"):
            seen = True
            if read(f"{PS}/{n}/online") == "1":
                return True
    return False if seen else None


def bat_health(b):
    """(health %, cycles or None, status) of battery b."""
    p = f"{PS}/{b}"
    full = read(f"{p}/energy_full") or read(f"{p}/charge_full")
    design = read(f"{p}/energy_full_design") or read(f"{p}/charge_full_design")
    health = round(100 * int(full) / int(design)) if full and design and int(design) else None
    cycles = read(f"{p}/cycle_count")
    cycles = int(cycles) if cycles and cycles.isdigit() and int(cycles) > 0 else None
    return health, cycles, read(f"{p}/status", "?")


def bat_runtime_hours():
    """Hours left on battery at the present draw, summed over batteries."""
    now = draw = 0.0
    for b in batteries():
        p = f"{PS}/{b}"
        if read(f"{p}/energy_now") and read(f"{p}/power_now"):
            now += int(read(f"{p}/energy_now"))
            draw += int(read(f"{p}/power_now"))
        elif read(f"{p}/charge_now") and read(f"{p}/current_now"):
            now += int(read(f"{p}/charge_now"))
            draw += int(read(f"{p}/current_now"))
    return now / draw if draw > 0 else None


# ------------------------------------------------------------ screen

def backlight():
    d = "/sys/class/backlight"
    names = glob_names(d)
    # prefer the firmware/platform interface over a raw one, like brightnessctl
    for kind in ("firmware", "platform", "raw"):
        for n in names:
            if read(f"{d}/{n}/type") == kind:
                return f"{d}/{n}"
    return f"{d}/{names[0]}" if names else None


def brightness_pct():
    b = backlight()
    if not b:
        return None
    cur, mx = read(f"{b}/actual_brightness") or read(f"{b}/brightness"), read(f"{b}/max_brightness")
    return round(100 * int(cur) / int(mx)) if cur and mx and int(mx) else None


def set_brightness(pct):
    run(["brightnessctl", "-q", "set", f"{pct}%"])


def connectors():
    """{drm connector name (eDP-1, HDMI-A-1, ...): (status, sysfs path)}."""
    found = {}
    d = "/sys/class/drm"
    for n in glob_names(d):
        m = re.match(r"card\d+-(.+)", n)
        if m and os.path.exists(f"{d}/{n}/status"):
            found[m.group(1)] = (read(f"{d}/{n}/status"), f"{d}/{n}")
    return found


def connected():
    return {n for n, (s, _) in connectors().items() if s == "connected"}


def internal_panel():
    for name, (_, path) in connectors().items():
        if name.startswith(("eDP", "LVDS", "DSI")):
            return name, path
    return None, None


def edid_info(path):
    """(diagonal inches, [text strings]) from a connector's EDID."""
    try:
        with open(f"{path}/edid", "rb") as f:
            e = f.read()
    except OSError:
        return None, []
    if len(e) < 128:
        return None, []
    inches = round(math.hypot(e[21], e[22]) / 2.54, 1) if e[21] and e[22] else None
    texts = []
    for off in (54, 72, 90, 108):
        blk = e[off:off + 18]
        if blk[0:3] == b"\0\0\0" and blk[3] in (0xFC, 0xFE):
            t = blk[5:18].split(b"\n")[0].decode("ascii", "replace").strip()
            if t:
                texts.append(t)
    return inches, texts


def mpv(args, connector=None):
    """mpv straight on the display (DRM: there's no desktop on this image), on
    one connector: the built-in panel unless named; its return code."""
    name, path = (connector, connectors().get(connector, (None, None))[1]) if connector \
        else internal_panel()
    where = []
    m = re.match(r"(card\d+)-", os.path.basename(path or ""))
    if m:  # the GPU the screen hangs off: with two GPUs it isn't always card0
        where = [f"--drm-device=/dev/dri/{m.group(1)}", f"--drm-connector={name}"]
    try:
        return subprocess.call(["mpv", "--really-quiet", "--vo=gpu,drm", "--gpu-context=drm"]
                               + where + args)
    except FileNotFoundError:
        return 127


def show_images(images, keys_note, connector=None):
    """Show images full screen; Space or Enter = next, q = quit."""
    conf = os.path.join(STATE_DIR, "mpv-input.conf")
    with open(conf, "w") as f:
        f.write("SPACE playlist-next force\nENTER playlist-next force\nKP_ENTER playlist-next force\n"
                "q quit\nESC quit\n")
    say(c("1;33", f"   > {keys_note}"))
    return mpv(["--fs", "--no-osc", "--osd-level=0", "--image-display-duration=inf",
                f"--input-conf={conf}", "--loop-playlist=no"] + images, connector)


RGB = {"red": (255, 0, 0), "green": (0, 255, 0), "blue": (0, 0, 255),
       "white": (255, 255, 255), "grey": (128, 128, 128), "black": (0, 0, 0),
       "yellow": (255, 255, 0), "cyan": (0, 255, 255), "magenta": (255, 0, 255)}


def colour_images(names):
    paths = []
    for i, n in enumerate(names):
        p = os.path.join(STATE_DIR, f"{i + 1}{n}.ppm")
        with open(p, "wb") as f:
            f.write(b"P6 16 16 255\n" + bytes(RGB[n]) * 256)
        paths.append(p)
    return paths


def bars_image():
    """Colour bars with a white frame: for the external monitor tests."""
    w, h = 320, 180
    cols = ["white", "yellow", "cyan", "green", "magenta", "red", "blue", "black"]
    px = bytearray()
    for y in range(h):
        for x in range(w):
            edge = x < 2 or y < 2 or x >= w - 2 or y >= h - 2
            px += bytes(RGB["white"] if edge else RGB[cols[x * len(cols) // w]])
    p = os.path.join(STATE_DIR, "bars.ppm")
    with open(p, "wb") as f:
        f.write(f"P6 {w} {h} 255\n".encode() + px)
    return p


# ------------------------------------------------------------ input devices

EV_KEY, EV_REL, EV_SW = 1, 2, 5
KEYNAMES = {
    1: "Esc", 12: "-", 13: "=", 14: "Backspace", 15: "Tab", 26: "[", 27: "]", 28: "Enter",
    29: "LeftCtrl", 39: ";", 40: "'", 41: "`", 42: "LeftShift", 43: "\\ (#)", 51: ",",
    52: ".", 53: "/", 54: "RightShift", 55: "KP*", 56: "LeftAlt", 57: "Space",
    58: "CapsLock", 69: "NumLock", 70: "ScrollLock", 86: "\\ (left of Z)", 87: "F11", 88: "F12",
    96: "KPEnter", 97: "RightCtrl", 98: "KP/", 99: "PrtSc", 100: "AltGr", 102: "Home",
    103: "Up", 104: "PgUp", 105: "Left", 106: "Right", 107: "End", 108: "Down",
    109: "PgDn", 110: "Insert", 111: "Delete", 113: "Mute", 114: "VolumeDown",
    115: "VolumeUp", 116: "Power", 119: "Pause", 125: "Super", 126: "RightSuper",
    127: "Menu", 140: "Calc", 142: "Sleep", 143: "WakeUp", 148: "Prog1", 149: "Prog2",
    152: "ScreenLock", 155: "Mail", 156: "Bookmarks", 163: "NextSong", 164: "PlayPause",
    165: "PreviousSong", 166: "StopCD", 171: "Config", 172: "HomePage", 190: "F20 (mic mute)",
    202: "Prog3", 203: "Prog4", 205: "Suspend", 210: "Print", 212: "Camera", 217: "Search",
    224: "BrightnessDown", 225: "BrightnessUp", 227: "SwitchVideoMode (display)",
    228: "KbdLightToggle", 229: "KbdLightDown", 230: "KbdLightUp", 236: "Battery",
    237: "Bluetooth", 238: "WLAN", 240: "Unknown", 247: "RFKill", 248: "MicMute",
    272: "LeftButton", 273: "RightButton", 274: "MiddleButton", 364: "Favorites",
    372: "Zoom", 374: "Keyboard", 444: "NotificationCenter", 445: "PickupPhone",
    446: "HangupPhone", 464: "Fn", 634: "SelectiveScreenshot",
}
for _i, _k in enumerate("1234567890"):
    KEYNAMES[2 + _i] = _k
for _row, _start in (("QWERTYUIOP", 16), ("ASDFGHJKL", 30), ("ZXCVBNM", 44)):
    for _i, _k in enumerate(_row):
        KEYNAMES[_start + _i] = _k
for _i in range(10):
    KEYNAMES[59 + _i] = f"F{_i + 1}"
for _i in range(12):
    KEYNAMES[183 + _i] = f"F{_i + 13}" if 183 + _i != 190 else KEYNAMES[190]

# the main block every laptop keyboard has; KEY_102ND only on ISO (UK) ones
MAIN_KEYS = ([1] + list(range(2, 59)) + list(range(59, 69)) + [87, 88, 97, 99, 100]
             + list(range(102, 112)) + [125])
MAIN_KEYS = [k for k in MAIN_KEYS if k != 55]
MIC_MUTE_KEYS = {248, 190}  # KEY_MICMUTE; F20 on some models
BRIGHTNESS_KEYS = {224: -10, 225: +10}


def input_devices():
    """[{name, event, ev, keys(set of codes), props}] from /proc/bus/input/devices."""
    devs, cur = [], {}
    for line in (read("/proc/bus/input/devices", "") or "").splitlines() + [""]:
        if not line.strip():
            if cur.get("event"):
                devs.append(cur)
            cur = {}
            continue
        tag, _, val = line.partition(": ")
        if tag == "N":
            cur["name"] = val.partition("=")[2].strip('"')
        elif tag == "H":
            ev = [h for h in val.partition("=")[2].split() if h.startswith("event")]
            cur["event"] = ev[0] if ev else None
        elif tag == "B":
            k, _, bits = val.partition("=")
            cur[k.lower()] = bits.split()
    for d in devs:
        d["evbits"] = int(d.get("ev", ["0"])[-1], 16)
        keys = set()
        for i, w in enumerate(reversed(d.get("key", []))):
            v = int(w, 16)
            for b in range(64):
                if v >> b & 1:
                    keys.add(i * 64 + b)
        d["keys"] = keys
        props = out(["udevadm", "info", "-q", "property", "-n", f"/dev/input/{d['event']}"])
        d["props"] = dict(l.split("=", 1) for l in props.splitlines() if "=" in l)
    return devs


def is_pointer(d):
    return d["evbits"] & (1 << EV_REL | 1 << 3) != 0


def keyboards():
    skip = ("Power Button", "Sleep Button", "Lid Switch", "PC Speaker")
    return [d for d in input_devices() if d["evbits"] & (1 << EV_KEY) and not is_pointer(d)
            and not d["name"].startswith(skip)]


class EvReader:
    """Reads input events from devices (through `sudo cat` if not root) into a queue."""

    FMT = "llHHi"
    SIZE = struct.calcsize(FMT)

    def __init__(self, devs):
        self.q = queue.Queue()
        self.procs = []
        for d in devs:
            p = subprocess.Popen(as_root(["cat", f"/dev/input/{d['event']}"]),
                                 stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            self.procs.append(p)
            threading.Thread(target=self._pump, args=(p, d["name"]), daemon=True).start()

    def _pump(self, p, name):
        while True:
            data = p.stdout.read(self.SIZE)
            if len(data) < self.SIZE:
                return
            sec, usec, typ, code, value = struct.unpack(self.FMT, data)
            self.q.put((name, typ, code, value, sec + usec / 1e6))

    def get(self, timeout):
        try:
            return self.q.get(timeout=timeout)
        except queue.Empty:
            return None

    def close(self):
        for p in self.procs:
            p.terminate()


class quiet_terminal:
    """Typed keys go nowhere while a key test reads the hardware directly."""

    def __enter__(self):
        self.fd = sys.stdin.fileno()
        self.old = termios.tcgetattr(self.fd) if sys.stdin.isatty() else None
        if self.old:
            tty.setcbreak(self.fd)
            new = termios.tcgetattr(self.fd)
            new[3] &= ~termios.ECHO
            termios.tcsetattr(self.fd, termios.TCSADRAIN, new)
        return self

    def __exit__(self, *a):
        if self.old:
            termios.tcflush(self.fd, termios.TCIFLUSH)
            termios.tcsetattr(self.fd, termios.TCSADRAIN, self.old)


def wait_key(codes, seconds, msg):
    """Wait for a press of one of codes on a keyboard: the code, or None
    (timed out, or Enter: the key does nothing)."""
    rd = EvReader(keyboards())
    say(c("1;33", f"   > {msg} (Enter if nothing happens)"))
    end = time.time() + seconds
    try:
        while time.time() < end:
            if enter_pressed(0):
                return None
            ev = rd.get(0.1)
            if ev and ev[1] == EV_KEY and ev[3] == 1 and ev[2] in codes:
                return ev[2]
    finally:
        rd.close()
    return None


# ------------------------------------------------------------ A: details

def cpu_model():
    for line in (read("/proc/cpuinfo", "") or "").splitlines():
        if line.startswith("model name"):
            m = line.split(":", 1)[1]
            return re.sub(r"\s+", " ", re.sub(r"\((R|TM|tm)\)|\bCPU\b", "", m)).strip()
    return ""


def intel_generation(model):
    m = re.search(r"i[3579]-(\d{4,5})", model)
    if not m:
        return None
    n = m.group(1)
    return int(n[:2]) if len(n) == 5 or n.startswith("1") else int(n[0])


def memory_modules():
    """[(GB, type, speed)] of the fitted modules, from dmidecode -t 17."""
    mods, cur = [], {}
    for line in out(["dmidecode", "-t", "17"], root=True).splitlines() + ["Memory Device"]:
        line = line.strip()
        if line == "Memory Device":
            m = re.match(r"(\d+)\s*(GB|MB)", cur.get("Size", ""))
            if m:
                gb = int(m.group(1)) / (1024 if m.group(2) == "MB" else 1)
                speed = re.match(r"\d+", cur.get("Configured Memory Speed", "")
                                 if cur.get("Configured Memory Speed", "Unknown")[0].isdigit()
                                 else cur.get("Speed", "") or "")
                mods.append((gb, cur.get("Type", ""), speed.group(0) if speed else ""))
            cur = {}
        elif ":" in line:
            k, v = line.split(":", 1)
            cur[k.strip()] = v.strip()
    return mods


def fmt_gb(gb):
    return f"{gb:g} GB"


def internal_drives():
    """[{name, model, size, kind}] internal drives: never a USB one (the sticks)."""
    try:
        data = json.loads(out(["lsblk", "-J", "-b", "-d", "-o", "NAME,MODEL,SIZE,ROTA,TRAN,TYPE"]))
    except ValueError:
        return []
    drives = []
    for d in data.get("blockdevices", []):
        name, tran = d.get("name", ""), d.get("tran") or ""
        if d.get("type") != "disk" or tran == "usb" or name.startswith(("loop", "zram", "sr", "mmcblk")):
            continue
        rota = d.get("rota") in (True, "1", 1)
        kind = "NVMe SSD" if name.startswith("nvme") else "hard drive" if rota else "SATA SSD"
        size = int(d.get("size") or 0) / 1e9
        size = f"{size / 1000:.2g} TB" if size >= 1000 else f"{round(size)} GB"
        drives.append({"name": name, "model": (d.get("model") or "").strip(), "size": size,
                       "kind": kind, "dev": f"/dev/{name}"})
    return drives


def gpu_renderer():
    """The OpenGL renderer the GPU gives on this console (eglinfo's GBM platform)."""
    o = out(["eglinfo", "-B"], timeout=30)
    # GBM is the real GPU as the console has it; the Device platform further
    # down also lists software renderers (llvmpipe)
    gbm = re.search(r"^GBM platform:(.*?)(?=^\S[^\n]* platform:|\Z)", o, re.M | re.S)
    for text in ([gbm.group(1)] if gbm else []) + [o]:
        m = re.search(r"renderer(?: string)?:\s*(.+)", text)
        if m:
            return m.group(1).strip()
    return ""


def wifi_card():
    for head_line, kv in lspci_blocks():
        if "Network controller" in head_line:
            name = re.sub(r"\s*\(rev \w+\)$", "", head_line.split(": ", 1)[-1])
            return name, kv.get("Kernel driver in use", "no driver")
    return None, None


def sec_A():
    head("A. Laptop details (Laptop Test Report, page 1)")
    man, ver, prod = dmi("system-manufacturer"), dmi("system-version"), dmi("system-product-name")
    if not man:
        info("dmidecode gave nothing: not root, and no passwordless sudo?")
    if "lenovo" in man.lower():
        detail("A1", f"Lenovo {ver}" if ver else prod)
        detail("A2", prod)
    else:
        brand = "HP" if "hewlett" in man.lower() else man.split()[0] if man else ""
        detail("A1", prod if prod.lower().startswith(brand.lower()) else f"{brand} {prod}".strip())
        detail("A2", "N/A" if "dell" in man.lower() else dmi("system-sku-number") or prod)
    detail("A3", dmi("system-serial-number"))
    model = cpu_model()
    detail("A4", model)
    mods = memory_modules()
    if mods:
        total = sum(m[0] for m in mods)
        sizes = [m[0] for m in mods]
        fitted = (f"{len(sizes)} × {fmt_gb(sizes[0])}" if len(set(sizes)) == 1
                  else " + ".join(fmt_gb(s) for s in sizes))
        kind = "-".join(x for x in mods[0][1:] if x and x != "Unknown")
        detail("A5", f"{fmt_gb(total)} {kind}, {fitted}".replace(" ,", ","))
    drives = internal_drives()
    detail("A6", ", ".join(f"{d['size']} {d['kind']}" for d in drives) or "none found")
    name, path = internal_panel()
    if path:
        res = (read(f"{path}/modes", "") or "").splitlines()
        inches, texts = edid_info(path)
        size = f'{inches}" ' if inches else ""
        detail("A7", f"{size}{res[0] if res else '?'}"
               + (f"  (panel {' / '.join(texts)}: look up IPS/TN)" if texts else "  (panel type: sticker/PSREF)"))
    else:
        detail("A7", "no built-in panel found")
    detail("A8", re.sub(r"^Mesa |\(R\)", "", gpu_renderer()).strip())
    wifi, driver = wifi_card()
    bt = " + Bluetooth" if os.path.exists("/sys/class/bluetooth/hci0") else ""
    detail("A9", f"{wifi} ({driver}){bt}" if wifi else f"no Wi-Fi card found{bt}")
    info("A10 keyboard layout, A11 operating system, A13 charger: by hand")
    if is_libreboot():
        detail("A12", f"Libreboot {dmi('bios-version')}")
    else:
        ec = re.search(r"Firmware Revision:\s*(\S+)", out(["dmidecode", "-t", "0"], root=True))
        detail("A12", dmi("bios-version") + (f" / EC {ec.group(1)}" if ec else ""))
    detail("A14", date.today().strftime("%-d %b %Y"))
    # Lane A (Windows 11), internal
    gen = intel_generation(model)
    if gen:
        internal(f"Lane A: Intel {gen}th gen: Windows 11 {'OK' if gen >= 8 else 'NOT supported (needs 8th gen+)'}")
    tpm = read("/sys/class/tpm/tpm0/tpm_version_major")
    internal(f"Lane A: TPM {tpm + '.0' if tpm else 'not visible (off in the BIOS?)'}; "
             f"Windows key in firmware: {'yes' if run(['test', '-e', '/sys/firmware/acpi/tables/MSDM'], root=True)[0] == 0 else 'no'}")


# ------------------------------------------------------------ 2: firmware (hints)

FINGERPRINT_VENDORS = ("138a:", "06cb:", "147e:", "08ff:", "27c6:", "10a5:", "1c7a:", "04f3:0c")


def fingerprint_usb():
    for line in out(["lsusb"]).splitlines():
        m = re.search(r"ID (\w{4}:\w{4}) (.*)", line)
        if m and (m.group(1).startswith(FINGERPRINT_VENDORS) or "finger" in line.lower()):
            return m.group(2) or m.group(1)
    return None


def sec_2():
    head("2. Start-up and firmware settings: by hand in the BIOS; hints from Linux")
    info(f"2.3 firmware: {S['details'].get('A12') or dmi('bios-version')} (latest? check the vendor's site)")
    rtc = out(["hwclock", "--get"], root=True)
    m = re.match(r"(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)(\.\d+)?([+-]\d\d:\d\d)?", rtc)
    synced = out(["timedatectl", "show", "-p", "NTPSynchronized", "--value"]) == "yes"
    if m:
        diff = datetime.fromisoformat(m.group(1) + (m.group(3) or "+00:00")).timestamp() - time.time()
        year = int(m.group(1)[:4])
        if year < 2020:
            info(f"2.4 the hardware clock reads {m.group(1)}: it was reset, the CMOS cell is likely flat")
        elif synced and abs(diff) > 120:
            hours = round(diff / 3600)
            why = " (Windows keeps local time: fine)" if hours and abs(diff - hours * 3600) < 120 else ""
            info(f"2.4 the hardware clock is {diff / 60:+.0f} min off network time{why}")
        else:
            info(f"2.4 hardware clock {m.group(1)} UTC{', matches network time' if synced else ''};"
                 " still do the power-off test")
    amt = any("Active Management Technology" in h for h, _ in lspci_blocks())
    info("2.6 an Intel AMT device is visible: vPro, check Ctrl+P (MEBx)" if amt
         else "2.6 no Intel AMT device visible: not vPro, or AMT is off (N/A or ✓)")
    seen = {
        "Wi-Fi": wifi_card()[0] is not None,
        "Bluetooth": os.path.exists("/sys/class/bluetooth/hci0"),
        "camera": bool(glob_names("/sys/class/video4linux")),
        "microphone": "input" in out(["pactl", "list", "short", "sources"]),
        "card reader": bool(glob_names("/sys/class/mmc_host")) or "card reader" in out(["lsusb"]).lower()
        or "card reader" in out(["lspci"]).lower(),
        "fingerprint": fingerprint_usb() is not None,
        "Thunderbolt": bool(glob_names("/sys/bus/thunderbolt/devices")),
    }
    info("2.7 Linux sees: " + ", ".join(k for k, v in seen.items() if v))
    missing = [k for k, v in seen.items() if not v]
    if missing:
        info("     not seen: " + ", ".join(missing) + " (not fitted, or switched off in the BIOS)")


# ------------------------------------------------------------ 3: CPU and memory

TOOLS = ["dmidecode", "lspci", "lsusb", "smartctl", "nvme", "hdparm", "sensors", "stress-ng",
         "evtest", "mpv", "v4l2-ctl", "bluetoothctl", "fprintd-enroll", "pcsc_scan", "boltctl",
         "fwupdmgr", "speaker-test", "pw-record", "pw-play", "pactl", "wpctl", "speedtest-cli",
         "mmcli", "nmcli", "nmtui", "ethtool", "brightnessctl", "udevadm", "rtcwake", "eglinfo",
         "glmark2-drm", "systemd-inhibit"]


def sec_3():
    head("3. Processor and memory")
    if want("3.1"):
        for k in ("A4", "A5", "A6", "A7"):
            if k not in S["details"]:
                sec_A()
                break
        say(f"   CPU {S['details'].get('A4')}, RAM {S['details'].get('A5')}, "
            f"storage {S['details'].get('A6')}, screen {S['details'].get('A7')}")
        missing = [t for t in TOOLS if not have(t)]
        if missing:
            mark("3.1", "fail", "test image incomplete")
            info(f"missing tools: {' '.join(missing)}: the stick's image is too old; rebuild it")
        else:
            # section A is read from the hardware itself, so it matches by
            # definition; comparing it with the listing is the seller's job
            mark("3.1", "pass")
            info("compare section A with the listing before it goes up")
    if want("3.2"):
        mods = memory_modules()
        fitted = sum(m[0] for m in mods)
        total = int(re.search(r"MemTotal:\s+(\d+)", read("/proc/meminfo", "MemTotal: 0")).group(1)) / 1024 ** 2
        if fitted:
            ok = total >= fitted * 0.85
            mark("3.2", "pass" if ok else "fail",
                 f"{total:.1f} GiB usable of {fmt_gb(fitted)} fitted" if ok
                 else f"only {total:.1f} GiB of {fmt_gb(fitted)} detected")
        else:
            info(f"3.2 {total:.1f} GiB usable; dmidecode lists no modules: compare with Memtest86+")
    if want("3.3"):
        mark("3.3", "hand", "Memtest86+ from the boot menu; passes / errors go in B8")


# ------------------------------------------------------------ 4: battery

def battery_auto():
    head("4. Battery and charging: the battery itself (charging is presale-guided)")
    bats = batteries()
    if not bats:
        mark("4.1", "fail", "no battery found")
        return
    mark("4.1", "pass", ", ".join(bats))
    if "dell" in vendor().lower():
        internal("Dell: BIOS Primary Battery Charge Configuration must be Standard or Adaptive")
    for i, b in enumerate(bats[:2]):
        health, cycles, status = bat_health(b)
        if i == 0:
            measure("B1", health if health is not None else "N/A")
            measure("B2", cycles if cycles is not None else "not reported")
            if health is not None and health < 80:
                info("60-79%: sell with the % in the listing" if health >= 60
                     else "below 60%: replace the battery or price it as needing one")
        else:
            measure("B3", health if health is not None else "N/A")
    if len(bats) < 2:
        measure("B3", "N/A")
    if ac_online() is False:
        info("running on battery: leave the charger in for presale-auto")
    if want("4.6"):
        # a charge limit left by the last owner (ThinkPads keep it in the EC):
        # always set back to 100%, it's what the buyer expects
        limits = {b: read(f"{PS}/{b}/charge_control_end_threshold") for b in bats}
        low = {b: v for b, v in limits.items() if v and v.isdigit() and int(v) < 100}
        if low:
            info("charge limit set: " + ", ".join(f"{b} {v}%" for b, v in low.items()) + "; setting 100%")
            for b in low:
                write_root(f"{PS}/{b}/charge_control_end_threshold", 100)
            still = [b for b in low if read(f"{PS}/{b}/charge_control_end_threshold") != "100"]
            mark("4.6", "fail" if still else "pass", f"limit still on {', '.join(still)}" if still else "reset to 100%")
        else:
            mark("4.6", "pass", "no limit" if not any(limits.values()) else "100%")


def battery_guided():
    """4.2, 4.4, 4.3 + B4: leaves the charger unplugged for 11.4."""
    head("4. Battery and charging")
    bats = batteries()
    if not bats:
        for i in ("4.2", "4.3", "4.4"):
            if want(i):
                mark(i, "fail", "no battery found")
        return
    if want("4.2"):
        if ac_online() is None:
            info("no AC adapter interface in /sys: judge charging by the charge light")
        if not ac_online():
            wait_for(ac_online, 90, "Plug in the laptop's own charger")
        if ac_online():
            charging = wait_for(lambda: bat_health(bats[0])[2] in ("Charging", "Full", "Not charging"), 10)
            info(f"on AC, battery {bat_health(bats[0])[2].lower()}")
            if charging:
                ask_mark("4.2", "Is the charge light on?", "charge light doesn't work")
            else:
                mark("4.2", "fail", "doesn't charge from the charger")
        else:
            mark("4.2", "fail", "charger not detected")
    if want("4.4"):
        if ac_online() or wait_for(ac_online, 60, "Plug in the charger"):
            wait_enter("Wiggle the charger plug gently in each direction for 15 s, starting now")
            drops, was, end = 0, True, time.time() + 15
            while time.time() < end:
                now = bool(ac_online())
                drops += was and not now
                was = now
                time.sleep(0.1)
            mark("4.4", "pass" if not drops else "fail",
                 "" if not drops else f"charging dropped out {drops}× when the plug moved")
        else:
            mark("4.4", "fail", "charger not detected")
    if want("4.3"):
        if wait_for(lambda: ac_online() is False, 60, "Unplug the charger"):
            set_brightness(50)
            secs = 20 if QUICK else 60
            say(f"   half brightness; leave it idle for {secs} s ...")
            time.sleep(secs)
            status = bat_health(bats[0])[2]
            mark("4.3", "pass" if status == "Discharging" else "fail",
                 "" if status == "Discharging" else f"battery says {status} off AC")
            hours = bat_runtime_hours()
            measure("B4", f"{round(hours * 2) / 2:g}" if hours else "N/A")
            set_brightness(100)
        else:
            mark("4.3", "fail", "never saw the charger unplugged")


def usb_c_charging():
    """4.5, then the charger goes back in."""
    if want("4.5"):
        head("4. Battery and charging: USB-C")
        ports = glob_names("/sys/class/typec")
        if not ports:
            mark("4.5", "na", "no USB-C ports")
        else:
            tb = out(["fwupdmgr", "get-devices", "--json"], timeout=60)
            try:
                for d in json.loads(tb).get("Devices", []):
                    if "thunderbolt" in d.get("Name", "").lower():
                        info(f"{d['Name']}: firmware {d.get('Version', '?')} (T480 & co: update if old)")
            except ValueError:
                pass
            if ask("Does this model charge over USB-C?", True):
                wait_for(lambda: ac_online() is False, 60, "Unplug the barrel charger")
                ok = wait_for(ac_online, 90, "Plug in the 65 W USB-C charger")
                mark("4.5", "pass" if ok else "fail", "" if ok else "doesn't charge over USB-C")
            else:
                mark("4.5", "na")
    if batteries() and ac_online() is False:
        wait_for(ac_online, 60, "Plug the charger back in")


# ------------------------------------------------------------ 5: screen

def graphics_auto():
    head("5. Screen and graphics: acceleration (looking at the screen is presale-guided)")
    if not want("5.7"):
        return
    renderer = gpu_renderer()
    info(f"renderer: {renderer or 'none'}")
    if not renderer or re.search(r"llvmpipe|softpipe|swrast", renderer, re.I):
        mark("5.7", "fail", "no graphics acceleration (software rendering)")
        return
    if QUICK:
        info("5.7 / B12: glmark2 skipped (--quick)")
        return
    say("   glmark2 on the screen: a few minutes")
    # alpha=0: Intel graphics before Skylake (X220, X230, T430, ...) can't show
    # a picture with an alpha channel, glmark2's default. It then prints an
    # error per frame, shows nothing and still ends with a score
    no_picture = r"Failed to (create FB|get gbm front buffer)"
    rc, o = run_live(["glmark2-drm", "--visual-config", "alpha=0"], stop=no_picture)
    if re.search(no_picture, o):
        mark("5.7", "hand", "glmark2 can't draw on this screen: not tested")
        return
    score = re.search(r"glmark2 Score:\s*(\d+)", o)
    if score:
        measure("B12", score.group(1))
    if rc == 0 and score:
        mark("5.7", "pass")
    else:
        mark("5.7", "fail", "glmark2 didn't finish" + (f" (exit {rc})" if rc else ""))


def brightness_test():
    """5.4: the brightness keys, from evdev. With no desktop to act on them,
    a key the firmware doesn't handle itself is stepped here, as a desktop
    would; either way the key has to arrive and the backlight has to follow."""
    if brightness_pct() is None:
        info("no backlight interface in /sys: judge it by eye")
        ask_mark("5.4", "Do the brightness keys go from minimum to maximum without flicker?", "brightness keys")
        return
    say(c("1;33", "   > Press brightness down to the minimum, then up to the maximum. Enter when done."))
    lo = hi = brightness_pct()
    keys = 0
    rd = EvReader(keyboards())
    end = time.time() + 120
    while time.time() < end and not enter_pressed(0):
        ev = rd.get(0.1)
        if ev and ev[1] == EV_KEY and ev[3] in (1, 2) and ev[2] in BRIGHTNESS_KEYS:
            keys += 1
            before = brightness_pct()
            time.sleep(0.15)
            if brightness_pct() == before:
                step = BRIGHTNESS_KEYS[ev[2]]
                set_brightness(min(100, max(1, before + step)))
        p = brightness_pct()
        lo, hi = min(lo, p), max(hi, p)
        print(f"\r   brightness {p:3}%   (seen {lo}%-{hi}%) ", end="", flush=True)
    rd.close()
    print()
    if not keys and not (lo <= 10 and hi >= 95):
        mark("5.4", "fail", "brightness keys send nothing")
    elif lo <= 10 and hi >= 95:
        ask_mark("5.4", "Did every step change it, with no flicker at low brightness?",
                 "flickers at low brightness")
    else:
        mark("5.4", "fail", f"brightness only went {lo}%-{hi}%")
    set_brightness(100)


def screen_guided():
    head("5. Screen and graphics")
    set_brightness(100)
    if want("5.1", "5.2"):
        say("   Six full-screen colours: red, green, blue, white, grey, black. Look closely at each.")
        imgs = colour_images(["red", "green", "blue", "white", "grey", "black"])
        show_images(imgs, "Space or Enter: next colour; q: stop")
        ask_mark("5.1", "No dead (black) or stuck (coloured) pixels on any colour?", "stuck/dead pixels: how many, where")
        ask_mark("5.2", "No lines, bright spots, pressure marks or patches?", "line/bright spot: what, where")
    if want("5.3"):
        show_images(colour_images(["black"]), "Black at full brightness: dim the room, look at the edges; q when done")
        ask_mark("5.3", "Backlight even, with only mild bleed or clouding at the edges?", "backlight bleed")
    if want("5.4"):
        brightness_test()
    if want("5.5"):
        show_images(colour_images(["white"]), "White: move the lid between 45° and 135° and twist it gently; q when done")
        ask_mark("5.5", "No flicker, lines or blackouts while the lid moved?", "flickers when the lid moves (screen cable)")
    if want("5.6"):
        touch = [d for d in input_devices() if d["props"].get("ID_INPUT_TOUCHSCREEN") == "1"]
        if not touch:
            mark("5.6", "na", "no touchscreen")
        else:
            touched = touch_test(touch)
            ask_mark("5.6", f"Touched {touched} places. Did it respond everywhere you touched?",
                     "touchscreen doesn't respond everywhere")


def touch_test(devs):
    """Count touches until Enter (there's no pointer on the console to follow)."""
    say(c("1;33", "   > Touch every corner, every edge and the middle of the screen. Enter when done."))
    rd = EvReader(devs)
    n = 0
    with quiet_terminal():
        while True:
            if select.select([sys.stdin], [], [], 0)[0] and sys.stdin.read(1) == "\n":
                break
            ev = rd.get(0.1)
            if ev and ev[1] == EV_KEY and ev[2] == 330 and ev[3] == 1:  # BTN_TOUCH down
                n += 1
                print(f"\r   touches: {n} ", end="", flush=True)
    rd.close()
    print()
    return n


# ------------------------------------------------------------ 6: keyboard

def key_test():
    devs = keyboards()
    if not devs:
        say("   no keyboard devices found")
        return None
    info("reading: " + ", ".join(d["name"] for d in devs))
    uk = ask("UK (ISO) keyboard, with a key left of Z and a tall Enter?", True)
    expected = set(MAIN_KEYS) | ({86} if uk else set())
    say(c("1;33", "   > Press every key once: all letters, numbers, punctuation, F1-F12, arrows,\n"
          "     Home/End, PgUp/PgDn, Insert/Delete, PrtSc, then every Fn key (volume, mute,\n"
          "     mic mute, brightness, ...). Characters aren't typed anywhere.\n"
          "     Press Esc 3 times quickly to finish."))
    pressed, last_up, repeats, chatter, extra, escs = {}, {}, {}, set(), [], []
    inhibit = background(["systemd-inhibit", "--what=handle-power-key:handle-suspend-key:"
                          "handle-hibernate-key", "--why=presale-guided key test", "sleep", "infinity"])
    rd = EvReader(devs)
    width = shutil.get_terminal_size().columns - 1
    with quiet_terminal():
        while True:
            ev = rd.get(0.5)
            if not ev:
                continue
            dev, typ, code, val, t = ev
            if typ != EV_KEY:
                continue
            if val == 2:
                repeats[code] = repeats.get(code, 0) + 1
                continue
            if val == 0:
                last_up[code] = t
                continue
            if code in last_up and t - last_up[code] < 0.03:
                chatter.add(code)
            pressed[code] = pressed.get(code, 0) + 1
            if code not in expected and code not in extra:
                extra.append(code)
            if code == 1:
                escs = [x for x in escs if t - x < 1.5] + [t]
                if len(escs) >= 3:
                    break
            left = sorted(expected - pressed.keys())
            line = (f"   {len(expected) - len(left)}/{len(expected)}  {KEYNAMES.get(code, code)}"
                    f" ({dev})  to press: " + " ".join(KEYNAMES.get(k, str(k)) for k in left))
            print("\r\033[K" + line[:width], end="", flush=True)
    rd.close()
    if inhibit:
        inhibit.terminate()
    print()
    S["keys_seen"] = sorted(pressed)
    save()
    return {"missing": sorted(expected - pressed.keys()), "chatter": sorted(chatter),
            "held": sorted(k for k, n in repeats.items() if n > 30), "extra": extra}


def names(codes):
    return ", ".join(KEYNAMES.get(k, f"key {k}") for k in codes)


def set_led(name, value):
    write_root(f"/sys/class/leds/{name}/brightness", value)


def sec_6():
    head("6. Keyboard and pointing")
    if want("6.1", "6.2"):
        r = key_test()
        if r is None:
            mark("6.1", "fail", "no keyboard found")
        else:
            if r["held"]:
                info(f"held down long (stuck?): {names(r['held'])}")
            if r["chatter"]:
                mark("6.1", "fail", f"repeats by itself: {names(r['chatter'])}")
            elif r["missing"]:
                say(f"   not pressed: {names(r['missing'])}")
                if ask("Are those all keys this laptop doesn't have?", False):
                    mark("6.1", "pass")
                else:
                    note = input(c("1;33", "   which are dead? ")).strip() or names(r["missing"])
                    mark("6.1", "fail", f"dead: {note}")
            else:
                ask_mark("6.1", "Did every key press cleanly, none stiff or sticky?", "stiff/sticky key")
            say(f"   other keys seen: {names(r['extra']) or 'none'}")
            ask_mark("6.2", "Did every Fn key show up above, or do its job (some brightness keys are EC-only)?",
                     "dead Fn key")
    if want("6.3"):
        # status lights: blink each one the kernel can drive
        skip = re.compile(r"numlock|scrolllock|kana|compose|kbd_backlight|thinklight|mmc|phy|rfkill|hci|wlan|::lan")
        leds, caps = [], False
        for n in glob_names("/sys/class/leds"):
            if skip.search(n):
                continue
            if n.endswith("::capslock"):
                if caps:
                    continue
                caps = True
            leds.append(n)
        for n in leds:
            old, mx = read(f"/sys/class/leds/{n}/brightness", "0"), read(f"/sys/class/leds/{n}/max_brightness", "1")
            say(f"   blinking {n} ...")
            for _ in range(3):
                set_led(n, mx)
                time.sleep(0.4)
                set_led(n, 0)
                time.sleep(0.4)
            set_led(n, old)
        ask_mark("6.3", "Did each of those lights blink, and are power and charge lights working?",
                 "status light doesn't work: which")
    if want("6.4"):
        kbd = [n for n in glob_names("/sys/class/leds") if re.search(r"kbd_backlight|thinklight", n)]
        if not kbd:
            mark("6.4", "na", "no keyboard backlight")
        else:
            for n in kbd:
                old, mx = read(f"/sys/class/leds/{n}/brightness", "0"), int(read(f"/sys/class/leds/{n}/max_brightness", "1"))
                for lvl in list(range(mx + 1)) + [0]:
                    say(f"   {n}: level {lvl}/{mx}")
                    set_led(n, lvl)
                    time.sleep(1.5)
                set_led(n, old)
            ask_mark("6.4", "Did all keys light evenly at every level?", "keyboard backlight uneven")
    if want("6.5", "6.6"):
        pointing()


BTN = {272: "left", 273: "right", 274: "middle"}


def watch_pointer(devs, msg, seconds=None):
    """Read devs until Enter (or seconds): (buttons seen, motion events, two-finger seen)."""
    rd = EvReader(devs)
    buttons, motion, two = set(), 0, False
    if msg:
        say(c("1;33", f"   > {msg}"))
    end = time.time() + (seconds or 600)
    with quiet_terminal():
        while time.time() < end:
            if seconds is None and select.select([sys.stdin], [], [], 0)[0]:
                if sys.stdin.read(1) == "\n":
                    break
            ev = rd.get(0.1)
            if not ev:
                continue
            _, typ, code, val, _ = ev
            if typ == EV_KEY and val == 1 and code in BTN:
                buttons.add(BTN[code])
                print(f"\r\033[K   buttons seen: {', '.join(sorted(buttons))}   moves: {motion}", end="", flush=True)
            elif typ == EV_KEY and code == 333 and val == 1:  # BTN_TOOL_DOUBLETAP
                two = True
            elif typ in (EV_REL, 3):
                motion += 1
                if seconds is None and motion % 25 == 0:
                    print(f"\r\033[K   buttons seen: {', '.join(sorted(buttons)) or 'none'}   moves: {motion}",
                          end="", flush=True)
    rd.close()
    print()
    return buttons, motion, two


def pointing():
    devs = input_devices()
    pads = [d for d in devs if d["props"].get("ID_INPUT_TOUCHPAD") == "1"]
    sticks = [d for d in devs if d["props"].get("ID_INPUT_POINTINGSTICK") == "1"]
    if want("6.5"):
        if not pads:
            mark("6.5", "fail", "no touchpad detected")
        else:
            b, _, two = watch_pointer(pads + sticks, "Touchpad: move over the whole surface, scroll with two "
                                      "fingers, click the left and right buttons. Enter when done.")
            need = {"left", "right"} if any(273 in d["keys"] for d in pads) else {"left"}
            if not need <= b:
                mark("6.5", "fail", f"{' and '.join(sorted(need - b))} button not detected")
            else:
                if not two:
                    info("no two-finger contact seen")
                ask_mark("6.5", "Did it feel smooth everywhere (the moves count kept rising), "
                         "with no dead areas?", "touchpad jumps / dead area")
    if want("6.6"):
        if not sticks:
            mark("6.6", "na", "no TrackPoint")
            return
        say("   TrackPoint drift: don't touch it for 10 s ...")
        _, drift, _ = watch_pointer(sticks, None, seconds=10)
        b, _, _ = watch_pointer(sticks + pads, "TrackPoint: move it, press its three buttons, hold middle + push "
                                "to scroll. Enter when done.")
        if drift > 5:
            mark("6.6", "fail", f"drifts on its own ({drift} moves untouched): replace the cap")
        elif len(b) < 3:
            mark("6.6", "fail", f"{', '.join(sorted(set(BTN.values()) - b))} button not detected")
        else:
            ask_mark("6.6", "Smooth movement, and middle-button scrolling works?", "TrackPoint jumpy")


# ------------------------------------------------------------ 7: sound and camera

def sinks():
    try:
        return json.loads(out(["pactl", "-f", "json", "list", "sinks"]) or "[]")
    except ValueError:
        return []


def headphones():
    """'available' / 'not available' / None (no jack detection)."""
    for s in sinks():
        for p in s.get("ports", []):
            if "headphone" in (p.get("name", "") + p.get("description", "")).lower():
                a = p.get("availability", "")
                return a if a in ("available", "not available") else None
    return None


def speaker_test():
    run(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "0"])
    run(["speaker-test", "-c", "2", "-t", "wav", "-l", "1"], timeout=30)


def record(seconds, path, msg):
    run(["wpctl", "set-volume", "@DEFAULT_AUDIO_SOURCE@", "1.0"])
    say(c("1;33", f"   > {msg}"))
    p = subprocess.Popen(["pw-record", "--rate", "48000", "--channels", "1", "--format", "s16", path],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for s in range(seconds, 0, -1):
        print(f"\r   recording ... {s} ", end="", flush=True)
        time.sleep(1)
    print()
    p.send_signal(2)
    p.wait(5)


def level_dbfs(path):
    """RMS level of a 16-bit WAV in dBFS (-inf for digital silence)."""
    try:
        with wave.open(path) as w:
            a = array.array("h", w.readframes(w.getnframes()))
    except (OSError, wave.Error, EOFError):
        return None
    a = a[len(a) // 10:]  # skip the start-up click
    if not a:
        return None
    rms = math.sqrt(sum(x * x for x in a) / len(a))
    return 20 * math.log10(rms / 32768) if rms else float("-inf")


def mic_mute_test(mic):
    """7.4: the key has to arrive; muting is done here, as a desktop would
    (the console has nothing listening for it), and the LED follows the mute."""
    seen = set(S.get("keys_seen") or [])
    if not seen & MIC_MUTE_KEYS and not ask("Has it a microphone mute key?", True):
        mark("7.4", "na")
        return
    key = wait_key(MIC_MUTE_KEYS, 60, "Press the mic mute key")
    if key is None:
        mark("7.4", "fail", "mic mute key sends nothing")
        return
    run(["wpctl", "set-mute", "@DEFAULT_AUDIO_SOURCE@", "1"])
    try:
        record(5, mic, "Talk again for 5 seconds")
        lvl = level_dbfs(mic)
        muted = lvl is not None and lvl < -65
        led = ask("Did the mic mute light come on (Enter if it has none)?", True)
    finally:
        run(["wpctl", "set-mute", "@DEFAULT_AUDIO_SOURCE@", "0"])
    mark("7.4", "pass" if muted and led else "fail",
         "" if muted and led else "muting doesn't silence the mic" if not muted else "mic mute light")


def sec_7():
    head("7. Sound and camera")
    mic = os.path.join(STATE_DIR, "mic.wav")
    if want("7.1"):
        run(["wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", "0.8"])
        say("   80% volume: it says \"Front Left\" from the left, then \"Front Right\" from the right.")
        speaker_test()
        ask_mark("7.1", "Both sides clear, with no crackle, buzz or rattle?", "speaker crackles / one side dead")
    if want("7.2"):
        jack = headphones()
        if jack is None:
            wait_enter("Plug in the earbuds")
        else:
            wait_for(lambda: headphones() == "available", 60, "Plug in the earbuds")
        say("   playing in the earbuds; wiggle the plug while it plays")
        speaker_test()
        ok = ask_mark("7.2", "Both sides in the earbuds, with no crackle?", "headphone jack: one side / crackle")
        if jack is not None:
            wait_for(lambda: headphones() == "not available", 60, "Unplug the earbuds")
            if ok and headphones() == "available":
                info("the jack still reads as plugged in")
    if want("7.3"):
        run(["wpctl", "set-mute", "@DEFAULT_AUDIO_SOURCE@", "0"])
        record(5, mic, "Talk normally for 5 seconds, from where you sit")
        lvl = level_dbfs(mic)
        if lvl is None or lvl < -50:
            mark("7.3", "fail", "the microphone hears nothing" if lvl is None or lvl == float("-inf")
                 else f"very quiet ({lvl:.0f} dBFS)")
        else:
            info(f"level {lvl:.0f} dBFS; playing it back")
            run(["pw-play", mic], timeout=15)
            ask_mark("7.3", "Was your voice clear?", "microphone muffled / noisy")
    if want("7.4"):
        mic_mute_test(mic)
    if want("7.5", "7.6"):
        cams = []
        for v in glob_names("/sys/class/video4linux"):
            if read(f"/sys/class/video4linux/{v}/index") == "0":
                cams.append((v, read(f"/sys/class/video4linux/{v}/name", "")))
        if not cams:
            mark("7.5", "fail", "no camera found (switched off in the BIOS?)")
            return
        info("cameras: " + ", ".join(f"/dev/{v} {n}" for v, n in cams))
        dev = next((f"/dev/{v}" for v, n in cams if "ir" not in n.lower().split()), f"/dev/{cams[0][0]}")
        frame = os.path.join(STATE_DIR, "frame.raw")
        rc, _ = run(["v4l2-ctl", "-d", dev, "--stream-mmap", "--stream-count=3", f"--stream-to={frame}"], timeout=20)
        if rc != 0 or not os.path.exists(frame) or not os.path.getsize(frame):
            mark("7.5", "fail", f"{dev} gives no picture")
            return
        say(c("1;33", "   > The camera picture opens: check focus and colour, the camera light, and the "
              "shutter (if fitted). q closes it."))
        mpv(["--profile=low-latency", "--untimed", f"av://v4l2:{dev}"])
        ask_mark("7.5", "A clear, focused picture with normal colours?", "webcam blurry / no picture")
        if ask("Has it a camera light or a privacy shutter?", True):
            ask_mark("7.6", "Did the light come on, and does the shutter cover the lens fully?",
                     "camera light / shutter")
        else:
            mark("7.6", "na")


# ------------------------------------------------------------ 8: network

def nm_devices():
    devs = []
    for line in out(["nmcli", "-t", "-f", "DEVICE,TYPE,STATE", "device"]).splitlines():
        p = line.split(":")
        if len(p) >= 3:
            devs.append({"dev": p[0], "type": p[1], "state": p[2]})
    return devs


def online():
    return out(["nmcli", "networking", "connectivity", "check"]) == "full"


def wifi_connected():
    return any(d["type"] == "wifi" and d["state"] == "connected" for d in nm_devices())


def rfkill_hard(kind):
    for line in out(["rfkill", "-n", "-o", "TYPE,HARD"]).splitlines():
        t, _, hard = line.partition(" ")
        if t == kind and hard.strip() == "blocked":
            return True
    return False


def pending(item):
    """For a row both scripts can do: run it unless it already has a result
    (asked for by name, it runs again)."""
    if WANT is not None:
        return want(item)
    return S["marks"].get(item, {}).get("r") not in ("pass", "na")


def wifi_test():
    """8.1 + B13. Ethernet is disconnected in NetworkManager meanwhile, so the
    cable can stay in. presale-auto only uses a saved network (wifi/ when the
    image was built) and leaves 8.1 open if none connects."""
    devs = nm_devices()
    if not any(d["type"] == "wifi" for d in devs):
        mark("8.1", "fail", "Wi-Fi switch off (hard blocked)" if rfkill_hard("wlan")
             else "no Wi-Fi card found (off in the BIOS?)")
        return
    wired = [d["dev"] for d in devs if d["type"] == "ethernet" and d["state"] == "connected"]
    for e in wired:
        run(["nmcli", "device", "disconnect", e])
    try:
        run(["nmcli", "radio", "wifi", "on"])
        saved = "802-11-wireless" in out(["nmcli", "-t", "-f", "TYPE", "connection", "show"])
        if not wait_for(wifi_connected, (45 if saved else 0) if MODE == "auto" else 10):
            if MODE == "auto":
                info("8.1 Wi-Fi: " + ("no saved network in range" if saved else
                                      "no saved network (wifi/ when the image is built)")
                     + "; presale-guided connects one")
                return
            say("   not connected: pick a network in nmtui, then Quit")
            interactive(["nmtui", "connect"])
        ok = wait_for(online, 30)
        sig = [l for l in out(["nmcli", "-t", "-f", "IN-USE,SIGNAL,SSID", "device", "wifi"]).splitlines()
               if l.startswith("*")]
        strength = sig[0].split(":")[1] + "% signal" if sig else ""
        if not ok:
            mark("8.1", "fail", "connects but no internet" if sig else "won't connect")
            return
        info(f"connected, {strength}; speed test ...")
        rc, o = run(["speedtest-cli", "--simple"], timeout=120)
        d = re.search(r"Download:\s*([\d.]+)", o)
        u = re.search(r"Upload:\s*([\d.]+)", o)
        if d and u:
            measure("B13", f"{float(d.group(1)):.0f} / {float(u.group(1)):.0f}")
        else:
            info("speedtest-cli failed: " + (o.strip().splitlines() or ["?"])[-1])
        ok = run(["curl", "-sfI", "-m", "10", "https://archlinux.org"])[0] == 0
        mark("8.1", "pass" if ok else "fail", strength if ok else "no web pages over Wi-Fi")
    finally:
        for e in wired:
            run(["nmcli", "device", "connect", e])


def bluetooth_test():
    run(["rfkill", "unblock", "bluetooth"], root=True)
    if not wait_for(lambda: os.path.exists("/sys/class/bluetooth/hci0"), 5):
        if MODE == "auto":
            info("8.2 no Bluetooth adapter found; presale-guided asks if it should have one")
        elif ask("No Bluetooth adapter found. Does this model have Bluetooth?", False):
            mark("8.2", "fail", "Bluetooth adapter not found (off in the BIOS?)")
        else:
            mark("8.2", "na")
        return
    run(["bluetoothctl", "power", "on"])
    if MODE == "guided":
        say("   Open your phone's Bluetooth settings (that makes it visible). Scanning 20 s ...")
    else:
        say("   Bluetooth: scanning 20 s ...")
    run(["bluetoothctl", "--timeout", "20", "scan", "on"], timeout=30)
    found = [l.split(" ", 2)[2] for l in out(["bluetoothctl", "devices"]).splitlines()
             if l.startswith("Device ") and len(l.split(" ", 2)) == 3]
    say("   found: " + (", ".join(found) or "nothing"))
    if MODE == "auto":
        if found:
            mark("8.2", "pass", f"{len(found)} device{'s' if len(found) > 1 else ''} found")
        else:
            info("8.2 nothing nearby to find; presale-guided scans again with your phone")
    elif not found:
        mark("8.2", "fail", "finds no devices")
    else:
        ask_mark("8.2", "Is your phone (or another device you know) in that list?", "doesn't find devices")


def ethernet_test():
    eth = [d["dev"] for d in nm_devices() if d["type"] == "ethernet"]
    if not eth:
        mark("8.3", "na", "no Ethernet port")
        return
    e = eth[0]
    cable = lambda: read(f"/sys/class/net/{e}/carrier") == "1"  # noqa: E731
    if not cable():
        if MODE == "auto":
            info("8.3 no Ethernet cable in; presale-guided asks for one")
            return
        if not wait_for(cable, 60, "Plug the Ethernet cable from the gigabit switch"):
            mark("8.3", "fail", "no link")
            return
    time.sleep(3)
    speed = int(read(f"/sys/class/net/{e}/speed", "0") or 0)
    measure("B14", speed)
    run(["nmcli", "radio", "wifi", "off"])
    try:
        net = wait_for(online, 30)
    finally:
        run(["nmcli", "radio", "wifi", "on"])
    if not net:
        mark("8.3", "fail", "link but no internet over Ethernet")
    elif speed >= 1000:
        mark("8.3", "pass", f"{speed} Mbit/s")
    elif MODE == "auto":
        info(f"8.3 link at {speed} Mbit/s: presale-guided asks whether that's the port's full speed")
    else:
        info(f"link at {speed} Mbit/s")
        ask_mark("8.3", "Is that this port's full speed (cable and switch are gigabit, "
                 "port is 10/100)?", f"links at {speed} Mbit/s only")


def wwan_test():
    o = out(["mmcli", "-L"])
    modems = re.findall(r"/Modem/\d+ (.+)", o)
    usb = [l.split(" ", 6)[-1] for l in out(["lsusb"]).splitlines()
           if re.search(r"Sierra|Fibocom|Quectel|Huawei|Telit|Ericsson|Gobi|WWAN|LTE|Mobile Broadband", l, re.I)]
    if modems:
        mark("8.4", "pass", modems[0])
    elif usb:
        mark("8.4", "pass", f"{usb[0]} (not running in ModemManager)")
    else:
        mark("8.4", "na", "no WWAN card")
        info("SIM slot but no card? Then it is N/A ('not fitted'), not ✗")


def network_auto():
    head("8. Wireless and network")
    if want("8.3"):  # first: then the Wi-Fi test knows Ethernet works
        ethernet_test()
    if want("8.1"):
        wifi_test()
    if want("8.2"):
        bluetooth_test()
    if want("8.4"):
        wwan_test()


def network_guided():
    todo = [i for i in ("8.1", "8.2", "8.3") if pending(i)]
    if not todo:
        return
    head("8. Wireless and network: what presale-auto couldn't do on its own")
    if "8.1" in todo:
        wifi_test()
    if "8.2" in todo:
        bluetooth_test()
    if "8.3" in todo:
        ethernet_test()


# ------------------------------------------------------------ 9: ports

def usb_watch(msg):
    """Show each USB device plugged in until Enter: [(port, speed Mbit/s)]."""
    q2 = queue.Queue()
    p = subprocess.Popen(["udevadm", "monitor", "--udev", "--subsystem-match=usb/usb_device"],
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)

    def pump():
        for line in p.stdout:
            m = re.match(r"UDEV\s+\[[\d.]+\]\s+add\s+(\S+)", line)
            if m:
                q2.put(m.group(1))
    threading.Thread(target=pump, daemon=True).start()
    say(c("1;33", f"   > {msg} (Enter when done)"))
    seen = []
    while not enter_pressed(0.2):
        while not q2.empty():
            path = q2.get()
            port = path.rsplit("/", 1)[-1]
            time.sleep(0.3)
            speed = read(f"/sys{path}/speed", "?")
            prod = read(f"/sys{path}/product", "") or read(f"/sys{path}/idProduct", "")
            usb = "USB 3" if speed.isdigit() and int(speed) >= 5000 else "USB 2" if speed == "480" else f"{speed} Mbit/s"
            seen.append((port, speed))
            ports = len({x for x, _ in seen})
            say(f"   + port {port}: {prod} at {usb}   ({ports} port{'s' if ports > 1 else ''} so far)")
    p.terminate()
    return seen


def outputs(kind):
    """drm connectors of one kind: HDMI, DP or VGA (eDP is the panel)."""
    pre = {"HDMI": ("HDMI",), "DP": ("DP-",), "VGA": ("VGA",)}[kind]
    return {n: v for n, v in connectors().items() if n.startswith(pre)}


def external_picture(connector):
    """Colour bars on the external monitor; True if it showed them well."""
    rc = show_images([bars_image()], "Colour bars on the monitor: q when you've looked", connector)
    if rc not in (0, 4):  # 4: quit by a key
        info(f"mpv couldn't draw on {connector} (exit {rc}): judge the console picture on it instead")
    return ask("Was the picture on the monitor sharp and steady, with every colour bar?")


def card_profiles():
    """[(card name, active profile, {profile: available})] from pactl."""
    try:
        cards = json.loads(out(["pactl", "-f", "json", "list", "cards"]) or "[]")
    except ValueError:
        return []
    found = []
    for card in cards:
        profiles = card.get("profiles") or {}
        if isinstance(profiles, list):
            profiles = {p.get("name"): p for p in profiles}
        found.append((card.get("name"), card.get("active_profile"),
                      {n: p.get("available", True) is not False for n, p in profiles.items()}))
    return found


def hdmi_sound():
    """9.6: switch the sound card to the display's output and play the speaker
    test there; True if it was heard. Everything is switched back after."""
    old_sink = out(["pactl", "get-default-sink"])
    restore = None
    ext = lambda: [s["name"] for s in sinks()  # noqa: E731
                   if re.search(r"hdmi|displayport", s["name"] + s.get("description", ""), re.I)]
    if not ext():
        for card, active, profiles in card_profiles():
            hdmi = [n for n, avail in profiles.items() if "hdmi" in n and avail]
            if hdmi:
                # plain stereo first; output:hdmi-stereo-extra1 is the second port, ...
                hdmi.sort(key=lambda n: ("input:" in n, "surround" in n, n))
                run(["pactl", "set-card-profile", card, hdmi[0]])
                restore = (card, active)
                wait_for(lambda: bool(ext()), 5)
                break
    if not ext():
        info("no sound output for the display: its port has no audio, or the monitor has no speakers")
        heard = False
    else:
        run(["pactl", "set-default-sink", ext()[0]])
        speaker_test()
        heard = ask("Did the monitor's speakers play \"Front Left\" and \"Front Right\"?")
    if restore and restore[1]:
        run(["pactl", "set-card-profile", restore[0], restore[1]])
    if old_sink:
        run(["pactl", "set-default-sink", old_sink])
    return heard


def video_out(item, kind, label):
    """9.3-9.5: an output of one kind."""
    if not outputs(kind):
        mark(item, "na", f"no {label} output")
        return
    if not ask(f"Has it a {label} port?", True):
        mark(item, "na")
        return
    if not wait_for(lambda: any(s == "connected" for s, _ in outputs(kind).values()), 90,
                    f"Plug the monitor into the {label} port"):
        mark(item, "fail", "monitor not detected")
        return
    conn = next(n for n, (s, _) in outputs(kind).items() if s == "connected")
    if external_picture(conn):
        mark(item, "pass")
    else:
        note = input(c("1;33", f"   note for {item} [no picture / flickers]: ")).strip() or "no picture / flickers"
        mark(item, "fail", note)


def sec_9():
    head("9. Ports and extras")
    if want("9.1"):
        total = ask_number("How many USB-A ports has it (the boot stick's included)?", 3)
        seen = usb_watch(f"Plug one USB device (a stick or mouse) into each of the other {total - 1} "
                         "USB-A ports in turn")
        works = len({p for p, _ in seen}) + 1
        mark("9.1", "pass" if works >= total else "fail",
             f"{min(works, total)} of {total}" + (" (the boot stick's port counted)" if total > 1 else ""))
    if want("9.2"):
        typec = glob_names("/sys/class/typec")
        tbt = glob_names("/sys/bus/thunderbolt/devices")
        if not typec and not tbt:
            mark("9.2", "na", "no USB-C ports")
        else:
            if tbt:
                info("Thunderbolt: " + (out(["boltctl", "list"]) or "no devices"))
            seen = usb_watch("Plug a USB-C stick or USB-C hub into each USB-C port in turn")
            faults = [] if seen else ["no USB data"]
            charge = S["marks"].get("4.5", {}).get("r")
            if charge == "fail":
                faults.append("doesn't charge")
            elif charge is None:
                info("charging over USB-C is 4.5: run `presale-guided 4.5`")
            old = connected()
            if wait_for(lambda: connected() - old, 60,
                        "Plug the monitor in with a USB-C to HDMI/DP adapter or cable"):
                if not external_picture(sorted(connected() - old)[0]):
                    faults.append("no video")
            else:
                faults.append("no video (monitor not detected)")
            mark("9.2", "fail" if faults else "pass", ", ".join(faults))
    for item, kind, label in (("9.3", "HDMI", "HDMI"), ("9.4", "DP", "DisplayPort / Mini DisplayPort"),
                              ("9.5", "VGA", "VGA")):
        if want(item):
            video_out(item, kind, label)
    if want("9.6"):
        digital = lambda: any(n.startswith(("HDMI", "DP")) for n in connected())  # noqa: E731
        if not outputs("HDMI") and not outputs("DP"):
            mark("9.6", "na", "no HDMI or DisplayPort output")
        elif digital() or wait_for(digital, 60, "Plug in a monitor with speakers (HDMI or DisplayPort)"):
            if hdmi_sound():
                mark("9.6", "pass")
            else:
                mark("9.6", "fail", "no sound through the display")
        else:
            mark("9.6", "na", "no digital video output")
    if want("9.7"):
        readers = glob_names("/sys/class/mmc_host") or re.findall(r"card ?reader", (out(["lsusb"]) + out(["lspci"])).lower())
        if not readers:
            mark("9.7", "na", "no SD card reader")
        else:
            before = set(glob_names("/sys/block"))
            new = lambda: [b for b in glob_names("/sys/block") if b not in before and not b.startswith(("loop", "dm-"))]  # noqa: E731
            if wait_for(lambda: new() and int(read(f"/sys/block/{new()[0]}/size", "0") or 0) > 0, 60,
                        "Insert an SD card"):
                rc, _ = run(["dd", f"if=/dev/{new()[0]}", "of=/dev/null", "bs=1M", "count=32"], root=True)
                mark("9.7", "pass" if rc == 0 else "fail", "" if rc == 0 else "card seen but unreadable")
            else:
                mark("9.7", "fail", "card not detected")
    if want("9.8"):
        fp = fingerprint_usb()
        if not fp:
            mark("9.8", "na", "no fingerprint reader")
        else:
            info(f"reader: {fp}")
            user = os.environ.get("USER") or "root"
            rc, o = run(["fprintd-list", user])
            if "No devices available" in o or rc == 127:
                mark("9.8", "hand", "no Linux driver for this reader: test it in Windows (13.7)")
            else:
                say("   enrol your right index finger (swipe/press when asked), then verify it")
                ok = interactive(["fprintd-enroll", "-f", "right-index-finger"]) == 0 and \
                    interactive(["fprintd-verify", "-f", "right-index-finger"]) == 0
                run(["fprintd-delete", user])
                mark("9.8", "pass" if ok else "fail", "" if ok else "won't enrol / verify")
    if want("9.9"):
        rc, o = run(["pcsc_scan", "-r"], timeout=10)
        has = re.search(r"^\s*\d+: .+", o, re.M) and "No reader" not in o
        if not has:
            mark("9.9", "na", "no smart card reader")
        else:
            info("reader: " + re.search(r"^\s*\d+: (.+)", o, re.M).group(1))
            say(c("1;33", "   > Insert a chip card (a bank card works) within 30 s"))
            _, o = run(["pcsc_scan"], timeout=30)
            ok = "ATR" in o
            mark("9.9", "pass" if ok else "fail", "" if ok else "card not read")
    if want("9.10"):
        drives = [b for b in glob_names("/sys/block") if b.startswith("sr")]
        if not drives:
            mark("9.10", "na", "no optical drive")
        else:
            sr = f"/dev/{drives[0]}"
            run(["eject", sr])
            if wait_for(lambda: int(read(f"/sys/block/{drives[0]}/size", "0") or 0) > 0, 120,
                        "Put a disc in the tray and close it"):
                say("   reading the whole disc (several minutes) ...")
                rc, o = run(["dd", f"if={sr}", "of=/dev/null", "bs=2048"], root=True, timeout=1800)
                mark("9.10", "pass" if rc == 0 else "fail", "" if rc == 0 else "read errors")
                run(["eject", sr])
            else:
                mark("9.10", "fail", "disc not detected")
    if want("9.11"):
        mark("9.11", "hand", "dock: by hand (N/A if none)")


# ------------------------------------------------------------ 10: storage

SPEED_MIN = {"NVMe SSD": 800, "SATA SSD": 350, "hard drive": 70}
WEAR_ATTRS = (177, 231, 233, 202, 169, 173)  # normalised value = life left


def smart(dev):
    o = out(["smartctl", "-j", "-x", dev], root=True, timeout=60)
    try:
        return json.loads(o)
    except ValueError:
        return {}


def life_used(j, kind):
    nv = j.get("nvme_smart_health_information_log")
    if nv:
        return nv.get("percentage_used")
    for page in j.get("ata_device_statistics", {}).get("pages", []):
        for row in page.get("table", []):
            if "Percentage Used Endurance" in row.get("name", "") and "value" in row:
                return row["value"]
    if kind == "hard drive":
        return None
    for attr in WEAR_ATTRS:
        for a in j.get("ata_smart_attributes", {}).get("table", []):
            if a.get("id") == attr and 0 < a.get("value", 0) <= 100:
                return 100 - a["value"]
    return None


def smart_faults(j):
    faults = []
    if j.get("smart_status", {}).get("passed") is False:
        faults.append("SMART says FAILING")
    nv = j.get("nvme_smart_health_information_log")
    if nv:
        if nv.get("critical_warning"):
            faults.append(f"critical warning {nv['critical_warning']}")
        if nv.get("media_errors"):
            faults.append(f"{nv['media_errors']} media errors")
        if nv.get("available_spare", 100) < nv.get("available_spare_threshold", 0):
            faults.append("spare blocks used up")
    for a in j.get("ata_smart_attributes", {}).get("table", []):
        raw = a.get("raw", {}).get("value", 0)
        if a.get("id") in (5, 187, 197, 198) and raw:
            faults.append(f"{a.get('name', a['id'])} {raw}")
    return faults


def self_test(dev, nvme):
    """Start a short self-test and wait for it: (passed or None, note)."""
    run(["smartctl", "-t", "short", dev], root=True)
    say("   short self-test running (about 2 minutes) ...")
    end = time.time() + 600
    while time.time() < end:
        time.sleep(5)
        j = smart(dev)
        if nvme:
            log = j.get("nvme_self_test_log", {})
            if log.get("current_self_test_operation", {}).get("value", 0):
                print(f"\r   {log.get('current_self_test_completion_percent', 0)}% ", end="", flush=True)
                continue
            table = log.get("table") or [{}]
            res = table[0].get("self_test_result", {})
            print()
            return res.get("value") == 0, res.get("string", "")
        st = j.get("ata_smart_data", {}).get("self_test", {}).get("status", {})
        if "remaining_percent" in st:
            print(f"\r   {100 - st['remaining_percent']}% ", end="", flush=True)
            continue
        table = j.get("ata_smart_self_test_log", {}).get("standard", {}).get("table") or [{}]
        print()
        return table[0].get("status", {}).get("passed"), table[0].get("status", {}).get("string", "")
    print()
    return None, "self-test didn't finish in 10 minutes: `smartctl -l selftest " + dev + "`"


def read_speed(dev):
    best = 0.0
    for _ in range(2):
        m = re.search(r"=\s*([\d.]+) MB/sec", out(["hdparm", "-t", dev], root=True, timeout=60))
        best = max(best, float(m.group(1)) if m else 0)
    return best


def sec_10():
    head("10. Storage")
    drives = internal_drives()
    if not drives:
        for i in ("10.1", "10.2", "10.3"):
            if want(i):
                mark(i, "fail", "no internal drive found")
        return
    res = {"10.1": [], "10.2": [], "10.3": []}  # item: [(result, note)] per drive
    for n, d in enumerate(drives):
        say(f"   /dev/{d['name']}: {d['model']}, {d['size']} {d['kind']}")
        first, who = n == 0, f"{d['name']}: " if len(drives) > 1 else ""
        j = smart(d["dev"])
        if want("10.1"):
            hours = j.get("power_on_time", {}).get("hours")
            used = life_used(j, d["kind"])
            if first:
                measure("B5", hours if hours is not None else "not reported")
                measure("B6", used if used is not None else "N/A")
            faults = smart_faults(j) + ([] if j.get("smart_status") else ["no SMART data"])
            res["10.1"].append(("fail", who + "; ".join(faults)) if faults else
                               ("pass", who + f"{used}% life used" if used and used >= 50 else ""))
        if want("10.3"):
            mbs, least = read_speed(d["dev"]), SPEED_MIN[d["kind"]]
            if first:
                measure("B7", f"{mbs:.0f}")
            res["10.3"].append(("pass", "") if mbs >= least else
                               ("fail", who + f"{mbs:.0f} MB/s, under {least} for a {d['kind']}"))
        if want("10.2"):
            passed, note = self_test(d["dev"], d["kind"] == "NVMe SSD")
            res["10.2"].append(("pass", "") if passed else ("hand" if passed is None else "fail", who + note))
        if want("10.4") and first:
            if d["kind"] == "NVMe SSD":
                o = out(["nvme", "id-ctrl", "-H", d["dev"]], root=True)
                crypto = re.search(r"Crypto Erase Supported", o) is not None
                internal(f"10.4 wipe /dev/{d['name']} (by hand, after every test): "
                         f"nvme format {d['dev']}n1 --ses={2 if crypto else 1}")
            else:
                o = out(["hdparm", "-I", d["dev"]], root=True)
                frozen = re.search(r"\s(not\s+)?frozen", o)
                state = "unknown" if not frozen else "not frozen" if frozen.group(1) else "FROZEN: sleep and wake it first"
                internal(f"10.4 wipe /dev/{d['name']} ({state}), by hand: hdparm --user-master u "
                         f"--security-set-pass p {d['dev']} && hdparm --user-master u "
                         f"--security-erase{'-enhanced' if 'enhanced erase' in o.lower() else ''} p {d['dev']}")
    for item, rs in res.items():
        if rs:
            worst = next((r for r in ("fail", "hand", "pass") if any(x == r for x, _ in rs)))
            mark(item, worst, "; ".join(nt for _, nt in rs if nt))
    if want("10.4"):
        mark("10.4", "hand", "wipe by hand: see the INTERNAL line")


# ------------------------------------------------------------ 11: cooling

def hwmon():
    """{name: path} of /sys/class/hwmon devices."""
    d = "/sys/class/hwmon"
    return {read(f"{d}/{h}/name", h): f"{d}/{h}" for h in glob_names(d)}


def cpu_temp():
    mons = hwmon()
    for chip, labels in (("coretemp", ("Package id 0",)), ("k10temp", ("Tctl", "Tdie")),
                         ("zenpower", ("Tdie",)), ("thinkpad", ("CPU",))):
        p = mons.get(chip)
        if not p:
            continue
        for f in sorted(os.listdir(p)):
            if f.endswith("_label") and read(f"{p}/{f}") in labels:
                v = read(f"{p}/{f[:-6]}_input")
                if v:
                    return int(v) / 1000
        if chip == "coretemp" and read(f"{p}/temp1_input"):
            return int(read(f"{p}/temp1_input")) / 1000
    for z in glob_names("/sys/class/thermal"):
        if read(f"/sys/class/thermal/{z}/type") in ("x86_pkg_temp", "acpitz"):
            return int(read(f"/sys/class/thermal/{z}/temp", "0")) / 1000
    return None


def fan_rpm():
    for p in hwmon().values():
        for f in sorted(os.listdir(p)):
            if re.match(r"fan\d+_input$", f):
                v = read(f"{p}/{f}")
                if v and v.isdigit():
                    return int(v)
    return None


def cpu_ghz():
    fs = [int(read(f"/sys/devices/system/cpu/{c}/cpufreq/scaling_cur_freq", "0") or 0)
          for c in glob_names("/sys/devices/system/cpu") if re.match(r"cpu\d+$", c)]
    fs = [f for f in fs if f]
    return sum(fs) / len(fs) / 1e6 if fs else None


def base_ghz():
    b = read("/sys/devices/system/cpu/cpu0/cpufreq/base_frequency")
    if b:
        return int(b) / 1e6
    m = re.search(r"@\s*([\d.]+)\s*GHz", read("/proc/cpuinfo", ""))
    return float(m.group(1)) if m else None


def throttles():
    n = 0
    for c in glob_names("/sys/devices/system/cpu"):
        v = read(f"/sys/devices/system/cpu/{c}/thermal_throttle/package_throttle_count")
        n += int(v) if v and v.isdigit() else 0
    return n


def sample_line(t, total, temp, fan, ghz, extra=""):
    print(f"\r\033[K   {int(t) // 60}:{int(t) % 60:02d}/{total // 60}:{total % 60:02d}  "
          f"{temp or 0:5.1f} °C  fan {fan if fan is not None else '-':>5} rpm  "
          f"{ghz or 0:4.2f} GHz {extra}", end="", flush=True)


def dell_fans():
    if "dell" in vendor().lower() and "dell_smm" not in hwmon():
        if run(["modprobe", "dell-smm-hwmon"], root=True)[0] != 0:
            run(["modprobe", "dell-smm-hwmon", "ignore_dmi=1"], root=True)
        info("loaded the Dell fan driver" if "dell_smm" in hwmon() else "Dell fan driver didn't load: fan speed unknown")


def stress(total):
    """Full load on every core for total seconds (stress-ng --verify), shown as
    it goes: (exit code, error lines, [(t, °C, rpm, GHz, on AC)])."""
    p = subprocess.Popen(["stress-ng", "--cpu", "0", "--cpu-method", "all", "--verify",
                          "--timeout", f"{total}s", "--metrics-brief"],
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
    log = []
    threading.Thread(target=lambda: log.extend(p.stdout), daemon=True).start()
    samples, start = [], time.time()
    while p.poll() is None:
        t = time.time() - start
        temp, fan, ghz, ac = cpu_temp(), fan_rpm(), cpu_ghz(), ac_online()
        samples.append((t, temp or 0, fan, ghz or 0, ac))
        sample_line(t, total, temp, fan, ghz, "on battery" if ac is False else "")
        time.sleep(2)
    print()
    time.sleep(0.2)
    errors = re.findall(r"^stress-ng: fail:.*$|failed: [1-9]", "".join(log), re.M)
    return p.returncode, errors, samples


def load_auto():
    """B9 idle, then 10 minutes of full load on the charger: 11.1, 11.3, B10, B11."""
    head("11. Cooling and stability")
    dell_fans()
    if want("11.1", "B9"):
        idle = 30 if QUICK else 300
        say(f"   idle for {idle // 60 or idle} {'min' if idle >= 60 else 's'} ...")
        temps, start = [], time.time()
        while time.time() - start < idle:
            temps.append(cpu_temp() or 0)
            sample_line(time.time() - start, idle, temps[-1], fan_rpm(), cpu_ghz())
            time.sleep(2)
        print()
        tail = temps[-15:]
        measure("B9", f"{sum(tail) / len(tail):.0f}")
    if not want("11.1", "11.3"):
        return
    if not have("stress-ng"):
        mark("11.1", "fail", "stress-ng missing from the image")
        return
    total = 60 if QUICK else 600
    say(f"   full load for {total // 60} min (stress-ng --verify)")
    thr0, fan0 = throttles(), fan_rpm()
    rc, errors, samples = stress(total)
    peak = max(s[1] for s in samples) if samples else 0
    measure("B10", f"{peak:.0f}")
    clocks = [s[3] for s in samples if s[0] >= total - 60] or [s[3] for s in samples]
    held = sum(clocks) / len(clocks) if clocks else 0
    measure("B11", f"{held:.2f}")
    fans = [s[2] for s in samples if s[2] is not None]
    if fans:
        S["fan"] = {"idle": fan0 or 0, "peak": max(fans)}
        save()
    if QUICK:
        info(f"--quick: {total} s only, exit {rc}; run `presale-auto 11` for the real marks")
        return
    mark("11.1", "pass" if rc == 0 and not errors else "fail",
         "" if rc == 0 and not errors else f"stress-ng errors (exit {rc})")
    base, thr = base_ghz(), throttles() - thr0
    if base:
        ok = held >= base * 0.9
        mark("11.3", "pass" if ok else "fail",
             f"{held:.2f} GHz held, base {base:.2f}" if ok else
             f"drops to {held:.2f} GHz, base {base:.2f}" + (f", {thr} throttle events" if thr else ""))
    else:
        # no base clock to go by (some AMD): what it held at the end against
        # what it ran at in the first half minute
        start = [s[3] for s in samples if s[0] < 30] or [held]
        first = sum(start) / len(start)
        ok = held >= first * 0.75
        mark("11.3", "pass" if ok else "fail",
             f"{held:.2f} GHz held, {first:.2f} at the start" if ok
             else f"drops from {first:.2f} to {held:.2f} GHz")
    if any(s[4] is False for s in samples):
        info("the charger was out during the load: 11.4 (on battery) is presale-guided's")


def battery_load():
    """11.4 on battery, and 11.2 by ear while the fan spins up and down."""
    if not want("11.4", "11.2"):
        return
    head("11. Cooling and stability: on battery, and the fan")
    dell_fans()
    on_battery = False
    if want("11.4") and not batteries():
        mark("11.4", "fail", "no battery found")
    elif want("11.4"):
        on_battery = ac_online() is False or wait_for(lambda: ac_online() is False, 60, "Unplug the charger")
        if not on_battery:
            mark("11.4", "fail", "never saw the charger unplugged")
    secs = 30 if QUICK else 120
    say(f"   full load for {secs} s{' on battery' if on_battery else ''}: listen to the fan speed up")
    fan0 = fan_rpm()
    rc, errors, samples = stress(secs)
    if on_battery:
        stayed = all(s[4] is False for s in samples)
        ok = rc == 0 and not errors and stayed
        mark("11.4", "pass" if ok else "fail",
             "" if ok else "charger plugged in during the test" if rc == 0 and not errors
             else f"unstable on battery (exit {rc})")
    if want("11.2"):
        say("   load off: listen to it slow down for 20 s ...")
        time.sleep(20)
        fans = [s[2] for s in samples if s[2] is not None]
        if fans:
            info(f"fan {fan0 or 0} → {max(fans)} rpm under load → {fan_rpm()} rpm now")
        elif "thinkpad" not in hwmon() and "dell_smm" not in hwmon():
            info("no fan speed reading on this model: listen")
        if S.get("fan"):
            info(f"in presale-auto's 10 min load: {S['fan']['idle']} → {S['fan']['peak']} rpm")
        ask_mark("11.2", "Did the fan speed up and settle down smoothly, with no grinding or rattle?",
                 "fan noisy / grinding")


# ------------------------------------------------------------ 12: sleep

def sleeps():
    v = read("/sys/power/suspend_stats/success", "0")
    return int(v) if v.isdigit() else 0


def snapshot():
    """What works now, to check again after waking."""
    devs = input_devices()
    return {"wifi": wifi_connected(),
            "sound": bool(out(["pactl", "list", "short", "sinks"])),
            "keyboard": any(d["props"].get("ID_INPUT_KEYBOARD") == "1" for d in devs),
            "touchpad": any(d["props"].get("ID_INPUT_TOUCHPAD") == "1" for d in devs)}


def after_wake(before):
    """What stopped working since before: [problems]."""
    problems = []
    time.sleep(3)
    if before["wifi"] and not wait_for(wifi_connected, 30):
        problems.append("Wi-Fi didn't reconnect")
    now = snapshot()
    for k, gone in (("sound", "no sound device"), ("keyboard", "keyboard gone"), ("touchpad", "touchpad gone")):
        if before[k] and not now[k]:
            problems.append(gone)
    return problems


def sleep_rtc(secs=20):
    """presale-auto: sleep, woken by the RTC alarm: [problems], or None if it
    can't set an alarm (then presale-guided does it with the power button)."""
    before = snapshot()
    rc, o = run(["rtcwake", "-m", "no", "-s", str(secs)], root=True)
    if rc != 0:
        info("can't set a wake-up alarm: " + (o.strip().splitlines() or ["?"])[-1])
        return None
    n, t0 = sleeps(), time.time()
    say(f"   sleeping; the wake-up alarm wakes it in {secs} s (if not, press the power button)")
    run(["systemctl", "suspend"])
    if not wait_for(lambda: sleeps() > n, secs + 120):
        return ["didn't sleep"]
    if time.time() - t0 > secs + 90:
        info("it didn't wake by itself (the RTC alarm): woken by hand")
    say("   awake; checking Wi-Fi, sound, keyboard and touchpad ...")
    problems = after_wake(before)
    if problems:
        info("after waking: " + ", ".join(problems))
    return problems


def sleep_once(how):
    """presale-guided: how = 'key' (systemctl suspend, wake with the power button) or 'lid'."""
    before = snapshot()
    n = sleeps()
    if how == "key":
        wait_enter("It will sleep now; when the sleep light shows, wake it with the power button")
        run(["systemctl", "suspend"])
        slept = wait_for(lambda: sleeps() > n, 120)
    else:
        slept = wait_for(lambda: sleeps() > n, 120,
                         "Close the lid, wait 10 s until the sleep light shows, then open it")
    if not slept:
        return ["didn't sleep"]
    say("   awake; checking Wi-Fi, sound, keyboard, touchpad and playing a sound ...")
    problems = after_wake(before)
    speaker_test()
    if problems:
        info("after waking: " + ", ".join(problems))
    elif not ask("Screen back, keys work, the sound played, the sleep light was right?"):
        problems.append(input(c("1;33", "   what was wrong? ")).strip() or "not right after waking")
    return problems


def sleep_test(once):
    """12.1 (and 15.5: Libreboot sleeps twice) with once(); False if it couldn't run."""
    lb = is_libreboot()
    rounds = 2 if lb else 1
    problems = []
    for i in range(rounds):
        if rounds > 1:
            say(f"   sleep {i + 1} of {rounds} (Libreboot: twice)")
        p = once()
        if p is None:
            return False
        problems += p
    mark("12.1", "fail" if problems else "pass", ", ".join(dict.fromkeys(problems)))
    if lb:
        mark("15.5", "fail" if problems else "pass")
    return True


def sleep_auto():
    head("12. Sleep and lid: sleep (the lid is presale-guided)")
    info("sleep mode: " + (read("/sys/power/mem_sleep") or "?") + " ([brackets] = in use)")
    if want("12.1", "15.5") and not sleep_test(sleep_rtc):
        info("12.1: presale-guided does it with the power button")


def sleep_guided():
    if pending("12.1"):
        head("12. Sleep and lid")
        sleep_test(lambda: sleep_once("key"))
    if want("12.2"):
        head("12. Sleep and lid: the lid")
        problems = sleep_once("lid")
        mark("12.2", "fail" if problems else "pass", ", ".join(problems))


# ------------------------------------------------------------ 15: Libreboot

def sec_15():
    head("15. Libreboot firmware")
    if not is_libreboot():
        for i in range(1, 8):
            if want(f"15.{i}"):
                mark(f"15.{i}", "na")
        info("factory firmware: cross out section 15")
        return
    if want("15.1"):
        mark("15.1", "pass", dmi("bios-version"))
    for i in ("15.2", "15.3", "15.4", "15.7"):
        if want(i):
            mark(i, "hand")
    if want("15.5") and "15.5" not in S["marks"]:
        info("15.5 comes from section 12 (two sleeps): run `presale-auto 12`")
    if want("15.6"):
        card, driver = wifi_card()
        if not card:
            mark("15.6", "fail", "no Wi-Fi card")
        elif driver == "ath9k":
            mark("15.6", "pass", card)
        else:
            mark("15.6", "fail", f"{driver} needs proprietary firmware: fit an ath9k card (AR9462 / AR5B22)")


# ------------------------------------------------------------ the filled-in report (pdf)

# "Laptop Test Report (fillable).pdf", the very file (report/report-fillable.pdf
# in the repo, copied unchanged): put on the image by build.sh. Only its
# field values are set; the copy keeps its pages, fields and tick-box looks.
HERE = os.path.dirname(os.path.realpath(__file__))
REPORT_PDFS = ("/usr/local/share/presale-test/report-fillable.pdf",
               os.path.join(HERE, "..", "report", "report-fillable.pdf"))
REPORT_DIR = "Test Reports"  # folder on the report stick
# A and B items -> the form's field names; A10, A11, A13 and B8 stay by hand
PDF_DETAILS = {"A1": "Make and model", "A2": "Machine type", "A3": "serial", "A4": "Processor",
               "A5": "Memory RAM", "A6": "Storage", "A7": "Screen", "A8": "Graphics",
               "A9": "Wi-Fi - Bluetooth card", "A12": "Firmware version", "A14": "Date tested"}
PDF_MEASURES = {"B1": "Battery health", "B2": "Battery charge cycles",
                "B3": "Second battery health if fitted", "B4": "Battery runtime, light use est-",
                "B5": "Drive power-on hours", "B6": "Drive life used", "B7": "Drive read speed",
                "B9": "CPU temperature at idle", "B10": "CPU peak temp, 10 min full load",
                "B11": "CPU clock speed held under load", "B12": "Graphics score glmark2",
                "B13": "Wi-Fi download - upload", "B14": "Ethernet link speed"}
PDF_BOX = {"pass": "Pass", "fail": "Fault", "na": "N-A"}  # "hand" rows stay blank
PDF_NOTE_LINES = [f"Notes and faults line {i}" for i in range(1, 6)]
PDF_SIZES = (9, 8.5, 8, 7.5, 7, 6.5, 6)  # largest that fits the box
STICK_FS = ("vfat", "exfat", "ntfs", "ext4", "ext3", "ext2", "btrfs", "xfs")


def pdf_detail(key, v):
    """A value as it goes on the buyer's report: no hints meant for the bench."""
    v = str(v)
    if key == "A7":
        v = v.split("  (")[0]  # "(panel ...: look up IPS/TN)"
    if key == "A9":
        v = re.sub(r" \([^()]*\)( \+ Bluetooth)?$", r"\1", v)  # the driver
    v = re.sub(r"\b(Corporation|Corp\.|Inc\.|Co\., Ltd\.)\s*", "", v)
    return re.sub(r"\s+", " ", v).strip()


def pdf_note(item, m):
    if item == "4.1" and m["r"] == "pass":
        return ""  # BAT0, BAT1: means nothing to a buyer
    return m.get("note", "").replace(" (the boot stick's port counted)", "")


def text_fits(text, width, size):
    import pymupdf
    return pymupdf.get_text_length(text, fontname="helv", fontsize=size) <= width


def fit_size(text, width):
    """The largest size in PDF_SIZES that fits, or None."""
    return next((s for s in PDF_SIZES if text_fits(text, width, s)), None)


def wrap(text, width, size):
    lines, cur = [], ""
    for word in text.split():
        trial = f"{cur} {word}".strip()
        if cur and not text_fits(trial, width, size):
            lines.append(cur)
            cur = word
        else:
            cur = trial
    return lines + ([cur] if cur else [])


def set_text(w, text):
    """Fill a text field, shrinking the text to fit; False if it can't."""
    width = w.rect.width - 4
    size = fit_size(text, width)
    if size is None:
        return False
    w.field_value = text
    w.text_font = "Helv"
    w.text_fontsize = size
    w.update()
    return True


def tick(doc, w):
    """Tick a box keeping its own look (✓ for Pass, ✗ for Fault): no new appearance."""
    doc.xref_set_key(w.xref, "V", "/Yes")
    doc.xref_set_key(w.xref, "AS", "/Yes")


def fill_report(path_out):
    """Write the filled-in report to path_out; (fields filled, rows ticked, notes moved)."""
    import pymupdf
    src = next((p for p in REPORT_PDFS if os.path.exists(p)), None)
    if not src:
        sys.exit("presale: the blank report isn't on this image (" + REPORT_PDFS[0] + ")")
    doc = pymupdf.open(src)
    widgets, pages = {}, list(doc)  # pages kept: a widget needs its page alive
    kids = {}  # parent field xref: the widgets on the pages that belong to it
    for page in pages:
        for w in page.widgets():
            widgets.setdefault(w.field_name, []).append(w)
            parent = doc.xref_get_key(w.xref, "Parent")
            if parent[0] == "xref":
                kids.setdefault(int(parent[1].split()[0]), []).append(w.xref)
    # the serial field (one field, a box on every page) must list the boxes on
    # the pages; saving the PDF in Preview once left it listing stale copies
    # (fixed in the file since), so make sure of it here
    for parent, xrefs in kids.items():
        doc.xref_set_key(parent, "Kids", "[" + " ".join(f"{x} 0 R" for x in xrefs) + "]")
    texts = {}
    for key, field in PDF_DETAILS.items():
        if S["details"].get(key):
            texts[field] = pdf_detail(key, S["details"][key])
    for key, field in PDF_MEASURES.items():
        if S["measures"].get(key) is not None:
            texts[field] = str(S["measures"][key])
    ticked, overflow = 0, []
    for item, m in S["marks"].items():
        box = PDF_BOX.get(m["r"])
        if not box:
            continue
        name = item.replace(".", "-")
        for w in widgets.get(f"{name} - {box}", []):
            tick(doc, w)
        ticked += 1
        note = pdf_note(item, m)
        if note:
            cells = widgets.get(f"{name} - Notes", [])
            if cells and fit_size(note, cells[0].rect.width - 4):
                texts[f"{name} - Notes"] = note
            else:
                texts[f"{name} - Notes"] = "see notes, page 4"
                overflow.append(f"{item}: {note}")
    filled = 0
    for field, text in texts.items():
        for w in widgets.get(field, []):  # serial: one field on every page
            if not set_text(w, text):
                cut = text
                while cut and not set_text(w, cut + "…"):
                    cut = cut[:-1]
        filled += 1
    if overflow:
        lines = widgets.get(PDF_NOTE_LINES[0], [])
        width = lines[0].rect.width - 4 if lines else 500
        wrapped = [l for note in overflow for l in wrap(note, width, 9)]
        if len(wrapped) > len(PDF_NOTE_LINES):
            wrapped = wrapped[:len(PDF_NOTE_LINES)]
            wrapped[-1] += " …"
        for field, text in zip(PDF_NOTE_LINES, wrapped):
            for w in widgets.get(field, []):
                set_text(w, text)
    # every box and value now has its look in the file: tell viewers to use
    # those, or some (MuPDF, ...) redraw the ✗ column's crosses as ticks
    form = doc.xref_get_key(doc.pdf_catalog(), "AcroForm")
    if form[0] == "xref":
        doc.xref_set_key(int(form[1].split()[0]), "NeedAppearances", "false")
    doc.save(path_out, garbage=3, deflate=True)
    doc.close()
    return filled, ticked, len(overflow)


def boot_media():
    """(labels, UUIDs) that mark the stick this was booted from. archiso finds
    its stick by archisosearchuuid= these days (archisolabel= before), and
    Ventoy's partitions are always called Ventoy and VTOYEFI."""
    cmdline = read("/proc/cmdline", "") or ""
    labels = {"Ventoy", "VTOYEFI"} | set(re.findall(r"archisolabel=(\S+)", cmdline))
    uuids = set(re.findall(r"archisosearchuuid=(\S+)", cmdline))
    uuids |= set(re.findall(r"archisodevice=UUID=(\S+)", cmdline))
    labels |= set(re.findall(r"archisodevice=LABEL=(\S+)", cmdline))
    return labels, uuids


def report_sticks(data=None):
    """[(disk, partition)] USB sticks the report can go on: never the boot stick."""
    if data is None:
        try:
            data = json.loads(out(["lsblk", "-J", "-o", "NAME,PATH,TRAN,TYPE,LABEL,UUID,FSTYPE,"
                                   "MOUNTPOINTS,SIZE,VENDOR,MODEL"]))
        except ValueError:
            return []
    labels, uuids = boot_media()

    def walk(n):
        yield n
        for ch in n.get("children") or []:
            yield from walk(ch)

    def is_boot(n):
        # only real values count: a disk node has no label or UUID (null),
        # which once matched a missing boot label and hid every stick
        return ((n.get("label") or None) in labels or (n.get("uuid") or None) in uuids
                or n.get("name") == "ventoy"
                or any((mp or "").startswith("/run/archiso") for mp in n.get("mountpoints") or []))
    found = []
    for disk in data.get("blockdevices", []):
        if disk.get("type") != "disk" or disk.get("tran") != "usb":
            continue
        nodes = list(walk(disk))
        if any(is_boot(n) for n in nodes):
            continue  # the stick this was booted from
        parts = [n for n in nodes if n.get("fstype") in STICK_FS]
        if parts:
            found.append((disk, parts[0]))
    return found


def stick_name(disk, part):
    what = " ".join(x for x in ((disk.get("vendor") or "").strip(), (disk.get("model") or "").strip()) if x)
    return f"{part['path']} {part.get('label') or ''} ({what or 'USB stick'}, {disk.get('size')}, " \
           f"{part['fstype']})".replace("  ", " ")


def choose_stick(wait):
    """(partition, its name), or None. Waits for one if wait (a whole run):
    presale-auto up to 10 min with nobody there, presale-guided 90 s."""
    sticks = report_sticks()
    if not sticks:
        info("no second USB stick found (the boot stick is never used)")
        if not wait:
            return None
        wait_for(lambda: bool(report_sticks()), 600 if MODE == "auto" else 90,
                 "Plug in the report stick (FAT32 or exFAT)")
        time.sleep(2)  # let udev finish
        sticks = report_sticks()
    if not sticks:
        return None
    if len(sticks) == 1 or MODE == "auto":
        if len(sticks) > 1:
            info(f"{len(sticks)} sticks in: using the first")
        return sticks[0][1], stick_name(*sticks[0])
    for i, s in enumerate(sticks):
        say(f"   {i + 1}. {stick_name(*s)}")
    n = ask_number("Which one?", 1)
    return (sticks[n - 1][1], stick_name(*sticks[n - 1])) if 1 <= n <= len(sticks) else None


def report_name(base, where, exists):
    """This boot's file name in where (a stick or folder): SERIAL.pdf, or
    SERIAL-2.pdf, ... when one from an earlier boot is there already (that one
    is never replaced). Kept for the boot, so presale-guided replaces what
    presale-auto saved, and a re-run replaces its own."""
    names = S.setdefault("pdf_names", {})
    key = f"{where}/{base}"
    if key not in names:
        name, n = f"{base}.pdf", 2
        while exists(name):
            name, n = f"{base}-{n}.pdf", n + 1
        names[key] = name
        save()
    return names[key]


def save_pdf(target_dir=None, wait=True):
    """Fill in the report and save it. wait=False (a re-run of some sections):
    don't wait for a stick."""
    head("Filled-in Laptop Test Report")
    try:
        import pymupdf  # noqa: F401
    except ImportError:
        sys.exit("presale: python-pymupdf isn't installed (packages.txt)")
    if not S["details"]:
        info("no laptop details yet: reading section A first")
        sec_A()
    base = re.sub(r"[^A-Za-z0-9._-]", "", S["details"].get("A3") or "") \
        or "no-serial-" + datetime.now().strftime("%Y%m%d-%H%M")
    tmp = os.path.join(STATE_DIR, base + ".pdf")
    filled, ticked, moved = fill_report(tmp)
    info(f"{filled} fields and {ticked} rows filled in"
         + (f"; {moved} long note{'s' if moved > 1 else ''} moved to the notes on page 4" if moved else ""))
    if target_dir:
        os.makedirs(target_dir, exist_ok=True)
        where = os.path.realpath(target_dir)
        dest = os.path.join(target_dir, report_name(base, where, lambda n: os.path.exists(os.path.join(where, n))))
        shutil.copyfile(tmp, dest)
        say(f"   saved {dest}")
        return
    chosen = choose_stick(wait)
    if not chosen:
        say(f"   no stick: the report is in {tmp} until reboot (`presale-{MODE} pdf` saves it)")
        return
    part, label = chosen
    mounted = [mp for mp in part.get("mountpoints") or [] if mp]
    mnt, ours = (mounted[0], False) if mounted else (os.path.join(STATE_DIR, "stick"), True)
    if ours:
        os.makedirs(mnt, exist_ok=True)
        fs = ["-t", "ntfs3"] if part["fstype"] == "ntfs" else []
        rc, o = run(["mount"] + fs + [part["path"], mnt], root=True)
        if rc != 0:
            say(f"   couldn't mount {label}: {o.strip()}")
            say(f"   the report is in {tmp} until reboot")
            return
    try:
        folder = os.path.join(mnt, REPORT_DIR)
        name = report_name(base, part.get("uuid") or part["path"],
                           lambda n: run(["test", "-e", os.path.join(folder, n)], root=True)[0] == 0)
        rc, o = run(["install", "-D", "-m", "644", tmp, os.path.join(folder, name)], root=True)
        run(["sync"])
        if rc == 0:
            say(f"   saved {REPORT_DIR}/{name} on {label}")
        else:
            say(f"   couldn't write to {label}: {o.strip()} (the report is in {tmp} until reboot)")
    finally:
        rc = run(["umount", mnt], root=True)[0]
        say("   safe to unplug the stick" if rc == 0 else f"   still mounted: `umount {mnt}` before unplugging")


# ------------------------------------------------------------ order and summary

RUNNERS = {  # (section, function) in the order they run
    "auto": [("A", sec_A), ("2", sec_2), ("3", sec_3), ("4", battery_auto), ("8", network_auto),
             ("10", sec_10), ("5", graphics_auto), ("11", load_auto), ("12", sleep_auto), ("15", sec_15)],
    # the battery tests leave the charger out for 11.4; usb_c_charging puts it back
    "guided": [("4", battery_guided), ("11", battery_load), ("4", usb_c_charging), ("5", screen_guided),
               ("6", sec_6), ("7", sec_7), ("8", network_guided), ("9", sec_9), ("12", sleep_guided)],
}
OTHER = {"auto": "guided", "guided": "auto"}
WANT = None  # None = everything, else the sections and items asked for


def want(*items):
    if WANT is None:
        return True
    return any(i in WANT or i.split(".")[0] in WANT for i in items)


def parse_targets(args):
    """Command-line targets -> the WANT set; exits on one this script doesn't do."""
    wanted, other = set(), f"presale-{OTHER[MODE]}"
    sections = {s for s, _ in RUNNERS[MODE]}
    for a in args:
        a = a.upper() if a[0].isalpha() else a
        if a in B_HOME[MODE]:
            wanted |= {B_HOME[MODE][a], a}
        elif a in B_HOME[OTHER[MODE]]:
            sys.exit(f"presale-{MODE}: {a} is measured by {other}")
        elif a == "B8":
            sys.exit(f"presale-{MODE}: B8 is Memtest86+'s, from the boot menu")
        elif a == "A" or re.fullmatch(r"A\d+", a):
            if MODE != "auto":
                sys.exit(f"presale-{MODE}: section A is read by presale-auto")
            wanted.add("A")
        elif a.split(".")[0] in BY_HAND:
            sys.exit(f"presale-{MODE}: {BY_HAND[a.split('.')[0]]} is checked by hand, nothing to run")
        elif a in TITLES:
            if a not in ITEMS[MODE]:
                sys.exit(f"presale-{MODE}: {a} is done by {other}" if a in ITEMS[OTHER[MODE]]
                         else f"presale-{MODE}: {a} is checked by hand")
            wanted.add(a)
        elif a in sections:
            wanted.add(a)
        elif any(a == s for s, _ in RUNNERS[OTHER[MODE]]):
            sys.exit(f"presale-{MODE}: section {a} is done by {other}")
        else:
            sys.exit(f"presale-{MODE}: no such section or item: {a} (see --list)")
    return wanted


def summary():
    head("Laptop Test Report: copy these onto the report")
    say(c("1", "A. Laptop details"))
    for k, label in DETAILS:
        v = S["details"].get(k)
        say(f"   {k:<4} {label:<24} " + (v if v else c("2", "by hand" if k in ("A10", "A11", "A13") else "not run")))
    say(c("1", "B. Measurements"))
    for k, label, unit in MEASUREMENTS:
        v = S["measures"].get(k)
        say(f"   {k:<4} {label:<36} " + (f"{v} {unit}".rstrip() if v is not None else
                                         c("2", "by hand" if k == "B8" else "not run")))
    say(c("1", "C. Cosmetic condition") + c("2", "  by hand"))
    count = {"pass": 0, "fail": 0, "na": 0, "hand": 0}
    todo = {"auto": 0, "guided": 0}
    for s, title, rows_ in SECTIONS:
        hand = s in BY_HAND or s == "2"  # section 2 is the BIOS: hints only
        say(c("1", f"{s}. {title}") + (c("2", "  by hand") if hand else ""))
        if s in BY_HAND and s != "13":
            count["hand"] += len(rows_)
            continue
        for i, text in enumerate(rows_):
            item = f"{s}.{i + 1}"
            m = S["marks"].get(item)
            if m:
                count[m["r"]] += 1
                sym = SYMBOL[m["r"]]
                note = f"  — {m['note']}" if m["note"] else ""
            else:
                by = "guided" if item in ITEMS["guided"] else "auto" if item in ITEMS["auto"] else None
                if by and not hand:
                    todo[by] += 1
                    sym, note = c("2", "·"), c("2", f"  (presale-{by})")
                else:
                    count["hand"] += 1
                    sym, note = c("2", "by hand"), ""
            say(f"   {item:<5} {pad(sym, 8)} {text}{note}")
    if S["internal"]:
        say(c("1;35", "INTERNAL (not for the report)"))
        for line in S["internal"]:
            say(c("35", "   " + line))
    left = "   ".join(f"{n} for presale-{k}" for k, n in todo.items() if n)
    say(f"\n   {count['pass']} ✓   {count['fail']} ✗   {count['na']} N/A   {count['hand']} by hand"
        + (f"   still to run: {left}" if left else ""))
    say(c("2", f"   `presale-{MODE} pdf` saves the filled-in report on a second USB stick again"))


def list_targets():
    say(f"presale-{MODE}: sections and items (presale-{MODE} {'5 7.3 B4' if MODE == 'guided' else '10 11.3 B7'} "
        "runs just those):")
    say("   summary  print the results so far")
    say("   pdf      fill in the Laptop Test Report and save it on a second USB stick")
    say("   pdf DIR  ... or in DIR")
    if MODE == "auto":
        say("   A        laptop details A1-A14")
    for k, label, _ in MEASUREMENTS:
        if k in B_HOME[MODE]:
            say(f"   {k:<8} {label} (with {'11' if k == 'B9' else B_HOME[MODE][k]})")
    for s, title, rows_ in SECTIONS:
        mine = [r for r in rows(s) if r in ITEMS[MODE]]
        if s == "2" and MODE == "auto":
            say(f"   {s:<8} {title} (hints for the BIOS checks)")
        if not mine:
            continue
        say(f"   {s:<8} {title}")
        for r in mine:
            both = " (if presale-auto couldn't)" if MODE == "guided" and r in ITEMS["auto"] else ""
            say(f"     {r:<6} {TITLES[r]}{both}")


INTRO = {
    "auto": ["Nothing to do but wait: leave the charger plugged in, Ethernet in if there's",
             "a port, and the report stick in. About 30 minutes; it sleeps and wakes once."],
    "guided": ["Have ready: the charger (and a 65 W USB-C one if it charges over USB-C),",
               "earbuds, a USB stick or mouse, a USB-C stick or hub, a monitor with speakers",
               "and its HDMI / DisplayPort / VGA cables (and a USB-C adapter), an Ethernet",
               "cable, an SD card, a chip card, a disc, and your phone (Bluetooth)."],
}


def countdown(secs):
    """presale-auto on its own at boot: a few seconds to get a shell instead."""
    try:
        for s in range(secs, 0, -1):
            print(f"\r{c('1', 'presale-auto')} starts in {s} s  (Ctrl+C for a shell) ", end="", flush=True)
            time.sleep(1)
        print()
    except KeyboardInterrupt:
        print()
        say("not started: `presale-auto` runs it, `presale-guided` the hands-on half")
        sys.exit(0)


def main(mode):
    global MODE, QUICK, WANT
    MODE = mode
    signal.signal(signal.SIGPIPE, signal.SIG_DFL)  # `presale-auto summary | less` and quit
    what = {"auto": "the Laptop Test Guide checks that need nobody",
            "guided": "the Laptop Test Guide checks that need a person (presale-auto does the rest)"}[mode]
    ap = argparse.ArgumentParser(prog=f"presale-{mode}", description=f"{what}; printed for the Laptop Test Report.")
    ap.add_argument("targets", nargs="*", help="sections (5), items (7.3, B4), 'summary', or 'pdf [DIR]'")
    ap.add_argument("--list", action="store_true", help="list the sections and items")
    ap.add_argument("--quick", action="store_true", help="skip the long waits")
    ap.add_argument("--reset", action="store_true", help="forget this boot's results (both scripts')")
    ap.add_argument("--no-pdf", action="store_true", help="don't save the filled-in report at the end")
    if mode == "auto":
        ap.add_argument("--autostart", action="store_true", help=argparse.SUPPRESS)
    a = ap.parse_args()
    if a.list:
        return list_targets()
    if a.reset:
        shutil.rmtree(STATE_DIR, ignore_errors=True)
        say("results forgotten")
        if not a.targets:
            return
    os.makedirs(STATE_DIR, exist_ok=True)
    load()
    if a.targets == ["summary"]:
        return summary()
    if a.targets[:1] == ["pdf"] and len(a.targets) > 2:
        sys.exit(f"presale-{mode}: pdf takes at most one folder")
    QUICK = a.quick
    WANT = parse_targets(a.targets) if a.targets and a.targets[0] != "pdf" else None
    if os.geteuid() != 0 and run(["sudo", "-n", "true"], check_tool=False)[0] != 0:
        sys.exit(f"presale-{mode} needs root, or passwordless sudo")
    if a.targets[:1] == ["pdf"]:
        return save_pdf(a.targets[1] if len(a.targets) > 1 else None)
    if mode == "auto" and a.autostart:
        countdown(10)
    say(c("1", f"presale-{mode}: {'everything' if WANT is None else ' '.join(a.targets)}"
          + (" (quick)" if QUICK else "")))
    if WANT is None:
        for line in INTRO[mode]:
            info(line)
        if mode == "auto":
            info("by hand: C, 1 and 2 (BIOS), Memtest86+ (3.3, B8); 13 and 14 at the end")
    finished = False
    try:
        for sec, fn in RUNNERS[mode]:
            if WANT is None or sec in WANT or any(w.split(".")[0] == sec for w in WANT) \
                    or (sec == "11" and "B9" in WANT):
                fn()
        finished = True
    except KeyboardInterrupt:
        print()
        info("stopped; results so far are kept")
    summary()
    if finished and not a.no_pdf:
        save_pdf(wait=WANT is None)  # a whole run waits for the stick; a re-run doesn't
    if finished and mode == "auto" and WANT is None:
        say(c("1", "\nNext: presale-guided") + " (the charger, screen, keys, sound, ports and lid; "
            "results so far are kept until reboot)")
