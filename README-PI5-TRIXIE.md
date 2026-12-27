# Raspberry Pi 5 / Debian trixie (aarch64)

This branch (`My_Changes`) builds the ASR-10 emulator on a Raspberry Pi 5 running
Debian trixie, 64-bit. Everything here is additive: the Windows, macOS and x86_64
Linux builds are untouched.

## Build

```
./build-Ensoniq-ASR-10-Emulator.sh --deps        # once, to install the apt packages
./build-Ensoniq-ASR-10-Emulator.sh               # the LV2 alone (the default)
./build-Ensoniq-ASR-10-Emulator.sh --all         # LV2 + standalone + VST3
./build-Ensoniq-ASR-10-Emulator.sh --standalone  # just the program and the CLI
./build-Ensoniq-ASR-10-Emulator.sh --vst3        # just the VST3
```

**The default build is the LV2 and nothing else** — that is what the pi-Stomp, the
Zynthian and the PiPedal load, and it takes a couple of minutes. The format arguments
combine freely, and naming any one of them drops the LV2 default, so
`--standalone --vst3` builds those two and no LV2. `deploy` takes the same four
arguments and has the same default.

There is **no CLAP**: the repository has no CLAP target at all, so `--clap` is
refused rather than quietly doing nothing.

`-?` lists every argument. `./deploy-Ensoniq-ASR-10-Emulator.sh` installs the result;
its `-?` also prints where each file goes.

The ROMs and an OS disk image are **not** in the repository. Put `asr_lo.bin`,
`asr_hi.bin` and an OS disk (`.img`, `.hfe`, `.eda` or `.ede`) in `roms/` before you
start the program — see `roms/README.txt`.

## What runs on a Pi 5

| Target | Argument | Notes |
|---|---|---|
| `asr10.lv2` | *(default)*, `--lv2` | the LV2 instrument, with the X11 and MOD GUIs |
| `asr10` | `--standalone` | the program, SDL2 front end, ALSA / PulseAudio / JACK via RtAudio |
| `asr10-cli` | `--standalone` | the headless runner |
| `ASR10.vst3` | `--vst3` | the VST3 instrument, bundle folder `Contents/aarch64-linux` |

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
  Pi 5 four parallel jobs can be killed by the OOM killer; `JOBS=2`, or simply not
  asking for `--vst3`, gets around it. The first VST3 build also clones the SDK, so
  it takes a while. The default LV2 build has none of this.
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
| 13, 14 | `volume`, `data` | the two panel sliders |
| 15–54 | the panel buttons | one momentary port each, by its legend (`load`, `enter`, `inst1`…) |
| 55–84 | `disp01`…`disp22`, `annun1`…`annun4`, `ind1`, `ind2`, `disk_led`, `booted` | outputs that carry the display to a GUI |

85 ports in all. They are generated from one table (`lv2/gen_ports.py`) into both the
C++ and the TTL, so the two cannot drift apart.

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
./deploy-Ensoniq-ASR-10-Emulator.sh              # the LV2, to all four devices
./deploy-Ensoniq-ASR-10-Emulator.sh --zynthian   # the LV2, to one device
./deploy-Ensoniq-ASR-10-Emulator.sh --dev-pi5 --all
```

`-?` prints the exact path per device. Devices that cannot be reached over ssh are
skipped, the rest still go ahead, and the skips are listed at the end.

### The ROMs

Put `asr_lo.bin`, `asr_hi.bin` and an OS disk image (`.img`, `.hfe`, `.eda`, `.ede`)
in this checkout's `roms/`. That folder is git-ignored, so they stay yours and never
reach the repository.

Deploy then copies them to where each device looks, without being asked:

| | |
|---|---|
| dev Pi 5 | `~/.lv2/asr10.lv2/roms`, `~/opt/ASR10-Emulator/roms`, the VST3's `Contents/Resources/roms`, and `~/.local/share/Ensoniq/ASR10emu/roms` as the fallback |
| pi-Stomp | `/home/pistomp/.lv2/asr10.lv2/roms` |
| Zynthian | `/zynthian/zynthian-plugins/lv2/asr10.lv2/roms` |
| PiPedal | `/usr/lib/lv2/asr10.lv2/roms` |

The bundle's own `roms/` is what the plug-in finds first, whichever user the host runs
as, because the engine resolves it from the path of the loaded `.so` rather than from
`$HOME` — which matters on the PiPedal and the Zynthian, where the host is a service
and not you.

**A redeploy never deletes ROMs already on a device.** They are carried into the new
bundle, and existing files are not overwritten, so a disk image you keep only on the
Zynthian survives. `--no-roms` skips the copying; it does not remove anything.

Without ROMs the plug-in still loads, but stays silent and says so in the host's log.

### The GUIs

Both of them are the real front panel, not a redrawn one.

**X11 (`asr10_x11ui.so`)** — for `jalv`, Ardour, Carla, and so the Zynthian. It draws
with `RackOffscreen`, the same off-screen renderer the VST3 editor uses, so the
faceplate, the printed legends, the LEDs and the vacuum fluorescent display with its
29 annunciators come out exactly as in the stand-alone program. Buttons, both sliders
and the Input Level knob are live, hit-tested through `RackUI`'s own geometry.

It never touches the machine directly: the plug-in publishes a table of function
pointers (`lv2/asr10_ui_iface.h`) reached through `data-access`, so every call runs
inside the plug-in's `.so`, where the engine's process-wide lock lives. The GUI links
the drawing code and none of the emulator.

The panel is 1870 x 515 units, so at 800 px wide it is 800 x 220 — it fits the Pi's
7-inch 800 x 480 screen with room to spare, and the host can resize it.

**MOD-UI (`modgui/`)** — for the pi-Stomp, and it looks the same, because the
background *is* the panel: `tools/internal_tools/panelshot` renders the faceplate with that same
renderer, and `lv2/gen_modgui.py` lays the hot spots out on the control geometry the
renderer reports. The display is drawn on a canvas with the same 15-segment character
set, the same segment geometry and the same annunciator legends as `src/vfd.cpp`, fed
by the `disp01..disp22` and `annun1..annun4` output ports.

To regenerate either after a panel change:

```
g++ -O2 -o /tmp/panelshot tools/internal_tools/panelshot.cpp src/rack_offscreen.cpp src/rack_ui.cpp \
    src/vfd.cpp src/lcd.cpp src/ui_text.cpp src/panel.cpp -Isrc $(pkg-config --cflags --libs sdl2)
/tmp/panelshot 1400 /tmp/panel.bmp > lv2/modgui/panel.json
convert /tmp/panel.bmp -strip lv2/modgui/panel.png
python3 lv2/gen_modgui.py
```

The X11 GUI has been run headlessly under Xvfb and renders the full panel. The MOD GUI
is generated from the same geometry and its JavaScript is syntax-checked in CI, but
MOD-UI itself is not something the build can exercise — give it a look on the pi-Stomp.
