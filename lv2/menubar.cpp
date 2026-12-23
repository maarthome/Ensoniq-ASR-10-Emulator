#include "menubar.h"
#include <algorithm>

static void fill(SDL_Renderer *R, const SDL_Rect &r, uint32_t c, uint8_t a = 255) {
    SDL_SetRenderDrawBlendMode(R, a == 255 ? SDL_BLENDMODE_NONE : SDL_BLENDMODE_BLEND);
    SDL_SetRenderDrawColor(R, (c >> 16) & 255, (c >> 8) & 255, c & 255, a);
    SDL_RenderFillRect(R, &r);
}
// the UI font is a Latin-1 atlas with no check mark or arrow glyph, so both are drawn
static void tick(SDL_Renderer *R, float x, float y, float h, uint32_t c) {
    SDL_SetRenderDrawBlendMode(R, SDL_BLENDMODE_NONE);
    SDL_SetRenderDrawColor(R, (c >> 16) & 255, (c >> 8) & 255, c & 255, 255);
    const float s = h * 0.5f, cy = y + h * 0.5f;
    for (int o = 0; o < 2; ++o) {      // two pixels thick
        SDL_RenderDrawLineF(R, x + o, cy, x + s * 0.42f + o, cy + s * 0.42f);
        SDL_RenderDrawLineF(R, x + s * 0.42f + o, cy + s * 0.42f, x + s + o, cy - s * 0.5f);
    }
}
static void arrow(SDL_Renderer *R, float x, float y, float h, uint32_t c) {
    SDL_SetRenderDrawBlendMode(R, SDL_BLENDMODE_NONE);
    SDL_SetRenderDrawColor(R, (c >> 16) & 255, (c >> 8) & 255, c & 255, 255);
    const int n = (int)(h * 0.3f), cy = (int)(y + h * 0.5f);
    for (int i = 0; i < n; ++i)
        SDL_RenderDrawLine(R, (int)x + i, cy - (n - i), (int)x + i, cy + (n - i));
}

static void frame(SDL_Renderer *R, const SDL_Rect &r, uint32_t c) {
    SDL_SetRenderDrawBlendMode(R, SDL_BLENDMODE_NONE);
    SDL_SetRenderDrawColor(R, (c >> 16) & 255, (c >> 8) & 255, c & 255, 255);
    SDL_RenderDrawRect(R, &r);
}

float MenuBar::menu_width(UiText &ui, const std::vector<MenuItem> &items) const {
    float w = 0;
    for (const auto &it : items) {
        float t = ui.width(UiText::BODY, it.label) + pad * 4;
        if (!it.sub.empty()) t += pad * 2;
        w = std::max(w, t);
    }
    return std::max(w, 120.0f);
}

void MenuBar::layout(UiText &ui, int w) {
    pad = std::max(4.0f, ui.em(UiText::BODY) * 0.45f);
    item_h = ui.line(UiText::BODY) + pad * 0.8f;
    float x = pad;
    for (auto &m : menus) {
        float tw = ui.width(UiText::BODY, m.title) + pad * 2;
        m.title_rect = { (int)x, 0, (int)tw, (int)height(ui) };
        x += tw;
    }
    (void)w;
}

void MenuBar::draw(SDL_Renderer *R, UiText &ui, int w, uint32_t accent, int mx, int my) {
    layout(ui, w);
    const int H = (int)height(ui);
    fill(R, { 0, 0, w, H }, 0x202124);
    fill(R, { 0, H - 1, w, 1 }, 0x3a3c41);

    for (size_t i = 0; i < menus.size(); ++i) {
        const Menu &m = menus[i];
        bool hot = (int)i == open_menu ||
                   (mx >= m.title_rect.x && mx < m.title_rect.x + m.title_rect.w && my < H);
        if (hot) fill(R, m.title_rect, (int)i == open_menu ? accent : 0x303338);
        ui.draw(UiText::BODY, m.title, m.title_rect.x + pad,
                (H - ui.line(UiText::BODY)) / 2, (int)i == open_menu ? 0x101114 : 0xd6d8dc);
    }
    // the notes, from the right edge inwards, so the longest menu title cannot push them off
    float rx = (float)w - pad;
    // not past the titles: a long name would otherwise be drawn over the last menu
    const float left_stop = menus.empty() ? 0.0f
        : (float)(menus.back().title_rect.x + menus.back().title_rect.w) + pad * 2;
    for (const auto &n : notes) {
        if (n.text.empty()) continue;
        const float tw = ui.width(UiText::BODY, n.text);
        const float bw = tw + (n.boxed ? pad * 2 : 0);
        if (rx - bw < left_stop) break;               // no room left: leave the rest out
        rx -= bw;
        const float ty = (H - ui.line(UiText::BODY)) / 2;
        if (n.boxed) {
            fill(R, { (int)rx, 3, (int)bw, H - 7 }, n.colour);
            ui.draw(UiText::BODY, n.text, rx + pad, ty, 0x101114);
        } else {
            ui.draw(UiText::BODY, n.text, rx, ty, n.colour);
        }
        rx -= pad * 1.5f;
    }

    if (open_menu < 0 || open_menu >= (int)menus.size()) { panel_rect = {0,0,0,0}; return; }

    const Menu &m = menus[open_menu];
    const float mw = menu_width(ui, m.items);
    float y = H;
    for (const auto &it : m.items) y += (it.cmd == -1) ? item_h * 0.4f : item_h;
    panel_rect = { m.title_rect.x, H, (int)mw, (int)(y - H) + (int)pad };

    fill(R, panel_rect, 0x26282c);
    frame(R, panel_rect, 0x4a4d53);

    float iy = H + pad * 0.4f;
    for (size_t k = 0; k < m.items.size(); ++k) {
        const MenuItem &it = m.items[k];
        if (it.cmd == -1) {
            fill(R, { panel_rect.x + (int)pad, (int)iy + (int)(item_h * 0.2f),
                      panel_rect.w - (int)pad * 2, 1 }, 0x45484e);
            iy += item_h * 0.4f;
            continue;
        }
        SDL_Rect ir{ panel_rect.x + 1, (int)iy, panel_rect.w - 2, (int)item_h };
        const bool hot = mx >= ir.x && mx < ir.x + ir.w && my >= ir.y && my < ir.y + ir.h;
        if (hot && !it.disabled) fill(R, ir, 0x33363c);
        uint32_t col = it.disabled ? 0x6b6e74 : 0xd6d8dc;
        if (it.checked) tick(R, ir.x + pad, iy + item_h * 0.15f, item_h * 0.7f, accent);
        ui.draw(UiText::BODY, it.label, ir.x + pad * 2.6f, iy, col);
        if (!it.sub.empty()) arrow(R, ir.x + ir.w - pad * 2.0f, iy, item_h, col);
        iy += item_h;
    }

    // the open submenu, beside its row
    sub_rect = { 0, 0, 0, 0 };
    if (open_sub >= 0 && open_sub < (int)m.items.size() && !m.items[open_sub].sub.empty()) {
        const auto &sub = m.items[open_sub].sub;
        float sy = H + pad * 0.4f;
        for (int k = 0; k < open_sub; ++k) sy += (m.items[k].cmd == -1) ? item_h * 0.4f : item_h;
        const float sw = menu_width(ui, sub);
        sub_rect = { panel_rect.x + panel_rect.w - 2, (int)sy,
                     (int)sw, (int)(sub.size() * item_h) + (int)pad };
        fill(R, sub_rect, 0x26282c);
        frame(R, sub_rect, 0x4a4d53);
        float y2 = sy + pad * 0.4f;
        for (const auto &it : sub) {
            SDL_Rect ir{ sub_rect.x + 1, (int)y2, sub_rect.w - 2, (int)item_h };
            if (mx >= ir.x && mx < ir.x + ir.w && my >= ir.y && my < ir.y + ir.h && !it.disabled)
                fill(R, ir, 0x33363c);
            if (it.checked) tick(R, ir.x + pad, y2 + item_h * 0.15f, item_h * 0.7f, accent);
            ui.draw(UiText::BODY, it.label, ir.x + pad * 2.6f, y2,
                    it.disabled ? 0x6b6e74 : 0xd6d8dc);
            y2 += item_h;
        }
    }
}

int MenuBar::click(int x, int y, UiText &ui, bool &used) {
    used = false;
    const int H = (int)height(ui);
    layout(ui, 0);

    if (y < H) {                                   // a title
        used = true;
        for (size_t i = 0; i < menus.size(); ++i) {
            const SDL_Rect &r = menus[i].title_rect;
            if (x >= r.x && x < r.x + r.w) {
                if (open_menu == (int)i) close();
                else { open_menu = (int)i; open_sub = -1; }
                return CMD_NONE;
            }
        }
        close();
        return CMD_NONE;
    }
    if (open_menu < 0) return CMD_NONE;
    const Menu &m = menus[open_menu];

    // the submenu takes the click first: it sits on top
    if (open_sub >= 0 && sub_rect.w > 0 &&
        x >= sub_rect.x && x < sub_rect.x + sub_rect.w &&
        y >= sub_rect.y && y < sub_rect.y + sub_rect.h) {
        used = true;
        const auto &sub = m.items[open_sub].sub;
        int k = (int)((y - sub_rect.y - (int)(pad * 0.4f)) / item_h);
        if (k >= 0 && k < (int)sub.size() && !sub[k].disabled) { int c = sub[k].cmd; close(); return c; }
        return CMD_NONE;
    }

    if (x >= panel_rect.x && x < panel_rect.x + panel_rect.w &&
        y >= panel_rect.y && y < panel_rect.y + panel_rect.h) {
        used = true;
        float iy = H + pad * 0.4f;
        for (size_t k = 0; k < m.items.size(); ++k) {
            const MenuItem &it = m.items[k];
            const float h = (it.cmd == -1) ? item_h * 0.4f : item_h;
            if (y >= iy && y < iy + h) {
                if (it.cmd == -1 || it.disabled) return CMD_NONE;
                if (!it.sub.empty()) { open_sub = (open_sub == (int)k) ? -1 : (int)k; return CMD_NONE; }
                int c = it.cmd; close(); return c;
            }
            iy += h;
        }
        return CMD_NONE;
    }
    close();                                       // a click anywhere else shuts the menu
    return CMD_NONE;
}

SDL_Rect MenuBar::covered(UiText &ui, int w) const {
    SDL_Rect r{ 0, 0, w, (int)height(ui) };
    auto grow = [&](const SDL_Rect &o) {
        if (o.w <= 0 || o.h <= 0) return;
        int x1 = std::min(r.x, o.x), y1 = std::min(r.y, o.y);
        int x2 = std::max(r.x + r.w, o.x + o.w), y2 = std::max(r.y + r.h, o.y + o.h);
        r = { x1, y1, x2 - x1, y2 - y1 };
    };
    grow(panel_rect); grow(sub_rect);
    return r;
}
