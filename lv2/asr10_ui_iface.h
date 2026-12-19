// The plug-in hands its UI a table of function pointers, reached through the LV2
// data-access feature. Every call then runs inside the plug-in's own .so, which matters:
// the engine serialises on a process-wide lock that lives there. The UI links the drawing
// code (RackOffscreen) but none of the machine.
#pragma once
#include <lv2/core/lv2.h>
#include <cstdint>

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
};
