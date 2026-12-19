#!/usr/bin/env bash
# Builds the Ensoniq ASR-10 Emulator on a Raspberry Pi 5 running Debian trixie (aarch64).
# Builds only; it installs nothing. Use deploy-Ensoniq-ASR-10-Emulator.sh for that.
#
#   ./build-Ensoniq-ASR-10-Emulator.sh            program, CLI, LV2 and VST3, for the Pi 5
#   ./build-Ensoniq-ASR-10-Emulator.sh -?         what the arguments do
#
# Output:  build/asr10, build/asr10-cli
#          build-lv2/asr10.lv2            (for pi-Stomp, Zynthian, PiPedal, the dev Pi 5)
#          build-vst/VST3/Release/ASR10.vst3
set -euo pipefail

ROOT=$(cd "$(dirname "$0")" && pwd)
JOBS=${JOBS:-4}
TARGET=pi5
WANT_VST3=1
WANT_APP=1
WANT_LV2=1
BUNDLED_SDL=0
DO_DEPS=0
DO_CLEAN=0
DO_PACKAGE=0
RUN_VALIDATOR=0

usage() {
    cat <<'USAGE'
build-Ensoniq-ASR-10-Emulator.sh - build the ASR-10 emulator on a Raspberry Pi (aarch64)

  (no arguments)   Build everything for the Pi 5: the program (asr10), the command-line
                   version (asr10-cli), the LV2 plug-in (asr10.lv2) and the VST3
                   plug-in (ASR10.vst3).

  --deps           Install the build dependencies with apt first (needs sudo). Debian
                   trixie / Raspberry Pi OS trixie package names.
  --pi4            Build for a Raspberry Pi 4 (Cortex-A72) instead of the Pi 5
                   (Cortex-A76). 64-bit only; the Pi 5 is the default.
  --generic        No -mcpu tuning at all: the result runs on any aarch64 board.
  --app-only       Build only the program and the command-line version.
  --lv2-only       Build only the LV2 plug-in. This is the quick one: the LV2 needs
                   nothing but the LV2 headers and the emulator core.
  --vst3-only      Build only the VST3 plug-in.
  --no-vst3        Everything except the VST3. Much faster: the VST3 is the only
                   part that drags in the Steinberg SDK and VSTGUI.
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
        --app-only) WANT_VST3=0; WANT_LV2=0 ;;
        --lv2-only) WANT_APP=0; WANT_VST3=0 ;;
        --vst3-only) WANT_APP=0; WANT_LV2=0 ;;
        --no-vst3) WANT_VST3=0 ;;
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

if [ "$WANT_LV2" = 1 ]; then
    echo "--- the LV2 plug-in ---"
    cmake -S "$ROOT/lv2" -B "$ROOT/build-lv2" $GEN \
        -DCMAKE_BUILD_TYPE=Release \
        -DCMAKE_C_FLAGS_RELEASE="$CFLAGS_COMMON" \
        -DCMAKE_CXX_FLAGS_RELEASE="$CFLAGS_COMMON"
    cmake --build "$ROOT/build-lv2" -j "$JOBS"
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
[ "$WANT_APP"  = 1 ] && echo "  program:  $ROOT/build/asr10"
[ "$WANT_APP"  = 1 ] && echo "  cli:      $ROOT/build/asr10-cli"
[ "$WANT_LV2"  = 1 ] && echo "  LV2:      $ROOT/build-lv2/asr10.lv2"
if [ "$WANT_VST3" = 1 ]; then
    V=$(find "$ROOT/build-vst" -maxdepth 4 -name "ASR10.vst3" -type d | head -1)
    echo "  VST3:     ${V:-(not found)}"
    [ -n "$V" ] && find "$V" -name "*.so" -printf "  so:       %p\n"
fi
echo
echo "The ROMs and an OS disk image are not in the repository: put them in $ROOT/roms"
echo "before starting the program (see roms/README.txt)."
