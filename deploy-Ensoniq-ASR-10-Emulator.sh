#!/usr/bin/env bash
# Installs an already-built Ensoniq ASR-10 Emulator. It builds nothing:
# run build-Ensoniq-ASR-10-Emulator.sh first.
#
#   ./deploy-Ensoniq-ASR-10-Emulator.sh      install on every device this repo supports
#   ./deploy-Ensoniq-ASR-10-Emulator.sh -?   what the arguments do, and where things go
#
# A device that cannot be reached is skipped; the rest still go ahead, the skips are
# listed at the end and the exit status is non-zero.
set -uo pipefail

ROOT=$(cd "$(dirname "$0")" && pwd)

# ---- devices: name | ssh target | LV2 directory
#      (the dev Pi 5 is this machine, so it has no ssh target)
DEV_LV2="$HOME/.lv2"
PISTOMP_HOST="pistomp@pistomp.local";  PISTOMP_LV2="/home/pistomp/.lv2"
ZYNTHIAN_HOST="root@zynthian.local";   ZYNTHIAN_LV2="/zynthian/zynthian-plugins/lv2"
PIPEDAL_HOST="pipedal@pipedal.local";  PIPEDAL_LV2="/usr/lib/lv2"

APPDIR_DEFAULT="$HOME/opt/ASR10-Emulator"
VST3_DIR="$HOME/.vst3"
DESKTOP_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
ICON_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor/256x256/apps"

DO_DEV=1 DO_PISTOMP=1 DO_ZYNTHIAN=1 DO_PIPEDAL=1
PICKED=0
WANT_LV2=1 WANT_APP=0 WANT_VST3=0    # the default is the LV2 alone, as in the build script
FPICKED=0
DO_REMOVE=0 WITH_ROMS=0
APPDIR="$APPDIR_DEFAULT"

usage() {
    cat <<USAGE
deploy-Ensoniq-ASR-10-Emulator.sh - install the built ASR-10 emulator

  (no arguments)   Install the LV2 plug-in on every device: the pi-Stomp, the
                   Zynthian, the PiPedal and the development Pi 5. Nothing else,
                   matching the build script's default.

  --dev-pi5        Only the development Pi 5.
  --pistomp        Only the pi-Stomp (LV2).
  --zynthian       Only the Zynthian (LV2).
  --pipedal        Only the PiPedal (LV2).
                   These four can be combined; naming any of them turns the others off.

  Formats (combine them freely; naming any one drops the LV2 default):
  --lv2            The LV2 plug-in.
  --standalone     The program and the menu entry (development Pi 5 only).
  --vst3           The VST3 plug-in (development Pi 5 only).
  --all            All three.
  --with-roms      Also copy roms/ into each installed LV2 bundle. Off by default:
                   the ROMs are yours, not the repository's, and they are big.
  --prefix DIR     Where the program folder goes (default $APPDIR_DEFAULT).
  --remove         Take everything this script installed away again, on every device
                   selected. Your ROMs, disk images and settings are left alone.
  -? | -h | --help This text.

Where things go
  development Pi 5   $(printf '%-9s %s\n' LV2 "$DEV_LV2/asr10.lv2")
                     $(printf '%-9s %s\n' program "$APPDIR_DEFAULT")
                     $(printf '%-9s %s\n' VST3 "$VST3_DIR/ASR10.vst3")
                     $(printf '%-9s %s\n' menu "$DESKTOP_DIR/org.asr10emu.desktop")
                     $(printf '%-9s %s\n' icon "$ICON_DIR/org.asr10emu.png")
                     $(printf '%-9s %s\n' settings "\$HOME/.config/Ensoniq/ASR10emu")
  pi-Stomp           $(printf '%-9s %s\n' LV2 "$PISTOMP_HOST:$PISTOMP_LV2/asr10.lv2")
  Zynthian           $(printf '%-9s %s\n' LV2 "$ZYNTHIAN_HOST:$ZYNTHIAN_LV2/asr10.lv2")
  PiPedal            $(printf '%-9s %s\n' LV2 "$PIPEDAL_HOST:$PIPEDAL_LV2/asr10.lv2")

The ROMs
  The plug-in looks for asr_lo.bin, asr_hi.bin and an OS disk image in its own bundle
  (asr10.lv2/roms), and failing that in ~/.local/share/Ensoniq/ASR10emu/roms on the
  device. Without them it loads but stays silent and says so in the host's log.
  --with-roms copies this checkout's roms/ along with the bundle.
USAGE
}

while [ $# -gt 0 ]; do
    case "$1" in
        --dev-pi5)   [ $PICKED = 0 ] && { DO_DEV=0 DO_PISTOMP=0 DO_ZYNTHIAN=0 DO_PIPEDAL=0; PICKED=1; }; DO_DEV=1 ;;
        --pistomp)   [ $PICKED = 0 ] && { DO_DEV=0 DO_PISTOMP=0 DO_ZYNTHIAN=0 DO_PIPEDAL=0; PICKED=1; }; DO_PISTOMP=1 ;;
        --zynthian)  [ $PICKED = 0 ] && { DO_DEV=0 DO_PISTOMP=0 DO_ZYNTHIAN=0 DO_PIPEDAL=0; PICKED=1; }; DO_ZYNTHIAN=1 ;;
        --pipedal)   [ $PICKED = 0 ] && { DO_DEV=0 DO_PISTOMP=0 DO_ZYNTHIAN=0 DO_PIPEDAL=0; PICKED=1; }; DO_PIPEDAL=1 ;;
        --lv2)        [ $FPICKED = 0 ] && { WANT_LV2=0; FPICKED=1; }; WANT_LV2=1 ;;
        --standalone) [ $FPICKED = 0 ] && { WANT_LV2=0; FPICKED=1; }; WANT_APP=1 ;;
        --vst3)       [ $FPICKED = 0 ] && { WANT_LV2=0; FPICKED=1; }; WANT_VST3=1 ;;
        --all)        FPICKED=1; WANT_LV2=1; WANT_APP=1; WANT_VST3=1 ;;
        --clap)
            echo "There is no CLAP in this repository: nothing to deploy for --clap." >&2
            exit 2 ;;
        --with-roms) WITH_ROMS=1 ;;
        --prefix) shift; APPDIR=${1:?--prefix needs a directory} ;;
        --remove) DO_REMOVE=1 ;;
        -\?|-h|--help) usage; exit 0 ;;
        *) echo "Unknown argument: $1" >&2; echo "Try -? for the list." >&2; exit 2 ;;
    esac
    shift
done

BUNDLE=$(find "$ROOT/build-lv2" -maxdepth 2 -name "asr10.lv2" -type d 2>/dev/null | head -1)
SKIPPED=()

# stage a copy of the bundle with the ROMs in it, if asked
stage_bundle() {
    [ -z "$BUNDLE" ] && return 1
    STAGE=$(mktemp -d)
    cp -R "$BUNDLE" "$STAGE/"
    if [ "$WITH_ROMS" = 1 ] && [ -d "$ROOT/roms" ]; then
        mkdir -p "$STAGE/asr10.lv2/roms"
        find "$ROOT/roms" -maxdepth 1 -type f \
             \( -iname "*.bin" -o -iname "*.img" -o -iname "*.hfe" -o -iname "*.eda" -o -iname "*.ede" \) \
             -exec cp {} "$STAGE/asr10.lv2/roms/" \; 2>/dev/null
    fi
    echo "$STAGE/asr10.lv2"
}

reachable() { ssh -o BatchMode=yes -o ConnectTimeout=6 "$1" true 2>/dev/null; }

# deploy_lv2 <label> <ssh target> <lv2 dir> ; empty ssh target = this machine
deploy_lv2() {
    local label=$1 host=$2 dir=$3 src
    if [ "$DO_REMOVE" = 1 ]; then
        if [ -z "$host" ]; then
            rm -rf "$dir/asr10.lv2" && echo "  $label: removed $dir/asr10.lv2"
        elif reachable "$host"; then
            ssh "$host" "rm -rf '$dir/asr10.lv2'" && echo "  $label: removed $host:$dir/asr10.lv2"
        else
            echo "  $label: not reachable ($host)" >&2; SKIPPED+=("$label: not reachable"); fi
        return
    fi
    if [ -z "$BUNDLE" ]; then
        echo "  $label: no built LV2 (run ./build-Ensoniq-ASR-10-Emulator.sh)" >&2
        SKIPPED+=("$label: LV2 not built"); return
    fi
    src=$(stage_bundle)
    if [ -z "$host" ]; then
        mkdir -p "$dir" && rm -rf "$dir/asr10.lv2" && cp -R "$src" "$dir/" \
            && echo "  $label: $dir/asr10.lv2"
    else
        if ! reachable "$host"; then
            echo "  $label: not reachable ($host)" >&2; SKIPPED+=("$label: not reachable")
            rm -rf "$(dirname "$src")"; return
        fi
        # PiPedal's /usr/lib/lv2 needs root
        local SUDO=""
        case "$dir" in /usr/*) SUDO="sudo " ;; esac
        if ssh "$host" "${SUDO}mkdir -p '$dir' && ${SUDO}rm -rf '$dir/asr10.lv2'" 2>/dev/null \
           && scp -q -r "$src" "$host:/tmp/asr10.lv2.staged" \
           && ssh "$host" "${SUDO}rm -rf '$dir/asr10.lv2' && ${SUDO}mv /tmp/asr10.lv2.staged '$dir/asr10.lv2'" 2>/dev/null; then
            echo "  $label: $host:$dir/asr10.lv2"
        else
            echo "  $label: copy failed" >&2; SKIPPED+=("$label: copy failed")
        fi
    fi
    rm -rf "$(dirname "$src")"
}

echo "=== ASR-10 emulator: deploy ==="

# ---------------------------------------------------------------- LV2 devices
if [ "$WANT_LV2" = 1 ]; then
    [ "$DO_DEV"      = 1 ] && deploy_lv2 "dev Pi 5"  ""                 "$DEV_LV2"
    [ "$DO_PISTOMP"  = 1 ] && deploy_lv2 "pi-Stomp"  "$PISTOMP_HOST"    "$PISTOMP_LV2"
    [ "$DO_ZYNTHIAN" = 1 ] && deploy_lv2 "Zynthian"  "$ZYNTHIAN_HOST"   "$ZYNTHIAN_LV2"
    [ "$DO_PIPEDAL"  = 1 ] && deploy_lv2 "PiPedal"   "$PIPEDAL_HOST"    "$PIPEDAL_LV2"
fi

# ---------------------------------------------------------------- the dev Pi 5 itself
if [ "$DO_DEV" = 1 ] && [ "$DO_REMOVE" = 0 ]; then
    if [ "$WANT_APP" = 1 ]; then
        if [ -x "$ROOT/build/asr10" ]; then
            mkdir -p "$APPDIR/roms" "$APPDIR/scsi" "$DESKTOP_DIR" "$ICON_DIR"
            install -m 755 "$ROOT/build/asr10" "$APPDIR/asr10"
            [ -x "$ROOT/build/asr10-cli" ] && install -m 755 "$ROOT/build/asr10-cli" "$APPDIR/asr10-cli"
            [ -f "$ROOT/roms/README.txt" ] && cp -n "$ROOT/roms/README.txt" "$APPDIR/roms/" 2>/dev/null
            [ -f "$ROOT/scsi/README.txt" ] && cp -n "$ROOT/scsi/README.txt" "$APPDIR/scsi/" 2>/dev/null
            [ -f "$ROOT/src/mac/asr10_icon.png" ] && cp "$ROOT/src/mac/asr10_icon.png" "$ICON_DIR/org.asr10emu.png"
            cat > "$DESKTOP_DIR/org.asr10emu.desktop" <<E
[Desktop Entry]
Type=Application
Name=ASR-10 Emulator
Comment=Emulator of the Ensoniq ASR-10
Exec="$APPDIR/asr10" %f
Path=$APPDIR
Icon=org.asr10emu
Terminal=false
Categories=AudioVideo;Audio;Music;
E
            command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$DESKTOP_DIR" >/dev/null 2>&1
            echo "  dev Pi 5: $APPDIR/asr10 (+ menu entry)"
        else
            echo "  dev Pi 5: no build/asr10 (run ./build-Ensoniq-ASR-10-Emulator.sh)" >&2
            SKIPPED+=("dev Pi 5: program not built")
        fi
    fi
    if [ "$WANT_VST3" = 1 ]; then
        VST=$(find "$ROOT/build-vst" -maxdepth 4 -name "ASR10.vst3" -type d 2>/dev/null | head -1)
        if [ -n "$VST" ]; then
            mkdir -p "$VST3_DIR" && rm -rf "$VST3_DIR/ASR10.vst3" && cp -R "$VST" "$VST3_DIR/"
            echo "  dev Pi 5: $VST3_DIR/ASR10.vst3"
        else
            echo "  dev Pi 5: no built VST3 (run ./build-Ensoniq-ASR-10-Emulator.sh)" >&2
            SKIPPED+=("dev Pi 5: VST3 not built")
        fi
    fi
fi

if [ "$DO_DEV" = 1 ] && [ "$DO_REMOVE" = 1 ]; then
    if [ "$WANT_APP" = 1 ]; then
        rm -f "$DESKTOP_DIR/org.asr10emu.desktop" "$ICON_DIR/org.asr10emu.png"
        command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$DESKTOP_DIR" >/dev/null 2>&1
        echo "  dev Pi 5: removed the menu entry and the icon"
        echo "  (the program folder $APPDIR is still there: delete it yourself if you want it gone)"
    fi
    if [ "$WANT_VST3" = 1 ]; then
        rm -rf "$VST3_DIR/ASR10.vst3"
        echo "  dev Pi 5: removed the VST3"
    fi
fi

echo
if [ ${#SKIPPED[@]} -gt 0 ]; then
    echo "Skipped:"
    for s in "${SKIPPED[@]}"; do echo "  - $s"; done
    exit 1
fi
[ "$DO_REMOVE" = 0 ] && cat <<'E'
Done. The plug-in needs asr_lo.bin, asr_hi.bin and an OS disk image in its bundle's
roms folder (or in ~/.local/share/Ensoniq/ASR10emu/roms on the device). Re-run with
--with-roms to copy this checkout's roms/ along with the bundle.
E
exit 0
