// The drawn menu bar of the X11 plug-in GUI: File, View, Settings, OEX, Floppy, SCSI, States.
//
// On Linux the stand-alone program has no menu bar at all - src/native_menu.cpp is Win32 and
// Cocoa only, and everything else falls into its "#else" branch, where init() returns false.
// So this is drawn here, with UiText, in the plug-in's own window.
#pragma once
#include <SDL.h>
#include <string>
#include <vector>
#include "ui_text.h"

struct MenuItem {
    std::string label;
    int cmd = -1;                 // -1 = a separator, -2 = a disabled note, -3 = a submenu head
    bool checked = false;
    bool disabled = false;
    std::vector<MenuItem> sub;
};

struct Menu {
    std::string title;
    std::vector<MenuItem> items;
    SDL_Rect title_rect{};        // filled in by draw()
};

// Something shown at the right-hand end of the bar rather than a menu: what the machine is
// doing, as the MOD interface shows it too.
struct BarNote {
    std::string text;
    uint32_t colour = 0xd6d8dc;
    bool boxed = false;           // drawn in a filled box, for something that is switched on
};

class MenuBar {
public:
    static const int CMD_NONE = -1;

    std::vector<Menu> menus;
    std::vector<BarNote> notes;   // right-aligned, in order from the right edge inwards
    int open_menu = -1;           // which title is pulled down
    int open_sub = -1;            // which item of it has its submenu open

    float height(UiText &ui) const { return ui.line(UiText::BODY) + 10; }
    void draw(SDL_Renderer *R, UiText &ui, int w, uint32_t accent, int mx, int my);
    // a click at (x, y): returns the command, or CMD_NONE. `used` = the click belonged to the bar.
    int click(int x, int y, UiText &ui, bool &used);
    void close() { open_menu = -1; open_sub = -1; }
    bool is_open() const { return open_menu >= 0; }
    // the rectangle the bar and any open menu cover, so the caller knows what to redraw
    SDL_Rect covered(UiText &ui, int w) const;

private:
    SDL_Rect panel_rect{}, sub_rect{};
    float item_h = 0, pad = 0;
    void layout(UiText &ui, int w);
    float menu_width(UiText &ui, const std::vector<MenuItem> &items) const;
};
