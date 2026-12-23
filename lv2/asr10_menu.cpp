#include "asr10_menu.h"

#include <algorithm>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <system_error>

#include "hfe_image.h"
#include "scsi.h"

namespace fs = std::filesystem;

namespace {

std::string lower(std::string s) {
    for (char &c : s) c = (char)((c >= 'A' && c <= 'Z') ? c + 32 : c);
    return s;
}

// The extensions src/scsi_page.cpp accepts for a drive image, kept in step with it.
bool drive_ext(const std::string &e) {
    static const char *const X[] = { ".hd", ".img", ".hda", ".hds", ".hdi", ".hdd", ".iso",
                                     ".cdr", ".toast", ".raw", ".dsk", ".ima", ".bin", ".scsi" };
    for (const char *x : X)
        if (e == x) return true;
    return false;
}

struct Entry {
    std::string name, path;
    uintmax_t size = 0;
    const char *kind = "";      // "HD" or "ROM", so the page can show which it is
};

std::string scan(const std::string &folder, bool floppies) {
    if (folder.empty()) return {};
    std::error_code ec;
    std::vector<Entry> out;
    fs::recursive_directory_iterator it(fs::u8path(folder), fs::directory_options::skip_permission_denied, ec);
    if (ec) return {};
    for (; it != fs::recursive_directory_iterator(); it.increment(ec)) {
        if (ec) break;
        if (!it->is_regular_file(ec) || ec) continue;
        const std::string ext = lower(it->path().extension().u8string());
        const bool want = floppies ? hfe::is_floppy_image_ext(it->path().extension().u8string())
                                   : drive_ext(ext);
        if (!want) continue;
        Entry e;
        e.name = it->path().filename().u8string();
        e.path = it->path().u8string();
        e.size = it->file_size(ec);
        if (ec) { e.size = 0; ec.clear(); }
        if (!floppies) e.kind = scsi_guess_type(e.path) == ScsiDevice::CD ? "ROM" : "HD";
        out.push_back(std::move(e));
        if (out.size() >= 2000) break;   // the page cannot show more than this usefully
    }
    std::sort(out.begin(), out.end(),
              [](const Entry &a, const Entry &b) { return lower(a.name) < lower(b.name); });

    std::string s;
    for (const Entry &e : out) {
        // a tab separates the fields, so a name with spaces survives; a name with a tab or a
        // newline in it would corrupt the list, so those entries are skipped
        if (e.name.find('\t') != std::string::npos || e.name.find('\n') != std::string::npos) continue;
        if (e.path.find('\t') != std::string::npos || e.path.find('\n') != std::string::npos) continue;
        s += e.name;
        s += '\t';
        s += e.path;
        s += '\t';
        s += std::to_string((unsigned long long)e.size);
        s += '\t';
        s += e.kind;
        s += '\n';
    }
    return s;
}

std::string slot_file(const std::string &dir, int slot) {
    return dir + "/slot" + std::to_string(slot + 1) + ".asr";
}

}  // namespace

namespace asr10_menu {

std::string list_floppies(const std::string &folder) { return scan(folder, true); }
std::string list_drives(const std::string &folder)   { return scan(folder, false); }

std::string state_slots(const std::string &dir) {
    std::string s(8, '0');
    if (dir.empty()) return s;
    std::error_code ec;
    for (int i = 0; i < 8; ++i) {
        const auto p = fs::u8path(slot_file(dir, i));
        if (fs::is_regular_file(p, ec) && !ec && fs::file_size(p, ec) > 0 && !ec) s[i] = '1';
        ec.clear();
    }
    return s;
}

bool save_state(const std::string &dir, int slot, const std::string &floppy,
                const std::vector<uint8_t> &machine, std::string &err) {
    if (slot < 0 || slot > 7) { err = "bad slot"; return false; }
    std::error_code ec;
    fs::create_directories(fs::u8path(dir), ec);
    // written to a temporary and renamed, so a slot is never left half written
    const std::string tmp = slot_file(dir, slot) + ".tmp";
    {
        std::ofstream o(tmp, std::ios::binary | std::ios::trunc);
        if (!o) { err = "cannot write to the states folder"; return false; }
        const uint32_t len = (uint32_t)floppy.size();
        o.write("ASR1", 4);
        o.write((const char *)&len, 4);
        if (len) o.write(floppy.data(), (std::streamsize)len);
        if (!machine.empty()) o.write((const char *)machine.data(), (std::streamsize)machine.size());
        if (!o) { err = "the write failed"; return false; }
    }
    fs::rename(fs::u8path(tmp), fs::u8path(slot_file(dir, slot)), ec);
    if (ec) { fs::remove(fs::u8path(tmp), ec); err = "could not replace the slot"; return false; }
    return true;
}

bool load_state(const std::string &dir, int slot, std::string &floppy,
                std::vector<uint8_t> &machine, std::string &err) {
    if (slot < 0 || slot > 7) { err = "bad slot"; return false; }
    std::ifstream in(slot_file(dir, slot), std::ios::binary);
    if (!in) { err = "that slot is empty"; return false; }
    char magic[4] = {0};
    uint32_t len = 0;
    in.read(magic, 4);
    in.read((char *)&len, 4);
    if (!in || memcmp(magic, "ASR1", 4) != 0 || len > 4096) { err = "that slot is not a state"; return false; }
    floppy.assign(len, '\0');
    if (len) in.read(&floppy[0], (std::streamsize)len);
    if (!in) { err = "that state is truncated"; return false; }
    machine.assign((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
    return true;
}

}  // namespace asr10_menu
