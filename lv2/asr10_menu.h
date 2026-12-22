// Folder listings and save states for the MOD GUI's menus.
//
// The X11 GUI does this work on its own thread: it is the UI, it runs on the machine the
// plug-in runs on, and it can call zenity for a file dialog. The MOD GUI is a web page that
// may be on another machine entirely, so it cannot see the device's disk at all. Everything
// here therefore runs plug-in side, on the LV2 worker thread - never in run(), which must
// not touch a directory - and the result goes back to the page as a patch:Set string.
#pragma once
#include <cstdint>
#include <string>
#include <vector>

namespace asr10_menu {

// One line per entry: name \t path \t size-in-bytes. Sorted by name, case folded.
// `folder` is scanned recursively, as the X11 disk library does.
std::string list_floppies(const std::string &folder);
std::string list_drives(const std::string &folder);

// Eight characters, '1' where slot N holds a state and '0' where it does not.
std::string state_slots(const std::string &dir);

// The same slotN.asr format the X11 GUI reads and writes, so states are interchangeable
// between the two GUIs: "ASR1", a 32-bit length, that many bytes of floppy path, then the
// machine state.
bool save_state(const std::string &dir, int slot, const std::string &floppy,
                const std::vector<uint8_t> &machine, std::string &err);
bool load_state(const std::string &dir, int slot, std::string &floppy,
                std::vector<uint8_t> &machine, std::string &err);

}  // namespace asr10_menu
