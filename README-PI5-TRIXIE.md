# Raspberry Pi 5 / Debian trixie (aarch64)

This branch (`My_Changes`) builds the ASR-10 emulator on a Raspberry Pi 5 running
Debian trixie, 64-bit. Everything here is additive: the Windows, macOS and x86_64
Linux builds are untouched.

## Build

```
./build-Ensoniq-ASR-10-Emulator.sh --deps     # once, to install the apt packages
./build-Ensoniq-ASR-10-Emulator.sh            # program + CLI + LV2 + VST3
./build-Ensoniq-ASR-10-Emulator.sh --lv2-only # just the LV2: a couple of minutes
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
| `asr10.lv2` | the LV2 instrument, for pi-Stomp, Zynthian, PiPedal and the dev Pi 5 |
| `ASR10.vst3` | the VST3 instrument, bundle folder `Contents/aarch64-linux` |

Nothing in the emulator sources is x86-specific — no SSE intrinsics, no
architecture-dependent code paths. The 68000 core (Musashi), the ES5506 / ES5510 DSP
and the disk handling all compile for aarch64 unchanged.

## What this branch changes

* `lv2/` — **the LV2 instrument** (new): `asr10_lv2.cpp`, `manifest.ttl`, `asr10.ttl`
  and its own `CMakeLists.txt`. See below.
* `build-Ensoniq-ASR-10-Emulator.sh` — the Pi build, `-mcpu=cortex-a76` by default
  (`--pi4` for Cortex-A72, `--generic` for no tuning).
* `deploy-Ensoniq-ASR-10-Emulator.sh` — installs the LV2 on the pi-Stomp, the
  Zynthian, the PiPedal and the dev Pi 5, and the program and VST3 on the dev Pi 5.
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


## The LV2 plug-in

`lv2/` wraps the emulator as an LV2 instrument, which is what the pi-Stomp (MOD-UI),
the Zynthian and the PiPedal can actually load — none of them loads a VST3.

It reuses `plugin/source/asr10_engine.cpp`, the same engine the VST3 uses. That engine
has no Steinberg dependency of its own, so the LV2 builds from the LV2 headers and the
emulator core alone: no SDK download, no VSTGUI, no SDL2. On a Pi 5 it is a couple of
minutes rather than the better part of an hour.

### Ports

| # | Port | |
|---|---|---|
| 0 | `control` | Atom in: MIDI, and `patch:Set` to load a disk image |
| 1 | `notify` | Atom out: the MIDI the ASR-10 sends, and `patch:Set` replies |
| 2, 3 | `in_l`, `in_r` | the sampler input (optional) |
| 4, 5 | `out_l`, `out_r` | main output |
| 6–11 | `aux1_l` … `aux3_r` | the three AUX pairs (optional) |
| 12 | `input_level` | Input Level pot, 0–1, 0.6667 = 0 dB |

An AUX pair counts as active only when the host connects it, and the engine then leaves
it out of the main mix, as the hardware does. Leave them unconnected for plain stereo.

### Loading a disk

The `#floppy` parameter is an `atom:Path`, writable with `patch:Set`, and it is saved
with the host's state along with the whole machine (`state:interface`). So a MOD-UI
pedalboard or a Zynthian snapshot comes back with the same disk and the sampler where
you left it.

### Checked by

`sord_validate` against the LV2 ontologies (0 errors), `lv2ls` / `lv2info`, and
`lv2bench`, which instantiates the plug-in, runs it and cleans it up. The ARM64
workflow does all of that on every push.

### Install

```
./deploy-Ensoniq-ASR-10-Emulator.sh              # all four devices
./deploy-Ensoniq-ASR-10-Emulator.sh --zynthian   # just one
```

`-?` prints the exact path per device. Devices that cannot be reached over ssh are
skipped, the rest still go ahead, and the skips are listed at the end.

### The ROMs

The plug-in looks for `asr_lo.bin`, `asr_hi.bin` and an OS disk image in its own
bundle (`asr10.lv2/roms`), then in `~/.local/share/Ensoniq/ASR10emu/roms` on the
device. Without them it still loads, but stays silent and says so in the host's log.
`deploy ... --with-roms` copies this checkout's `roms/` along with the bundle.

### Not done yet

No GUI. On the Zynthian you get its own generated control page, and on MOD-UI the
generic knob panel. The repo already renders the front panel off screen
(`src/rack_offscreen.cpp`, which the VST3 editor uses), so an X11 GUI for `jalv` and
a MOD GUI for the pi-Stomp are both within reach from here.
