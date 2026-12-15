#!/usr/bin/env bash
# Build the hardware test ISO with archiso: plain Arch (releng, on the
# console, logged in as root), plus the laptop test tools in packages.txt,
# presale-auto and presale-guided, and the fillable Laptop Test Report they
# fill in. presale-auto starts by itself on tty1 once per boot.
#
#   sudo ./build.sh                               # ISO in ./out/
#   sudo ./build.sh -o /run/media/$USER/Ventoy    # straight onto the stick
#
# Needs an Arch x86_64 host with archiso. ISOs are build output and stay out
# of git (out/ and *.iso are ignored), as do Wi-Fi networks in wifi/.
#
# What changes from releng:
# - the packages in packages.txt are added to its list
# - the scripts, their library and the report go in through the profile's
#   airootfs overlay, with their modes in profiledef.sh's file_permissions
#   (mkarchiso copies the overlay without modes)
# - NetworkManager instead of iwd + systemd-networkd + systemd-resolved,
#   with any saved networks in wifi/*.nmconnection
# - Bluetooth enabled
# - the lid sleeps (releng ignores it), the power button doesn't switch off
# - the Terminus console font
# - root's ~/.zlogin starts presale-auto on tty1
# - the boot doesn't wait for a TPM 2.0 or for network time, and the kernel's
#   error messages stay off the console (dmesg has them)

set -euo pipefail

REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
RELENG=/usr/share/archiso/configs/releng
NAME=hardware-test
OUT=$REPO/out
WORK=/var/tmp/hardware-test-iso
KEEP_WORK=0
HOST_WIFI=1

step() { printf '\033[1;32m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33mwarning:\033[0m %s\n' "$*" >&2; }
die() {
	printf '\033[1;31merror:\033[0m %s\n' "$*" >&2
	exit 1
}

usage() {
	cat <<EOF
Usage: sudo ./build.sh [options]

Builds the hardware test ISO (archiso, releng profile + the laptop tests).

  -o, --out DIR       where the ISO goes (default: $OUT)
      --work DIR      scratch space, a few GB; wiped before and after
                      (default: $WORK)
      --keep-work     leave the work dir after the build (to look inside)
      --no-host-wifi  leave out the Wi-Fi network this machine is on (by
                      default its SSID and password go into the image, for
                      presale-auto's Wi-Fi test)
  -h, --help          this help
EOF
}

while (($#)); do
	case $1 in
	-o | --out)
		[[ $# -ge 2 ]] || die "$1 needs a directory"
		OUT=$2
		shift
		;;
	--work)
		[[ $# -ge 2 ]] || die "$1 needs a directory"
		WORK=$2
		shift
		;;
	--keep-work) KEEP_WORK=1 ;;
	--no-host-wifi) HOST_WIFI=0 ;;
	-h | --help)
		usage
		exit 0
		;;
	*) die "unknown option: $1 (see --help)" ;;
	esac
	shift
done

# ---------------------------------------------------------------- checks

((EUID == 0)) || die "run as root (sudo): mkarchiso needs it"
for tool in mkarchiso pacman findmnt; do
	command -v "$tool" >/dev/null || die "missing $tool: pacman -S archiso"
done
[[ -d $RELENG ]] || die "no $RELENG (archiso not installed?)"
for f in packages.txt bin/presale-auto bin/presale-guided lib/presale.py report/report-fillable.pdf; do
	[[ -f $REPO/$f ]] || die "missing $REPO/$f"
done
[[ $WORK == /?* && $WORK != *..* ]] || die "--work must be an absolute path"
WORK=${WORK%/}
mkdir -p "$OUT"
OUT=$(cd "$OUT" && pwd)

PROFILE=$WORK/profile
OVERLAY=$PROFILE/airootfs

# never rm -rf through a mount left behind by an interrupted build
clean_work() {
	if findmnt -rno TARGET | grep -q "^$WORK/"; then
		die "something is still mounted under $WORK; unmount it first (findmnt | grep $WORK)"
	fi
	rm -rf --one-file-system "$WORK"
}

if [[ -e $WORK ]]; then
	step "Removing the previous build in $WORK"
	clean_work
fi
mkdir -p "$WORK"

# ---------------------------------------------------------------- profile

step "Profile: releng, adapted"
cp -a "$RELENG" "$PROFILE"

# name the ISO; the label stays dated like releng's (evaluated by mkarchiso)
# shellcheck disable=SC2016 # the $(date ...) is meant for profiledef.sh, not here
sed -i \
	-e "s/^iso_name=.*/iso_name=\"$NAME\"/" \
	-e 's/^iso_label=.*/iso_label="HWTEST_$(date --date="@${SOURCE_DATE_EPOCH:-$(date +%s)}" +%Y%m)"/' \
	-e "s/^iso_publisher=.*/iso_publisher=\"$NAME\"/" \
	-e "s/^iso_application=.*/iso_application=\"Laptop hardware tests (presale-auto, presale-guided)\"/" \
	"$PROFILE/profiledef.sh"
grep -q "^iso_name=\"$NAME\"" "$PROFILE/profiledef.sh" || die "profiledef.sh: couldn't set iso_name"

perm() { # perm PATH MODE: file_permissions for a file in the overlay
	printf 'file_permissions["%s"]="0:0:%s"\n' "$1" "$2" >>"$PROFILE/profiledef.sh"
}
echo >>"$PROFILE/profiledef.sh"

# kernel options, on every boot menu entry (they all have archisobasedir=):
# - systemd.tpm2_wait=no: when the firmware says there's a TPM 2.0 but Linux
#   gets no /dev/tpmrm0 (seen on a Libreboot X270), the boot stops for 90 s
# - loglevel=3: kernel errors that repeat (the same TPM, every 10 s) don't
#   print over presale-guided's questions; dmesg still has them
step "Boot menu: kernel options"
KERNEL_OPTS="systemd.tpm2_wait=no loglevel=3"
mapfile -t menus < <(grep -rlF 'archisobasedir=%INSTALL_DIR%' \
	"$PROFILE"/{efiboot,syslinux,grub} 2>/dev/null || true)
((${#menus[@]})) || die "no boot menu entries found in the releng profile (did archiso change?)"
sed -i "s|archisobasedir=%INSTALL_DIR%|& $KERNEL_OPTS|" "${menus[@]}"

# packages.txt: names checked against pacman first, so a typo stops the
# build now, not halfway through
step "Profile: packages.txt"
mapfile -t pkgs < <(sed -e 's/#.*//' -e 's/[[:space:]]*$//' -e '/^[[:space:]]*$/d' "$REPO/packages.txt")
missing=()
for p in "${pkgs[@]}"; do
	pacman -Si "$p" >/dev/null 2>&1 || missing+=("$p")
done
((${#missing[@]} == 0)) || die "not in the pacman repos (or the host needs pacman -Sy): ${missing[*]}"
for p in "${pkgs[@]}"; do
	grep -qxF "$p" "$PROFILE/packages.x86_64" || echo "$p" >>"$PROFILE/packages.x86_64"
done

step "Overlay: presale-auto, presale-guided and the report"
install -D -m 755 "$REPO/bin/presale-auto" "$OVERLAY/usr/local/bin/presale-auto"
install -D -m 755 "$REPO/bin/presale-guided" "$OVERLAY/usr/local/bin/presale-guided"
install -D -m 644 "$REPO/lib/presale.py" "$OVERLAY/usr/local/lib/presale-test/presale.py"
install -D -m 644 "$REPO/report/report-fillable.pdf" "$OVERLAY/usr/local/share/presale-test/report-fillable.pdf"
perm /usr/local/bin/presale-auto 755
perm /usr/local/bin/presale-guided 755

# units, enabled the way releng enables its own: as symlinks in the overlay
# (mkarchiso copies symlinks as they are)
enable_unit() { # enable_unit UNIT WANTS_DIR [ALIAS]
	install -d "$OVERLAY/etc/systemd/system/$2"
	ln -sfn "/usr/lib/systemd/system/$1" "$OVERLAY/etc/systemd/system/$2/$1"
	[[ -z ${3:-} ]] || ln -sfn "/usr/lib/systemd/system/$1" "$OVERLAY/etc/systemd/system/$3"
}

step "Overlay: NetworkManager instead of iwd + systemd-networkd"
rm -f \
	"$OVERLAY"/etc/systemd/system/multi-user.target.wants/{iwd,systemd-networkd,systemd-resolved}.service \
	"$OVERLAY"/etc/systemd/system/sockets.target.wants/systemd-networkd.socket \
	"$OVERLAY"/etc/systemd/system/network-online.target.wants/systemd-networkd-wait-online.service \
	"$OVERLAY"/etc/systemd/system/dbus-org.freedesktop.{network1,resolve1}.service \
	"$OVERLAY"/etc/resolv.conf
rm -rf "$OVERLAY"/etc/systemd/network "$OVERLAY"/etc/systemd/system/systemd-networkd-wait-online.service.d
enable_unit NetworkManager.service multi-user.target.wants
enable_unit NetworkManager-dispatcher.service multi-user.target.wants dbus-org.freedesktop.nm-dispatcher.service
enable_unit NetworkManager-wait-online.service network-online.target.wants

# releng holds pacman's keyring back until the clock is set from the network,
# which shows as an endless start job when there isn't one. The tests don't
# need it; the clock is still set (systemd-timesyncd stays)
rm -f "$OVERLAY/etc/systemd/system/sysinit.target.wants/systemd-time-wait-sync.service"

# Wi-Fi networks presale-auto connects to by itself: NetworkManager keyfiles,
# kept out of git (see the README for how to make one)
install -d -m 700 "$OVERLAY/etc/NetworkManager/system-connections"
shopt -s nullglob
for f in "$REPO"/wifi/*.nmconnection; do
	name=$(basename "$f")
	install -m 600 "$f" "$OVERLAY/etc/NetworkManager/system-connections/$name"
	perm "/etc/NetworkManager/system-connections/$name" 600
	step "Overlay: Wi-Fi network $name"
done
shopt -u nullglob

# the network this machine is connected to (unless --no-host-wifi), as a
# fresh keyfile with only the SSID and password (the host's own one is tied
# to its Wi-Fi card by interface name and MAC address). Straight into the
# image: nothing is written to the repo. If it can't be done, the build goes
# on without it.
host_wifi() {
	local con ssid keymgmt psk name sec=()
	command -v nmcli >/dev/null || {
		warn "no Wi-Fi from this machine: no nmcli (it doesn't run NetworkManager)"
		return
	}
	con=$(nmcli -t -f NAME,TYPE connection show --active | awk -F: '$2 == "802-11-wireless" { print $1; exit }')
	[[ -n $con ]] || {
		warn "no Wi-Fi from this machine: not connected to a Wi-Fi network"
		return
	}
	field() { nmcli -s -g "$1" connection show "$con" | sed 's/\\\(.\)/\1/g'; }
	ssid=$(field 802-11-wireless.ssid)
	keymgmt=$(field 802-11-wireless-security.key-mgmt)
	case $keymgmt in
	"") ;; # open network
	wpa-psk | sae)
		psk=$(field 802-11-wireless-security.psk)
		[[ -n $psk ]] || {
			warn "no Wi-Fi from this machine: $con's password isn't stored by NetworkManager (a desktop keyring has it?); use wifi/"
			return
		}
		sec=(wifi-sec.key-mgmt "$keymgmt" wifi-sec.psk "$psk")
		;;
	*)
		warn "no Wi-Fi from this machine: $con uses $keymgmt (enterprise?), only password networks work; use wifi/"
		return
		;;
	esac
	name="host-$(tr -c 'A-Za-z0-9_-' _ <<<"$ssid" | sed 's/_$//').nmconnection"
	nmcli --offline connection add type wifi con-name "$ssid" ssid "$ssid" "${sec[@]}" \
		>"$OVERLAY/etc/NetworkManager/system-connections/$name"
	chmod 600 "$OVERLAY/etc/NetworkManager/system-connections/$name"
	perm "/etc/NetworkManager/system-connections/$name" 600
	step "Overlay: Wi-Fi network $ssid (this machine's; --no-host-wifi leaves it out)"
}
((!HOST_WIFI)) || host_wifi

enable_unit bluetooth.service bluetooth.target.wants dbus-org.bluez.service # bluetoothctl
enable_unit pcscd.socket sockets.target.wants                               # pcsc_scan (releng has it too)

# releng ignores the lid and the suspend key (an installer shouldn't sleep);
# 12.2 needs the lid to sleep. The power button wakes it from sleep in
# 12.1, and on some laptops the same press would then switch it off: it's
# ignored (poweroff, or hold the button)
rm -f "$OVERLAY/etc/systemd/logind.conf.d/do-not-suspend.conf"
install -d "$OVERLAY/etc/systemd/logind.conf.d"
cat >"$OVERLAY/etc/systemd/logind.conf.d/hardware-test.conf" <<'EOF'
[Login]
HandleLidSwitch=suspend
HandleLidSwitchExternalPower=suspend
HandlePowerKey=ignore
EOF

# Terminus: sharp at any size, and it has the °, —, √ and × the scripts print
echo 'FONT=ter-v22b' >"$OVERLAY/etc/vconsole.conf"

echo hwtest >"$OVERLAY/etc/hostname"

cat >"$OVERLAY/etc/motd" <<'EOF'
Hardware test image

  presale-auto      the checks that need nobody (starts by itself on tty1)
  presale-guided    the checks that need you: charger, screen, keys, sound, ports, lid
  presale-auto summary      the results so far
  presale-auto pdf          save the filled-in report on a second USB stick again

Memtest86+ is in the boot menu. Wi-Fi by hand: nmtui. Shut down: poweroff.

EOF

# presale-auto on tty1, once per boot (it counts down 10 s: Ctrl+C for a
# shell). releng's .zlogin runs ~/.automated_script.sh (script= on the
# kernel command line) first, as before.
cat >>"$OVERLAY/root/.zlogin" <<'EOF'

# the hardware tests: presale-auto starts by itself on tty1, once per boot
if [[ $(tty) == /dev/tty1 && ! -e /tmp/presale-test/autostarted ]]; then
	mkdir -p /tmp/presale-test && : >/tmp/presale-test/autostarted
	presale-auto --autostart
fi
EOF

# ---------------------------------------------------------------- ISO

step "mkarchiso"
mkarchiso -v -w "$WORK/work" -o "$OUT" "$PROFILE"

iso=
for f in "$OUT/$NAME"-*.iso; do # newest: the one just built
	[[ -n $iso && ! $f -nt $iso ]] || iso=$f
done
[[ -f $iso ]] || die "mkarchiso finished but there's no ISO in $OUT"
[[ -z ${SUDO_USER:-} ]] || chown "$SUDO_USER:" "$iso"
((KEEP_WORK)) || clean_work

step "Done: $iso ($(du -h "$iso" | cut -f1))"
printf '    try it: run_archiso -i %q   (UEFI; -b for BIOS)\n' "$iso"
printf '    Ventoy: copy it onto the stick\n'
