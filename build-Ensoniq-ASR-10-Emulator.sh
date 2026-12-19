#!/usr/bin/env bash
# Builds the Ensoniq ASR-10 Emulator on a Raspberry Pi 5 running Debian trixie (aarch64).
# Builds only; it installs nothing. Use deploy-Ensoniq-ASR-10-Emulator.sh for that.
#
#   ./build-Ensoniq-ASR-10-Emulator.sh            the LV2 plug-in (the default)
#   ./build-Ensoniq-ASR-10-Emulator.sh --all      LV2 + standalone + VST3
#   ./build-Ensoniq-ASR-10-Emulator.sh -?         what the arguments do
#
# Output:  build-lv2/asr10.lv2            (for pi-Stomp, Zynthian, PiPedal, the dev Pi 5)
#          build/asr10, build/asr10-cli   (--standalone)
#          build-vst/VST3/Release/ASR10.vst3   (--vst3)
set -euo pipefail

ROOT=$(cd "$(dirname "$0")" && pwd)
JOBS=${JOBS:-4}
TARGET=pi5
WANT_LV2=1          # the default build is the LV2 alone
WANT_APP=0
WANT_VST3=0
PICKED=0            # a format argument was given: build exactly what was named
BUNDLED_SDL=0
DO_DEPS=0
DO_CLEAN=0
DO_PACKAGE=0
RUN_VALIDATOR=0

usage() {
    cat <<'USAGE'
build-Ensoniq-ASR-10-Emulator.sh - build the ASR-10 emulator on a Raspberry Pi (aarch64)

  (no arguments)   Build the LV2 plug-in (asr10.lv2) for the Pi 5, and nothing else.
                   That is what the pi-Stomp, the Zynthian and the PiPedal load, and
                   it needs only the LV2 headers and the emulator core, so it is the
                   quick build.

  Formats (combine them freely; naming any one drops the LV2 default):
  --lv2            The LV2 plug-in (asr10.lv2).
  --standalone     The program (asr10) and the command-line version (asr10-cli).
  --vst3           The VST3 plug-in (ASR10.vst3). The slow one: it is the only part
                   that pulls in the Steinberg SDK and VSTGUI.
  --all            All three.
                   There is no CLAP: the repository has no CLAP target at all.

  --deps           Install the build dependencies with apt first (needs sudo). Debian
                   trixie / Raspberry Pi OS trixie package names.
  --pi4            Build for a Raspberry Pi 4 (Cortex-A72) instead of the Pi 5
                   (Cortex-A76). 64-bit only; the Pi 5 is the default.
  --generic        No -mcpu tuning at all: the result runs on any aarch64 board.
  --bundled-sdl    Download SDL2 and link it statically into the program, instead of
                   using the system libsdl2. Slower, but the program then carries its
                   own SDL2.
  --validator      Also run the Steinberg validator over the built plug-in. Off by
                   default because it is slow on a Pi.
  --package        Also pack the result as dist/ASR10-Emulator-Linux-aarch64.tar.gz.
  --clean          Delete the build directories first.
  -j N | JOBS=N    Parallel compiler jobs (default 4). On a 4GB Pi 5 the VST3 build
                   can run out of memory at 4; try JOBS=2 if a job is killed.
  -? | -h | --help This text.

Note: the emulator needs the ASR-10 ROMs and an OS disk image, which are not in the
repository. Put them in roms/ before running the program (see roms/README.txt).
USAGE
}

while [ $# -gt 0 ]; do
    case "$1" in
        --deps) DO_DEPS=1 ;;
        --pi4) TARGET=pi4 ;;
        --generic) TARGET=generic ;;
        --lv2)        [ $PICKED = 0 ] && { WANT_LV2=0; PICKED=1; }; WANT_LV2=1 ;;
        --standalone) [ $PICKED = 0 ] && { WANT_LV2=0; PICKED=1; }; WANT_APP=1 ;;
        --vst3)       [ $PICKED = 0 ] && { WANT_LV2=0; PICKED=1; }; WANT_VST3=1 ;;
        --all)        PICKED=1; WANT_LV2=1; WANT_APP=1; WANT_VST3=1 ;;
        --clap)
            echo "There is no CLAP in this repository: nothing to build for --clap." >&2
            exit 2 ;;
        --bundled-sdl) BUNDLED_SDL=1 ;;
        --validator) RUN_VALIDATOR=1 ;;
        --package) DO_PACKAGE=1 ;;
        --clean) DO_CLEAN=1 ;;
        -j) shift; JOBS=${1:?-j needs a number} ;;
        -\?|-h|--help) usage; exit 0 ;;
        *) echo "Unknown argument: $1" >&2; echo "Try -? for the list." >&2; exit 2 ;;
    esac
    shift
done

ARCH=$(uname -m)
if [ "$ARCH" != aarch64 ]; then
    echo "This script is for 64-bit ARM (aarch64); this machine reports $ARCH." >&2
    echo "On a Pi, a 32-bit userland will not do: install the 64-bit OS." >&2
    exit 1
fi

if [ "$DO_PACKAGE" = 1 ] && { [ "$WANT_APP" != 1 ] || [ "$WANT_VST3" != 1 ]; }; then
    echo "--package packs the program together with the VST3, so it needs both:" >&2
    echo "use --all, or --standalone --vst3, alongside --package." >&2
    exit 2
fi

case "$TARGET" in
    pi5)     TUNE="-mcpu=cortex-a76" ;;
    pi4)     TUNE="-mcpu=cortex-a72" ;;
    generic) TUNE="" ;;
esac

echo "=== ASR-10 emulator: $TARGET (aarch64), $JOBS jobs ==="

if [ "$DO_DEPS" = 1 ]; then
    echo "--- installing build dependencies (apt) ---"
    sudo apt-get update
    sudo apt-get install -y --no-install-recommends \
        build-essential cmake ninja-build pkg-config git lv2-dev \
        libsdl2-dev libasound2-dev libpulse-dev libjack-jackd2-dev \
        libx11-dev libxext-dev libxrandr-dev libxcursor-dev libxi-dev libxss-dev \
        libxinerama-dev libxfixes-dev libxkbcommon-dev libgl1-mesa-dev libegl1-mesa-dev \
        libdbus-1-dev libudev-dev \
        libx11-xcb-dev libxcb-util-dev libxcb-cursor-dev libxcb-xkb-dev \
        libxkbcommon-x11-dev libxcb-keysyms1-dev \
        libfontconfig1-dev libfreetype6-dev libcairo2-dev libpango1.0-dev \
        libgtkmm-3.0-dev libsqlite3-dev libexpat1-dev
fi

GEN=""
command -v ninja >/dev/null 2>&1 && GEN="-G Ninja"

if [ "$DO_CLEAN" = 1 ]; then
    echo "--- removing build directories ---"
    rm -rf "$ROOT/build" "$ROOT/build-vst" "$ROOT/build-lv2"
fi

CFLAGS_COMMON="-O3 $TUNE"

if [ "$WANT_LV2" = 1 ]; then
    echo "--- the LV2 plug-in ---"
    cmake -S "$ROOT/lv2" -B "$ROOT/build-lv2" $GEN \
        -DCMAKE_BUILD_TYPE=Release \
        -DCMAKE_C_FLAGS_RELEASE="$CFLAGS_COMMON" \
        -DCMAKE_CXX_FLAGS_RELEASE="$CFLAGS_COMMON"
    cmake --build "$ROOT/build-lv2" -j "$JOBS"
fi

if [ "$WANT_APP" = 1 ]; then
    echo "--- the program and the command-line version ---"
    cmake -S "$ROOT" -B "$ROOT/build" $GEN \
        -DCMAKE_BUILD_TYPE=Release \
        -DCMAKE_C_FLAGS_RELEASE="$CFLAGS_COMMON" \
        -DCMAKE_CXX_FLAGS_RELEASE="$CFLAGS_COMMON" \
        -DASR10_GUI=ON \
        -DASR10_BUNDLED_SDL=$( [ "$BUNDLED_SDL" = 1 ] && echo ON || echo OFF )
    cmake --build "$ROOT/build" -j "$JOBS" --target asr10 asr10-cli
fi

if [ "$WANT_VST3" = 1 ]; then
    echo "--- the VST3 plug-in (Steinberg SDK and VSTGUI are downloaded on the first run) ---"
    cmake -S "$ROOT/plugin" -B "$ROOT/build-vst" $GEN \
        -DCMAKE_BUILD_TYPE=Release \
        -DCMAKE_C_FLAGS_RELEASE="$CFLAGS_COMMON" \
        -DCMAKE_CXX_FLAGS_RELEASE="$CFLAGS_COMMON" \
        -DSMTG_RUN_VST_VALIDATOR=$( [ "$RUN_VALIDATOR" = 1 ] && echo ON || echo OFF )
    cmake --build "$ROOT/build-vst" -j "$JOBS" --target ASR10
fi

if [ "$DO_PACKAGE" = 1 ]; then
    echo "--- packing ---"
    VST=$(find "$ROOT/build-vst" -maxdepth 4 -name "ASR10.vst3" -type d | head -1)
    ARCH=$ARCH "$ROOT/installer/linux/package.sh" "$ROOT/build" "$VST" "$ROOT/dist"
fi

echo
echo "=== done ==="
[ "$WANT_LV2"  = 1 ] && echo "  LV2:      $ROOT/build-lv2/asr10.lv2"
[ "$WANT_APP"  = 1 ] && echo "  program:  $ROOT/build/asr10"
[ "$WANT_APP"  = 1 ] && echo "  cli:      $ROOT/build/asr10-cli"
if [ "$WANT_VST3" = 1 ]; then
    V=$(find "$ROOT/build-vst" -maxdepth 4 -name "ASR10.vst3" -type d | head -1)
    echo "  VST3:     ${V:-(not found)}"
    [ -n "$V" ] && find "$V" -name "*.so" -printf "  so:       %p\n"
fi
echo
echo "The ROMs are not in the repository. Put the firmware and an OS disk image in"
echo "$ROOT/roms - the emulator takes asr_lo.bin + asr_hi.bin,"
echo "or the original dump names, or an interleaved asr10_rom.bin (see roms/README.txt)."
echo "deploy then copies them to each device on its own; -? says where they land."
