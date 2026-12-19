// LV2 instrument wrapper around the ASR-10 emulator.
//
// It reuses the plug-in engine (plugin/source/asr10_engine.cpp), which owns one Asr10 machine
// and has no VST3 SDK dependency of its own, so this builds from the emulator core alone.
//
// Ports: MIDI in (atom, also patch:Set to load a disk), MIDI/notify out (atom), the stereo
// sampler input, the main stereo output and the three AUX pairs, and the Input Level control.
#include <lv2/core/lv2.h>
#include <lv2/atom/atom.h>
#include <lv2/atom/util.h>
#include <lv2/atom/forge.h>
#include <lv2/midi/midi.h>
#include <lv2/urid/urid.h>
#include <lv2/state/state.h>
#include <lv2/worker/worker.h>
#include <lv2/log/log.h>
#include <lv2/log/logger.h>
#include <lv2/patch/patch.h>

#include <cstring>
#include <cstdlib>
#include <string>
#include <vector>
#include <new>

#include "asr10_engine.h"

#define ASR10_URI "https://github.com/maarthome/Ensoniq-ASR-10-Emulator#asr10"
#define ASR10_FLOPPY_URI ASR10_URI "#floppy"
#define ASR10_STATE_URI  ASR10_URI "#machine"

enum PortIndex {
    P_CONTROL = 0,   // atom in: MIDI + patch
    P_NOTIFY,        // atom out: MIDI out + patch replies
    P_IN_L, P_IN_R,
    P_OUT_L, P_OUT_R,
    P_AUX1_L, P_AUX1_R,
    P_AUX2_L, P_AUX2_R,
    P_AUX3_L, P_AUX3_R,
    P_INPUT_LEVEL,
    P_N
};

struct Urids {
    LV2_URID midi_event;
    LV2_URID atom_Path, atom_URID, atom_Object, atom_Sequence, atom_eventTransfer;
    LV2_URID patch_Set, patch_Get, patch_property, patch_value;
    LV2_URID floppy, machine, atom_Chunk;
};

struct Asr10Lv2 {
    Asr10Engine engine;
    LV2_URID_Map *map = nullptr;
    LV2_Worker_Schedule *schedule = nullptr;
    LV2_Log_Logger logger{};
    LV2_Atom_Forge forge{};
    Urids urids{};

    const LV2_Atom_Sequence *control = nullptr;
    LV2_Atom_Sequence *notify = nullptr;
    const float *in_l = nullptr, *in_r = nullptr;
    float *out[10] = {};              // main L/R, aux1 L/R, aux2 L/R, aux3 L/R, S/PDIF L/R
    const float *input_level = nullptr;

    float last_level = -1;
    std::string floppy_path;          // what the host asked for / what is in the drive
    std::string bundle_path;
    std::vector<EngineMidi> midi_in;
    std::vector<float> silence;       // for outputs the host left unconnected
    std::vector<float> scratch;       // dummy buffer for the S/PDIF pair
    bool booted = false;
};

// ------------------------------------------------------------------ helpers

static void map_urids(Asr10Lv2 *self) {
    LV2_URID_Map *m = self->map;
    Urids &u = self->urids;
    u.midi_event        = m->map(m->handle, LV2_MIDI__MidiEvent);
    u.atom_Path         = m->map(m->handle, LV2_ATOM__Path);
    u.atom_URID         = m->map(m->handle, LV2_ATOM__URID);
    u.atom_Object       = m->map(m->handle, LV2_ATOM__Object);
    u.atom_Sequence     = m->map(m->handle, LV2_ATOM__Sequence);
    u.atom_Chunk        = m->map(m->handle, LV2_ATOM__Chunk);
    u.atom_eventTransfer= m->map(m->handle, LV2_ATOM__eventTransfer);
    u.patch_Set         = m->map(m->handle, LV2_PATCH__Set);
    u.patch_Get         = m->map(m->handle, LV2_PATCH__Get);
    u.patch_property    = m->map(m->handle, LV2_PATCH__property);
    u.patch_value       = m->map(m->handle, LV2_PATCH__value);
    u.floppy            = m->map(m->handle, ASR10_FLOPPY_URI);
    u.machine           = m->map(m->handle, ASR10_STATE_URI);
}

// tell the host which disk is in the drive
static void send_floppy(Asr10Lv2 *self, uint32_t frame) {
    if (self->floppy_path.empty()) return;
    LV2_Atom_Forge_Frame f;
    lv2_atom_forge_frame_time(&self->forge, frame);
    lv2_atom_forge_object(&self->forge, &f, 0, self->urids.patch_Set);
    lv2_atom_forge_key(&self->forge, self->urids.patch_property);
    lv2_atom_forge_urid(&self->forge, self->urids.floppy);
    lv2_atom_forge_key(&self->forge, self->urids.patch_value);
    lv2_atom_forge_path(&self->forge, self->floppy_path.c_str(), (uint32_t)self->floppy_path.size());
    lv2_atom_forge_pop(&self->forge, &f);
}

// ------------------------------------------------------------------ LV2

static LV2_Handle instantiate(const LV2_Descriptor *, double rate,
                              const char *bundle, const LV2_Feature *const *features) {
    auto *self = new (std::nothrow) Asr10Lv2();
    if (!self) return nullptr;
    self->bundle_path = bundle ? bundle : "";

    const LV2_Feature *unmap_f = nullptr;
    (void)unmap_f;
    for (int i = 0; features && features[i]; ++i) {
        if (!strcmp(features[i]->URI, LV2_URID__map))
            self->map = (LV2_URID_Map *)features[i]->data;
        else if (!strcmp(features[i]->URI, LV2_WORKER__schedule))
            self->schedule = (LV2_Worker_Schedule *)features[i]->data;
    }
    if (!self->map) { delete self; return nullptr; }
    lv2_log_logger_init(&self->logger, self->map, nullptr);
    for (int i = 0; features && features[i]; ++i)
        if (!strcmp(features[i]->URI, LV2_LOG__log))
            self->logger.log = (LV2_Log_Log *)features[i]->data;

    map_urids(self);
    lv2_atom_forge_init(&self->forge, self->map);

    // The ROMs and the OS disk: next to the plug-in binary (bundle/roms), else the per-user
    // folder the stand-alone program uses. asr10_module_dir() resolves to the bundle for an .so.
    std::string res = asr10_module_dir() + "/roms";
    std::string user = asr10_user_dir();
    if (!self->engine.boot(res, user)) {
        // second try: the bundle folder itself, then the user folder's roms
        if (!self->engine.boot(self->bundle_path + "roms", user) &&
            !self->engine.boot(user + "/roms", user)) {
            lv2_log_error(&self->logger,
                "ASR-10: no ROMs (%s). Put asr_lo.bin, asr_hi.bin and an OS disk image there.\n",
                self->engine.error().c_str());
        } else self->booted = true;
    } else self->booted = true;

    self->engine.set_sample_rate(rate);
    return (LV2_Handle)self;
}

static void connect_port(LV2_Handle instance, uint32_t port, void *data) {
    auto *self = (Asr10Lv2 *)instance;
    switch (port) {
        case P_CONTROL:     self->control = (const LV2_Atom_Sequence *)data; break;
        case P_NOTIFY:      self->notify  = (LV2_Atom_Sequence *)data; break;
        case P_IN_L:        self->in_l = (const float *)data; break;
        case P_IN_R:        self->in_r = (const float *)data; break;
        case P_INPUT_LEVEL: self->input_level = (const float *)data; break;
        default:
            if (port >= P_OUT_L && port <= P_AUX3_R)
                self->out[port - P_OUT_L] = (float *)data;
            break;
    }
}

static void activate(LV2_Handle) {}

static void run(LV2_Handle instance, uint32_t n_samples) {
    auto *self = (Asr10Lv2 *)instance;

    // the notify port has to be prepared even when nothing is sent
    if (self->notify) {
        const uint32_t cap = self->notify->atom.size;
        lv2_atom_forge_set_buffer(&self->forge, (uint8_t *)self->notify, cap);
        LV2_Atom_Forge_Frame seq;
        lv2_atom_forge_sequence_head(&self->forge, &seq, 0);

        // ---- incoming events
        self->midi_in.clear();
        if (self->control) {
            LV2_ATOM_SEQUENCE_FOREACH(self->control, ev) {
                if (ev->body.type == self->urids.midi_event) {
                    const uint8_t *msg = (const uint8_t *)(ev + 1);
                    EngineMidi m{};
                    m.offset = (int)ev->time.frames;
                    m.len = (int)(ev->body.size > 3 ? 3 : ev->body.size);
                    for (int i = 0; i < m.len; ++i) m.bytes[i] = msg[i];
                    if (m.len > 0) self->midi_in.push_back(m);
                } else if (ev->body.type == self->urids.atom_Object) {
                    const auto *obj = (const LV2_Atom_Object *)&ev->body;
                    if (obj->body.otype == self->urids.patch_Get) {
                        send_floppy(self, (uint32_t)ev->time.frames);
                    } else if (obj->body.otype == self->urids.patch_Set) {
                        const LV2_Atom *prop = nullptr, *val = nullptr;
                        lv2_atom_object_get(obj, self->urids.patch_property, &prop,
                                                 self->urids.patch_value, &val, 0);
                        if (prop && val && ((const LV2_Atom_URID *)prop)->body == self->urids.floppy
                            && val->type == self->urids.atom_Path) {
                            const char *p = (const char *)(val + 1);
                            self->floppy_path = p ? p : "";
                            // queued in the engine and applied in process()
                            if (!self->floppy_path.empty())
                                self->engine.insert_disk(self->floppy_path);
                            else
                                self->engine.eject_disk();
                            send_floppy(self, (uint32_t)ev->time.frames);
                        }
                    }
                }
            }
        }

        // ---- Input Level
        if (self->input_level) {
            const float v = *self->input_level;
            if (v != self->last_level) { self->engine.set_input_level(v); self->last_level = v; }
        }

        // ---- audio
        if (self->silence.size() < n_samples) self->silence.assign(n_samples, 0.0f);
        if (self->scratch.size() < n_samples * 2) self->scratch.assign(n_samples * 2, 0.0f);

        float *outs[10];
        for (int i = 0; i < 8; ++i) outs[i] = self->out[i];
        outs[8] = self->scratch.data();                 // S/PDIF: no ports, write it away
        outs[9] = self->scratch.data() + n_samples;

        // AUX pairs count as "active in the host" only when the host connected them; then the
        // engine leaves them out of the main mix, exactly as the hardware does.
        const bool aux_active[3] = {
            self->out[2] != nullptr && self->out[3] != nullptr,
            self->out[4] != nullptr && self->out[5] != nullptr,
            self->out[6] != nullptr && self->out[7] != nullptr,
        };
        for (int i = 0; i < 8; ++i) if (!outs[i]) outs[i] = self->silence.data();

        const float *il = self->in_l ? self->in_l : self->silence.data();
        const float *ir = self->in_r ? self->in_r : self->silence.data();

        self->engine.process(outs, il, ir, (int)n_samples, self->midi_in, aux_active);

        // ---- MIDI the ASR-10 sent
        std::vector<uint8_t> mo = self->engine.take_midi_out();
        for (size_t i = 0; i < mo.size();) {
            const uint8_t st = mo[i];
            size_t len = 1;
            if (st >= 0x80 && st < 0xF0) len = ((st & 0xF0) == 0xC0 || (st & 0xF0) == 0xD0) ? 2 : 3;
            else if (st == 0xF0) { // sysex: to its terminator
                size_t e = i + 1;
                while (e < mo.size() && mo[e] != 0xF7) ++e;
                len = (e < mo.size() ? e - i + 1 : mo.size() - i);
            } else if (st >= 0xF1 && st <= 0xF3) len = (st == 0xF2) ? 3 : 2;
            if (i + len > mo.size()) len = mo.size() - i;
            lv2_atom_forge_frame_time(&self->forge, 0);
            lv2_atom_forge_atom(&self->forge, (uint32_t)len, self->urids.midi_event);
            lv2_atom_forge_write(&self->forge, &mo[i], (uint32_t)len);
            i += len;
        }

        lv2_atom_forge_pop(&self->forge, &seq);
    }
}

static void deactivate(LV2_Handle) {}

static void cleanup(LV2_Handle instance) { delete (Asr10Lv2 *)instance; }

// ------------------------------------------------------------------ state

static LV2_State_Status save(LV2_Handle instance, LV2_State_Store_Function store,
                             LV2_State_Handle handle, uint32_t flags,
                             const LV2_Feature *const *) {
    auto *self = (Asr10Lv2 *)instance;
    const std::string fl = self->engine.floppy_path();
    if (!fl.empty())
        store(handle, self->urids.floppy, fl.c_str(), (uint32_t)fl.size() + 1,
              self->urids.atom_Path, LV2_STATE_IS_POD | LV2_STATE_IS_PORTABLE);
    std::vector<uint8_t> st = self->engine.machine_state();
    if (!st.empty())
        store(handle, self->urids.machine, st.data(), (uint32_t)st.size(),
              self->urids.atom_Chunk, LV2_STATE_IS_POD);
    (void)flags;
    return LV2_STATE_SUCCESS;
}

static LV2_State_Status restore(LV2_Handle instance, LV2_State_Retrieve_Function retrieve,
                                LV2_State_Handle handle, uint32_t flags,
                                const LV2_Feature *const *) {
    auto *self = (Asr10Lv2 *)instance;
    size_t size = 0; uint32_t type = 0, fl2 = 0;
    std::string floppy;
    if (const void *p = retrieve(handle, self->urids.floppy, &size, &type, &fl2))
        if (size) floppy.assign((const char *)p, strnlen((const char *)p, size));
    std::vector<uint8_t> machine;
    if (const void *p = retrieve(handle, self->urids.machine, &size, &type, &fl2))
        if (size) machine.assign((const uint8_t *)p, (const uint8_t *)p + size);
    self->floppy_path = floppy;
    self->engine.restore(floppy, self->engine.scsi_paths(), machine);
    (void)flags;
    return LV2_STATE_SUCCESS;
}

static const void *extension_data(const char *uri) {
    static const LV2_State_Interface state_iface = { save, restore };
    if (!strcmp(uri, LV2_STATE__interface)) return &state_iface;
    return nullptr;
}

static const LV2_Descriptor descriptor = {
    ASR10_URI, instantiate, connect_port, activate, run, deactivate, cleanup, extension_data
};

extern "C" LV2_SYMBOL_EXPORT const LV2_Descriptor *lv2_descriptor(uint32_t index) {
    return index == 0 ? &descriptor : nullptr;
}
