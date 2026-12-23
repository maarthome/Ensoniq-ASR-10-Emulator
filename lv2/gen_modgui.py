#!/usr/bin/env python3
"""Builds the MOD GUI from the real faceplate.

tools/panelshot renders the panel with the same renderer the X11 GUI uses and prints
where every control sits on that image; this turns it into the HTML and CSS, so the MOD
GUI is the actual panel with hot spots on it, not a redrawn one.

    python3 lv2/gen_modgui.py
"""
import json, pathlib, re
from gen_ports import BUTTONS          # symbol <-> panel code, the one table

HERE = pathlib.Path(__file__).parent
G = json.loads((HERE / "modgui" / "panel.json").read_text())
IW, IH = G["image"]["w"], G["image"]["h"]
# A jack is 56px tall on the device and the output side carries nine - eight audio and the
# MIDI - so the faceplate must be at least 9*56 tall or the last ones hang off the panel.
# Scaling the jacks instead does not work: MOD places a plug from measured coordinates, so
# anything that scales the box leaves the plug sitting beside its socket. The pedal is
# enlarged by the same factor in both directions, so the faceplate keeps its proportions
# and every hot spot, lamp and cap follows - all of them are percentages.
JACK_H, N_OUT_JACKS = 56, 9
_need = JACK_H * N_OUT_JACKS + 24      # a little slack, so they are not edge to edge
PED_SCALE = max(1.0, _need / IH)
PED_W, PED_H = round(IW * PED_SCALE), round(IH * PED_SCALE)

PLUGIN_URI = "https://github.com/maarthome/Ensoniq-ASR-10-Emulator#asr10"
BAR = 26          # height of the drawn menu bar, as in the X11 GUI


# The View > Colour list comes from src/display_colours.h so the two GUIs offer the same
# choices in the same order, rather than a copy that drifts.
_ch = (HERE.parent / "src" / "display_colours.h").read_text()
COLOURS = [{"key": k, "name": n, "vfd": "#%06x" % int(v, 16), "accent": "#%06x" % int(a, 16)}
           for k, n, v, a in re.findall(
               r'\{\s*"([a-z]+)",\s*"([^"]+)",\s*0x([0-9a-fA-F]{6}),\s*0x([0-9a-fA-F]{6})\s*\}', _ch)]
assert COLOURS, "no colours parsed from display_colours.h"

def pct(v, total): return round(100.0 * v / total, 4)
code2sym = {code: sym for sym, _, code in BUTTONS}

html = ['<div class="mod-pedal mod-asr10" mod-instance-id="{{{instanceID}}}">',
        '  <div mod-role="drag-handle" class="mod-drag-handle" title="Drag to move"></div>',
        '  <div class="asr10-menubar">',
        '    <div class="asr10-titles"></div>',
        '    <div class="asr10-status"></div>',
        '  </div>',
        '  <div class="asr10-menus"></div>',
        '  <div class="asr10-face">']

# ---- display: a canvas over the glass, drawn from the output ports
d = G["display"]
html.append('    <canvas class="asr10-vfd" width="640" height="154" '
            f'style="left:{pct(d["x"],IW)}%;top:{pct(d["y"],IH)}%;'
            f'width:{pct(d["w"],IW)}%;height:{pct(d["h"],IH)}%"></canvas>')

# ---- panel buttons
for b in G["buttons"]:
    sym = code2sym.get(b["code"])
    if sym is None:
        continue
    html.append(f'    <div class="asr10-btn" data-code="{b["code"]}" '
                f'data-symbol="{sym}" title="{sym}" '
                f'style="left:{pct(b["x"],IW)}%;top:{pct(b["y"],IH)}%;'
                f'width:{pct(b["w"],IW)}%;height:{pct(b["h"],IH)}%"></div>')

# ---- the instrument lamps
#
# src/rack_ui.cpp draws these as led(765.5 + 61.6*i, 512, 14, 8), a centred 14x8 lamp above
# each instrument button, and the buttons themselves as 60.6 wide from x 735.2 + 61.6*i.
# Those are panel units; panel.json is in image pixels, so the scale and offset are worked
# out from the instrument buttons rather than written down, and stay right if the faceplate
# is ever rendered at another size.
_inst = {}
for _b in G["buttons"]:
    _s = code2sym.get(_b["code"], "")
    if re.fullmatch(r"inst[1-8]", _s):
        _inst[int(_s[4:])] = _b
assert len(_inst) == 8, "the eight instrument buttons are needed to place the lamps"
SCALE = (_inst[2]["x"] - _inst[1]["x"]) / 61.6
OFF_X = _inst[1]["x"] - 735.2 * SCALE
OFF_Y = _inst[1]["y"] - 546.0 * SCALE if False else None
# the mode row is at panel y 433 and gives the vertical offset
_mode = min((b for b in G["buttons"] if code2sym.get(b["code"]) == "load"), key=lambda b: b["x"])
OFF_Y = _mode["y"] - 433.0 * SCALE
assert abs(60.6 * SCALE - _inst[1]["w"]) < 0.05, "the scale does not reproduce the button width"

for _i in range(8):
    _cx = (765.5 + 61.6 * _i) * SCALE + OFF_X
    _cy = 512.0 * SCALE + OFF_Y
    _w, _h = 14.0 * SCALE, 8.0 * SCALE
    html.append(f'    <div class="asr10-led" data-led="{_i + 1}" '
                f'style="left:{pct(_cx - _w / 2, IW)}%;top:{pct(_cy - _h / 2, IH)}%;'
                f'width:{pct(_w, IW)}%;height:{pct(_h, IH)}%"></div>')

# ---- sliders and the input knob, where the panel actually has them
#
# These were left off while the hot spots were MOD's own widgets: its default is a
# filmstrip, which needs a sprite sheet and does nothing without one. The GUI handles its
# own input now, so they are real controls again - and Data Entry matters, because it is
# how the machine's file lists are browsed.
# Measured off the faceplate before it was painted out: the cap is 32x26 and the rect in
# panel.json is where its centre travels, which is why the cap is placed by its middle.
CAP_W, CAP_H = 32.0, 26.0
for _sym, _k in (("volume", "volume"), ("data", "data")):
    _r = G[_k]
    html.append(f'    <div class="asr10-slider" data-port="{_sym}" title="{_sym}" '
                f'style="left:{pct(_r["x"],IW)}%;top:{pct(_r["y"],IH)}%;'
                f'width:{pct(_r["w"],IW)}%;height:{pct(_r["h"],IH)}%">'
                f'<div class="asr10-cap" style="'
                f'left:{pct((_r["w"] - CAP_W) / 2, _r["w"])}%;width:{pct(CAP_W, _r["w"])}%;'
                f'height:{pct(CAP_H, _r["h"])}%"></div></div>')
_in = G["input"]
html.append(f'    <div class="asr10-knob" data-port="input_level" title="input level" '
            f'style="left:{pct(_in["cx"] - _in["r"], IW)}%;top:{pct(_in["cy"] - _in["r"], IH)}%;'
            f'width:{pct(2 * _in["r"], IW)}%;height:{pct(2 * _in["r"], IH)}%">'
            f'<div class="asr10-pointer"></div></div>')

_pw = G["power"]
html.append(f'    <div class="asr10-btn asr10-power" data-hold="reset" '
            f'title="power - hold 1s to restart, so the OS rescans the SCSI bus" '
            f'style="left:{pct(_pw["x"],IW)}%;top:{pct(_pw["y"],IH)}%;'
            f'width:{pct(_pw["w"],IW)}%;height:{pct(_pw["h"],IH)}%"></div>')

e = G["eject"]
html.append(f'    <div class="asr10-btn" data-command="eject" title="eject" '
            f'style="left:{pct(e["x"],IW)}%;top:{pct(e["y"],IH)}%;'
            f'width:{pct(e["w"],IW)}%;height:{pct(e["h"],IH)}%"></div>')

html += ['  </div>']

# A MOD pedal is more than a faceplate. Without an element carrying mod-role="drag-handle"
# modgui.js never calls .draggable() at all, so the pedal cannot be moved; without the jack
# elements below there is nothing to wire the plug-in to, so no audio can reach it however
# the ports are declared. MOD fills these three sections from the plug-in's own port list.
html += [
    '  <div class="mod-pedal-input">',
    '    {{#effect.ports.audio.input}}',
    '    <div class="mod-input mod-input-disconnected" title="{{name}}" '
    'mod-role="input-audio-port" mod-port-symbol="{{symbol}}">',
    '      <div class="mod-pedal-input-image"></div>',
    '    </div>',
    '    {{/effect.ports.audio.input}}',
    '    {{#effect.ports.midi.input}}',
    '    <div class="mod-input mod-input-disconnected" title="{{name}}" '
    'mod-role="input-midi-port" mod-port-symbol="{{symbol}}">',
    '      <div class="mod-pedal-input-image"></div>',
    '    </div>',
    '    {{/effect.ports.midi.input}}',
    '  </div>',
    '  <div class="mod-pedal-output">',
    '    {{#effect.ports.audio.output}}',
    '    <div class="mod-output mod-output-disconnected" title="{{name}}" '
    'mod-role="output-audio-port" mod-port-symbol="{{symbol}}">',
    '      <div class="mod-pedal-output-image"></div>',
    '    </div>',
    '    {{/effect.ports.audio.output}}',
    '    {{#effect.ports.midi.output}}',
    '    <div class="mod-output mod-output-disconnected" title="{{name}}" '
    'mod-role="output-midi-port" mod-port-symbol="{{symbol}}">',
    '      <div class="mod-pedal-output-image"></div>',
    '    </div>',
    '    {{/effect.ports.midi.output}}',
    '  </div>',
    '</div>']
(HERE / "modgui" / "asr10.html").write_text("\n".join(html) + "\n")

# The faceplate is rendered with the faders wherever they stood, and that cap is part of
# the picture: drawing a live one over it leaves two caps on the track, one of them stuck.
# The baked cap is painted out here - a fader track is uniform down its length, so a clean
# row of it copied over the cap's rows is exactly what belongs there - and the live cap is
# then the only one.
def _erase_cap(img, r):
    from PIL import Image
    OVER = 22
    x0, y0 = int(r["x"]) - 10, int(r["y"]) - OVER
    x1, y1 = int(r["x"] + r["w"]) + 10, int(r["y"] + r["h"]) + OVER
    x0, y0 = max(0, x0), max(0, y0)
    x1, y1 = min(img.width, x1), min(img.height, y1)
    band = img.crop((x0, y0, x1, y1))
    rows = []
    for yy in range(band.height):
        row = list(band.crop((0, yy, band.width, yy + 1)).convert("L").getdata())
        rows.append((sum(row) / len(row), yy))
    rows.sort()
    clean_y = rows[len(rows) // 2][1]          # the median row: track, not cap
    clean = band.crop((0, clean_y, band.width, clean_y + 1))
    for yy in range(band.height):
        band.paste(clean, (0, yy))
    img.paste(band, (x0, y0))

try:
    from PIL import Image as _Im
    _plate = _Im.open(HERE / "modgui" / "panel.png").convert("RGB")
    for _k in ("volume", "data"):
        _erase_cap(_plate, G[_k])
    # The instrument lamps are lit in the render too, so a live lamp drawn over one leaves
    # the baked colour showing round its edge - red over yellow. They are painted out with
    # the panel colour just above them and the live lamp supplies every state, off included.
    for _i in range(8):
        _cx = (765.5 + 61.6 * _i) * SCALE + OFF_X
        _cy = 512.0 * SCALE + OFF_Y
        _hw, _hh = 14.0 * SCALE / 2 + 11, 8.0 * SCALE / 2 + 11
        _box = (int(_cx - _hw), int(_cy - _hh), int(_cx + _hw) + 1, int(_cy + _hh) + 1)
        # A patch from beside the lamp brings its neighbour's glow with it, so a narrow
        # column is taken from the middle of the gap between two lamps - the darkest place
        # on the row - and tiled across. The panel shades top to bottom, not side to side,
        # so a column repeated sideways matches what was there.
        _gap = int(_cx + 61.6 * SCALE / 2)
        if _gap + 3 > _plate.width: _gap = int(_cx - 61.6 * SCALE / 2)
        _col = _plate.crop((_gap - 2, _box[1], _gap + 3, _box[3]))
        for _x in range(_box[0], _box[2], _col.width):
            _plate.paste(_col, (_x, _box[1]))
    # The knob is drawn with its pointer where the render caught it, so a live pointer over
    # it makes two. Replacing every pixel by the median at its radius does remove it, but a
    # knob face is lit from one side and comes out a flat disc. Only the pointer's own
    # pixels are replaced instead - it is far brighter than the face - and only within the
    # face itself, so the shading survives and the tick marks around the knob are untouched.
    _kn = G["input"]
    _kcx, _kcy, _krr = _kn["cx"], _kn["cy"], _kn["r"] * 0.72
    _bright = 110
    _rings = {}
    for _y in range(int(_kcy - _krr), int(_kcy + _krr) + 1):
        for _x in range(int(_kcx - _krr), int(_kcx + _krr) + 1):
            if ((_x - _kcx) ** 2 + (_y - _kcy) ** 2) ** 0.5 <= _krr:
                _p = _plate.getpixel((_x, _y))
                if sum(_p) / 3 < _bright:
                    _rings.setdefault(int(((_x - _kcx) ** 2 + (_y - _kcy) ** 2) ** 0.5), []).append(_p)
    _med = {_k3: tuple(sorted(_c[_i] for _c in _v)[len(_v) // 2] for _i in range(3))
            for _k3, _v in _rings.items() if _v}
    for _y in range(int(_kcy - _krr), int(_kcy + _krr) + 1):
        for _x in range(int(_kcx - _krr), int(_kcx + _krr) + 1):
            _d = ((_x - _kcx) ** 2 + (_y - _kcy) ** 2) ** 0.5
            if _d <= _krr and sum(_plate.getpixel((_x, _y))) / 3 >= _bright and int(_d) in _med:
                _plate.putpixel((_x, _y), _med[int(_d)])

    _capless = HERE / "modgui" / ".panel-capless.png"
    _plate.save(_capless)
    _PANEL_SRC = _capless
    print("faders painted out of the faceplate")
except Exception as _e:                        # without Pillow the old picture is used
    _PANEL_SRC = HERE / "modgui" / "panel.png"
    print(f"could not paint out the faders ({_e}); the baked caps will show")

# The faceplate goes into the stylesheet as a data URI. MOD serves the stylesheet itself,
# so there is no resource URL to resolve and nothing to get wrong - two attempts at guessing
# how the GUI should reach panel.png both ended with a transparent panel. Quantised to 256
# colours first: visually identical on this artwork, a third of the bytes.
import base64, subprocess, tempfile, os
_png = _PANEL_SRC
_small = os.path.join(tempfile.gettempdir(), "asr10_panel_q.png")
try:
    subprocess.run(["convert", str(_png), "-strip", "-colors", "256", "PNG8:" + _small],
                   check=True, capture_output=True)
    _data = pathlib.Path(_small).read_bytes()
except Exception:
    _data = _png.read_bytes()
PANEL_B64 = base64.b64encode(_data).decode()
print(f"faceplate embedded: {len(_data)} bytes -> {len(PANEL_B64)} base64")

css = f""".mod-asr10 {{ position: relative; width: {PED_W}px; height: {PED_H + BAR}px; }}
/* NOTE: .asr10-face must not set a z-index. It would become a stacking context, and the
   controls inside it could then never rise above this handle whatever their own z-index:
   the handle would take every press and the panel would be one big move cursor.

   The handle covers the whole pedal but lies under everything that can be clicked, so a
   press on a button, a menu or a jack reaches that and a press anywhere else - bare
   faceplate, the empty part of the menu bar - starts a drag. jQuery UI decides by what
   the press landed on, so the stacking order is what separates the two. Without an
   element carrying mod-role=drag-handle modgui.js never makes the pedal draggable. */
.mod-asr10 .mod-drag-handle {{
    position: absolute; inset: 0; cursor: move; z-index: 1;
}}
/* the bar is drawn above the handle but lets presses through to it; its titles take
   their own presses back */
.mod-asr10 .asr10-menubar {{ pointer-events: none; }}
.mod-asr10 .asr10-title {{ pointer-events: auto; }}
/* Jacks down the two side bezels, clear of the panel's own controls. */
/* Inputs down the left edge, outputs down the right. There are nine on the output side -
   eight audio and the MIDI - and stacked at their natural height that column is taller
   than the pedal, so centring it pushed the top jacks off the panel and out over the
   pedalboard. They are spread down the height of the faceplate instead, which fits
   whatever number of ports the plug-in ends up with. */
.mod-asr10 .mod-pedal-input,
.mod-asr10 .mod-pedal-output {{
    position: absolute; top: {BAR}px; bottom: 0; z-index: 6;
    display: flex; flex-direction: column; justify-content: space-evenly;
}}
.mod-asr10 .mod-pedal-input  {{ left: 0;  align-items: flex-start; }}
.mod-asr10 .mod-pedal-output {{ right: 0; align-items: flex-end; }}
.mod-asr10 .mod-input,
.mod-asr10 .mod-output {{ display: block; margin: 0; flex: 0 0 auto; }}


/* ---- the menu bar: File View Settings OEX Floppy SCSI States, as the X11 GUI draws it */
.mod-asr10 .asr10-menubar {{
    position: absolute; left: 0; top: 0; width: 100%; height: {BAR}px;
    background: linear-gradient(#303338, #212429); border-bottom: 1px solid #14161a;
    font: 12px/{BAR}px "DejaVu Sans", "Liberation Sans", Arial, sans-serif;
    color: #d6d9dd; user-select: none; overflow: hidden; z-index: 20;
}}
.mod-asr10 .asr10-titles {{ position: absolute; left: 6px; top: 0; white-space: nowrap; z-index: 2; }}
.mod-asr10 .asr10-title {{
    display: inline-block; padding: 0 10px; height: {BAR}px; cursor: default;
}}
.mod-asr10 .asr10-title:hover, .mod-asr10 .asr10-title.open {{ background: #3f8fd0; color: #fff; }}
/* Fast disk access is a setting worth seeing without opening a menu: it makes loading
   quick and can xrun a busy graph, so it should not be possible to leave it on by
   accident. Clicking it turns it off. */
.mod-asr10 .asr10-fast {{
    display: inline-block; margin-left: 16px; padding: 0 8px; height: {BAR - 8}px;
    line-height: {BAR - 8}px; margin-top: 4px; vertical-align: top;
    border: 1px solid #a8761a; border-radius: 3px;
    background: #4a3410; color: #ffc020; font-size: 10px; letter-spacing: .6px;
    cursor: pointer; pointer-events: auto;
}}
.mod-asr10 .asr10-fast:hover {{ background: #6a4a16; color: #ffdd77; }}
/* what is loaded: the floppy and each SCSI ID, built like the fast disk marker */
.mod-asr10 .asr10-chip {{
    display: inline-block; margin-left: 8px; padding: 0 8px; height: {BAR - 8}px;
    line-height: {BAR - 8}px; margin-top: 4px; vertical-align: top;
    border: 1px solid #3a3e44; border-radius: 3px;
    background: #24272b; color: #aeb3b8; font-size: 10px; letter-spacing: .4px;
    cursor: pointer; pointer-events: auto; max-width: 190px; overflow: hidden;
    text-overflow: ellipsis; white-space: nowrap;
}}
.mod-asr10 .asr10-chip b {{ color: #93d2f5; font-weight: normal; }}
.mod-asr10 .asr10-chip:hover {{ background: #2f343a; color: #e6f2fb; }}
.mod-asr10 .asr10-status {{
    position: absolute; right: 10px; top: 0; max-width: 46%; overflow: hidden;
    text-overflow: ellipsis; white-space: nowrap; color: #93d2f5; z-index: 2; pointer-events: none;
}}
/* the pull-downs live outside the bar so they are not clipped by its overflow */
.mod-asr10 .asr10-menus {{ position: absolute; left: 0; top: 0; width: 100%; height: 0; z-index: 30; }}
.mod-asr10 .asr10-menu {{
    position: absolute; top: {BAR}px; min-width: 150px; padding: 4px 0;
    background: #272a2f; border: 1px solid #14161a; box-shadow: 0 6px 18px rgba(0,0,0,.55);
    font: 12px/20px "DejaVu Sans", "Liberation Sans", Arial, sans-serif; color: #d6d9dd;
}}
.mod-asr10 .asr10-item {{ position: relative; padding: 2px 26px 2px 24px; cursor: default; white-space: nowrap; }}
.mod-asr10 .asr10-item:hover {{ background: #3f8fd0; color: #fff; }}
.mod-asr10 .asr10-item.disabled {{ color: #7c8085; }}
.mod-asr10 .asr10-item.disabled:hover {{ background: none; color: #7c8085; }}
.mod-asr10 .asr10-sep {{ height: 1px; margin: 4px 8px; background: #3a3e44; }}
.mod-asr10 .asr10-check {{ position: absolute; left: 8px; }}
.mod-asr10 .asr10-arrow {{ position: absolute; right: 8px; }}
.mod-asr10 .asr10-sub {{ position: absolute; left: 100%; top: -5px; }}

/* ---- the disk library and the SCSI page, the two drawn pages the X11 GUI has */
.mod-asr10 .asr10-dialog {{
    position: absolute; left: 50%; top: {BAR + 24}px; width: 760px; max-height: {IH - 60}px;
    transform: translateX(-50%); display: flex; flex-direction: column;
    background: #232629; border: 1px solid #0e1013; box-shadow: 0 10px 34px rgba(0,0,0,.6);
    font: 12px/18px "DejaVu Sans", "Liberation Sans", Arial, sans-serif; color: #d6d9dd; z-index: 40;
}}
.mod-asr10 .asr10-dialog h2 {{
    margin: 0; padding: 7px 10px; font-size: 13px; font-weight: normal;
    background: linear-gradient(#303338, #262a2e); border-bottom: 1px solid #14161a;
}}
.mod-asr10 .asr10-dialog .asr10-close {{ float: right; cursor: pointer; padding: 0 4px; }}
.mod-asr10 .asr10-dialog .asr10-close:hover {{ color: #fff; }}
.mod-asr10 .asr10-body {{ overflow: auto; padding: 6px 0; }}
.mod-asr10 .asr10-row {{ padding: 3px 10px; cursor: pointer; display: flex; gap: 10px; }}
.mod-asr10 .asr10-row:hover {{ background: #3f8fd0; color: #fff; }}
.mod-asr10 .asr10-row .asr10-sz {{ margin-left: auto; color: #8d9298; }}
.mod-asr10 .asr10-row:hover .asr10-sz {{ color: #e6f2fb; }}
.mod-asr10 .asr10-foot {{ padding: 6px 10px; border-top: 1px solid #14161a; display: flex; gap: 8px; }}
.mod-asr10 .asr10-foot input {{
    flex: 1; background: #1a1c1f; border: 1px solid #3a3e44; color: #d6d9dd; padding: 3px 6px;
}}
.mod-asr10 .asr10-foot button {{
    background: #3a3e44; border: 1px solid #14161a; color: #d6d9dd; padding: 3px 10px; cursor: pointer;
}}
.mod-asr10 .asr10-foot button:hover {{ background: #3f8fd0; color: #fff; }}
.mod-asr10 .asr10-id {{ width: 44px; color: #93d2f5; }}
.mod-asr10 .asr10-kind {{ width: 34px; color: #8d9298; font-size: 10px; align-self: center; }}
.mod-asr10 .asr10-row:hover .asr10-kind {{ color: #e6f2fb; }}
.mod-asr10 .asr10-empty {{ padding: 14px 12px; color: #8d9298; }}

.mod-asr10 .asr10-face {{
    position: absolute; left: 0; right: 0; bottom: 0; top: {BAR}px;
    pointer-events: none;
    background-repeat: no-repeat;
    background-position: center;
    background-size: 100% 100%;
    background-image: url(data:image/png;base64,{PANEL_B64});
}}
.mod-asr10 .asr10-vfd {{ position: absolute; pointer-events: none; z-index: 2; }}
.mod-asr10 .asr10-btn {{
    position: absolute; cursor: pointer; border-radius: 2px; z-index: 2; pointer-events: auto;
    background: rgba(255,255,255,0); transition: background .06s linear;
}}
.mod-asr10 .asr10-btn:hover  {{ background: rgba(255,255,255,0.10); }}
/* The lamps above Instrument 1-8. Dark when off, and the two lit colours are the ones
   src/rack_ui.cpp uses, so the two GUIs agree: 0xff2a1a loaded, 0xffc020 selected. */
.mod-asr10 .asr10-led {{
    position: absolute; border-radius: 1px; pointer-events: none; z-index: 2;
    background: #241a17;
    box-shadow: inset 0 1px 1px rgba(0,0,0,.6);
}}
.mod-asr10 .asr10-led.lit-load {{
    background: #ff2a1a; box-shadow: 0 0 6px 1px rgba(255,42,26,0.75);
}}
.mod-asr10 .asr10-led.lit-sel {{
    background: #ffc020; box-shadow: 0 0 6px 1px rgba(255,192,32,0.75);
}}
.mod-asr10 .asr10-btn.held   {{ background: rgba(0,0,0,0.45); box-shadow: inset 0 1px 2px rgba(0,0,0,.6); }}
.mod-asr10 .asr10-slider {{ position: absolute; cursor: ns-resize; z-index: 2; pointer-events: auto; }}
.mod-asr10 .asr10-slider .asr10-cap {{
    position: absolute; border-radius: 2px; pointer-events: none;
    /* placed by its middle, because the track rect is where the cap's centre travels */
    transform: translateY(-50%);
    background: linear-gradient(#55575c, #2e3034);
    border: 1px solid #16181b; box-shadow: 0 1px 2px rgba(0,0,0,.5);
}}
.mod-asr10 .asr10-slider .asr10-cap::after {{
    content: ''; position: absolute; left: 12%; right: 12%; top: 50%; height: 2px;
    margin-top: -1px; background: #e8e8e8; border-radius: 1px;
}}
.mod-asr10 .asr10-knob {{
    position: absolute; cursor: ns-resize; border-radius: 50%;
    z-index: 2; pointer-events: auto;
}}
/* The pointer the artwork used to carry, drawn live now that it has been painted out of
   the faceplate. It sweeps the same arc the tick marks describe. */
.mod-asr10 .asr10-knob .asr10-pointer {{
    position: absolute; left: 50%; top: 16%; width: 2px; height: 34%;
    margin-left: -1px; background: #e8eaec; border-radius: 1px;
    transform-origin: 50% 100%; pointer-events: none;
}}
"""
(HERE / "modgui" / "asr10.css").write_text(css)
print(f"modgui: {sum(1 for b in G['buttons'] if b['code'] in code2sym)} buttons, "
      f"2 sliders, 1 knob, 1 display, over a {IW}x{IH} faceplate")

# ---------------------------------------------------------------- the display, in JavaScript
import re
ART = (HERE / ".." / "src" / "vfd_art.h").read_text()

m = re.search(r"VFD_CHARSET\[64\] = \{(.*?)\};", ART, re.S)
charset = [int(x, 16) for x in re.findall(r"0x([0-9a-fA-F]{4})", m.group(1))]
assert len(charset) == 64, len(charset)

legs = []
for t, g, idx, x, y, w, h in re.findall(
        r'\{ "([^"]*)", (\d+), (0x[0-9a-f]+), ([\d.]+)f, ([\d.]+)f, ([\d.]+)f, ([\d.]+)f',
        ART):
    legs.append({"t": t, "g": int(g), "i": int(idx, 16),
                 "x": float(x), "y": float(y), "w": float(w), "h": float(h)})
assert len(legs) == 29, len(legs)

js = """// Generated by lv2/gen_modgui.py - do not edit by hand.
//
// Draws the ASR-10 vacuum fluorescent display on a canvas over the faceplate: the same
// 15-segment character set, the same segment geometry and the same 29 annunciator legends
// the native renderer uses (src/vfd.cpp, src/vfd_art.h), so the MOD GUI's display matches
// the X11 one. The characters arrive on the disp01..disp22 output ports, the annunciators
// packed two bits per legend on annun1..annun4.

function (event, funcs) {
  // MOD reads this file as a single function expression, so everything has to live
  // inside it: a top-level statement before the function makes the whole file fail to
  // evaluate, and then none of this runs at all. The drawing module is built once and
  // kept on window.
  var ASR10 = window.__asr10_modgui || (window.__asr10_modgui = (function () {
  var CHARSET = %(charset)s;
  var LEGENDS = %(legends)s;
  // glass and glyph metrics, from src/vfd.cpp
  var GLASS_W = 590, GLASS_H = 118, X0 = 14, LY = 9, CY = 83, PITCH = 26;
  var GW = 13.4, GH = 21.5, SLANT = 0.11, T = 1.8;
  var L = T / 2, R = GW - T / 2, TT = T / 2, B = GH - T / 2, M = GH / 2, C = GW / 2;
  var LIT = '#39c6f0', GHOST = 'rgba(57,198,240,0.13)';
  function lit(st)   { return (st && st.lit)   || LIT; }
  function ghost(st) { return (st && st.ghost) || GHOST; }

  function shear(p) { return { x: p.x + (GH - p.y) * SLANT, y: p.y }; }
  // a bar with pointed ends, shortened by gap, exactly as vfd.cpp builds it
  function bar(p, q, t, gap) {
    var dx = q.x - p.x, dy = q.y - p.y, len = Math.sqrt(dx * dx + dy * dy);
    dx /= len; dy /= len;
    var nx = -dy, ny = dx, h = t / 2;
    var a = { x: p.x + dx * gap, y: p.y + dy * gap }, b = { x: q.x - dx * gap, y: q.y - dy * gap };
    return [a, { x: a.x + dx * h + nx * h, y: a.y + dy * h + ny * h },
            { x: b.x - dx * h + nx * h, y: b.y - dy * h + ny * h }, b,
            { x: b.x - dx * h - nx * h, y: b.y - dy * h - ny * h },
            { x: a.x + dx * h - nx * h, y: a.y + dy * h - ny * h }].map(shear);
  }
  var g = 0.45, gd = 1.6, td = 1.55;
  var SEGS = [
    bar({x:L,y:TT},{x:R,y:TT},T,g), bar({x:R,y:TT},{x:R,y:M},T,g), bar({x:R,y:M},{x:R,y:B},T,g),
    bar({x:L,y:B},{x:R,y:B},T,g),   bar({x:L,y:M},{x:L,y:B},T,g),  bar({x:L,y:TT},{x:L,y:M},T,g),
    bar({x:L,y:M},{x:C,y:M},T,g),   bar({x:C,y:M},{x:R,y:M},T,g),
    bar({x:L,y:TT},{x:C,y:M},td,gd),bar({x:C,y:TT},{x:C,y:M},T,g), bar({x:R,y:TT},{x:C,y:M},td,gd),
    bar({x:C,y:M},{x:L,y:B},td,gd), bar({x:C,y:M},{x:C,y:B},T,g),  bar({x:C,y:M},{x:R,y:B},td,gd)
  ];

  function poly(ctx, p, ox, oy) {
    ctx.beginPath();
    ctx.moveTo(ox + p[0].x, oy + p[0].y);
    for (var i = 1; i < p.length; i++) ctx.lineTo(ox + p[i].x, oy + p[i].y);
    ctx.closePath(); ctx.fill();
  }

  function draw(canvas, st) {
    var ctx = canvas.getContext('2d');
    if (!ctx) return;
    var s = canvas.width / GLASS_W;
    ctx.setTransform(s, 0, 0, s, 0, 0);
    ctx.clearRect(0, 0, GLASS_W, GLASS_H);
    ctx.fillStyle = '#040708';
    ctx.fillRect(0, 0, GLASS_W, GLASS_H);

    // annunciators
    ctx.textBaseline = 'top';
    for (var i = 0; i < LEGENDS.length; i++) {
      var l = LEGENDS[i];
      var v = st.annun[l.g * 16 + l.i] | 0;
      var on = v === 1 || (v === 2 && st.blink);
      ctx.fillStyle = on ? lit(st) : ghost(st);
      ctx.font = 'bold ' + l.h + 'px "DejaVu Sans Condensed", "Arial Narrow", sans-serif';
      ctx.save();
      ctx.translate(X0 + l.x, LY + l.y);
      ctx.scale(l.w / Math.max(1, ctx.measureText(l.t).width), 1);
      ctx.fillText(l.t, 0, 0);
      ctx.restore();
    }

    // the 22 characters
    for (var c = 0; c < 22; c++) {
      var code = st.chars[c] | 0;
      var at = (st.attr && st.attr[c]) | 0;
      var mask = (code >= 0x20 && code < 0x60) ? CHARSET[code - 0x20] : 0;
      // blinking text goes dark while the blinking legends are lit, as in src/vfd.cpp
      if ((at & 4) && !st.blink) mask = 0;
      var ox = X0 + c * PITCH, oy = CY;
      for (var n = 0; n < 14; n++) {
        ctx.fillStyle = (mask & (1 << n)) ? lit(st) : ghost(st);
        poly(ctx, SEGS[n], ox, oy - GH + 2);
      }
      // The underline segment: the edit cursor that shows where a character will be
      // typed, and the underline and marked attributes. src/vfd.cpp lights it for
      // attr & 11 and places it just under the glyph box.
      ctx.fillStyle = (at & 11) ? lit(st) : ghost(st);
      ctx.fillRect(ox - 0.4, oy - GH + 2 + 24.5, GW + 2.8, 1.4);
    }
  }
  return { draw: draw, GLASS_W: GLASS_W, GLASS_H: GLASS_H };
  })());


  // ---------------------------------------------------------------- the menu bar
  //
  // The same seven menus the X11 GUI draws, with the same items in the same order
  // (lv2/asr10_x11ui.cpp build_menus). What differs is how an item acts: the X11 GUI calls
  // the plug-in directly and opens zenity for a file, neither of which a web page can do,
  // so anything touching the device's disk goes over patch messages and the file dialogs
  // are drawn here, filled from the listings the plug-in sends back.
  var MENU = window.__asr10_menubar || (window.__asr10_menubar = (function () {
    var URI = '%(uri)s';
    var COLOURS = %(colours)s;
    var seq = 0;

    function esc(t) {
      return String(t).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
    }
    // Every command carries a counter because the host drops a patch:Set whose value equals
    // the one it already holds - without it, the same menu item would only ever work once.
    function cmd(f, text)       { f.patch_set(URI + '#command', 's', text + '|' + (++seq)); }
    function prop(f, name, val) { f.patch_set(URI + '#' + name, 's', val); }

    function size(n) {
      n = parseInt(n, 10) || 0;
      if (n >= 1048576) return (n / 1048576).toFixed(1) + ' MB';
      if (n >= 1024)    return Math.round(n / 1024) + ' kB';
      return n + ' B';
    }
    function rows(text) {
      var out = [];
      String(text || '').split('\\n').forEach(function (line) {
        if (!line) return;
        var f = line.split('\\t');
        if (f.length >= 2) out.push({ name: f[0], path: f[1], size: f[2] || 0, kind: f[3] || '' });
      });
      return out;
    }

    function build(m, f) {
      var slots = m.slots || '00000000';
      var colours = COLOURS.map(function (c, i) {
        return { label: c.name, check: i === m.colour, act: function () { m.colour = i; } };
      });
      var save = [], load = [];
      for (var i = 0; i < 8; i++) (function (i) {
        var used = slots.charAt(i) === '1';
        save.push({ label: 'Slot ' + (i + 1) + (used ? '  (in use)' : ''),
                    act: function () { cmd(f, 'stateSave:' + i); } });
        load.push({ label: 'Slot ' + (i + 1) + (used ? '' : '  (empty)'), disabled: !used,
                    act: function () { cmd(f, 'stateLoad:' + i); } });
      })(i);

      return [
        { title: 'File', items: [
          { label: 'Open Disk...', act: function () { m.dialog = 'floppy'; } },
          { label: 'Save Disk',    act: function () { cmd(f, 'saveDisk'); } },
          { label: 'Eject Disk',   act: function () { cmd(f, 'eject'); } },
          { sep: true },
          { label: 'Reset',        act: function () { cmd(f, 'reset'); } } ] },
        { title: 'View', items: [
          { label: 'Screen: VFD', check: !m.lcd, act: function () { m.lcd = false; } },
          { label: 'Screen: LCD', check: !!m.lcd, act: function () { m.lcd = true; } },
          { sep: true },
          { label: 'Colour', sub: colours } ] },
        { title: 'Settings', items: [
          { label: "Audio device and buffer: the host's", disabled: true },
          { sep: true },
          // Off by default: it runs the machine ahead inside the audio callback, which
          // overruns the block and xruns a shared graph. On, a disk load is far quicker.
          { label: 'Fast disk access (can cause xruns)', check: !!m.fastDisk,
            act: function () { f.set_port_value('fast_disk', m.fastDisk ? 0 : 1); } },
          { sep: true },
          { label: 'Reload settings from the app',
            act: function () { cmd(f, 'reloadSettings'); } } ] },
        { title: 'OEX', items: [
          { label: 'Output Expander', disabled: true },
          { sep: true },
          { label: "Aux 1-3 follow the host's", disabled: true },
          { label: 'connections to the aux ports', disabled: true } ] },
        { title: 'Floppy', items: [
          { label: 'Disk Library...',  act: function () { m.dialog = 'floppy'; cmd(f, 'rescanFloppies'); } },
          { label: 'Choose Folder...', act: function () { m.dialog = 'floppyDir'; } } ] },
        { title: 'SCSI', items: [
          { label: 'SCSI Drives...',   act: function () { m.dialog = 'scsi'; cmd(f, 'rescanDrives'); } },
          { label: 'Choose Folder...', act: function () { m.dialog = 'driveDir'; } },
          { label: 'Choose Drive Library...', act: function () { m.dialog = 'driveDir'; } },
          { sep: true },
          { label: 'New Drive Image...', act: function () { m.dialog = 'newdrive'; } } ] },
        { title: 'States', items: [
          { label: 'Save State', sub: save },
          { label: 'Load State', sub: load },
          { sep: true },
          // a page cannot open a file manager on the device, so it shows where the slots are
          { label: 'Open States Folder',
            act: function () { m.status = m.dirs.state || 'The states folder is not known yet'; } } ] }
      ];
    }
    return { build: build, esc: esc, rows: rows, size: size, cmd: cmd, prop: prop,
             COLOURS: COLOURS };
  })());

  var st = event.icon.data('asr10');
  if (!st) {
    st = { chars: new Array(22).fill(32), annun: new Array(32).fill(0), blink: true,
           vals: {},
           menu: { colour: 0, lcd: false, open: -1, dialog: '', status: '',
                   dirs: {}, floppy: [], drives: [], bus: [], slots: '00000000' } };
    event.icon.data('asr10', st);
  }
  var canvas = event.icon.find('.asr10-vfd')[0];
  var icon = event.icon;
  var m = st.menu;
  st.funcs = funcs;

  // the display follows View > Colour, and View > Screen picks the VFD or the LCD's purple
  function paint() {
    var c = MENU.COLOURS[m.colour] || MENU.COLOURS[0];
    var hex = m.lcd ? '#c89bff' : c.vfd;
    var n = parseInt(hex.slice(1), 16);
    st.lit = hex;
    st.ghost = 'rgba(' + ((n >> 16) & 255) + ',' + ((n >> 8) & 255) + ',' + (n & 255) + ',0.13)';
    if (canvas) ASR10.draw(canvas, st);
  }

  function close() { m.open = -1; m.dialog = ''; render(); }

  // Instrument 1-8 light red when a sound is loaded and green when it is the one being
  // played, and either can blink: Panel::ind[0..7] is the red state and ind[8..15] the
  // selected one, each 0 off, 1 on, 2 blinking. The faceplate is drawn unlit, so the
  // state is painted over the button here, as the native renderer does.
  function paintLeds() {
    if (!st.ind) return;
    for (var i = 0; i < 8; i++) {
      var el = icon.find('.asr10-led[data-led="' + (i + 1) + '"]');
      if (!el.length) continue;
      var red = st.ind[i] | 0, sel = st.ind[8 + i] | 0;
      // a blinking lamp is lit while the display's blinking legends are dark, as on the ASR
      var on = function (v) { return v === 1 || (v === 2 && !st.blink); };
      // selected wins: an instrument being played is a loaded one too
      el.toggleClass('lit-sel', on(sel))
        .toggleClass('lit-load', !on(sel) && on(red));
    }
  }

  // The panel's own buttons. They are bound here rather than left to MOD's switch widget,
  // which sets a trigger port to its maximum on mouse down and never puts it back: the
  // press after that is no change at all and is thrown away, so a button works once and
  // then seems dead until something happens to reset it. Press and release go out as
  // ordered events on the atom port instead, which cannot be missed or coalesced.
  function bindButtons() {
    var f = st.funcs;
    icon.find('.asr10-btn').each(function () {
      var el = $(this);
      if (el.data('asr10bound')) return;
      el.data('asr10bound', true);
      var code = el.attr('data-code');
      var once = el.attr('data-command');

      var hold = el.attr('data-hold');
      var timer = null;
      var up = function () {
        $(document).off('mouseup.asr10 touchend.asr10');
        el.removeClass('held');
        if (timer) { clearTimeout(timer); timer = null; }
        if (code != null) MENU.cmd(st.funcs, 'btn:' + code + ':0');
      };
      var down = function (e) {
        e.preventDefault();
        el.addClass('held');
        if (hold != null) {
          // the real panel wants the switch held; a tap must not restart the machine
          timer = setTimeout(function () {
            timer = null;
            MENU.cmd(st.funcs, hold);
            m.status = 'Restarting - the OS will look at the SCSI bus again';
            render();
          }, 1000);
        }
        else if (once != null) MENU.cmd(st.funcs, once);
        else if (code != null) MENU.cmd(st.funcs, 'btn:' + code + ':1');
        $(document).on('mouseup.asr10 touchend.asr10', up);
      };
      el.on('mousedown', down).on('touchstart', down);
    });

    // Volume and Data Entry ride their track; Input Level is a knob turned by dragging up
    // and down. All three are plain 0..1 control ports, so they are set directly rather
    // than through the atom port: a continuous control sends a stream of differing values,
    // so the host's drop-the-same-value rule never bites.
    icon.find('.asr10-slider, .asr10-knob').each(function () {
      var el = $(this);
      if (el.data('asr10bound')) return;
      el.data('asr10bound', true);
      var port = el.attr('data-port');
      var knob = el.hasClass('asr10-knob');
      var startY = 0, startV = 0;

      var set = function (v) {
        v = Math.max(0, Math.min(1, v));
        st.vals[port] = v;
        f.set_port_value(port, v);
        showControl(port, v);
      };
      var move = function (e) {
        var pt = e.touches ? e.touches[0] : (e.originalEvent && e.originalEvent.touches
                 ? e.originalEvent.touches[0] : e);
        if (knob) set(startV + (startY - pt.clientY) / 120);
        else {
          var r = el[0].getBoundingClientRect();
          set(r.height ? (r.bottom - pt.clientY) / r.height : 0);   // the top of the track is 1
        }
      };
      var up = function () { $(document).off('mousemove.asr10s mouseup.asr10s touchmove.asr10s touchend.asr10s'); };
      var down = function (e) {
        e.preventDefault(); e.stopPropagation();
        var pt = e.touches ? e.touches[0] : (e.originalEvent && e.originalEvent.touches
                 ? e.originalEvent.touches[0] : e);
        startY = pt.clientY;
        startV = st.vals[port] || 0;
        if (!knob) move(e);                 // a slider jumps to where it was pressed
        $(document).on('mousemove.asr10s touchmove.asr10s', move)
                   .on('mouseup.asr10s touchend.asr10s', up);
      };
      el.on('mousedown', down).on('touchstart', down);
    });
  }

  // where the cap sits, and which way the pointer faces
  function showControl(port, v) {
    var el = icon.find('[data-port="' + port + '"]');
    if (!el.length) return;
    if (el.hasClass('asr10-knob'))
      el.find('.asr10-pointer').css('transform', 'rotate(' + (-140 + 280 * v) + 'deg)');
    else
      el.find('.asr10-cap').css('top', ((1 - v) * 100) + '%%');
  }

  function render() {
    var f = st.funcs;
    var menus = MENU.build(m, f);

    var titles = icon.find('.asr10-titles').empty();
    menus.forEach(function (menu, i) {
      $('<div class="asr10-title"></div>').text(menu.title)
        .toggleClass('open', m.open === i)
        .on('mousedown', function (e) {
          e.preventDefault(); e.stopPropagation();
          m.open = (m.open === i) ? -1 : i;
          render();
        })
        .on('mouseenter', function () { if (m.open >= 0 && m.open !== i) { m.open = i; render(); } })
        .appendTo(titles);
    });
    if (m.fastDisk) {
      $('<div class="asr10-fast"></div>')
        .text('FAST DISK')
        .attr('title', 'Fast disk access is on - loading is quicker, but a busy graph may xrun. Click to turn it off.')
        .on('mousedown', function (e) {
          e.preventDefault(); e.stopPropagation();
          f.set_port_value('fast_disk', 0);
        })
        .appendTo(titles);
    }
    // The device the machine itself is using - the floppy, or the SCSI ID it last
    // addressed - with what is in it. Clicking it opens the page that device belongs to.
    (function () {
      var short = function (path) {
        var n = String(path || '').split('/').pop().replace(/\\.[^.]*$/, '');
        return n.length > 18 ? n.slice(0, 17) + '\\u2026' : n;
      };
      var tag, path, page;
      if (m.cur === 'fd') {
        tag = 'FLOPPY'; path = m.floppy_in || ''; page = 'floppy';
      } else if (m.cur !== '' && m.cur != null) {
        var id = parseInt(m.cur, 10);
        path = (m.bus || [])[id] || '';
        var row = (m.drives || []).filter(function (d) { return d.path === path; })[0];
        tag = 'SCSI ' + id + ' ' + (row ? row.kind : (/\\.(iso|cdr|toast)$/i.test(path) ? 'ROM' : 'HD'));
        page = 'scsi';
      } else return;
      $('<div class="asr10-chip"></div>')
        .append($('<b></b>').text(tag))
        .append(document.createTextNode(path ? ' ' + short(path) : ' empty'))
        .attr('title', path || 'nothing in it')
        .on('mousedown', function (e) {
          e.preventDefault(); e.stopPropagation(); m.dialog = page; render();
        })
        .appendTo(titles);
    })();
    icon.find('.asr10-status').text(m.status || '');

    var host = icon.find('.asr10-menus').empty();
    if (m.open >= 0 && menus[m.open]) {
      var at = titles.children().eq(m.open);
      var panel = $('<div class="asr10-menu"></div>')
        .css('left', (at.position().left + titles.position().left) + 'px');
      menus[m.open].items.forEach(function (it) { panel.append(item(it, f)); });
      host.append(panel);
    }
    if (m.dialog) host.append(dialog(f));
  }

  function item(it, f) {
    if (it.sep) return $('<div class="asr10-sep"></div>');
    var row = $('<div class="asr10-item"></div>')
      .toggleClass('disabled', !!it.disabled)
      .append($('<span></span>').text(it.label));
    if (it.check) row.prepend('<span class="asr10-check">\u2713</span>');
    if (it.sub)   row.append('<span class="asr10-arrow">\u25b8</span>');
    if (it.disabled) return row;

    if (it.sub) {
      var sub = $('<div class="asr10-menu asr10-sub"></div>').hide();
      it.sub.forEach(function (s2) { sub.append(item(s2, f)); });
      row.append(sub);
      row.on('mouseenter', function () { sub.show(); })
         .on('mouseleave', function () { sub.hide(); });
      return row;
    }
    row.on('mousedown', function (e) {
      e.preventDefault(); e.stopPropagation();
      if (it.act) it.act();
      m.open = -1;
      paint();
      render();
    });
    return row;
  }

  // The X11 GUI opens zenity for a path and has its own drawn Disk Library and SCSI pages.
  // A web page has neither, so both are drawn here from the listings the plug-in sends.
  function dialog(f) {
    var kind = m.dialog;
    var box = $('<div class="asr10-dialog"></div>');
    var head = $('<h2></h2>').text(
      kind === 'floppy' ? 'Disk Library' :
      kind === 'scsi'   ? 'SCSI Drives' :
      kind === 'floppyDir' ? 'Folder with disk images' : 'Folder with SCSI drive images');
    $('<span class="asr10-close" title="Close">\u2715</span>')
      .on('mousedown', function (e) { e.preventDefault(); e.stopPropagation(); close(); })
      .prependTo(head);
    box.append(head);
    var body = $('<div class="asr10-body"></div>').appendTo(box);
    box.on('mousedown', function (e) { e.stopPropagation(); });

    if (kind === 'floppyDir' || kind === 'driveDir') {
      var which = kind === 'floppyDir' ? 'floppyDir' : 'driveDir';
      body.append($('<div class="asr10-empty"></div>').text(
        'The folder is read on the machine the plug-in runs on, so type its path there.'));
      var foot = $('<div class="asr10-foot"></div>').appendTo(box);
      var input = $('<input type="text">')
        .val(kind === 'floppyDir' ? (m.dirs.floppy || '') : (m.dirs.drive || '')).appendTo(foot);
      $('<button>Use this folder</button>').on('mousedown', function (e) {
        e.preventDefault(); e.stopPropagation();
        MENU.prop(f, which, input.val());
        m.dialog = kind === 'floppyDir' ? 'floppy' : 'scsi';
        render();
      }).appendTo(foot);
      return box;
    }

    if (kind === 'newdrive') {
      var sizes = [50, 100, 200, 250, 500, 750, 1024, 1536, 2048];   // src/new_drive_sizes.h
      body.append($('<div class="asr10-empty"></div>').text(
        'A blank drive image is made in ' + (m.dirs.drive || 'the SCSI folder') +
        ' and mounted. It is sparse, so it costs nothing until the machine writes to it. ' +
        '50 to 2048 MB. The drive is formatted as it is made, ready to use, and every block ' +
        'is written so a card with no room is found out now rather than later. A big drive '+
        'therefore takes a while, and the ASR-10 tops out around 2 GB.' +
        'that edge reports itself write protected instead of formatting.'));
      var nf = $('<div class="asr10-foot"></div>').appendTo(box);
      var nameIn = $('<input type="text">').val('NEWDRIVE.hd').appendTo(nf);
      var sizeIn = $('<input type="number" min="50" max="2048" step="1">')
        .attr('list', 'asr10-sizes').val(100).css('flex', '0 0 90px').appendTo(nf);
      var list = $('<datalist id="asr10-sizes"></datalist>').appendTo(nf);
      sizes.forEach(function (mb) { list.append($('<option></option>').attr('value', mb)); });
      $('<span></span>').text('MB').css('align-self', 'center').appendTo(nf);
      var idIn = $('<select></select>').appendTo(nf);
      for (var q = 0; q < 8; q++) {
        if (q === 3) continue;              // ID 3 is the machine itself
        idIn.append($('<option></option>').attr('value', q)
          .text('ID ' + q + (m.bus[q] ? ' - in use' : ' - free')));
      }
      for (var r = 0; r < 8; r++) if (r !== 3 && !m.bus[r]) { idIn.val(r); break; }
      $('<button>Create</button>').on('mousedown', function (e) {
        e.preventDefault(); e.stopPropagation();
        var nm = (nameIn.val() || '').trim();
        if (!nm) return;
        // always a hard disk, and the name says it: the type is then never in doubt,
        // however the image is mounted later
        if (!/\\.[A-Za-z0-9]+$/.test(nm)) nm += '.hd';
        var dir = (m.dirs.drive || '').replace(/\\/+$/, '');
        var mb = parseInt(sizeIn.val(), 10);
        if (!(mb > 0)) { m.status = 'Give the new drive a size in MB'; render(); return; }
        if (mb > 1024) { m.status = 'Too big: keep a drive to 1024 MB or less'; render(); return; }
        MENU.cmd(f, 'newdrive:' + idIn.val() + ':' + mb + '\\t' + dir + '/' + nm);
        m.status = 'Making ' + nm + '...';
        close();
      }).appendTo(nf);
      return box;
    }

    if (kind === 'floppy') {
      if (!m.floppy.length)
        body.append($('<div class="asr10-empty"></div>').text(
          'No disk images in ' + (m.dirs.floppy || 'the disk folder')));
      m.floppy.forEach(function (d) {
        $('<div class="asr10-row"></div>')
          .append($('<span></span>').text(d.name))
          .append($('<span class="asr10-sz"></span>').text(MENU.size(d.size)))
          .on('mousedown', function (e) {
            e.preventDefault(); e.stopPropagation();
            MENU.cmd(f, 'insert:' + d.path);
            m.status = 'Inserted ' + d.name;
            close();
          }).appendTo(body);
      });
      var ff = $('<div class="asr10-foot"></div>').appendTo(box);
      $('<span></span>').css('flex', '1').text(m.dirs.floppy || '').appendTo(ff);
      $('<button>Rescan</button>').on('mousedown', function (e) {
        e.preventDefault(); e.stopPropagation(); MENU.cmd(f, 'rescanFloppies');
      }).appendTo(ff);
      return box;
    }

    // SCSI: what is on the bus now, then the drives that can be mounted
    var sel = $('<select></select>');
    for (var i = 0; i < 8; i++) {
      if (i === 3) continue;          // the ASR-10 is ID 3: mount_scsi refuses it
      var taken = m.bus[i] ? ' - ' + m.bus[i].split('/').pop() : ' - free';
      sel.append($('<option></option>').attr('value', i).text('ID ' + i + taken));
    }
    for (var j = 0; j < 8; j++) if (j !== 3 && !m.bus[j]) { sel.val(j); break; }

    m.bus.forEach(function (path, id) {
      if (!path) return;
      $('<div class="asr10-row"></div>')
        .append($('<span class="asr10-id"></span>').text('ID ' + id))
        .append($('<span></span>').text(path.split('/').pop()))
        .append($('<span class="asr10-sz"></span>').text('unmount'))
        .on('mousedown', function (e) {
          e.preventDefault(); e.stopPropagation();
          MENU.cmd(f, 'mount:' + id + '\\t');
          m.status = 'Unmounted ID ' + id;
          render();
        }).appendTo(body);
    });
    if (m.bus.some(function (b) { return !!b; }))
      body.append($('<div class="asr10-sep"></div>'));
    if (!m.drives.length)
      body.append($('<div class="asr10-empty"></div>').text(
        'No drive images in ' + (m.dirs.drive || 'the SCSI folder')));
    m.drives.forEach(function (d) {
      $('<div class="asr10-row"></div>')
        .append($('<span class="asr10-kind"></span>').text(d.kind))
        .append($('<span></span>').text(d.name))
        .append($('<span class="asr10-sz"></span>').text(MENU.size(d.size)))
        .on('mousedown', function (e) {
          e.preventDefault(); e.stopPropagation();
          MENU.cmd(f, 'mount:' + sel.val() + '\\t' + d.path);
          m.status = 'Mounted ' + d.name + ' on ID ' + sel.val();
          render();
        }).appendTo(body);
    });
    var sf = $('<div class="asr10-foot"></div>').appendTo(box);
    sel.appendTo(sf);
    $('<button>Rescan</button>').on('mousedown', function (e) {
      e.preventDefault(); e.stopPropagation(); MENU.cmd(f, 'rescanDrives');
    }).appendTo(sf);
    return box;
  }


  if (event.type === 'start') {
    var vals = event.ports || [];
    for (var i = 0; i < vals.length; i++) apply(st, vals[i].symbol, vals[i].value);
    paint();
    render();
    bindButtons();
    paintLeds();
    // a click anywhere else closes an open menu, as it does in the X11 GUI
    if (!st.closer) {
      st.closer = function () { if (m.open >= 0) { m.open = -1; render(); } };
      $(document).on('mousedown', st.closer);
    }
    // the page has just opened and knows none of the folders, listings or slots: ask
    funcs.patch_get('%(uri)s#status');
    // the blinking annunciators and characters run at the same 4 Hz as the native display
    if (st.timer) clearInterval(st.timer);
    st.timer = setInterval(function () {
      st.blink = !st.blink;
      if (canvas && canvas.isConnected) { ASR10.draw(canvas, st); paintLeds(); }
      else clearInterval(st.timer);
    }, 250);
  } else if (event.type === 'change') {
    if (event.uri) {
      // a property the plug-in sent back: a listing, a folder, the bus, the slots
      var key = String(event.uri).split('#').pop(), v = event.value;
      if      (key === 'floppyList') m.floppy = MENU.rows(v);
      else if (key === 'driveList')  m.drives = MENU.rows(v);
      else if (key === 'floppyDir')  m.dirs.floppy = v;
      else if (key === 'driveDir')   m.dirs.drive = v;
      else if (key === 'stateDir')   m.dirs.state = v;
      else if (key === 'stateSlots') m.slots = v;
      else if (key === 'floppy')     m.floppy_in = v;
      else if (key === 'status')     m.status = v;
      else if (key === 'scsiBus') {
        m.bus = [];
        m.cur = '';
        String(v || '').split('\\n').forEach(function (line) {
          if (!line) return;
          var f2 = line.split('\\t');
          if (f2[0] === 'cur') { m.cur = f2[1] || ''; return; }   // fd, a SCSI id, or nothing
          m.bus[parseInt(f2[0], 10)] = f2[1] || '';
        });
      } else return;
      render();
    } else if (apply(st, event.symbol, event.value) && canvas) {
      ASR10.draw(canvas, st);
    }
  }

  function apply(st, sym, value) {
    if (sym === 'fast_disk') { st.menu.fastDisk = value > 0.5; render(); return false; }
    if (sym === 'volume' || sym === 'data' || sym === 'input_level') {
      st.vals[sym] = value;
      showControl(sym, value);
      return false;
    }
    var mi = /^ind(\\d)$/.exec(sym);
    if (mi) {
      if (!st.ind) st.ind = new Array(16).fill(0);
      var b = (parseInt(mi[1], 10) - 1) * 8, iv = value | 0;
      for (var k = 0; k < 8; k++) st.ind[b + k] = (iv >> (k * 2)) & 3;
      paintLeds();
      return false;
    }
    var m = /^disp(\\d\\d)$/.exec(sym);
    if (m) {
      // the character is the low byte, Panel::attr the next one
      var cell = parseInt(m[1], 10) - 1, raw = value | 0;
      st.chars[cell] = raw & 255;
      if (!st.attr) st.attr = new Array(22).fill(0);
      st.attr[cell] = (raw >> 8) & 15;
      return true;
    }
    m = /^annun(\\d)$/.exec(sym);
    if (m) {
      var base = (parseInt(m[1], 10) - 1) * 8, v = value | 0;
      // group 0 is ind2[0..15], group 1 is ind3[0..15]; 8 legends per port, 2 bits each
      for (var i = 0; i < 8; i++) st.annun[base + i] = (v >> (i * 2)) & 3;
      return true;
    }
    return false;
  }
}
""" % {"uri": PLUGIN_URI,
       "colours": json.dumps([{"name": c["name"], "vfd": c["vfd"]} for c in COLOURS]),
       "charset": "[" + ",".join("0x%04x" % c for c in charset) + "]",
       "legends": "[" + ",".join(
           '{t:"%s",g:%d,i:%d,x:%g,y:%g,w:%g,h:%g}' % (l["t"], l["g"], l["i"], l["x"], l["y"], l["w"], l["h"])
           for l in legs) + "]"}

(HERE / "modgui" / "asr10.js").write_text(js)
print(f"display: {len(charset)} glyphs, {len(legs)} annunciator legends -> asr10.js")

# ---------------------------------------------------------------- modgui.ttl
from gen_ports import ports as PORTS
pl = []
for i, sym, name, kind, kw in PORTS:
    if kind not in ("ctl_in", "button"):
        continue
    pl.append(f'''            [ lv2:index {i} ; lv2:symbol "{sym}" ; lv2:name "{name}" ]''')

ttl = """@prefix lv2:    <http://lv2plug.in/ns/lv2core#> .
@prefix modgui: <http://moddevices.com/ns/modgui#> .

# Generated by lv2/gen_modgui.py - do not edit by hand.
# The GUI is the real faceplate: modgui/panel.png is rendered by tools/panelshot with the
# same renderer the X11 GUI uses, and the hot spots sit on its actual control geometry.

<https://github.com/maarthome/Ensoniq-ASR-10-Emulator#asr10>
    modgui:gui [
        modgui:resourcesDirectory <modgui> ;
        modgui:iconTemplate <modgui/asr10.html> ;
        modgui:stylesheet <modgui/asr10.css> ;
        modgui:javascript <modgui/asr10.js> ;
        modgui:screenshot <modgui/panel.png> ;
        modgui:thumbnail <modgui/thumb.png> ;
        modgui:brand "Ensoniq" ;
        modgui:label "ASR-10" ;
        modgui:model "Emulator" ;
        modgui:panel "panel" ;
        modgui:color "#1a1b1e" ;
        modgui:knob "knob" ;
        modgui:monitoredOutputs %(mon)s ;
        modgui:port %(ports)s
    ] .
""" % {
    "ports": " ,\n".join(pl).lstrip(),
    "mon": " ,\n            ".join(
        f'[ lv2:symbol "{sym}" ]' for _, sym, _, kind, _ in PORTS if kind == "ctl_out"),
}
(HERE / "modgui.ttl").write_text(ttl)
print(f"modgui.ttl: {len(pl)} controls, "
      f"{sum(1 for p in PORTS if p[3]=='ctl_out')} monitored outputs")
