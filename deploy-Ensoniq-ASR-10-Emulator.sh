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
# Each device keeps the LV2 path it already used; only the Zynthian is /usr/local/lib/lv2.
# Whichever it is, the bundle carries its own roms, scsi and floppies folders, so a device
# has everything in one directory.
DEV_LV2="$HOME/.lv2"
PISTOMP_HOST="pistomp@pistomp.local";  PISTOMP_LV2="/home/pistomp/.lv2"
ZYNTHIAN_HOST="root@zynthian.local";   ZYNTHIAN_LV2="/usr/local/lib/lv2"
# This is where this plug-in goes on the Zynthian. Do not move it to
# /zynthian/zynthian-plugins/lv2: that folder is read as well, so a bundle in both shows up
# twice and the device warns about duplicate plug-ins.
PIPEDAL_HOST="pipedal@pipedal.local";  PIPEDAL_LV2="/usr/lib/lv2"

APPDIR_DEFAULT="$HOME/opt/ASR10-Emulator"
USER_ROMS="${XDG_DATA_HOME:-$HOME/.local/share}/Ensoniq/ASR10emu/roms"
VST3_DIR="$HOME/.vst3"
DESKTOP_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
ICON_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor/256x256/apps"

DO_DEV=1 DO_PISTOMP=1 DO_ZYNTHIAN=1 DO_PIPEDAL=1
PICKED=0
WANT_LV2=1 WANT_APP=0 WANT_VST3=0    # the default is the LV2 alone, as in the build script
FPICKED=0
DO_REMOVE=0 WITH_ROMS=0   # the ROMs stay here unless --with-roms is given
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
  --with-roms      Also copy this checkout's roms/ to each device. Off by default: the
                   ROMs rarely change and they make every deploy slower, and a device
                   that already has them keeps them.
  --no-roms        The default, kept so older commands still work.
                   ROMs already on a device are kept either way: a redeploy never
                   deletes them, so you only have to put them there once.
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
  Put asr_lo.bin, asr_hi.bin and an OS disk image (.img/.hfe/.eda/.ede) in this
  checkout's roms/ - that folder is git-ignored, so they stay yours. They are then
  copied, when you pass --with-roms, to where each device looks for them:

  Each device keeps its own LV2 path, and in every one the bundle carries all three
  data folders - roms, scsi and floppies - so everything is in one directory:

    development Pi 5   $DEV_LV2/asr10.lv2/{roms,scsi,floppies}
    pi-Stomp           $PISTOMP_HOST:$PISTOMP_LV2/asr10.lv2/{roms,scsi,floppies}
    Zynthian           $ZYNTHIAN_HOST:$ZYNTHIAN_LV2/asr10.lv2/{roms,scsi,floppies}
    PiPedal            $PIPEDAL_HOST:$PIPEDAL_LV2/asr10.lv2/{roms,scsi,floppies}

  They come from roms/, scsi/ and floppies/ in this checkout. The program and the
  VST3 on the dev Pi 5 also get the ROMs in $APPDIR_DEFAULT/roms
  and $USER_ROMS.

  The GUI's Floppy and SCSI pages open on the bundle's folders when the app has no
  setting of its own; Choose Folder... in either menu still points them anywhere.

  The bundle's own roms/ is what the plug-in finds first, whichever user the host runs
  as, because it resolves it from the path of the loaded .so. ROMs already on a device
  are never deleted by a redeploy: they are carried into the new bundle. Existing files
  are not overwritten, so a disk image you keep only on the Zynthian stays put.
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
        --no-roms) WITH_ROMS=0 ;;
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

# the ROMs and OS disk images in this checkout (roms/ is git-ignored, so these are yours)
rom_files() {
    [ -d "$ROOT/roms" ] || return 0
    find "$ROOT/roms" -maxdepth 1 -type f \
         \( -iname "*.bin" -o -iname "*.img" -o -iname "*.hfe" -o -iname "*.eda" -o -iname "*.ede" \) 2>/dev/null
}
N_ROMS=$(rom_files | wc -l)
if [ "$WITH_ROMS" != 1 ]; then
    [ "$N_ROMS" -gt 0 ] && echo "ROMs: not sent (--with-roms to send them); each device keeps its own"
elif [ "$N_ROMS" -gt 0 ]; then
    echo "ROMs: $N_ROMS file(s) in $ROOT/roms"
    # the emulator takes any of three forms (Asr10::load_rom_dir in src/asr10.cpp)
    if   [ -f "$ROOT/roms/asr_lo.bin" ] && [ -f "$ROOT/roms/asr_hi.bin" ]; then
        echo "  firmware: asr_lo.bin + asr_hi.bin"
    elif [ -f "$ROOT/roms/asr-648c-lo-1.5b.bin" ] && [ -f "$ROOT/roms/asr-65e0-hi-1.5b.bin" ]; then
        echo "  firmware: the original dump names (asr-648c-lo / asr-65e0-hi)"
    elif [ -f "$ROOT/roms/asr10_rom.bin" ]; then
        echo "  firmware: asr10_rom.bin (interleaved)"
    else
        echo "  note: no firmware the emulator recognises. It takes asr_lo.bin + asr_hi.bin," >&2
        echo "        or asr-648c-lo-1.5b.bin + asr-65e0-hi-1.5b.bin, or asr10_rom.bin." >&2
        echo "        What is in roms/ now:" >&2
        rom_files | while read -r f; do echo "          $(basename "$f")" >&2; done
    fi
    # an OS disk image, by extension: the emulator boots from whichever it finds
    if ! rom_files | grep -qiE "\\.(img|hfe|eda|ede|iso)$"; then
        echo "  note: no OS disk image (.img/.hfe/.eda/.ede) - the machine cannot boot without one" >&2
    fi
fi

# stage a copy of the bundle with the ROMs in it, if asked
stage_bundle() {
    [ -z "$BUNDLE" ] && return 1
    STAGE=$(mktemp -d)
    cp -R "$BUNDLE" "$STAGE/"
    # roms, scsi and floppies live inside the bundle, so everything is in one directory
    for d in roms scsi floppies; do
        mkdir -p "$STAGE/asr10.lv2/$d"
        [ -d "$ROOT/$d" ] || continue
        find "$ROOT/$d" -maxdepth 1 -type f ! -name "README.txt" \
             -exec cp {} "$STAGE/asr10.lv2/$d/" \; 2>/dev/null
    done
    if [ "$WITH_ROMS" != 1 ]; then rm -f "$STAGE/asr10.lv2/roms"/*; fi
    echo "$STAGE/asr10.lv2"
}

reachable() { ssh -o BatchMode=yes -o ConnectTimeout=6 "$1" true 2>/dev/null; }

# copy the ROMs into a folder here, without overwriting what is already there
put_roms() {
    [ "$WITH_ROMS" = 1 ] || return 0
    [ "$N_ROMS" -gt 0 ] || return 0
    mkdir -p "$1"
    rom_files | while read -r f; do cp -n "$f" "$1/" 2>/dev/null || true; done
}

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
    # Check the build is complete here, before anything on the device is touched.
    for f in manifest.ttl asr10.ttl asr10_lv2.so; do
        if [ ! -s "$BUNDLE/$f" ]; then
            echo "  $label: the built bundle has no $f - build again before deploying" >&2
            SKIPPED+=("$label: incomplete build"); return
        fi
    done
    src=$(stage_bundle)
    if [ -z "$host" ]; then
        # anything already in the target bundle's roms/ is carried over, so a redeploy
        # never costs you the ROMs you put there
        for d in roms scsi floppies; do
            [ -d "$dir/asr10.lv2/$d" ] || continue
            mkdir -p "$src/$d"
            cp -n "$dir/asr10.lv2/$d/"* "$src/$d/" 2>/dev/null || true
        done
        mkdir -p "$dir" && rm -rf "$dir/asr10.lv2.new" && cp -R "$src" "$dir/asr10.lv2.new" \
            && { [ -d "$dir/asr10.lv2" ] && mv "$dir/asr10.lv2" "$dir/asr10.lv2.old" || true; } \
            && mv "$dir/asr10.lv2.new" "$dir/asr10.lv2" && rm -rf "$dir/asr10.lv2.old" \
            && echo "  $label: $dir/asr10.lv2$(ls "$dir/asr10.lv2/roms" 2>/dev/null | grep -q . && echo " (+roms)")"
    else
        if ! reachable "$host"; then
            echo "  $label: not reachable ($host)" >&2; SKIPPED+=("$label: not reachable")
            rm -rf "$(dirname "$src")"; return
        fi
        # PiPedal's /usr/lib/lv2 needs root
        local SUDO=""
        case "$dir" in /usr/*) SUDO="sudo " ;; esac
        # Staging goes in the remote home, not /tmp: on the Zynthian /tmp is a small
        # tmpfs and the bundle no longer fits in it (the X11 GUI alone is ~3 MB), which
        # showed up as every single scp write failing. A home directory is on the card.
        local ST=".asr10-deploy"
        # Staging is kept between deploys on purpose: it is what rsync compares against,
        # so only the files that actually changed cross the network next time. Wiping it
        # would make every deploy a full send again.
        if ! ssh "$host" "mkdir -p ~/$ST" 2>/dev/null; then
            echo "  $label: could not prepare ~/$ST" >&2; SKIPPED+=("$label: copy failed")
            rm -rf "$(dirname "$src")"; return
        fi
        # The ROMs and every disk image are inside the bundle, so a plain copy sends all of
        # them on every deploy - tens of megabytes for a change of a few hundred kilobytes.
        # rsync sends only what differs; scp is the fallback when the device has no rsync.
        if command -v rsync >/dev/null 2>&1 && ssh "$host" "command -v rsync >/dev/null 2>&1"; then
            if ! rsync -a --delete-after "$src/" "$host:$ST/asr10.lv2/" 2>/dev/null; then
                echo "  $label: copy failed (rsync)" >&2
                SKIPPED+=("$label: copy failed")
                ssh "$host" "rm -rf ~/$ST" 2>/dev/null
                rm -rf "$(dirname "$src")"; return
            fi
        elif ssh "$host" "rm -rf ~/$ST/asr10.lv2" 2>/dev/null &&
             ! scp -q -r "$src" "$host:$ST/asr10.lv2"; then
            echo "  $label: copy failed (is the device out of space? df -h on it)" >&2
            SKIPPED+=("$label: copy failed")
            rm -rf "$(dirname "$src")"; return
        fi
        if ssh "$host" "
                        # Refuse to go on unless the staged bundle is complete. What is
                        # already installed is working; a half copy is worse than no update.
                        for f in manifest.ttl asr10.ttl asr10_lv2.so; do
                            [ -s ~/$ST/asr10.lv2/\$f ] || { echo 'staged bundle has no '\$f >&2; exit 1; }
                        done
                        ${SUDO}mkdir -p '$dir' &&
                        # Build the new bundle beside the old one and swap it in with a
                        # rename, so the installed plug-in is only ever replaced once the
                        # replacement is complete. An interrupted copy now leaves the
                        # working bundle untouched instead of deleting it.
                        ${SUDO}rm -rf '$dir/asr10.lv2.new' '$dir/asr10.lv2.old' &&
                        ${SUDO}cp -R ~/$ST/asr10.lv2 '$dir/asr10.lv2.new' &&
                        # The images already on the device come across as hard links: the
                        # bundle and its replacement are on one filesystem, so this costs
                        # no space and no copying, and the originals stay where they are
                        # until the swap has succeeded. Anything the deploy brought wins.
                        for d in roms scsi floppies; do
                            [ -d '$dir/asr10.lv2/'\$d ] || continue
                            ${SUDO}mkdir -p '$dir/asr10.lv2.new/'\$d
                            ${SUDO}cp -aln '$dir/asr10.lv2/'\$d/. '$dir/asr10.lv2.new/'\$d/ 2>/dev/null ||
                            ${SUDO}cp -an  '$dir/asr10.lv2/'\$d/. '$dir/asr10.lv2.new/'\$d/ 2>/dev/null || true
                        done &&
                        { [ -d '$dir/asr10.lv2' ] && ${SUDO}mv '$dir/asr10.lv2' '$dir/asr10.lv2.old' || true; } &&
                        ${SUDO}mv '$dir/asr10.lv2.new' '$dir/asr10.lv2' &&
                        ${SUDO}rm -rf '$dir/asr10.lv2.old'" 2>/dev/null; then
            nr=$(ssh "$host" "ls '$dir/asr10.lv2/roms' 2>/dev/null | wc -l" 2>/dev/null)
            echo "  $label: $host:$dir/asr10.lv2$([ "${nr:-0}" -gt 0 ] && echo " (+${nr} rom file(s))")"
        else
            echo "  $label: could not put it in $dir (permissions, or out of space)" >&2
            SKIPPED+=("$label: install failed")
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
            put_roms "$APPDIR/roms"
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
            echo "  dev Pi 5: $APPDIR/asr10 (+ menu entry)$([ -n "$(ls "$APPDIR/roms"/*.bin 2>/dev/null)" ] && echo " (+roms)")"
        else
            echo "  dev Pi 5: no build/asr10 (run ./build-Ensoniq-ASR-10-Emulator.sh)" >&2
            SKIPPED+=("dev Pi 5: program not built")
        fi
    fi
    if [ "$WANT_VST3" = 1 ]; then
        VST=$(find "$ROOT/build-vst" -maxdepth 4 -name "ASR10.vst3" -type d 2>/dev/null | head -1)
        if [ -n "$VST" ]; then
            mkdir -p "$VST3_DIR" && rm -rf "$VST3_DIR/ASR10.vst3" && cp -R "$VST" "$VST3_DIR/"
            put_roms "$VST3_DIR/ASR10.vst3/Contents/Resources/roms"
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

# the folder the engine falls back to when a bundle carries no ROMs of its own: it serves
# the program, the VST3 and anything else running as this user on the dev Pi 5
if [ "$DO_DEV" = 1 ] && [ "$DO_REMOVE" = 0 ] && [ "$WITH_ROMS" = 1 ] && [ "$N_ROMS" -gt 0 ]; then
    put_roms "$USER_ROMS"
    echo "  dev Pi 5: $USER_ROMS"
fi

echo
if [ ${#SKIPPED[@]} -gt 0 ]; then
    echo "Skipped:"
    for s in "${SKIPPED[@]}"; do echo "  - $s"; done
    exit 1
fi
if [ "$DO_REMOVE" = 0 ]; then
    if [ "$WITH_ROMS" = 1 ] && [ "$N_ROMS" -gt 0 ]; then
        echo "Done. The ROMs went with it; -? lists the exact folder per device."
    else
        echo "Done. No ROMs were copied: put asr_lo.bin, asr_hi.bin and an OS disk image in"
        echo "$ROOT/roms and deploy again, and the plug-in will find them."
    fi
fi
exit 0
