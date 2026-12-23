// The plug-in hands its UI a table of function pointers, reached through the LV2
// data-access feature. Every call then runs inside the plug-in's own .so, which matters:
// the engine serialises on a process-wide lock that lives there. The UI links the drawing
// code (RackOffscreen) but none of the machine.
#pragma once
#include <lv2/core/lv2.h>
#include <cstdint>
#include <cstddef>

#define ASR10_UI_IFACE_URI "https://github.com/maarthome/Ensoniq-ASR-10-Emulator#uiIface"

struct EngineSnapshot;

struct Asr10UiIface {
    void  (*snapshot)(LV2_Handle, EngineSnapshot *out);
    void  (*button)(LV2_Handle, int code, bool down);
    void  (*analog)(LV2_Handle, int ch, uint16_t v);
    void  (*insert_disk)(LV2_Handle, const char *path);
    void  (*eject_disk)(LV2_Handle);
    float (*input_level)(LV2_Handle);
    void  (*set_input_level)(LV2_Handle, float);
    int   (*colour)(LV2_Handle);
    bool  (*lcd)(LV2_Handle);
    void  (*power_reset)(LV2_Handle);
    void  (*check_settings)(LV2_Handle);
    float (*volume)(LV2_Handle);        // the slider positions the UI should draw
    float (*data)(LV2_Handle);
    void  (*set_volume)(LV2_Handle, float);
    void  (*set_data)(LV2_Handle, float);

    // ---- what the menu bar and the Floppy / SCSI pages need. Strings are written into the
    // caller's buffer and NUL-terminated, so nothing crosses the .so boundary but bytes.
    void   (*save_floppy)(LV2_Handle);
    void   (*mount_scsi)(LV2_Handle, int id, const char *path, int type);
    void   (*unmount_scsi)(LV2_Handle, int id);
    void   (*floppy_path)(LV2_Handle, char *buf, size_t cap);
    void   (*scsi_bus)(LV2_Handle, int id, char *buf, size_t cap);
    void   (*folder)(LV2_Handle, int which, char *buf, size_t cap);   // 0 floppy 1 scsi library 2 scsi drives 3 labels
    void   (*user_dir)(LV2_Handle, char *buf, size_t cap);
    void   (*module_dir)(LV2_Handle, char *buf, size_t cap);   // the .lv2 bundle
    size_t (*machine_state)(LV2_Handle, uint8_t *buf, size_t cap);    // returns the size it needs
    void   (*restore_state)(LV2_Handle, const char *floppy, const uint8_t *machine, size_t n);

    // ---- what the menu bar shows on its right. Added after the rest, so the table only
    // grows at the end.
    bool   (*fast_disk)(LV2_Handle);        // is fast disk access on
    int    (*current_device)(LV2_Handle);   // -2 none yet, -1 the floppy drive, else a SCSI ID

    // Makes a formatted drive of mb megabytes and mounts it on the given SCSI ID, through
    // the same worker the MOD interface uses, so it does not hold up the interface. The
    // drive appears in the SCSI page when it is done.
    void   (*new_drive)(LV2_Handle, const char *path, int mb, int id);
};
