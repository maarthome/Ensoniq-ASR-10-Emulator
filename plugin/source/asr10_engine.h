// The emulated ASR-10 inside the plug-in: owns one Asr10 machine and runs it in step with the host.
//
// Each machine has its own 68000 and its own lock, so several plug-in instances run at the same time
// (hosts process them on several threads). Only whole image files, which instances can share, go
// through one lock for all (image_files(), u8file.h).
#pragma once
#include <filesystem>
#include <cstdint>
#include <map>
#include <string>
#include <vector>
#include <memory>
#include <atomic>
#include <mutex>
#include <functional>
#include "asr10.h"

struct EngineMidi { int offset; uint8_t bytes[3]; int len; };

// what the editor needs to draw the front panel
struct EngineSnapshot {
    Panel panel;
    bool audio_led[4] = {};
    bool disk = false, drive_busy = false;
    uint32_t scsi_activity = 0, scsi_writes = 0;
    float in_left = 0, in_right = 0;
    std::string floppy, scsi;            // floppy image path, SCSI summary
    std::string bus[8];                  // the image on each SCSI ID ("" = none)
    std::string status;                  // last message for the status line
    uint32_t status_serial = 0;
    bool booted = false;
};

class Asr10Engine {
public:
    Asr10Engine();
    ~Asr10Engine();

    // resources = folder with the ROMs (and os353.img), user = writable folder for disk images
    bool boot(const std::string &resources, const std::string &user);
    bool booted() const { return ok; }
    const std::string &error() const { return err; }
    void message(const std::string &s) { set_status(s); }   // a line for the editor

    void set_sample_rate(double fs);
    // out[0..9] = main L/R, aux1 L/R, aux2 L/R, aux3 L/R, S/PDIF L/R (any may be null); in = stereo
    // input or null (the sampler input, and the DI-10 S/PDIF input when the board is fitted).
    // aux_active[i] = AUX i+1 output bus is active in the host (it is then left out of the main mix)
    void process(float *const *out, const float *in_l, const float *in_r, int frames,
                 const std::vector<EngineMidi> &midi, const bool aux_active[3]);
    std::vector<uint8_t> take_midi_out();          // bytes sent by the ASR (audio thread)

    // ----- control (any thread; queued and applied by process(), or directly when not processing)
    void button(int idx, bool down);               // panel button (RackUI index / AUDIO_A / AUDIO_B / PATCH_L / PATCH_R)
    static constexpr int PATCH_L = 42, PATCH_R = 43;   // the keyboard's Patch Select buttons
    void analog(int ch, uint16_t v);
    void insert_disk(const std::string &path);     // floppy (or SCSI hard disk when > 2 MB)
    void insert_files(const std::vector<std::string> &files);   // .efe/.efa files: put on a temporary floppy
    void eject_disk();
    void attach_scsi(const std::string &path);
    void detach_scsi();
    // the editor's SCSI page: an image on a given ID (type -1 = from the image, else a ScsiDevice::Type), or nothing
    void mount_scsi(int id, const std::string &path, int type);
    void unmount_scsi(int id);
    std::vector<int> scsi_types() const;           // the kind chosen for each ID's image (-1 = from the image), for the project
    void set_scsi_types(const std::vector<int> &t);   // (before restore())
    // the stand-alone program's folders (asr10.cfg): floppy images, drive library, label pictures; kinds chosen there
    struct Folders { std::string floppy, scsi_library, scsi_drives, labels; std::map<std::string, int> scsi_type; };
    Folders folders() const;
    // The device the machine is using: DEV_FLOPPY, DEV_NONE, or a SCSI ID 0..7. Worked
    // out from which of the two moved data most recently.
    enum { DEV_NONE = -2, DEV_FLOPPY = -1 };
    int current_device() const;
    // settings come from the stand-alone program (asr10.cfg); call now and then (editor timer)
    // to pick up changes made there
    void check_settings();
    int colour() const { return colour_.load(); }  // display colour chosen in the app (display_colours.h)
    bool lcd() const { return lcd_.load(); }       // display chosen in the app: purple LCD instead of the VFD
    // Input Level pot (0..1, 2/3 = 0 dB): starts from the app's setting, then kept in the project
    float input_level() const { return input_level_.load(); }
    void set_input_level(float v);
    void power_reset();
    // Fast disk access: while the disk is busy the machine is also run ahead, for up to 40%
    // of the block's wall-clock time on top of the block itself. A stand-alone program can
    // afford that; a plug-in sharing the graph with others cannot, so a host can turn it off
    // and its choice then wins over the app's setting.
    void set_fast_disk(bool on) { fast_disk_set_ = true; fast_disk_ = on; }
    bool fast_disk() const { return fast_disk_; }

    // state saved with the host project
    std::string floppy_path() const;
    std::vector<std::string> scsi_paths() const;
    // machine = a save state (Asr10::save_state) or empty: then the ASR-10 restarts with that floppy and SCSI drives;
    // with a state it goes on where it was when the project was saved
    void restore(const std::string &floppy, const std::vector<std::string> &scsi, const std::vector<uint8_t> &machine = {});
    std::vector<uint8_t> machine_state();          // the whole machine, for the project (empty if not booted)

    EngineSnapshot snapshot();
    double emulated_seconds();                     // CPU time of the machine (diagnostics)
    void save_floppy();                            // write back a modified floppy image

private:
    void run_commands();                           // (mx held)
    void ensure_frames(size_t frames);
    void set_status(const std::string &s);
    std::string attach_scsi_folder(Asr10 &a);     // (re)attach the folder's drives + the user's images
    std::string scsi_folder_path() const;          // the folder actually used ("" = none)
    void apply_settings(Asr10 &a, bool first);     // read asr10.cfg and apply it

    std::unique_ptr<Asr10> m;
    // mutable: this branch reads the current device, the floppy path and the SCSI
    // paths from const accessors, which have to take the lock too. Upstream marks
    // fold_mx the same way for the same reason.
    mutable std::mutex mx;                         // guards the machine
    bool ok = false;
    std::string err, user_dir, res_dir;
    double fs = 44100;

    std::mutex cmd_mx;
    std::vector<std::function<void(Asr10 &)>> cmds;
    std::vector<uint8_t> midi_out;
    std::string status; uint32_t status_serial = 0;
    std::vector<std::string> scsi_list;            // images attached by the user, by SCSI ID
    std::vector<int> scsi_type_list;               // their kinds (-1 = from the image)
    mutable std::mutex fold_mx;
    Folders folders_;
    std::string floppy;
    bool boot_scsi_ = false;
    std::string os_disk;                           // the OS disk image found at start (even when booting from SCSI)
    std::atomic<bool> lcd_{false};
    std::atomic<int> colour_{0};
    bool fast_disk_ = true;                        // fast disk access (the app's option)
    bool fast_disk_set_ = false;
    uint64_t fdc_io_ = 0, scsi_io_ = 0;
    int cur_dev_ = DEV_NONE;                   // set by the host (do not take the app's value)
    bool turbo_prev_ = false;                      // the last block ran ahead (sound faded out)
    std::atomic<int64_t> ctl_touch_ms_{-100000};  // last move of a slider or wheel (no fast disk access shortly after)
    std::atomic<float> input_level_{2.0f / 3};
    bool input_level_set_ = false;               // set by the project (do not take the app's value)
    std::string scsi_folder;                       // chosen folder, "" = default
    std::string app_dir;                           // the stand-alone program's folder (from the .cfg)
    std::filesystem::file_time_type cfg_stamp{};
};

std::string asr10_module_dir();                    // folder of the plug-in binary
std::string asr10_user_dir();                      // per-user data folder (created)
