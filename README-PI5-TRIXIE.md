# Raspberry Pi 5 / Debian trixie (aarch64)

This branch (`My_Changes`) builds the ASR-10 emulator on a Raspberry Pi 5 running
Debian trixie, 64-bit. Everything here is additive: the Windows, macOS and x86_64
Linux builds are untouched.

## Build

```
./build-Ensoniq-ASR-10-Emulator.sh --deps     # once, to install the apt packages
./build-Ensoniq-ASR-10-Emulator.sh            # program + CLI + VST3
```

`-?` lists every argument. `./deploy-Ensoniq-ASR-10-Emulator.sh` installs the result;
its `-?` also prints where each file goes.

The ROMs and an OS disk image are **not** in the repository. Put `asr_lo.bin`,
`asr_hi.bin` and an OS disk (`.img`, `.hfe`, `.eda` or `.ede`) in `roms/` before you
start the program — see `roms/README.txt`.

## What runs on a Pi 5

| Target | Notes |
|---|---|
| `asr10` | the program, SDL2 front end, ALSA / PulseAudio / JACK through RtAudio |
| `asr10-cli` | the headless runner |
| `ASR10.vst3` | the VST3 instrument, bundle folder `Contents/aarch64-linux` |

Nothing in the emulator sources is x86-specific — no SSE intrinsics, no
architecture-dependent code paths. The 68000 core (Musashi), the ES5506 / ES5510 DSP
and the disk handling all compile for aarch64 unchanged.

## What this branch changes

* `build-Ensoniq-ASR-10-Emulator.sh` — the Pi build, `-mcpu=cortex-a76` by default
  (`--pi4` for Cortex-A72, `--generic` for no tuning).
* `deploy-Ensoniq-ASR-10-Emulator.sh` — installs the program, the menu entry and the
  plug-in on the Pi.
* `installer/linux/package.sh` — the package name follows the architecture
  (`ASR10-Emulator-Linux-aarch64.tar.gz`) instead of always saying `x86_64`.
* `installer/fill-readme.sh`, `installer/linux/README-LINUX.txt` — `%ARCH%` is filled
  in, and the text no longer says the package is for PCs only.
* `.github/workflows/linux-arm64.yml` — the same build on a native ARM runner, so the
  aarch64 build keeps being checked.

## Notes

* **Memory.** The VST3 pulls in the Steinberg SDK, VSTGUI and a static SDL2. On a 4GB
  Pi 5 four parallel jobs can be killed by the OOM killer; `JOBS=2` or `--app-only`
  gets around it. The first VST3 build also clones the SDK, so it takes a while.
* **The VST3 bundle folder.** The Steinberg SDK names it from `uname -m`, so a build
  on the Pi gives `Contents/aarch64-linux` with no help needed. Only a *cross*-build
  from an x86_64 machine mislabels it, and then `CROSS_COMPILE=aarch64-linux-gnu-`
  puts it right.
* **The Steinberg validator** is off by default in the build script (`--validator`
  turns it on): it is slow on a Pi and the build does not need it.
* **ALSA** is what gives the program MIDI in and out. Without `libasound2-dev` the
  build still succeeds, but MIDI is compiled out — `--deps` installs it.
