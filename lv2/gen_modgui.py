#!/usr/bin/env python3
"""Builds the MOD GUI from the real faceplate.

tools/panelshot renders the panel with the same renderer the X11 GUI uses and prints
where every control sits on that image; this turns it into the HTML and CSS, so the MOD
GUI is the actual panel with hot spots on it, not a redrawn one.

    python3 lv2/gen_modgui.py
"""
import json, pathlib
from gen_ports import BUTTONS          # symbol <-> panel code, the one table

HERE = pathlib.Path(__file__).parent
G = json.loads((HERE / "modgui" / "panel.json").read_text())
IW, IH = G["image"]["w"], G["image"]["h"]

def pct(v, total): return round(100.0 * v / total, 4)
code2sym = {code: sym for sym, _, code in BUTTONS}

html = ['<div class="mod-pedal mod-asr10" mod-instance-id="{{{instanceID}}}">',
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
    html.append(f'    <div class="asr10-btn" mod-role="input-control-port" mod-widget="switch" '
                f'mod-port-symbol="{sym}" title="{sym}" '
                f'style="left:{pct(b["x"],IW)}%;top:{pct(b["y"],IH)}%;'
                f'width:{pct(b["w"],IW)}%;height:{pct(b["h"],IH)}%"></div>')

# ---- sliders and the input knob, where the panel actually has them

e = G["eject"]
html.append(f'    <div class="asr10-btn" mod-role="input-control-port" mod-widget="switch" '
            f'mod-port-symbol="eject" title="eject" '
            f'style="left:{pct(e["x"],IW)}%;top:{pct(e["y"],IH)}%;'
            f'width:{pct(e["w"],IW)}%;height:{pct(e["h"],IH)}%"></div>')

html += ['  </div>']

# A MOD pedal is more than a faceplate. Without an element carrying mod-role="drag-handle"
# modgui.js never calls .draggable() at all, so the pedal cannot be moved; without the jack
# elements below there is nothing to wire the plug-in to, so no audio can reach it however
# the ports are declared. MOD fills these three sections from the plug-in's own port list.
html += [
    '  <div mod-role="drag-handle" class="mod-drag-handle" title="Drag to move"></div>',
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

# The faceplate goes into the stylesheet as a data URI. MOD serves the stylesheet itself,
# so there is no resource URL to resolve and nothing to get wrong - two attempts at guessing
# how the GUI should reach panel.png both ended with a transparent panel. Quantised to 256
# colours first: visually identical on this artwork, a third of the bytes.
import base64, subprocess, tempfile, os
_png = HERE / "modgui" / "panel.png"
_small = os.path.join(tempfile.gettempdir(), "asr10_panel_q.png")
try:
    subprocess.run(["convert", str(_png), "-strip", "-colors", "256", "PNG8:" + _small],
                   check=True, capture_output=True)
    _data = pathlib.Path(_small).read_bytes()
except Exception:
    _data = _png.read_bytes()
PANEL_B64 = base64.b64encode(_data).decode()
print(f"faceplate embedded: {len(_data)} bytes -> {len(PANEL_B64)} base64")

css = f""".mod-asr10 {{ position: relative; width: {IW}px; height: {IH}px; }}
/* The drag handle is a strip along the top bezel: the topmost control sits at y=52,
   so 44px cannot swallow a button press. Without it the pedal is not draggable. */
.mod-asr10 .mod-drag-handle {{
    position: absolute; left: 0; top: 0; width: 100%; height: 44px;
    cursor: move; z-index: 5;
}}
/* Jacks down the two side bezels, clear of the panel's own controls. */
.mod-asr10 .mod-pedal-input,
.mod-asr10 .mod-pedal-output {{ position: absolute; top: 96px; z-index: 6; }}
.mod-asr10 .mod-pedal-input  {{ left: 0; }}
.mod-asr10 .mod-pedal-output {{ right: 0; }}
.mod-asr10 .mod-input,
.mod-asr10 .mod-output {{ display: block; margin: 3px 0; }}

.mod-asr10 .asr10-face {{
    position: absolute; inset: 0;
    background-repeat: no-repeat;
    background-position: center;
    background-size: 100% 100%;
    background-image: url(data:image/png;base64,{PANEL_B64});
}}
.mod-asr10 .asr10-vfd {{ position: absolute; pointer-events: none; }}
.mod-asr10 .asr10-btn {{
    position: absolute; cursor: pointer; border-radius: 2px;
    background: rgba(255,255,255,0); transition: background .06s linear;
}}
.mod-asr10 .asr10-btn:hover  {{ background: rgba(255,255,255,0.10); }}
.mod-asr10 .asr10-btn.held   {{ background: rgba(0,0,0,0.45); box-shadow: inset 0 1px 2px rgba(0,0,0,.6); }}
.mod-asr10 .asr10-slider {{ position: absolute; cursor: ns-resize; }}
.mod-asr10 .asr10-slider .asr10-cap {{
    position: absolute; left: -9px; width: 26px; height: 11px; border-radius: 2px;
    background: linear-gradient(#6f7177, #3b3d42); border: 1px solid #85878d; pointer-events: none;
}}
.mod-asr10 .asr10-knob {{ position: absolute; cursor: ns-resize; border-radius: 50%; }}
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

function (event) {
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
      ctx.fillStyle = on ? LIT : GHOST;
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
      var mask = (code >= 0x20 && code < 0x60) ? CHARSET[code - 0x20] : 0;
      var ox = X0 + c * PITCH, oy = CY;
      for (var n = 0; n < 14; n++) {
        ctx.fillStyle = (mask & (1 << n)) ? LIT : GHOST;
        poly(ctx, SEGS[n], ox, oy - GH + 2);
      }
    }
  }
  return { draw: draw, GLASS_W: GLASS_W, GLASS_H: GLASS_H };
  })());

  var st = event.icon.data('asr10');
  if (!st) {
    st = { chars: new Array(22).fill(32), annun: new Array(32).fill(0), blink: true };
    event.icon.data('asr10', st);
  }
  var canvas = event.icon.find('.asr10-vfd')[0];

  if (event.type === 'start') {
    var vals = event.ports || [];
    for (var i = 0; i < vals.length; i++) apply(st, vals[i].symbol, vals[i].value);
    if (canvas) ASR10.draw(canvas, st);
    // the blinking annunciators and characters run at the same 4 Hz as the native display
    if (st.timer) clearInterval(st.timer);
    st.timer = setInterval(function () {
      st.blink = !st.blink;
      if (canvas && canvas.isConnected) ASR10.draw(canvas, st);
      else clearInterval(st.timer);
    }, 250);
  } else if (event.type === 'change') {
    if (apply(st, event.symbol, event.value) && canvas) ASR10.draw(canvas, st);
  }

  function apply(st, sym, value) {
    var m = /^disp(\\d\\d)$/.exec(sym);
    if (m) { st.chars[parseInt(m[1], 10) - 1] = value; return true; }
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
""" % {"charset": "[" + ",".join("0x%04x" % c for c in charset) + "]",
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
