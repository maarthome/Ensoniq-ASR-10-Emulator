// Renders the rack front panel to a BMP and prints the control geometry as JSON.
// Used to generate the LV2 MOD GUI's background and its hot spots, so that GUI sits on
// the real faceplate instead of a redrawn one.
//
//   panelshot <width px> <out.bmp>        > lv2/modgui/panel.json
#include "rack_offscreen.h"
#include "panel.h"
#include <SDL.h>
#include <cstdio>
#include <cstring>
#include <cstdlib>

int main(int argc, char **argv) {
    if (argc < 3) { fprintf(stderr, "usage: panelshot <width> <out.bmp>\n"); return 2; }
    SDL_Init(SDL_INIT_VIDEO);
    const int W = atoi(argv[1]);
    RackOffscreen off(W);
    if (!off.ok()) { fprintf(stderr, "offscreen renderer failed\n"); return 1; }

    Panel p; p.reset();
    memset(p.disp, ' ', sizeof p.disp);
    bool held[64] = {};
    RackState s;
    s.panel = &p; s.ticks = 0; s.held = held;
    s.volume = 1.0f; s.data = 0.5f; s.input_level = 2.0f / 3;
    off.invalidate();
    off.render(s);

    SDL_Surface *sf = SDL_CreateRGBSurfaceWithFormat(0, off.width(), off.height(), 32, SDL_PIXELFORMAT_ARGB8888);
    for (int y = 0; y < off.height(); ++y)
        memcpy((uint8_t *)sf->pixels + (size_t)y * sf->pitch,
               (const uint8_t *)off.pixels() + (size_t)y * off.pitch(), (size_t)off.width() * 4);
    if (SDL_SaveBMP(sf, argv[2]) != 0) { fprintf(stderr, "save failed: %s\n", SDL_GetError()); return 1; }

    // ---- geometry, in pixels of the image just written, for the MOD GUI
    RackUI &r = off.ui();
    const float k = (float)off.width() / RackUI::PW;
    RackUI::Slider vs = r.volume_slider(), ds = r.data_slider();
    RackUI::Knob ik = r.input_knob();
    printf("{\n");
    printf("  \"image\": { \"w\": %d, \"h\": %d },\n", off.width(), off.height());
    printf("  \"buttons\": [\n");
    const auto &bs = r.button_rects();
    for (size_t i = 0; i < bs.size(); ++i)
        printf("    { \"code\": %d, \"x\": %.2f, \"y\": %.2f, \"w\": %.2f, \"h\": %.2f }%s\n",
               bs[i].idx, r.X(bs[i].x), r.Y(bs[i].y), bs[i].w * k, bs[i].h * k,
               i + 1 < bs.size() ? "," : "");
    printf("  ],\n");
    printf("  \"volume\": { \"x\": %.2f, \"y\": %.2f, \"w\": %.2f, \"h\": %.2f },\n", vs.x, vs.y, vs.w, vs.h);
    printf("  \"data\":   { \"x\": %.2f, \"y\": %.2f, \"w\": %.2f, \"h\": %.2f },\n", ds.x, ds.y, ds.w, ds.h);
    printf("  \"input\":  { \"cx\": %.2f, \"cy\": %.2f, \"r\": %.2f },\n", ik.cx, ik.cy, ik.r);
    printf("  \"display\": { \"x\": %.2f, \"y\": %.2f, \"w\": %.2f, \"h\": %.2f },\n",
           r.X(668), r.Y(228), 619 * k, 149 * k);
    printf("  \"power\": { \"x\": %.2f, \"y\": %.2f, \"w\": %.2f, \"h\": %.2f },\n",
           r.X(236), r.Y(405), 65 * k, 90 * k);
    printf("  \"eject\": { \"x\": %.2f, \"y\": %.2f, \"w\": %.2f, \"h\": %.2f }\n",
           r.X(1758), r.Y(268), 31 * k, 68 * k);
    printf("}\n");
    return 0;
}
