// Front panel of the rack unit for the SDL front end: faceplate, buttons, LEDs, sliders,
// display window, floppy drive and the printed legends.
//
// Layout is kept in "panel units" (a 1870 x 515 panel with the rack ears, measured on a
// photo of the rack front) and scaled to logical window pixels.
#pragma once
#include <SDL.h>
#include <cstdint>
#include <vector>
#include "input_level.h"

class Panel;
class VfdRenderer;

struct RackState {
    const Panel *panel = nullptr;
    uint32_t ticks = 0;
    const bool *held = nullptr;        // held[panel button index], 64 entries
    float volume = 1, data = 0.5f;     // slider positions 0..1 (1 = top)
    bool disk = false, drive_busy = false;
    uint32_t scsi_writes = 0;          // SCSI bytes written: the LED blinks faster while writing
    uint32_t scsi_activity = 0;        // SCSI bus activity counter: the LED over the floppy drive blinks when it changes
    float in_left = 0, in_right = 0;   // input peak since the last frame (0..1)
    float input_level = 2.0f / 3;      // Input Level knob position 0..1 (see RackUI::input_gain)
    bool power_held = false;
    bool audio_led[4] = {};            // Audio Track A/B: Selected (yellow), Source Monitor (red)
};

class RackUI {
public:
    static constexpr float PW = 1870, PH = 515;          // panel units
    static constexpr float OX = 0, OY = 4;               // where the panel goes in the window
    explicit RackUI(float width) : K(width / PW) {}
    float height() const { return PH * K; }
    float X(float u) const { return OX + (u - 85) * K; }
    float Y(float v) const { return OY + (v - 155) * K; }

    bool init(SDL_Renderer *r);
    // window pixels per logical unit: the legends and the faceplate are then drawn from copies
    // made at that size (hq_scale.h); call it whenever the window's size changes
    void set_pixel_scale(float ps);
    bool prescale(VfdRenderer &vfd);                     // off-screen use: see rack_ui.cpp
    ~RackUI();
    void draw(const RackState &s, VfdRenderer &vfd);
    // colour of the legends printed in blue (follows the display colour)
    void set_accent(uint32_t c);
    uint32_t accent() const { return accent_; }
    // the parts that look different in state b than in a (window pixels; see the plug-in editor)
    void changed_regions(const RackState &a, const RackState &b, std::vector<SDL_Rect> &out);

    // hit testing (logical window coordinates)
    int button_at(int x, int y) const;                   // panel button index, AUDIO_A/AUDIO_B or -1
    static constexpr int AUDIO_A = 40, AUDIO_B = 41;     // the Audio Track buttons (not on the panel micro)
    enum Area { NONE, POWER, EJECT, DRIVE };
    Area area_at(int x, int y) const;
    // slider geometry for the mouse: top of the knob travel and its length
    struct Slider { float x, y, w, h; };
    Slider volume_slider() const { return slider(VOL_X, VOL_TOP, VOL_BOT); }
    Slider data_slider() const { return slider(DATA_X, DATA_TOP, DATA_BOT); }
    // Input Level knob (on the real rack it is on the back panel): drag up/down, mouse wheel,
    // double click = back to 0 dB. Position 0..1: 0 = off, 2/3 = 0 dB, 1 = +18 dB.
    struct Knob { float cx, cy, r; };
    Knob input_knob() const { return { X(IN_X), Y(IN_Y), 26 * K }; }
    static bool knob_hit(const Knob &k, int x, int y) { float dx = x - k.cx, dy = y - k.cy; return dx * dx + dy * dy <= k.r * k.r; }
    // control geometry in panel units (top-left corner), for front ends that are not SDL:
    // the LV2 MOD GUI places its hot spots from exactly this table.
    struct Btn { int idx; float x, y, w, h; };
    const std::vector<Btn> &button_rects() const { return buttons; }
    static constexpr float INPUT_LEVEL_0DB = ::INPUT_LEVEL_0DB;
    static float input_gain(float pos) { return input_level_gain(pos); }   // knob position -> linear gain
    static float input_db(float pos) { return input_level_db(pos); }       // knob position -> dB (-100 = off)

private:
    float K;
    uint32_t accent_ = 0x3f9bd0;
    uint32_t scsi_seen = 0, scsi_seen_t = 0;   // last activity count and when it changed (LED hold)
    uint32_t scsi_wseen = 0, scsi_write_t = 0, scsi_start_t = 0;   // last write count, when it changed, burst start
    bool scsi_seen_init = false, scsi_hit = false;
    SDL_Renderer *R = nullptr;
    SDL_Texture *plate = nullptr, *glow = nullptr;
    std::vector<SDL_Texture *> legend;
    SDL_Texture *plate_px = nullptr;                     // (prescale())
    SDL_Rect plate_dst{};
    std::vector<SDL_Texture *> legend_px;
    std::vector<SDL_Rect> legend_dst;
    std::vector<uint32_t> plate_cpu; int plate_tw = 0, plate_th = 0;   // (set_pixel_scale())
    float hq_ps = 0;
    SDL_Texture *plate_hq = nullptr;
    std::vector<SDL_Texture *> legend_hq;
    void free_hq();
    uint32_t legend_colour(int i) const;

    std::vector<Btn> buttons;
    static constexpr float VOL_X = 346, VOL_TOP = 368, VOL_BOT = 556;   // same travel as Data Entry
    static constexpr float DATA_X = 1609, DATA_TOP = 368, DATA_BOT = 556;
    static constexpr float IN_X = 224, IN_Y = 244;      // Input Level knob, left of the input LEDs

    SDL_FRect rect(float x, float y, float w, float h) const { return { X(x), Y(y), w * K, h * K }; }
    Slider slider(float cx, float top, float bot) const;
    void fill(const SDL_FRect &r, uint32_t c, uint8_t a = 255);
    void vgrad(const SDL_FRect &r, uint32_t top, uint32_t bot);
    void circle(float cx, float cy, float rad, uint32_t c);
    void line(float x1, float y1, float x2, float y2, uint32_t c);
    void led(float cx, float cy, float w, float h, uint32_t on_colour, bool on);
    void button(const Btn &b, bool pressed);
    void slider_knob(float cx, float top, float bot, float val);
    void bar(float x1, float y1, float x2, float y2, float w, uint32_t c);   // thick line (panel units)
    void rotary(float cx, float cy, float rad, float val);
    bool scsi_led(const RackState &s);
    bool last_scsi_lit = false;
};
