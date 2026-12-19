// X11 plug-in GUI for the ASR-10 emulator LV2.
//
// It draws the rack front panel with RackOffscreen - the same off-screen renderer the VST3
// editor uses - so the panel, the vacuum fluorescent display and its annunciators come out
// exactly as in the stand-alone program. Nothing is re-drawn here by hand.
//
// The machine itself is never touched directly: every call goes through the table of function
// pointers the plug-in publishes (asr10_ui_iface.h), so it runs inside the plug-in's own .so,
// which is where the engine's lock lives.
#include <lv2/core/lv2.h>
#include <lv2/ui/ui.h>
#include <lv2/urid/urid.h>
#include <lv2/instance-access/instance-access.h>
#include <lv2/data-access/data-access.h>

#include <X11/Xlib.h>
#include <X11/Xutil.h>

#include <cstring>
#include <cstdlib>
#include <cstdio>
#include <string>
#include <vector>
#include <chrono>

#include "asr10_engine.h"   // EngineSnapshot only: the engine itself stays in the plug-in's .so
#include "asr10_ui_iface.h"
#include "rack_offscreen.h"
#include "display_colours.h"

#define ASR10_URI "https://github.com/maarthome/Ensoniq-ASR-10-Emulator#asr10"
#define ASR10_X11UI_URI "https://github.com/maarthome/Ensoniq-ASR-10-Emulator#x11ui"

// 1870 x 515 panel units; 1000 px wide is comfortable, and it scales to the Pi's 800 x 480 screen
static const int DEFAULT_W = 1000;
static int panel_height(int w) { return (int)(w * (double)RackUI::PH / RackUI::PW) + 8; }

static uint32_t now_ms() {
    using namespace std::chrono;
    return (uint32_t)duration_cast<milliseconds>(steady_clock::now().time_since_epoch()).count();
}

struct Asr10X11UI {
    const Asr10UiIface *api = nullptr;
    LV2_Handle plugin = nullptr;
    LV2UI_Resize *resize = nullptr;

    Display *dpy = nullptr;
    Window win = 0, parent = 0;
    GC gc = nullptr;
    XImage *image = nullptr;
    std::vector<uint32_t> fb;                 // our copy of the pixels (XImage points at it)
    int w = DEFAULT_W, h = 0;

    RackOffscreen *off = nullptr;

    // what the pointer is doing
    int held_button = -1;                     // panel button index currently pressed
    int drag = 0;                             // 1 = volume slider, 2 = data slider, 3 = input knob
    float volume = 1.0f, data = 0.5f;
    float knob_start = 0; int knob_y0 = 0;
    bool power_held = false;
    bool need_full = true;
};

// ------------------------------------------------------------------ drawing

static void build_image(Asr10X11UI *ui) {
    if (ui->image) { ui->image->data = nullptr; XDestroyImage(ui->image); ui->image = nullptr; }
    ui->fb.assign((size_t)ui->off->width() * ui->off->height(), 0xff101114);
    ui->image = XCreateImage(ui->dpy, DefaultVisual(ui->dpy, DefaultScreen(ui->dpy)),
                             24, ZPixmap, 0, (char *)ui->fb.data(),
                             ui->off->width(), ui->off->height(), 32, 0);
}

static void redraw(Asr10X11UI *ui, bool full) {
    if (!ui->off || !ui->off->ok()) return;

    EngineSnapshot snap;
    ui->api->snapshot(ui->plugin, &snap);

    bool held[64] = {};
    if (ui->held_button >= 0 && ui->held_button < 64) held[ui->held_button] = true;

    RackState rs;
    rs.panel = &snap.panel;
    rs.ticks = now_ms();
    rs.held = held;
    rs.volume = ui->volume;
    rs.data = ui->data;
    rs.disk = snap.disk; rs.drive_busy = snap.drive_busy;
    rs.scsi_activity = snap.scsi_activity; rs.scsi_writes = snap.scsi_writes;
    rs.in_left = snap.in_left; rs.in_right = snap.in_right;
    rs.input_level = ui->api->input_level(ui->plugin);
    rs.power_held = ui->power_held;
    for (int i = 0; i < 4; ++i) rs.audio_led[i] = snap.audio_led[i];

    ui->off->set_lcd(ui->api->lcd(ui->plugin));
    const DisplayColour &dc = display_colour(ui->api->colour(ui->plugin));
    ui->off->set_colour(dc.vfd, dc.accent);
    if (full) ui->off->invalidate();

    if (!ui->off->render(rs) && !full) return;      // nothing changed

    const uint32_t *px = ui->off->pixels();
    const int pitch32 = ui->off->pitch() / 4;
    SDL_Rect d = full ? SDL_Rect{ 0, 0, ui->off->width(), ui->off->height() } : ui->off->dirty();
    if (d.w <= 0 || d.h <= 0) return;

    for (int y = 0; y < d.h; ++y)
        memcpy(&ui->fb[(size_t)(d.y + y) * ui->off->width() + d.x],
               &px[(size_t)(d.y + y) * pitch32 + d.x], (size_t)d.w * 4);

    XPutImage(ui->dpy, ui->win, ui->gc, ui->image, d.x, d.y, d.x, d.y, d.w, d.h);
    XFlush(ui->dpy);
}

// ------------------------------------------------------------------ pointer

static void press(Asr10X11UI *ui, int x, int y) {
    RackUI &r = ui->off->ui();
    RackUI::Knob k = r.input_knob();
    if (RackUI::knob_hit(k, x, y)) {
        ui->drag = 3; ui->knob_start = ui->api->input_level(ui->plugin); ui->knob_y0 = y; return;
    }
    RackUI::Slider v = r.volume_slider(), dsl = r.data_slider();
    auto on_slider = [&](const RackUI::Slider &s) {
        return x >= s.x - s.w && x <= s.x + s.w && y >= s.y - 10 && y <= s.y + s.h + 10;
    };
    if (on_slider(v)) { ui->drag = 1; }
    else if (on_slider(dsl)) { ui->drag = 2; }
    if (ui->drag == 1 || ui->drag == 2) {
        const RackUI::Slider &s = (ui->drag == 1) ? v : dsl;
        float t = 1.0f - (y - s.y) / (s.h > 0 ? s.h : 1);
        t = t < 0 ? 0 : (t > 1 ? 1 : t);
        if (ui->drag == 1) { ui->volume = t; ui->api->set_volume(ui->plugin, t); }
        else               { ui->data = t;   ui->api->set_data(ui->plugin, t); }
        return;
    }
    if (r.area_at(x, y) == RackUI::POWER) { ui->power_held = true; return; }
    if (r.area_at(x, y) == RackUI::EJECT) { ui->api->eject_disk(ui->plugin); return; }
    int b = r.button_at(x, y);
    if (b >= 0) { ui->held_button = b; ui->api->button(ui->plugin, b, true); }
}

static void motion(Asr10X11UI *ui, int x, int y) {
    if (!ui->drag) return;
    RackUI &r = ui->off->ui();
    if (ui->drag == 3) {
        float t = ui->knob_start + (ui->knob_y0 - y) / 150.0f;
        t = t < 0 ? 0 : (t > 1 ? 1 : t);
        ui->api->set_input_level(ui->plugin, t);
        return;
    }
    RackUI::Slider s = (ui->drag == 1) ? r.volume_slider() : r.data_slider();
    float t = 1.0f - (y - s.y) / (s.h > 0 ? s.h : 1);
    t = t < 0 ? 0 : (t > 1 ? 1 : t);
    if (ui->drag == 1) { ui->volume = t; ui->api->set_volume(ui->plugin, t); }
    else               { ui->data = t;   ui->api->set_data(ui->plugin, t); }
    (void)x;
}

static void release(Asr10X11UI *ui) {
    if (ui->held_button >= 0) { ui->api->button(ui->plugin, ui->held_button, false); ui->held_button = -1; }
    ui->power_held = false;
    ui->drag = 0;
}

// ------------------------------------------------------------------ LV2 UI

static LV2UI_Handle instantiate(const LV2UI_Descriptor *, const char *, const char *,
                                LV2UI_Write_Function, LV2UI_Controller,
                                LV2UI_Widget *widget, const LV2_Feature *const *features) {
    auto *ui = new Asr10X11UI();
    const LV2_Extension_Data_Feature *ext = nullptr;

    for (int i = 0; features && features[i]; ++i) {
        const char *u = features[i]->URI;
        if (!strcmp(u, LV2_UI__parent))             ui->parent = (Window)(uintptr_t)features[i]->data;
        else if (!strcmp(u, LV2_INSTANCE_ACCESS_URI)) ui->plugin = (LV2_Handle)features[i]->data;
        else if (!strcmp(u, LV2_DATA_ACCESS_URI))   ext = (const LV2_Extension_Data_Feature *)features[i]->data;
        else if (!strcmp(u, LV2_UI__resize))        ui->resize = (LV2UI_Resize *)features[i]->data;
    }
    if (!ui->plugin || !ext || !ext->data_access) { delete ui; return nullptr; }
    ui->api = (const Asr10UiIface *)ext->data_access(ASR10_UI_IFACE_URI);
    if (!ui->api) { delete ui; return nullptr; }

    ui->dpy = XOpenDisplay(nullptr);
    if (!ui->dpy) { delete ui; return nullptr; }

    ui->off = new RackOffscreen(ui->w);
    if (!ui->off->ok()) { XCloseDisplay(ui->dpy); delete ui->off; delete ui; return nullptr; }
    ui->w = ui->off->width();
    ui->h = ui->off->height();

    const int scr = DefaultScreen(ui->dpy);
    Window root = ui->parent ? ui->parent : RootWindow(ui->dpy, scr);
    ui->win = XCreateSimpleWindow(ui->dpy, root, 0, 0, ui->w, ui->h, 0,
                                  BlackPixel(ui->dpy, scr), BlackPixel(ui->dpy, scr));
    XSelectInput(ui->dpy, ui->win, ExposureMask | ButtonPressMask | ButtonReleaseMask |
                                   PointerMotionMask | StructureNotifyMask);
    ui->gc = XCreateGC(ui->dpy, ui->win, 0, nullptr);
    build_image(ui);
    XMapWindow(ui->dpy, ui->win);
    XFlush(ui->dpy);

    ui->volume = ui->api->volume(ui->plugin);
    ui->data = ui->api->data(ui->plugin);

    if (ui->resize) ui->resize->ui_resize(ui->resize->handle, ui->w, ui->h);
    *widget = (LV2UI_Widget)(uintptr_t)ui->win;
    return (LV2UI_Handle)ui;
}

static void cleanup(LV2UI_Handle handle) {
    auto *ui = (Asr10X11UI *)handle;
    if (!ui) return;
    if (ui->image) { ui->image->data = nullptr; XDestroyImage(ui->image); }
    if (ui->gc) XFreeGC(ui->dpy, ui->gc);
    if (ui->win) XDestroyWindow(ui->dpy, ui->win);
    if (ui->dpy) XCloseDisplay(ui->dpy);
    delete ui->off;
    delete ui;
}

static void port_event(LV2UI_Handle, uint32_t, uint32_t, uint32_t, const void *) {}

static int idle(LV2UI_Handle handle) {
    auto *ui = (Asr10X11UI *)handle;
    if (!ui || !ui->dpy) return 1;

    bool expose = false;
    while (XPending(ui->dpy)) {
        XEvent e;
        XNextEvent(ui->dpy, &e);
        switch (e.type) {
            case Expose:        expose = true; break;
            case ButtonPress:
                if (e.xbutton.button == 1) press(ui, e.xbutton.x, e.xbutton.y);
                else if (e.xbutton.button == 4 || e.xbutton.button == 5) {
                    RackUI::Knob k = ui->off->ui().input_knob();
                    if (RackUI::knob_hit(k, e.xbutton.x, e.xbutton.y)) {
                        float t = ui->api->input_level(ui->plugin) + (e.xbutton.button == 4 ? 0.02f : -0.02f);
                        t = t < 0 ? 0 : (t > 1 ? 1 : t);
                        ui->api->set_input_level(ui->plugin, t);
                    }
                }
                break;
            case ButtonRelease: if (e.xbutton.button == 1) release(ui); break;
            case MotionNotify:  motion(ui, e.xmotion.x, e.xmotion.y); break;
            case ConfigureNotify: break;
            default: break;
        }
    }
    ui->api->check_settings(ui->plugin);      // picks up a display colour changed in the app
    redraw(ui, expose || ui->need_full);
    ui->need_full = false;
    return 0;
}

static int ui_resize_cb(LV2UI_Feature_Handle handle, int w, int) {
    auto *ui = (Asr10X11UI *)handle;
    if (!ui || w < 320) return 1;
    delete ui->off;
    ui->off = new RackOffscreen(w);
    ui->w = ui->off->width();
    ui->h = ui->off->height();
    XResizeWindow(ui->dpy, ui->win, ui->w, ui->h);
    build_image(ui);
    ui->need_full = true;
    return 0;
}

static const void *ui_extension_data(const char *uri) {
    static const LV2UI_Idle_Interface idle_iface = { idle };
    static const LV2UI_Resize resize_iface = { nullptr, ui_resize_cb };
    if (!strcmp(uri, LV2_UI__idleInterface)) return &idle_iface;
    if (!strcmp(uri, LV2_UI__resize)) return &resize_iface;
    return nullptr;
}

static const LV2UI_Descriptor descriptor = {
    ASR10_X11UI_URI, instantiate, cleanup, port_event, ui_extension_data
};

extern "C" LV2_SYMBOL_EXPORT const LV2UI_Descriptor *lv2ui_descriptor(uint32_t index) {
    return index == 0 ? &descriptor : nullptr;
}
