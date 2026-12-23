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
#include <X11/keysym.h>

#include <cstring>
#include <cstdlib>
#include <cstdio>
#include <string>
#include <vector>
#include <chrono>

#include "asr10_engine.h"   // EngineSnapshot only: the engine itself stays in the plug-in's .so
#include "ports.inc"
#include "asr10_ui_iface.h"
#include "rack_offscreen.h"
#include "display_colours.h"
#include "menubar.h"
#include "floppy_page.h"
#include "scsi_page.h"
#include "ui_text.h"
#include <sys/stat.h>
#include <fstream>
#include <cstdio>

enum Cmd {
    C_OPEN_DISK = 1, C_SAVE_DISK, C_EJECT, C_RESET,
    C_SCREEN_VFD = 10, C_SCREEN_LCD,
    C_RELOAD_SETTINGS = 20, C_FAST_DISK,
    C_FLOPPY_PAGE = 30, C_FLOPPY_FOLDER,
    C_SCSI_PAGE = 40, C_SCSI_FOLDER, C_SCSI_LIBRARY, C_SCSI_NEW_DRIVE,
    C_STATE_FOLDER = 50,
    C_COLOUR_0 = 100,          // + index in DISPLAY_COLOURS
    C_STATE_SAVE_0 = 200,      // + slot 0..7
    C_STATE_LOAD_0 = 220
};

// zenity or kdialog, as src/native_menu.cpp does for its folder picker on Linux
static std::string run_dialog(const std::string &cmd) {
    FILE *f = popen(cmd.c_str(), "r");
    if (!f) return "";
    char buf[4096]; std::string out;
    while (fgets(buf, sizeof buf, f)) out += buf;
    int rc = pclose(f);
    while (!out.empty() && (out.back() == '\n' || out.back() == '\r')) out.pop_back();
    return rc == 0 ? out : std::string();
}
static std::string pick_file(const std::string &title) {
    std::string t; for (char c : title) if (c != '"' && c != '\\' && c != '$' && c != '`') t += c;
    std::string r = run_dialog("zenity --file-selection --title=\"" + t +
        "\" --file-filter=\"Disk images | *.img *.IMG *.hfe *.HFE *.eda *.EDA *.ede *.EDE *.iso *.ISO\" "
        "--file-filter=\"All files | *\" 2>/dev/null");
    if (r.empty()) r = run_dialog("kdialog --getopenfilename . --title \"" + t + "\" 2>/dev/null");
    return r;
}
static std::string pick_folder(const std::string &title) {
    std::string t; for (char c : title) if (c != '"' && c != '\\' && c != '$' && c != '`') t += c;
    std::string r = run_dialog("zenity --file-selection --directory --title=\"" + t + "\" 2>/dev/null");
    if (r.empty()) r = run_dialog("kdialog --getexistingdirectory . --title \"" + t + "\" 2>/dev/null");
    return r;
}
static std::string iface_str(const Asr10UiIface *a, LV2_Handle h, int which) {
    char buf[4096] = {0};
    a->folder(h, which, buf, sizeof buf);
    return buf;
}
// Where a page starts. The app's own setting wins; failing that, the folder shipped inside
// the bundle (asr10.lv2/floppies, asr10.lv2/scsi). "Choose Folder..." still overrides both -
// these are only a starting point, not a restriction.
static std::string page_folder(const Asr10UiIface *a, LV2_Handle h, int which, const char *fallback) {
    std::string d = iface_str(a, h, which);
    if (!d.empty()) return d;
    char mod[4096] = {0};
    a->module_dir(h, mod, sizeof mod);
    if (!mod[0]) return d;
    std::string b = std::string(mod) + "/" + fallback;
    struct stat sb;
    return (stat(b.c_str(), &sb) == 0 && S_ISDIR(sb.st_mode)) ? b : d;
}

#define ASR10_URI "https://github.com/maarthome/Ensoniq-ASR-10-Emulator#asr10"
#define ASR10_X11UI_URI "https://github.com/maarthome/Ensoniq-ASR-10-Emulator#x11ui"

// 1870 x 515 panel units. 1400 is the default: the legends and the display stay crisp over
// VNC, which is how this GUI is actually used, and the window is resizable either way.
static const int DEFAULT_W = 1400;
static int panel_height(int w) { return (int)(w * (double)RackUI::PH / RackUI::PW) + 8; }

static std::string state_dir(const Asr10UiIface *a, LV2_Handle h) {
    char buf[4096] = {0};
    a->user_dir(h, buf, sizeof buf);
    std::string d = std::string(buf) + "/states";
    mkdir(d.c_str(), 0755);
    return d;
}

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
    // our own surface: the panel is copied into it, then the menu bar and the pages are
    // drawn on top with SDL's software renderer
    SDL_Surface *surf = nullptr;
    SDL_Renderer *R = nullptr;
    SDL_Texture *panel_tex = nullptr;
    UiText text;
    MenuBar bar;
    // the host's way in for control ports: the fast disk setting is one, so the host is told
    // rather than the engine being changed behind its back
    LV2UI_Write_Function write = nullptr;
    LV2UI_Controller controller = nullptr;
    FloppyPage floppy;
    ScsiPage scsi;
    int page = 0;                 // 0 none, 1 floppy, 2 scsi
    int menu_h = 0;
    int lcd = 0, colour = 0;      // View: this GUI's own choice of display
    int mouse_x = 0, mouse_y = 0;
    std::string status;
    uint32_t status_t = 0;

    // what the pointer is doing
    int held_button = -1;                     // panel button index currently pressed
    int drag = 0;                             // 1 = volume slider, 2 = data slider, 3 = input knob
    float volume = 1.0f, data = 0.5f;
    float knob_start = 0; int knob_y0 = 0;
    bool power_held = false;
    bool need_full = true;
    uint32_t settings_t = 0;        // check_settings() stats a file and takes the engine lock
    uint32_t drawn_t = 0;           // last redraw: snapshot() competes with the audio thread
};

// ------------------------------------------------------------------ the menus

static void build_menus(Asr10X11UI *ui) {
    ui->bar.menus.clear();

    Menu file{ "File", {} };
    file.items.push_back({ "Open Disk...", C_OPEN_DISK });
    file.items.push_back({ "Save Disk", C_SAVE_DISK });
    file.items.push_back({ "Eject Disk", C_EJECT });
    file.items.push_back({ "", -1 });
    file.items.push_back({ "Reset", C_RESET });
    ui->bar.menus.push_back(file);

    Menu view{ "View", {} };
    view.items.push_back({ "Screen: VFD", C_SCREEN_VFD, ui->lcd == 0 });
    view.items.push_back({ "Screen: LCD", C_SCREEN_LCD, ui->lcd != 0 });
    view.items.push_back({ "", -1 });
    MenuItem colours{ "Colour", -3 };
    for (int i = 0; i < N_DISPLAY_COLOURS; ++i)
        colours.sub.push_back({ DISPLAY_COLOURS[i].name, C_COLOUR_0 + i, i == ui->colour });
    view.items.push_back(colours);
    ui->bar.menus.push_back(view);

    Menu set{ "Settings", {} };
    set.items.push_back({ "Audio device and buffer: the host's", -2, false, true });
    set.items.push_back({ "", -1 });
    set.items.push_back({ "Reload settings from the app", C_RELOAD_SETTINGS });
    set.items.push_back({ "", -1 });
    // the machine reads its disks ahead when this is on; it is a control port, so the host
    // is told rather than the engine being poked behind its back
    set.items.push_back({ "Fast disk access", C_FAST_DISK,
                          ui->api->fast_disk && ui->api->fast_disk(ui->plugin), false });
    ui->bar.menus.push_back(set);

    Menu oex{ "OEX", {} };
    oex.items.push_back({ "Output Expander", -2, false, true });
    oex.items.push_back({ "", -1 });
    oex.items.push_back({ "Aux 1-3 follow the host's", -2, false, true });
    oex.items.push_back({ "connections to the aux ports", -2, false, true });
    ui->bar.menus.push_back(oex);

    Menu fl{ "Floppy", {} };
    fl.items.push_back({ "Disk Library...", C_FLOPPY_PAGE });
    fl.items.push_back({ "Choose Folder...", C_FLOPPY_FOLDER });
    ui->bar.menus.push_back(fl);

    Menu sc{ "SCSI", {} };
    sc.items.push_back({ "SCSI Drives...", C_SCSI_PAGE });
    sc.items.push_back({ "Choose Folder...", C_SCSI_FOLDER });
    sc.items.push_back({ "Choose Drive Library...", C_SCSI_LIBRARY });
    sc.items.push_back({ "", -1 });
    sc.items.push_back({ "New Drive Image...", C_SCSI_NEW_DRIVE });
    ui->bar.menus.push_back(sc);

    Menu st{ "States", {} };
    MenuItem sv{ "Save State", -3 }, ld{ "Load State", -3 };
    const std::string dir = state_dir(ui->api, ui->plugin);
    for (int i = 0; i < 8; ++i) {
        const std::string f = dir + "/slot" + std::to_string(i + 1) + ".asr";
        struct stat sb;
        const bool used = stat(f.c_str(), &sb) == 0 && sb.st_size > 0;
        sv.sub.push_back({ "Slot " + std::to_string(i + 1) + (used ? "  (in use)" : ""), C_STATE_SAVE_0 + i });
        ld.sub.push_back({ "Slot " + std::to_string(i + 1) + (used ? "" : "  (empty)"),
                           C_STATE_LOAD_0 + i, false, !used });
    }
    st.items.push_back(sv);
    st.items.push_back(ld);
    st.items.push_back({ "", -1 });
    st.items.push_back({ "Open States Folder", C_STATE_FOLDER });
    ui->bar.menus.push_back(st);
}

static void say(Asr10X11UI *ui, const std::string &s) { ui->status = s; ui->status_t = now_ms(); }

static void save_state(Asr10X11UI *ui, int slot) {
    const size_t n = ui->api->machine_state(ui->plugin, nullptr, 0);
    if (!n) { say(ui, "Nothing to save: the machine has not booted"); return; }
    std::vector<uint8_t> buf(n);
    ui->api->machine_state(ui->plugin, buf.data(), buf.size());
    char fp[4096] = {0};
    ui->api->floppy_path(ui->plugin, fp, sizeof fp);
    const std::string f = state_dir(ui->api, ui->plugin) + "/slot" + std::to_string(slot + 1) + ".asr";
    std::ofstream o(f, std::ios::binary);
    if (!o) { say(ui, "Could not write " + f); return; }
    const uint32_t len = (uint32_t)strlen(fp);
    o.write("ASR1", 4);
    o.write((const char *)&len, 4);
    o.write(fp, len);
    o.write((const char *)buf.data(), (std::streamsize)buf.size());
    say(ui, "Saved to slot " + std::to_string(slot + 1));
    build_menus(ui);
}

static void load_state(Asr10X11UI *ui, int slot) {
    const std::string f = state_dir(ui->api, ui->plugin) + "/slot" + std::to_string(slot + 1) + ".asr";
    std::ifstream in(f, std::ios::binary);
    if (!in) { say(ui, "Slot " + std::to_string(slot + 1) + " is empty"); return; }
    char magic[4]; uint32_t len = 0;
    in.read(magic, 4); in.read((char *)&len, 4);
    if (memcmp(magic, "ASR1", 4) != 0 || len > 4096) { say(ui, "Slot " + std::to_string(slot + 1) + " is not a state"); return; }
    std::string fp(len, 0);
    if (len) in.read(&fp[0], len);
    std::vector<uint8_t> buf((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
    ui->api->restore_state(ui->plugin, fp.c_str(), buf.data(), buf.size());
    say(ui, "Loaded slot " + std::to_string(slot + 1));
}

static void do_command(Asr10X11UI *ui, int cmd) {
    if (cmd >= C_STATE_SAVE_0 && cmd < C_STATE_SAVE_0 + 8) { save_state(ui, cmd - C_STATE_SAVE_0); return; }
    if (cmd >= C_STATE_LOAD_0 && cmd < C_STATE_LOAD_0 + 8) { load_state(ui, cmd - C_STATE_LOAD_0); return; }
    if (cmd >= C_COLOUR_0 && cmd < C_COLOUR_0 + N_DISPLAY_COLOURS) {
        ui->colour = cmd - C_COLOUR_0; ui->need_full = true; build_menus(ui); return;
    }
    switch (cmd) {
        case C_OPEN_DISK: {
            const std::string f = pick_file("Open a disk image");
            if (!f.empty()) { ui->api->insert_disk(ui->plugin, f.c_str()); say(ui, "Inserted " + f); }
            else say(ui, "No file chosen (zenity or kdialog is needed)");
            break;
        }
        case C_SAVE_DISK: ui->api->save_floppy(ui->plugin); say(ui, "Disk saved"); break;
        case C_EJECT:     ui->api->eject_disk(ui->plugin); say(ui, "Disk ejected"); break;
        case C_RESET:     ui->api->power_reset(ui->plugin); say(ui, "Reset"); break;
        case C_SCREEN_VFD: ui->lcd = 0; ui->need_full = true; build_menus(ui); break;
        case C_SCREEN_LCD: ui->lcd = 1; ui->need_full = true; build_menus(ui); break;
        case C_RELOAD_SETTINGS: ui->api->check_settings(ui->plugin); say(ui, "Settings reloaded"); break;

        case C_FAST_DISK: {
            const bool on = ui->api->fast_disk && ui->api->fast_disk(ui->plugin);
            if (ui->write && ui->controller) {
                const float v = on ? 0.0f : 1.0f;
                ui->write(ui->controller, P_FAST_DISK, sizeof v, 0, &v);
                say(ui, on ? "Fast disk access off" : "Fast disk access on");
            } else {
                say(ui, "The host is not taking control changes from this interface");
            }
            break;
        }

        case C_SCSI_NEW_DRIVE: {
            if (!ui->api->new_drive) { say(ui, "This plug-in cannot make drives"); break; }
            // the same folder the SCSI page uses: the chosen one, or the bundle's own scsi
            const std::string folder = page_folder(ui->api, ui->plugin, 2, "scsi");
            if (folder.empty()) {
                say(ui, "No drives folder - choose one with SCSI > Choose Folder...");
                break;
            }
            std::string name = run_dialog(
                "zenity --entry --title=\"New Drive Image\" "
                "--text=\"Name for the new drive\" --entry-text=NEWDRIVE 2>/dev/null");
            if (name.empty())
                name = run_dialog("kdialog --inputbox \"Name for the new drive\" NEWDRIVE "
                                  "2>/dev/null");
            if (name.empty()) break;                                    // cancelled
            std::string mb = run_dialog(
                "zenity --entry --title=\"New Drive Image\" "
                "--text=\"Size in MB, 50 to 2048\" --entry-text=150 2>/dev/null");
            if (mb.empty())
                mb = run_dialog("kdialog --inputbox \"Size in MB, 50 to 2048\" 150 2>/dev/null");
            if (mb.empty()) break;
            const int size = atoi(mb.c_str());
            if (size < 50 || size > 2048) { say(ui, "A drive is 50 to 2048 MB"); break; }
            if (std::filesystem::u8path(name).extension().empty()) name += ".hd";
            const std::string path =
                (std::filesystem::u8path(folder) / std::filesystem::u8path(name)).u8string();
            std::error_code ec;
            if (std::filesystem::exists(std::filesystem::u8path(path), ec)) {
                say(ui, name + " already exists");
                break;
            }
            int id = -1;                                                // the first free ID
            for (int i = 0; i < 7; ++i) {
                if (i == 3) continue;                                   // the machine's own
                char b[4096] = {0};
                ui->api->scsi_bus(ui->plugin, i, b, sizeof b);
                if (!b[0]) { id = i; break; }
            }
            if (id < 0) { say(ui, "No free SCSI ID"); break; }
            ui->api->new_drive(ui->plugin, path.c_str(), size, id);
            say(ui, "Making " + name + " on SCSI " + std::to_string(id) + "...");
            break;
        }
        case C_FLOPPY_PAGE:
            ui->floppy.set_folder(page_folder(ui->api, ui->plugin, 0, "floppies"));
            ui->floppy.set_labels_folder(iface_str(ui->api, ui->plugin, 3));
            ui->page = 1; ui->need_full = true; break;
        case C_FLOPPY_FOLDER: {
            const std::string d = pick_folder("Folder with disk images");
            if (!d.empty()) { ui->floppy.set_folder(d); ui->page = 1; ui->need_full = true; }
            break;
        }
        case C_SCSI_PAGE:
            ui->scsi.set_folder(page_folder(ui->api, ui->plugin, 2, "scsi"));
            ui->scsi.set_labels_folder(iface_str(ui->api, ui->plugin, 3));
            ui->page = 2; ui->need_full = true; break;
        case C_SCSI_FOLDER: {
            const std::string d = pick_folder("Folder with SCSI drive images");
            if (!d.empty()) { ui->scsi.set_folder(d); ui->page = 2; ui->need_full = true; }
            break;
        }
        case C_SCSI_LIBRARY: {
            const std::string d = pick_folder("SCSI drive library folder");
            if (!d.empty()) { ui->scsi.set_folder(d); ui->page = 2; ui->need_full = true; }
            break;
        }
        case C_STATE_FOLDER: {
            const std::string d = state_dir(ui->api, ui->plugin);
            if (system(("xdg-open \"" + d + "\" >/dev/null 2>&1 &").c_str()) != 0) say(ui, d);
            break;
        }
        default: break;
    }
}

// ------------------------------------------------------------------ drawing

// the window is the menu bar plus the panel; everything is drawn into one surface
static bool build_surface(Asr10X11UI *ui) {
    if (ui->panel_tex) { SDL_DestroyTexture(ui->panel_tex); ui->panel_tex = nullptr; }
    if (ui->R) { SDL_DestroyRenderer(ui->R); ui->R = nullptr; }
    if (ui->surf) { SDL_FreeSurface(ui->surf); ui->surf = nullptr; }
    if (ui->image) { ui->image->data = nullptr; XDestroyImage(ui->image); ui->image = nullptr; }

    ui->w = ui->off->width();
    ui->h = ui->menu_h + ui->off->height();
    ui->surf = SDL_CreateRGBSurfaceWithFormat(0, ui->w, ui->h, 32, SDL_PIXELFORMAT_ARGB8888);
    if (!ui->surf) return false;
    ui->R = SDL_CreateSoftwareRenderer(ui->surf);
    if (!ui->R) return false;
    ui->panel_tex = SDL_CreateTexture(ui->R, SDL_PIXELFORMAT_ARGB8888,
                                      SDL_TEXTUREACCESS_STREAMING, ui->off->width(), ui->off->height());
    ui->text.init(ui->R);
    ui->menu_h = (int)ui->bar.height(ui->text);
    // the menu bar's height is known only once the font is loaded: size the window again
    if (ui->h != ui->menu_h + ui->off->height()) {
        ui->h = ui->menu_h + ui->off->height();
        SDL_FreeSurface(ui->surf);
        ui->surf = SDL_CreateRGBSurfaceWithFormat(0, ui->w, ui->h, 32, SDL_PIXELFORMAT_ARGB8888);
        SDL_DestroyRenderer(ui->R);
        ui->R = SDL_CreateSoftwareRenderer(ui->surf);
        SDL_DestroyTexture(ui->panel_tex);
        ui->panel_tex = SDL_CreateTexture(ui->R, SDL_PIXELFORMAT_ARGB8888,
                                          SDL_TEXTUREACCESS_STREAMING, ui->off->width(), ui->off->height());
        ui->text.init(ui->R);
    }
    ui->image = XCreateImage(ui->dpy, DefaultVisual(ui->dpy, DefaultScreen(ui->dpy)),
                             24, ZPixmap, 0, (char *)ui->surf->pixels, ui->w, ui->h, 32, ui->surf->pitch);
    ui->need_full = true;
    return true;
}

// rebuild everything at a new width, keeping the panel's proportions
static bool resize_to(Asr10X11UI *ui, int w) {
    if (w < 480) w = 480;
    if (w > 4096) w = 4096;
    if (ui->off && ui->off->width() == w) return false;
    ui->floppy.release_textures();
    ui->scsi.release_textures();
    delete ui->off;
    ui->off = new RackOffscreen(w);
    if (!ui->off->ok()) return false;
    build_surface(ui);
    XResizeWindow(ui->dpy, ui->win, ui->w, ui->h);
    return true;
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

    ui->off->set_lcd(ui->lcd != 0);
    const DisplayColour &dc = display_colour(ui->colour);
    ui->off->set_colour(dc.vfd, dc.accent);
    if (full) ui->off->invalidate();

    const bool panel_changed = ui->off->render(rs);
    const bool overlay = ui->bar.is_open() || ui->page != 0;
    if (!panel_changed && !full && !overlay) return;

    // the panel, under the menu bar
    SDL_UpdateTexture(ui->panel_tex, nullptr, ui->off->pixels(), ui->off->pitch());
    SDL_Rect dst{ 0, ui->menu_h, ui->off->width(), ui->off->height() };
    SDL_RenderCopy(ui->R, ui->panel_tex, nullptr, &dst);

    // a page covers the panel, as it does in the stand-alone program and the VST3 editor
    if (ui->page) {
        SDL_Rect area{ 0, ui->menu_h, ui->w, ui->h - ui->menu_h };
        const int mx = ui->mouse_x, my = ui->mouse_y;
        if (ui->page == 1) {
            char fp[4096] = {0};
            ui->api->floppy_path(ui->plugin, fp, sizeof fp);
            ui->floppy.draw(ui->R, ui->text, area, fp, dc.accent, mx, my);
        } else {
            std::string bus[8];
            for (int i = 0; i < 8; ++i) {
                char b[4096] = {0};
                ui->api->scsi_bus(ui->plugin, i, b, sizeof b);
                bus[i] = b;
            }
            ui->scsi.draw(ui->R, ui->text, area, bus, 3, dc.accent, mx, my);
        }
    }

    // what the machine is doing, at the right-hand end of the bar, as the MOD interface
    // shows it: whether fast disk access is on, and which device is selected with what in it
    ui->bar.notes.clear();
    {
        char buf[4096] = {0};
        const int dev = ui->api->current_device ? ui->api->current_device(ui->plugin) : -2;
        if (dev >= -1) {
            std::string tag, name;
            if (dev == -1) {
                tag = "FLOPPY";
                ui->api->floppy_path(ui->plugin, buf, sizeof buf);
            } else {
                tag = "SCSI " + std::to_string(dev);
                ui->api->scsi_bus(ui->plugin, dev, buf, sizeof buf);
            }
            name = std::filesystem::u8path(buf).stem().u8string();
            if (name.size() > 18) name = name.substr(0, 17) + "\u2026";
            ui->bar.notes.push_back({ tag + (name.empty() ? " empty" : " " + name),
                                      0x9aa0a6, false });
        }
        if (ui->api->fast_disk && ui->api->fast_disk(ui->plugin))
            ui->bar.notes.push_back({ "FAST DISK", dc.accent, true });
    }

    ui->bar.draw(ui->R, ui->text, ui->w, dc.accent, ui->mouse_x, ui->mouse_y);

    if (!ui->status.empty() && now_ms() - ui->status_t < 4000) {
        const float tw = ui->text.width(UiText::BODY, ui->status) + 16;
        SDL_Rect sr{ ui->w - (int)tw - 8, ui->menu_h + 6, (int)tw, (int)ui->text.line(UiText::BODY) + 6 };
        SDL_SetRenderDrawBlendMode(ui->R, SDL_BLENDMODE_BLEND);
        SDL_SetRenderDrawColor(ui->R, 0x18, 0x1a, 0x1d, 220);
        SDL_RenderFillRect(ui->R, &sr);
        ui->text.draw(UiText::BODY, ui->status, sr.x + 8, sr.y + 3, dc.accent);
    } else if (!ui->status.empty()) ui->status.clear();

    SDL_RenderPresent(ui->R);
    XPutImage(ui->dpy, ui->win, ui->gc, ui->image, 0, 0, 0, 0, ui->w, ui->h);
    XFlush(ui->dpy);
}

// ------------------------------------------------------------------ pointer

// x, y are already in panel coordinates (the menu bar's height taken off)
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
                                LV2UI_Write_Function write, LV2UI_Controller controller,
                                LV2UI_Widget *widget, const LV2_Feature *const *features) {
    auto *ui = new Asr10X11UI();
    ui->write = write;
    ui->controller = controller;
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
    ui->menu_h = 26;                          // provisional until the font is loaded
    ui->h = ui->menu_h + ui->off->height();

    const int scr = DefaultScreen(ui->dpy);
    Window root = ui->parent ? ui->parent : RootWindow(ui->dpy, scr);
    ui->win = XCreateSimpleWindow(ui->dpy, root, 0, 0, ui->w, ui->h, 0,
                                  BlackPixel(ui->dpy, scr), BlackPixel(ui->dpy, scr));
    XSelectInput(ui->dpy, ui->win, ExposureMask | ButtonPressMask | ButtonReleaseMask |
                                   PointerMotionMask | StructureNotifyMask | KeyPressMask);
    ui->gc = XCreateGC(ui->dpy, ui->win, 0, nullptr);
    if (!build_surface(ui)) { XCloseDisplay(ui->dpy); delete ui->off; delete ui; return nullptr; }
    build_menus(ui);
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
    ui->floppy.release_textures();
    ui->scsi.release_textures();
    if (ui->panel_tex) SDL_DestroyTexture(ui->panel_tex);
    if (ui->R) SDL_DestroyRenderer(ui->R);
    if (ui->image) { ui->image->data = nullptr; XDestroyImage(ui->image); }
    if (ui->surf) SDL_FreeSurface(ui->surf);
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
            case ButtonPress: {
                const int bx = e.xbutton.x, by = e.xbutton.y;
                const int py = by - ui->menu_h;            // panel coordinates
                if (e.xbutton.button == 1) {
                    bool used = false;
                    const int cmd = ui->bar.click(bx, by, ui->text, used);
                    if (cmd != MenuBar::CMD_NONE) { do_command(ui, cmd); ui->need_full = true; break; }
                    if (used) { ui->need_full = true; break; }
                    if (ui->page) {
                        // A page is laid out with area.y = menu_h, so its rectangles are in
                        // surface coordinates: click it with by, not the panel's py. (Getting
                        // this wrong put every hit one menu bar too high - wide enough to still
                        // land on a drive card, not on the Close button.)
                        std::string path; int id = 0;
                        if (ui->page == 1) {
                            switch (ui->floppy.click(bx, by, path)) {
                                case FloppyPage::INSERT: ui->api->insert_disk(ui->plugin, path.c_str());
                                                         ui->page = 0; break;
                                case FloppyPage::EJECT:  ui->api->eject_disk(ui->plugin); break;
                                case FloppyPage::CLOSE:  ui->page = 0; break;
                                case FloppyPage::CHOOSE_FOLDER: do_command(ui, C_FLOPPY_FOLDER); break;
                                case FloppyPage::RESCAN: ui->floppy.rescan(); break;
                                default: break;
                            }
                        } else {
                            switch (ui->scsi.click(bx, by, path, id)) {
                                case ScsiPage::MOUNT:   ui->api->mount_scsi(ui->plugin, id, path.c_str(),
                                                                            ui->scsi.mount_type()); break;
                                case ScsiPage::UNMOUNT: ui->api->unmount_scsi(ui->plugin, id); break;
                                case ScsiPage::CLOSE:   ui->page = 0; break;
                                case ScsiPage::CHOOSE_FOLDER: do_command(ui, C_SCSI_FOLDER); break;
                                case ScsiPage::RESCAN:  ui->scsi.rescan(); break;
                                default: break;
                            }
                        }
                        ui->need_full = true;
                        break;
                    }
                    if (py >= 0) press(ui, bx, py);
                } else if (e.xbutton.button == 4 || e.xbutton.button == 5) {
                    const float dy = e.xbutton.button == 4 ? 1.0f : -1.0f;
                    if (ui->page == 1) { ui->floppy.wheel(dy); ui->need_full = true; }
                    else if (ui->page == 2) { ui->scsi.wheel(dy); ui->need_full = true; }
                    else {
                        RackUI::Knob k = ui->off->ui().input_knob();
                        if (RackUI::knob_hit(k, bx, py)) {
                            float t = ui->api->input_level(ui->plugin) + dy * 0.02f;
                            t = t < 0 ? 0 : (t > 1 ? 1 : t);
                            ui->api->set_input_level(ui->plugin, t);
                        }
                    }
                }
                break;
            }
            case ButtonRelease: if (e.xbutton.button == 1) release(ui); break;
            case MotionNotify:
                ui->mouse_x = e.xmotion.x; ui->mouse_y = e.xmotion.y;
                if (ui->bar.is_open() || ui->page) ui->need_full = true;
                else motion(ui, e.xmotion.x, e.xmotion.y - ui->menu_h);
                break;
            case ConfigureNotify:
                // the host or the user resized us: follow, keeping the panel's proportions
                if (e.xconfigure.width > 0 && e.xconfigure.width != ui->w) {
                    if (resize_to(ui, e.xconfigure.width)) expose = true;
                }
                break;
            case KeyPress: {
                KeySym ks = XLookupKeysym(&e.xkey, 0);
                if (ks == XK_Escape) {
                    if (ui->bar.is_open()) ui->bar.close();
                    else if (ui->page) ui->page = 0;
                    ui->need_full = true;
                }
                break;
            }
            default: break;
        }
    }
    // check_settings() stats the app's .cfg and takes the engine's lock, which the audio
    // thread also wants: once a second, not every frame
    const uint32_t t = now_ms();
    if (t - ui->settings_t > 1000) { ui->settings_t = t; ui->api->check_settings(ui->plugin); }

    if ((ui->page == 1 && ui->floppy.animating()) || (ui->page == 2 && ui->scsi.animating()))
        ui->need_full = true;

    // Every redraw calls snapshot(), which takes the engine's process-wide lock - the same
    // one the audio thread needs each cycle. Hosts idle a UI as often as they please, so
    // cap it at 25 Hz: past that it only steals the lock from the machine. An expose or a
    // click still draws at once, so the GUI stays responsive.
    const bool urgent = expose || ui->bar.is_open() || ui->page != 0;
    if (!urgent && t - ui->drawn_t < 40) return 0;
    ui->drawn_t = t;

    redraw(ui, expose || ui->need_full);
    ui->need_full = false;
    return 0;
}

static int ui_resize_cb(LV2UI_Feature_Handle handle, int w, int) {
    auto *ui = (Asr10X11UI *)handle;
    if (!ui) return 1;
    resize_to(ui, w);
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
