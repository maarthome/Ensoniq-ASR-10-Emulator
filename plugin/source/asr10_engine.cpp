#include "asr10_engine.h"
#include "efe_disk.h"
#include "search_dirs.h"
#include "hfe_image.h"
#include "os_disk.h"
#include "settings.h"
#include "input_level.h"
#include "m68k.h"
#include <cstring>
#include <cstdlib>
#include <filesystem>
#include <algorithm>
#include <chrono>
#if defined(_WIN32)
#include <windows.h>
#include <shlobj.h>
#else
#include <dlfcn.h>
#endif

namespace fs = std::filesystem;

// The folder the installer put the program in (with its roms folder), "" if it was not installed:
// Windows: the InstallLocation of its entry in the uninstall list; macOS: Applications/<product>.
static std::string installed_dir() {
#if defined(_WIN32)
    wchar_t buf[1024]; DWORD sz = sizeof buf;
    if (RegGetValueW(HKEY_LOCAL_MACHINE, L"Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\ASR10Emulator", L"InstallLocation",
                     RRF_RT_REG_SZ | RRF_SUBKEY_WOW6464KEY, nullptr, buf, &sz) != ERROR_SUCCESS) return std::string();
    std::error_code ec;
    fs::path p(buf);
    return fs::is_directory(p, ec) ? p.u8string() : std::string();
#elif defined(__APPLE__)
    std::error_code ec;
    fs::path p("/Applications/ASR-10 Emulator");
    return fs::is_directory(p / "roms", ec) ? p.u8string() : std::string();
#else
    return std::string();
#endif
}

// ------------------------------------------------------------------ shared 68000 core
static std::mutex g_mx;                 // guards every machine and the Musashi globals
static Asr10Engine *g_owner = nullptr;  // instance whose CPU context is loaded in Musashi

// AUDIO_A / AUDIO_B button indices used by the editor (same as RackUI)
static const int AUDIO_A = 40, AUDIO_B = 41;

Asr10Engine::Asr10Engine() { cpu_ctx.resize(m68k_context_size()); }

Asr10Engine::~Asr10Engine() {
    std::lock_guard<std::mutex> g(g_mx);
    if (m && m->fdc.dirty) m->fdc.save();
    if (g_owner == this) g_owner = nullptr;
    m.reset();
    g_machine = g_owner ? g_owner->m.get() : nullptr;
}

void Asr10Engine::activate() {
    if (g_owner != this) {
        if (g_owner) m68k_get_context(g_owner->cpu_ctx.data());
        m68k_set_context(cpu_ctx.data());
        g_owner = this;
    }
    g_machine = m.get();
}

static bool copy_if_missing(const fs::path &src, const fs::path &dst) {
    std::error_code ec;
    if (fs::exists(dst, ec)) {
        // The OS disk is written to, as a floppy is, so its size drifts from the one in the
        // bundle and the two cannot be compared - but an empty file is never a disk image.
        // One left behind by a copy that failed part way would otherwise be kept for ever:
        // the machine would go on booting with no OS while the image it was copied from sat
        // in the bundle, intact and never looked at again.
        const auto n = fs::file_size(dst, ec);
        if (!ec && n > 0) return true;
        ec.clear();
        fs::remove(dst, ec);
        ec.clear();
    }
    if (!fs::exists(src, ec)) return false;
    fs::create_directories(dst.parent_path(), ec);
    return fs::copy_file(src, dst, ec);
}

bool Asr10Engine::boot(const std::string &resources, const std::string &user) {
    std::lock_guard<std::mutex> g(g_mx);
    res_dir = resources; user_dir = user;
    if (g_owner && g_owner != this) m68k_get_context(g_owner->cpu_ctx.data());   // keep the running one
    m.reset(new Asr10());                  // the constructor points g_machine at the new machine
    g_owner = this;
    m->set_ram_mb(16);
    m->out_rate = fs;
    m->midi_out = [this](uint8_t b) { midi_out.push_back(b); };
    // The files are where the stand-alone program finds them: its "roms" folder (the program
    // records its folder in asr10.cfg as app_dir), the per-user folder, and last the bundle.
    Settings st; st.load((fs::u8path(user) / "asr10.cfg").u8string());
    {   // installed with the installer: the files are in the folder it installed (its roms folder has the
        // ROMs and the OS disk the installer asked for), whatever program folder was recorded before
        const std::string inst = installed_dir();
        std::error_code ec2;
        if (!inst.empty() && fs::is_directory(fs::u8path(inst) / "roms", ec2)) st.app_dir = inst;
    }
    std::vector<std::string> dirs;
    if (!st.app_dir.empty()) { for (auto &d : rom_subdirs(st.app_dir)) dirs.push_back(d); dirs.push_back(st.app_dir); }
    dirs.push_back((fs::u8path(user) / "roms").u8string()); dirs.push_back(user);
    if (!resources.empty()) dirs.push_back(resources);
    app_dir = st.app_dir;
    std::string rom_dir;
    for (auto &d : dirs) if (m->load_rom_dir(d)) { rom_dir = d; break; }
    if (rom_dir.empty()) {
        err = "ASR-10 ROM not found: put asr_lo.bin and asr_hi.bin in the emulator's roms folder or in " + (fs::u8path(user) / "roms").u8string();
        return ok = false;
    }
    // the OS disk: the same image the program uses (it is written to, as a floppy is)
    std::error_code ec;
    auto find_disk = [&](const std::string &dir) -> fs::path {   // (os_disk.h)
        const std::string f = find_os_disk(dir);
        return f.empty() ? fs::path() : fs::u8path(f);
    };
    // The OS disk is looked for where the program is (its "roms" folder) and in the bundle, never in the per-user
    // folder: an image left there is not used once it has been removed from the program's folder. (An image that
    // is only in the bundle is copied to the user folder, as the bundle may not be writable; the copy is used
    // only while the bundle image exists.)
    fs::path os;
    if (!st.app_dir.empty())
        for (auto &d : rom_subdirs(st.app_dir)) { os = find_disk(d); if (!os.empty()) break; }
    if (os.empty() && !resources.empty()) {
        fs::path b = find_disk(resources);
        if (!b.empty() && copy_if_missing(b, fs::u8path(user) / b.filename())) os = fs::u8path(user) / b.filename();
    }
    os_disk = os.empty() ? std::string() : os.u8string();
    boot_scsi_ = st.boot_scsi;
    floppy = (os.empty() || st.boot_scsi) ? std::string() : os.u8string();   // boot = scsi: no floppy at start
    if (!floppy.empty() && !m->fdc.load(floppy)) {
        // Not empty, but the drive would not take it: say which file, so it is clear the
        // problem is that image and not a missing one.
        set_status("The OS disk could not be read: " + floppy);
        floppy.clear();
    }
    m->analog[Asr10::AN_VOLUME] = 980;
    apply_settings(*m, true);              // the stand-alone program's settings (asr10.cfg)
    m->reset();
    ok = true;
    set_status(floppy.empty() ? (st.boot_scsi ? "Booting from SCSI: no floppy in the drive" : "No OS disk: drop a disk image on the panel") : "");
    return true;
}

void Asr10Engine::set_status(const std::string &s) { status = s; status_serial++; }

void Asr10Engine::set_sample_rate(double rate) {
    std::lock_guard<std::mutex> g(g_mx);
    fs = rate > 1000 ? rate : 44100;
    if (m) { m->out_rate = fs; m->audio.clear(); m->audio_aux.clear(); m->audio_dig.clear(); }
}

void Asr10Engine::run_commands() {
    std::vector<std::function<void(Asr10 &)>> todo;
    { std::lock_guard<std::mutex> g(cmd_mx); todo.swap(cmds); }
    for (auto &f : todo) f(*m);
}

void Asr10Engine::ensure_frames(size_t frames) {
    for (int guard = 0; m->audio.size() / 2 < frames && guard < 10000; guard++) {
        size_t have = m->audio.size() / 2;
        double clocks = (double)(frames - have) * m->cpu_clock / fs;
        m->run((int64_t)clocks + 64);
    }
}

void Asr10Engine::process(float *const *out, const float *in_l, const float *in_r, int frames,
                          const std::vector<EngineMidi> &midi, const bool aux_active[3]) {
    std::lock_guard<std::mutex> g(g_mx);
    // When the disk runs ahead below, it may only use time this block has not already
    // spent, so the start is noted here rather than at the catch-up itself.
    const auto t_block = std::chrono::steady_clock::now();
    if (!ok || frames <= 0) {
        for (int c = 0; c < 10; c++) if (out[c]) memset(out[c], 0, sizeof(float) * (frames > 0 ? frames : 0));
        return;
    }
    activate();
    run_commands();
    bool sep_before = m->aux_separate();
    for (int i = 0; i < 3; i++) m->aux_to_main[i] = !aux_active[i];
    if (m->aux_separate() != sep_before) m->audio_aux.assign((m->audio.size() / 2) * 6, 0.0f);
    if (in_l && in_r) {
        static thread_local std::vector<float> tmp;
        tmp.resize((size_t)frames * 2);
        for (int i = 0; i < frames; i++) { tmp[2 * i] = in_l[i]; tmp[2 * i + 1] = in_r[i]; }
        m->feed_input(tmp.data(), frames, fs);
        if (m->di10) m->feed_digital(tmp.data(), frames, fs);   // the same host input is the DI-10's S/PDIF input
    }
    for (auto &e : midi) {
        ensure_frames((size_t)std::max(0, std::min(e.offset, frames)));
        for (int k = 0; k < e.len; k++) m->midi_in(e.bytes[k]);
    }
    ensure_frames((size_t)frames);
    const float *a = m->audio.data();
    if (out[0]) for (int i = 0; i < frames; i++) out[0][i] = a[2 * i];
    if (out[1]) for (int i = 0; i < frames; i++) out[1][i] = a[2 * i + 1];
    bool sep = m->aux_separate() && m->audio_aux.size() >= (size_t)frames * 6;
    for (int c = 2; c < 8; c++) {
        if (!out[c]) continue;
        if (sep) { const float *x = m->audio_aux.data(); for (int i = 0; i < frames; i++) out[c][i] = x[6 * i + (c - 2)]; }
        else memset(out[c], 0, sizeof(float) * frames);
    }
    // DI-10 S/PDIF output (outputs 9-10)
    const size_t nd = std::min((size_t)frames, m->audio_dig.size() / 2);   // (it may run a frame apart)
    for (int c = 8; c < 10; c++) {
        if (!out[c]) continue;
        const float *x = m->audio_dig.data();
        for (int i = 0; i < frames; i++) out[c][i] = (size_t)i < nd ? x[2 * i + (c - 8)] : 0.0f;
    }
    m->audio_dig.erase(m->audio_dig.begin(), m->audio_dig.begin() + (ptrdiff_t)nd * 2);
    if (m->audio_dig.size() > m->audio.size() + 64) m->audio_dig.clear();   // (keeps pace with the main stream)
    m->audio.erase(m->audio.begin(), m->audio.begin() + (size_t)frames * 2);
    if (sep) m->audio_aux.erase(m->audio_aux.begin(), m->audio_aux.begin() + (size_t)frames * 6);
    else m->audio_aux.clear();

    // Fast disk access: while a file loads or saves (sequencer stopped) the machine also runs ahead
    // for up to ~40% of this block's duration of host time; that sound is dropped, so the outputs fade
    // out over the first such block and back in after the last one.
    // (not while a slider or wheel moves: browsing the files with the Data Entry slider reads the
    // disk, and the OS must see the slider at the machine's own pace)
    // which device the machine is on: whichever moved data in this block, SCSI first
    if (m->fdc.io_count != fdc_io_)  { fdc_io_  = m->fdc.io_count;  cur_dev_ = DEV_FLOPPY; }
    if (m->scsi.io_count != scsi_io_) { scsi_io_ = m->scsi.io_count; cur_dev_ = m->scsi.last_target; }

    const int64_t now_ms = std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::steady_clock::now().time_since_epoch()).count();
    const bool fast = fast_disk_ && m->disk_busy() && now_ms - ctl_touch_ms_ > 500;
    if (fast || turbo_prev_) {
        for (int c = 0; c < 10; c++) {
            if (!out[c]) continue;
            for (int i = 0; i < frames; i++) {
                const float t = (float)i / (float)frames;
                out[c][i] *= fast ? (turbo_prev_ ? 0.0f : 1.0f - t) : t;
            }
        }
    }
    if (fast) {
        using clk = std::chrono::steady_clock;
        // The old rule was 40% of the block's duration, spent on top of everything above:
        // the block then wanted about 140% of the time it had, so a shared graph xran for
        // as long as the disk was busy. The run-ahead now gets only what this block has
        // left - the time its own work did not use - and never takes the block past
        // SHARE of its period, which leaves room for the rest of the graph and for jitter.
        // On a machine where the emulation is cheap that is most of the period, so a load
        // is still far quicker than real time; on a busy one it quietly does less.
        const double SHARE = 0.60;
        const double period = (double)frames / fs;
        const double used = std::chrono::duration<double>(clk::now() - t_block).count();
        const double budget = std::min(SHARE * period - used, 0.5 * period);
        if (budget > 0.0) {
            const auto t0 = clk::now();
            const int64_t step = (int64_t)(m->cpu_clock / 1000);     // 1 ms of the machine's time
            while (m->disk_busy() && std::chrono::duration<double>(clk::now() - t0).count() < budget) {
                m->run(step);
                m->audio.clear(); m->audio_aux.clear(); m->audio_dig.clear();
            }
        }
        m->audio.clear(); m->audio_aux.clear(); m->audio_dig.clear();
    }
    turbo_prev_ = fast;
}

std::vector<uint8_t> Asr10Engine::take_midi_out() {
    std::vector<uint8_t> r;
    r.swap(midi_out);             // filled while the machine runs inside process(): same thread
    return r;
}

// ------------------------------------------------------------------ control
static void push(std::mutex &mx, std::vector<std::function<void(Asr10 &)>> &q, std::function<void(Asr10 &)> f) {
    std::lock_guard<std::mutex> g(mx); q.push_back(std::move(f));
}

void Asr10Engine::button(int idx, bool down) {
    push(cmd_mx, cmds, [idx, down](Asr10 &a) {
        if (idx == AUDIO_A || idx == AUDIO_B) a.audio_button[idx - AUDIO_A] = down;
        else if (idx >= 0 && idx < 64) a.panel.button(idx, down);
    });
}

void Asr10Engine::analog(int ch, uint16_t v) {
    ctl_touch_ms_ = std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::steady_clock::now().time_since_epoch()).count();
    push(cmd_mx, cmds, [ch, v](Asr10 &a) { if (ch >= 0 && ch < 8) a.analog[ch] = v; });
}

void Asr10Engine::save_floppy() {
    std::lock_guard<std::mutex> g(g_mx);
    if (m && m->fdc.dirty && m->fdc.save()) set_status("Disk saved: " + m->fdc.path);
}

void Asr10Engine::insert_files(const std::vector<std::string> &files) {
    push(cmd_mx, cmds, [this, files](Asr10 &a) {
        if (efe::too_big_for_floppy(files, true)) {      // too big for a floppy: on a temporary SCSI hard disk, on a free ID
            std::string path, label, err = efe::make_scsi_disk_file(files, true, "asr10-scsi-", path, label);
            if (!err.empty()) { set_status(err); return; }
            int id = -1;
            for (int c : { 5, 6, 4, 2, 1, 0, 7 }) if (id < 0 && (!a.scsi.dev[c] || a.scsi.dev[c]->path.find("asr10-scsi-") != std::string::npos)) id = c;
            if (id < 0) { set_status("Too big for a floppy disk, and every SCSI ID is in use"); return; }
            if (!a.scsi.attach(id, path, ScsiDevice::HD)) { set_status("Cannot mount " + path); return; }
            const std::string n = std::to_string(id);
            set_status((files.size() == 1 ? "\"" + label + "\"" : std::to_string(files.size()) + " files") + " went on a SCSI hard disk (ID " + n + "): CMD > System/MIDI > CHANGE STORAGE DEVICE = SCSI " + n + ", then LOAD");
            return;
        }
        std::string path, label, err = efe::make_disk_file(files, true, "asr10-", path, label);
        if (!err.empty()) { set_status(err); return; }
        if (a.fdc.dirty) a.fdc.save();
        if (a.insert_disk(path)) { floppy = path; set_status("\"" + label + "\" is on the disk in the drive: press LOAD to load it"); }
        else set_status("Cannot open " + path);
    });
}

void Asr10Engine::insert_disk(const std::string &path) {
    if (efe::is_single_file(path)) { insert_files({ path }); return; }
    push(cmd_mx, cmds, [this, path](Asr10 &a) {
        std::error_code ec;
        auto size = fs::file_size(fs::u8path(path), ec);
        if (!ec && size > 2 * 1024 * 1024 && !hfe::is_hfe_path(path)) {      // a hard disk image: on the SCSI bus
            bool before[8];
            for (int i = 0; i < 8; i++) before[i] = a.scsi.dev[i] != nullptr;
            std::string r = a.scsi.attach_file(path, 3, 4);
            for (int i = 0; i < 8; i++) if (!before[i] && a.scsi.dev[i]) {
                if (scsi_list.size() <= (size_t)i) scsi_list.resize(i + 1);
                scsi_list[i] = path;
            }
            set_status(r.empty() ? "Cannot attach " + path : r + "  (hold Power ~1 s so that the OS sees it)");
            return;
        }
        if (a.fdc.dirty) a.fdc.save();
        if (a.insert_disk(path)) { floppy = path; set_status("Disk: " + path); }
        else set_status("Cannot open " + path);
    });
}

void Asr10Engine::eject_disk() {
    push(cmd_mx, cmds, [this](Asr10 &a) {
        if (!a.fdc.has_disk()) { set_status("The drive is empty"); return; }
        if (a.fdc.dirty) a.fdc.save();
        a.eject_disk(); floppy.clear(); set_status("Disk ejected");
    });
}

void Asr10Engine::attach_scsi(const std::string &path) {
    push(cmd_mx, cmds, [this, path](Asr10 &a) {
        int id = -1;
        for (int i = 0; i < 8 && id < 0; i++) if (i != 3 && !a.scsi.dev[i]) id = i;
        if (id < 0) { set_status("SCSI: no free ID"); return; }
        if (!a.scsi.attach(id, path, scsi_guess_type(path))) { set_status("Cannot open " + path); return; }
        if (scsi_list.size() <= (size_t)id) scsi_list.resize(id + 1);
        scsi_list[id] = path;
        set_status("SCSI ID " + std::to_string(id) + ": " + path + "  (hold Power ~1 s so that the OS sees it)");
    });
}

static ScsiDevice::Type type_for(int t, const std::string &path) {
    return t == ScsiDevice::HD || t == ScsiDevice::CD || t == ScsiDevice::REMOVABLE ? (ScsiDevice::Type)t : scsi_guess_type(path);
}

int Asr10Engine::current_device() const {
    std::lock_guard<std::mutex> g(g_mx);
    return cur_dev_;
}

std::string Asr10Engine::scsi_folder_path() const {
    std::error_code ec;
    if (!scsi_folder.empty() && fs::is_directory(fs::u8path(scsi_folder), ec)) return scsi_folder;
    // the app's folder first (macOS: the "scsi" folder next to the .app), the per-user folder last
    if (!app_dir.empty() && fs::is_directory(fs::u8path(app_dir) / "scsi", ec)) return (fs::u8path(app_dir) / "scsi").u8string();
    fs::path d = fs::u8path(user_dir) / "scsi";
    if (fs::is_directory(d, ec)) return d.u8string();
    return std::string();
}

std::string Asr10Engine::attach_scsi_folder(Asr10 &a) {
    for (auto &d : a.scsi.dev) d.reset();
    std::error_code ec;
    for (size_t i = 0; i < scsi_list.size(); i++)        // images attached one by one stay
        if (!scsi_list[i].empty() && fs::exists(fs::u8path(scsi_list[i]), ec))
            a.scsi.attach((int)i, scsi_list[i], type_for(i < scsi_type_list.size() ? scsi_type_list[i] : -1, scsi_list[i]));
    std::string d = scsi_folder_path();
    if (!d.empty()) a.scsi.attach_dir(d);
    return d;
}

// The plug-in has no settings of its own: it follows the stand-alone program's asr10.cfg (the SCSI
// drive folder), read at start and whenever it changes.
static fs::file_time_type cfg_time(const std::string &p) {
    std::error_code ec;
    auto t = fs::last_write_time(fs::u8path(p), ec);
    return ec ? fs::file_time_type::min() : t;
}

void Asr10Engine::apply_settings(Asr10 &a, bool first) {
    std::string cfg = (fs::u8path(user_dir) / "asr10.cfg").u8string();
    cfg_stamp = cfg_time(cfg);
    Settings st; st.load(cfg);
    lcd_ = st.lcd;
    colour_ = st.colour;
    if (!fast_disk_set_) fast_disk_ = st.fast_disk;
    if (first && !input_level_set_) input_level_ = st.input_level;   // the app's Input Level pot
    a.input_gain.store(input_level_gain(input_level_.load()));
    if (st.di10() != a.di10) {                 // DI-10 fitted or removed in the app: the OS looks for it at start
        a.di10 = st.di10();
        if (!first) { a.audio_dig.clear(); a.reset(); set_status(a.di10 ? "DI-10 Digital I/O fitted (from the app's options): the ASR-10 restarted" : "DI-10 Digital I/O removed (from the app's options): the ASR-10 restarted"); }
    }
    {
        std::lock_guard<std::mutex> g(fold_mx);
        folders_.floppy = st.floppy_dir; folders_.scsi_library = st.scsi_library; folders_.labels = st.labels_dir;
        folders_.scsi_type = st.scsi_type;
    }
    if (first || st.scsi_dir != scsi_folder) {
        scsi_folder = st.scsi_dir;
        std::string d = attach_scsi_folder(a);
        if (!first) set_status(d.empty() ? "No SCSI folder" : "SCSI folder (from the app): " + d + "  (hold Power ~1 s so that the OS sees the drives)");
    }
    { std::lock_guard<std::mutex> g(fold_mx); folders_.scsi_drives = scsi_folder_path(); }
}

void Asr10Engine::set_input_level(float v) {
    v = std::clamp(v, 0.0f, 1.0f);
    input_level_ = v; input_level_set_ = true;
    push(cmd_mx, cmds, [v](Asr10 &a) { a.input_gain.store(input_level_gain(v)); });
}

void Asr10Engine::check_settings() {
    if (!ok || cfg_time((fs::u8path(user_dir) / "asr10.cfg").u8string()) == cfg_stamp) return;
    push(cmd_mx, cmds, [this](Asr10 &a) { apply_settings(a, false); });
}


void Asr10Engine::mount_scsi(int id, const std::string &path, int type) {
    if (id < 0 || id > 7 || id == 3) return;
    push(cmd_mx, cmds, [this, id, path, type](Asr10 &a) {
        for (int j = 0; j < 8; j++)                    // (an image on one ID at a time)
            if (j != id && a.scsi.dev[j] && a.scsi.dev[j]->path == path) {
                a.scsi.dev[j].reset();
                if ((size_t)j < scsi_list.size()) scsi_list[j].clear();
            }
        if (!a.scsi.attach(id, path, type_for(type, path))) { set_status("Cannot open " + path); return; }
        if (scsi_list.size() <= (size_t)id) scsi_list.resize(id + 1);
        if (scsi_type_list.size() < scsi_list.size()) scsi_type_list.resize(scsi_list.size(), -1);
        scsi_list[id] = path; scsi_type_list[id] = type;
        set_status("SCSI ID " + std::to_string(id) + ": " + a.scsi.dev[id]->describe() + "  (hold Power ~1 s so that the OS sees it)");
    });
}

void Asr10Engine::unmount_scsi(int id) {
    if (id < 0 || id > 7) return;
    push(cmd_mx, cmds, [this, id](Asr10 &a) {
        a.scsi.dev[id].reset();
        if ((size_t)id < scsi_list.size()) scsi_list[id].clear();
        set_status("SCSI ID " + std::to_string(id) + ": empty");
    });
}

std::vector<int> Asr10Engine::scsi_types() const {
    std::vector<int> t = scsi_type_list;
    t.resize(scsi_list.size(), -1);
    return t;
}
void Asr10Engine::set_scsi_types(const std::vector<int> &t) { push(cmd_mx, cmds, [this, t](Asr10 &) { scsi_type_list = t; }); }

Asr10Engine::Folders Asr10Engine::folders() const { std::lock_guard<std::mutex> g(fold_mx); return folders_; }

void Asr10Engine::detach_scsi() {
    push(cmd_mx, cmds, [this](Asr10 &a) {
        for (int i = 0; i < 8; i++) a.scsi.dev[i].reset();
        scsi_list.clear(); set_status("SCSI disks detached");
    });
}

void Asr10Engine::power_reset() {
    push(cmd_mx, cmds, [this](Asr10 &a) {
        if (a.fdc.dirty) a.fdc.save();
        a.reset(); set_status("Reset (Power)");
    });
}

std::string Asr10Engine::floppy_path() const { return floppy; }
std::vector<std::string> Asr10Engine::scsi_paths() const { return scsi_list; }

std::vector<uint8_t> Asr10Engine::machine_state() {
    std::vector<uint8_t> raw;
    {
        std::lock_guard<std::mutex> g(g_mx);
        if (!ok || !m) return raw;
        activate();                        // (the CPU registers are in Musashi's globals)
        run_commands();
        if (m->fdc.dirty) m->fdc.save();   // the state takes the floppy back from its file
        raw = m->save_state_raw();
    }
    return Asr10::pack_state(raw);         // (packed without holding up the audio thread)
}

void Asr10Engine::restore(const std::string &fl, const std::vector<std::string> &scsi, const std::vector<uint8_t> &machine) {
    push(cmd_mx, cmds, [this, fl, scsi, machine](Asr10 &a) {
        std::error_code ec;
        bool any = false;
        scsi_list.clear();
        for (size_t i = 0; i < scsi.size() && i < 8; i++) {
            if (scsi[i].empty() || i == 3 || !fs::exists(fs::u8path(scsi[i]), ec)) continue;
            if (scsi_list.size() <= i) scsi_list.resize(i + 1);
            scsi_list[i] = scsi[i]; any = true;
        }
        attach_scsi_folder(a);
        // (a saved project's floppy is not restored when it is a copy of the OS disk in the per-user folder, or the
        // OS disk while booting from SCSI)
        fs::path flp = fs::u8path(fl), ud = fs::u8path(user_dir);
        bool auto_os = !fl.empty() && (flp.parent_path() == ud || flp.parent_path() == ud / "roms" ||
                                       (boot_scsi_ && !os_disk.empty() && flp.filename() == fs::u8path(os_disk).filename()));
        if (!fl.empty() && !auto_os && fl != floppy && fs::exists(flp, ec)) {
            if (a.fdc.dirty) a.fdc.save();
            if (a.fdc.load(fl)) floppy = fl;
        }
        if (!machine.empty()) {                      // the machine as it was when the project was saved
            std::string why;
            if (a.load_state(machine, &why)) {
                floppy = a.fdc.has_disk() ? a.fdc.path : std::string();
                a.audio.clear(); a.audio_aux.clear(); a.audio_dig.clear();
                set_status(why.empty() ? "Resumed where the project was saved" : "Resumed where the project was saved (" + why + ")");
                return;
            }
            set_status("The saved machine state could not be used (" + why + "): the ASR-10 restarted");
            a.reset();
            return;
        }
        if (any || !fl.empty()) a.reset();           // the OS looks for SCSI devices when it boots
    });
}

EngineSnapshot Asr10Engine::snapshot() {
    EngineSnapshot s;
    std::lock_guard<std::mutex> g(g_mx);
    if (!m) return s;
    if (ok) { activate(); run_commands(); }
    s.booted = ok;
    s.panel = m->panel;
    for (int l = 0; l < 4; l++) s.audio_led[l] = m->audio_led(l);
    s.disk = m->fdc.has_disk(); s.drive_busy = m->fdc.motor != 0; s.scsi_activity = m->scsi.activity.load(std::memory_order_relaxed);
    s.scsi_writes = m->scsi.writes.load(std::memory_order_relaxed);
    s.in_left = m->in_peak_ch[0]; s.in_right = m->in_peak_ch[1];
    m->in_peak_ch[0] = m->in_peak_ch[1] = 0;
    s.floppy = s.disk ? m->fdc.path : std::string();
    for (int i = 0; i < 8; i++) s.bus[i] = m->scsi.dev[i] ? m->scsi.dev[i]->path : std::string();
    s.scsi = m->scsi.summary();
    s.status = ok ? status : err; s.status_serial = status_serial;
    return s;
}

double Asr10Engine::emulated_seconds() {
    std::lock_guard<std::mutex> g(g_mx);
    return m ? m->cycles() / m->cpu_clock : 0;
}

// ------------------------------------------------------------------ folders
std::string asr10_module_dir() {
#if defined(_WIN32)
    HMODULE h = nullptr;
    GetModuleHandleExW(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS | GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT,
                       (LPCWSTR)&asr10_module_dir, &h);
    wchar_t buf[MAX_PATH * 2];
    DWORD n = GetModuleFileNameW(h, buf, MAX_PATH * 2);
    return fs::path(std::wstring(buf, n)).parent_path().u8string();
#else
    Dl_info info;
    if (dladdr((void *)&asr10_module_dir, &info) && info.dli_fname)
        return fs::path(info.dli_fname).parent_path().u8string();
    return ".";
#endif
}

std::string asr10_user_dir() {
    fs::path p;
#if defined(_WIN32)
    if (const wchar_t *a = _wgetenv(L"APPDATA")) p = fs::path(a) / "Ensoniq" / "ASR10emu";
#elif defined(__APPLE__)
    if (const char *h = getenv("HOME")) p = fs::path(h) / "Library" / "Application Support" / "Ensoniq" / "ASR10emu";
#else
    if (const char *x = getenv("XDG_DATA_HOME")) p = fs::path(x) / "Ensoniq" / "ASR10emu";
    else if (const char *h = getenv("HOME")) p = fs::path(h) / ".local" / "share" / "Ensoniq" / "ASR10emu";
#endif
    if (p.empty()) p = fs::temp_directory_path() / "ASR10emu";
    std::error_code ec;
    fs::create_directories(p, ec);
    return p.u8string();
}
