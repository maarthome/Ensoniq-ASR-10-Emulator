#!/usr/bin/env bash
# Installs an already-built Ensoniq ASR-10 Emulator. It builds nothing:
# run build-Ensoniq-ASR-10-Emulator.sh first.
#
#   ./deploy-Ensoniq-ASR-10-Emulator.sh      install on every device this repo supports
#   ./deploy-Ensoniq-ASR-10-Emulator.sh -?   what the arguments do, and where things go
set -uo pipefail

ROOT=$(cd "$(dirname "$0")" && pwd)
APPDIR_DEFAULT="$HOME/opt/ASR10-Emulator"
VST3_DIR="$HOME/.vst3"
DESKTOP_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
ICON_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor/256x256/apps"

DO_DEV=1
WANT_VST3=1
WANT_APP=1
DO_REMOVE=0
APPDIR="$APPDIR_DEFAULT"

usage() {
    cat <<USAGE
deploy-Ensoniq-ASR-10-Emulator.sh - install the built ASR-10 emulator

  (no arguments)   Install on every device this repo supports: the development Pi 5
                   itself. See "Devices" below for why that is the only one.

  --dev-pi5        The development Pi 5 only (the default, and currently the only one).
  --app-only       Install only the program, not the VST3 plug-in.
  --vst3-only      Install only the VST3 plug-in.
  --prefix DIR     Where the program folder goes (default $APPDIR_DEFAULT).
  --remove         Take the program, the plug-in and the menu entry away again.
                   Your roms/ and settings are left alone.
  -? | -h | --help This text.

Devices
  development Pi 5   program   $APPDIR_DEFAULT
                     VST3      $VST3_DIR/ASR10.vst3
                     menu      $DESKTOP_DIR/org.asr10emu.desktop
                     icon      $ICON_DIR/org.asr10emu.png
                     ROMs      \$APPDIR/roms  (asr_lo.bin, asr_hi.bin and an OS disk image)
                     settings  \$HOME/.config/Ensoniq/ASR10emu

  pi-Stomp, Zynthian, PiPedal
                     Not supported by this repo. Those three host LV2 plug-ins
                     (MOD-UI, zynthian-ui, PiPedal); this repo builds a standalone
                     program and a VST3, neither of which they can load. If the
                     emulator is ever wrapped as an LV2, they become targets here.

USAGE
}

while [ $# -gt 0 ]; do
    case "$1" in
        --dev-pi5) DO_DEV=1 ;;
        --app-only) WANT_VST3=0 ;;
        --vst3-only) WANT_APP=0 ;;
        --prefix) shift; APPDIR=${1:?--prefix needs a directory} ;;
        --remove) DO_REMOVE=1 ;;
        -\?|-h|--help) usage; exit 0 ;;
        *) echo "Unknown argument: $1" >&2; echo "Try -? for the list." >&2; exit 2 ;;
    esac
    shift
done

SKIPPED=()

if [ "$DO_REMOVE" = 1 ]; then
    rm -f "$DESKTOP_DIR/org.asr10emu.desktop" "$ICON_DIR/org.asr10emu.png"
    [ -L "$VST3_DIR/ASR10.vst3" ] && rm -f "$VST3_DIR/ASR10.vst3"
    [ -d "$VST3_DIR/ASR10.vst3" ] && rm -rf "$VST3_DIR/ASR10.vst3"
    command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$DESKTOP_DIR" >/dev/null 2>&1
    echo "Removed the menu entry, the icon and the plug-in."
    echo "The program folder $APPDIR is still there: delete it yourself if you want it gone."
    exit 0
fi

# ---------------------------------------------------------------- development Pi 5
if [ "$DO_DEV" = 1 ]; then
    echo "=== development Pi 5 ==="

    if [ "$WANT_APP" = 1 ]; then
        if [ -x "$ROOT/build/asr10" ]; then
            mkdir -p "$APPDIR/roms" "$APPDIR/scsi" "$DESKTOP_DIR" "$ICON_DIR"
            install -m 755 "$ROOT/build/asr10" "$APPDIR/asr10"
            [ -x "$ROOT/build/asr10-cli" ] && install -m 755 "$ROOT/build/asr10-cli" "$APPDIR/asr10-cli"
            [ -f "$ROOT/roms/README.txt" ] && cp -n "$ROOT/roms/README.txt" "$APPDIR/roms/" 2>/dev/null
            [ -f "$ROOT/scsi/README.txt" ] && cp -n "$ROOT/scsi/README.txt" "$APPDIR/scsi/" 2>/dev/null
            if [ -f "$ROOT/src/mac/asr10_icon.png" ]; then
                cp "$ROOT/src/mac/asr10_icon.png" "$ICON_DIR/org.asr10emu.png"
            fi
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
            echo "  program -> $APPDIR/asr10"
            echo "  menu    -> $DESKTOP_DIR/org.asr10emu.desktop"
        else
            echo "  no build/asr10: build it first (./build-Ensoniq-ASR-10-Emulator.sh)" >&2
            SKIPPED+=("development Pi 5: program not built")
        fi
    fi

    if [ "$WANT_VST3" = 1 ]; then
        VST=$(find "$ROOT/build-vst" -maxdepth 4 -name "ASR10.vst3" -type d 2>/dev/null | head -1)
        if [ -n "$VST" ]; then
            mkdir -p "$VST3_DIR"
            rm -rf "$VST3_DIR/ASR10.vst3"
            cp -R "$VST" "$VST3_DIR/"
            echo "  VST3    -> $VST3_DIR/ASR10.vst3"
        else
            echo "  no built VST3: build it first (./build-Ensoniq-ASR-10-Emulator.sh)" >&2
            SKIPPED+=("development Pi 5: VST3 not built")
        fi
    fi
fi

echo
if [ ${#SKIPPED[@]} -gt 0 ]; then
    echo "Skipped:"
    for s in "${SKIPPED[@]}"; do echo "  - $s"; done
    exit 1
fi
echo "Done. Put the ROMs and an OS disk image in $APPDIR/roms and start the program once,"
echo "so that the plug-in finds them too."
