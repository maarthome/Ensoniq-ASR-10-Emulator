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
#include "asr10.h"
#include "panel.h"

#define ASR10_URI "https://github.com/maarthome/Ensoniq-ASR-10-Emulator#asr10"
#define ASR10_FLOPPY_URI ASR10_URI "#floppy"
#define ASR10_STATE_URI  ASR10_URI "#machine"
#define ASR10_SCSI_URI   ASR10_URI "#scsi"
#define ASR10_SCSITYPE_URI ASR10_URI "#scsiTypes"

#include "ports.inc"
#include "asr10_ui_iface.h"

struct Urids {
    LV2_URID midi_event;
    LV2_URID atom_Path, atom_URID, atom_Object, atom_Sequence, atom_eventTransfer;
    LV2_URID patch_Set, patch_Get, patch_property, patch_value;
    LV2_URID floppy, machine, scsi, scsi_types, atom_Chunk, atom_String;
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
    const float *ctl[P_N] = {};        // every control port, by index
    float last_ctl[P_N];               // what we last saw there
    float *out_ctl[P_N] = {};          // the output control ports

    double rate = 48000;
    int disp_countdown = 0;      // frames until the display ports are refreshed again
    int disp_period = 2400;      // ~20 Hz: snapshot() is far too heavy for every cycle
    float last_level = -1, last_volume = -1, last_data = -1, last_fast = -1;
    float ui_volume = 1.0f, ui_data = 0.5f;   // slider positions, for the UI and for the host
    uint32_t last_updates = ~0u;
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
    u.scsi              = m->map(m->handle, ASR10_SCSI_URI);
    u.scsi_types        = m->map(m->handle, ASR10_SCSITYPE_URI);
    u.atom_String       = m->map(m->handle, LV2_ATOM__String);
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
    for (int i = 0; i < P_N; ++i) self->last_ctl[i] = 0.0f;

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
    self->rate = rate > 0 ? rate : 48000;
    self->disp_period = (int)(self->rate / 20.0);     // refresh the display ports at 20 Hz
    self->engine.set_fast_disk(false);               // a plug-in cannot overrun its block
    return (LV2_Handle)self;
}

static void connect_port(LV2_Handle instance, uint32_t port, void *data) {
    auto *self = (Asr10Lv2 *)instance;
    switch (port) {
        case P_CONTROL:     self->control = (const LV2_Atom_Sequence *)data; break;
        case P_NOTIFY:      self->notify  = (LV2_Atom_Sequence *)data; break;
        case P_IN_L:        self->in_l = (const float *)data; break;
        case P_IN_R:        self->in_r = (const float *)data; break;
        default:
            if (port >= P_OUT_L && port <= P_AUX3_R)
                self->out[port - P_OUT_L] = (float *)data;
            else if (port >= P_INPUT_LEVEL && port < P_DISP01)
                self->ctl[port] = (const float *)data;      // inputs: level, sliders, buttons
            else if (port >= P_DISP01 && port < P_N)
                self->out_ctl[port] = (float *)data;         // outputs: display, LEDs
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

        // ---- Input Level, Volume, Data Entry
        if (const float *p = self->ctl[P_INPUT_LEVEL]) {
            if (*p != self->last_level) { self->engine.set_input_level(*p); self->last_level = *p; }
        }
        if (const float *p = self->ctl[P_VOLUME]) {
            if (*p != self->last_volume) {
                self->last_volume = *p; self->ui_volume = *p;
                self->engine.analog(Asr10::AN_VOLUME, (uint16_t)(*p * 1000));
            }
        }
        if (const float *p = self->ctl[P_DATA]) {
            if (*p != self->last_data) {
                self->last_data = *p; self->ui_data = *p;
                // 8..720: the same travel the stand-alone program and the VST3 editor use
                self->engine.analog(Asr10::AN_DATA, (uint16_t)(8 + *p * (720 - 8)));
            }
        }

        // Fast disk access. Off unless the host asks for it: with it on, the engine runs the
        // machine ahead during disk access for 40% of the block's time on top of the block,
        // which a graph shared with other plug-ins cannot absorb - it shows up as xruns a few
        // seconds after loading, while the ASR-10 boots off its disk.
        if (const float *p = self->ctl[P_FAST_DISK]) {
            if (*p != self->last_fast) {
                self->last_fast = *p;
                self->engine.set_fast_disk(*p >= 0.5f);
            }
        }

        // ---- panel buttons: a port crossing 0.5 presses or releases the button
        for (int b = 0; b < N_BUTTON_PORTS; ++b) {
            const int port = BUTTON_PORTS[b].port, code = BUTTON_PORTS[b].code;
            const float *p = self->ctl[port];
            if (!p) continue;
            const bool down = *p >= 0.5f, was = self->last_ctl[port] >= 0.5f;
            if (down == was) continue;
            self->last_ctl[port] = *p;
            if (code >= 0) self->engine.button(code, down);
            else if (down && code == -1) { self->engine.eject_disk(); self->floppy_path.clear(); }
            else if (down && code == -2) self->engine.power_reset();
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

        // ---- the display, the annunciators and the instrument LEDs, for a host GUI
        //
        // Asr10Engine::snapshot() takes the engine's process-wide lock, copies the whole
        // Panel (a std::deque and a std::function among it) and eleven std::strings, and
        // swaps the CPU context in. That is far too much for the audio thread, so it runs
        // at 20 Hz rather than every cycle - plenty for a display, and it keeps run()
        // free of heap traffic the rest of the time. The X11 GUI does not use these ports
        // at all; it reads the engine from its own thread.
        self->disp_countdown -= (int)n_samples;
        if (self->out_ctl[P_DISP01] && self->disp_countdown <= 0) {
            self->disp_countdown = self->disp_period;
            EngineSnapshot snap = self->engine.snapshot();
            const Panel &pn = snap.panel;
            if ((uint32_t)pn.updates != self->last_updates) {
                self->last_updates = (uint32_t)pn.updates;
                for (int i = 0; i < ASR10_DISP_CHARS; ++i)
                    if (float *o = self->out_ctl[P_DISP01 + i]) *o = (float)(uint8_t)pn.disp[i];
                // 8 legends per port, 2 bits each (0 off, 1 on, 2 blinking)
                for (int g = 0; g < ASR10_ANNUN_PORTS; ++g) {
                    const uint8_t *src = (g < 2 ? pn.ind2 : pn.ind3) + (g % 2) * 8;
                    unsigned v = 0;
                    for (int i = 0; i < 8; ++i) v |= (unsigned)(src[i] % 3) << (i * 2);
                    if (float *o = self->out_ctl[P_ANNUN1 + g]) *o = (float)v;
                }
                for (int g = 0; g < ASR10_IND_PORTS; ++g) {
                    unsigned v = 0;
                    for (int i = 0; i < 8; ++i) v |= (unsigned)(pn.ind[g * 8 + i] % 3) << (i * 2);
                    if (float *o = self->out_ctl[P_IND1 + g]) *o = (float)v;
                }
            }
            if (float *o = self->out_ctl[P_DISK_LED]) *o = snap.disk ? 1.0f : 0.0f;
            if (float *o = self->out_ctl[P_BOOTED]) *o = self->engine.booted() ? 1.0f : 0.0f;
        }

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
    // The SCSI drives: one line per SCSI ID, empty where nothing is mounted, so the IDs
    // are kept. Without this the mounts were simply never saved, and restore() handed the
    // engine the fresh instance's (empty) list back.
    const std::vector<std::string> sp = self->engine.scsi_paths();
    if (!sp.empty()) {
        std::string joined;
        for (size_t i = 0; i < sp.size(); ++i) { joined += sp[i]; if (i + 1 < sp.size()) joined += '\n'; }
        store(handle, self->urids.scsi, joined.c_str(), (uint32_t)joined.size() + 1,
              self->urids.atom_String, LV2_STATE_IS_POD | LV2_STATE_IS_PORTABLE);
    }
    // and how each image was mounted ("Mount as"), -1 = taken from the image
    const std::vector<int> ty = self->engine.scsi_types();
    if (!ty.empty()) {
        std::string t;
        for (size_t i = 0; i < ty.size(); ++i) { t += std::to_string(ty[i]); if (i + 1 < ty.size()) t += ','; }
        store(handle, self->urids.scsi_types, t.c_str(), (uint32_t)t.size() + 1,
              self->urids.atom_String, LV2_STATE_IS_POD | LV2_STATE_IS_PORTABLE);
    }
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
    std::vector<std::string> scsi;
    if (const void *p = retrieve(handle, self->urids.scsi, &size, &type, &fl2))
        if (size) {
            const std::string j((const char *)p, strnlen((const char *)p, size));
            size_t a = 0;
            for (;;) {
                const size_t b = j.find('\n', a);
                scsi.push_back(j.substr(a, b == std::string::npos ? std::string::npos : b - a));
                if (b == std::string::npos) break;
                a = b + 1;
            }
        }
    std::vector<int> types;
    if (const void *p = retrieve(handle, self->urids.scsi_types, &size, &type, &fl2))
        if (size) {
            const std::string j((const char *)p, strnlen((const char *)p, size));
            size_t a = 0;
            for (;;) {
                const size_t b = j.find(',', a);
                const std::string one = j.substr(a, b == std::string::npos ? std::string::npos : b - a);
                types.push_back(one.empty() ? -1 : atoi(one.c_str()));
                if (b == std::string::npos) break;
                a = b + 1;
            }
        }

    self->floppy_path = floppy;
    if (!types.empty()) self->engine.set_scsi_types(types);   // the header says: before restore()
    self->engine.restore(floppy, scsi, machine);
    (void)flags;
    return LV2_STATE_SUCCESS;
}

// ------------------------------------------------------------------ interface for the UI

static void ui_snapshot(LV2_Handle h, EngineSnapshot *out) { *out = ((Asr10Lv2 *)h)->engine.snapshot(); }
static void ui_button(LV2_Handle h, int code, bool down)   { ((Asr10Lv2 *)h)->engine.button(code, down); }
static void ui_analog(LV2_Handle h, int ch, uint16_t v)    { ((Asr10Lv2 *)h)->engine.analog(ch, v); }
static void ui_insert(LV2_Handle h, const char *p)         { auto *s = (Asr10Lv2 *)h; s->floppy_path = p ? p : ""; s->engine.insert_disk(s->floppy_path); }
static void ui_eject(LV2_Handle h)                         { auto *s = (Asr10Lv2 *)h; s->floppy_path.clear(); s->engine.eject_disk(); }
static float ui_in_level(LV2_Handle h)                     { return ((Asr10Lv2 *)h)->engine.input_level(); }
static void ui_set_in_level(LV2_Handle h, float v)         { ((Asr10Lv2 *)h)->engine.set_input_level(v); }
static int  ui_colour(LV2_Handle h)                        { return ((Asr10Lv2 *)h)->engine.colour(); }
static bool ui_lcd(LV2_Handle h)                           { return ((Asr10Lv2 *)h)->engine.lcd(); }
static void ui_reset(LV2_Handle h)                         { ((Asr10Lv2 *)h)->engine.power_reset(); }
static void ui_check(LV2_Handle h)                         { ((Asr10Lv2 *)h)->engine.check_settings(); }
static float ui_volume(LV2_Handle h)                       { return ((Asr10Lv2 *)h)->ui_volume; }
static float ui_data(LV2_Handle h)                         { return ((Asr10Lv2 *)h)->ui_data; }
static void ui_set_volume(LV2_Handle h, float v) {
    auto *s = (Asr10Lv2 *)h; s->ui_volume = v;
    s->engine.analog(Asr10::AN_VOLUME, (uint16_t)(v * 1000));
}
static void ui_set_data(LV2_Handle h, float v) {
    auto *s = (Asr10Lv2 *)h; s->ui_data = v;
    s->engine.analog(Asr10::AN_DATA, (uint16_t)(8 + v * (720 - 8)));
}

static void str_out(const std::string &v, char *buf, size_t cap) {
    if (!buf || !cap) return;
    size_t n = v.size() < cap - 1 ? v.size() : cap - 1;
    memcpy(buf, v.data(), n); buf[n] = 0;
}
static void ui_save_floppy(LV2_Handle h)                    { ((Asr10Lv2 *)h)->engine.save_floppy(); }
static void ui_mount(LV2_Handle h, int id, const char *p, int t) { ((Asr10Lv2 *)h)->engine.mount_scsi(id, p ? p : "", t); }
static void ui_unmount(LV2_Handle h, int id)                { ((Asr10Lv2 *)h)->engine.unmount_scsi(id); }
static void ui_floppy_path(LV2_Handle h, char *b, size_t c) { str_out(((Asr10Lv2 *)h)->engine.floppy_path(), b, c); }
static void ui_scsi_bus(LV2_Handle h, int id, char *b, size_t c) {
    EngineSnapshot s = ((Asr10Lv2 *)h)->engine.snapshot();
    str_out(id >= 0 && id < 8 ? s.bus[id] : std::string(), b, c);
}
static void ui_folder(LV2_Handle h, int which, char *b, size_t c) {
    Asr10Engine::Folders f = ((Asr10Lv2 *)h)->engine.folders();
    str_out(which == 0 ? f.floppy : which == 1 ? f.scsi_library : which == 2 ? f.scsi_drives : f.labels, b, c);
}
static void ui_user_dir(LV2_Handle, char *b, size_t c)      { str_out(asr10_user_dir(), b, c); }
static void ui_module_dir(LV2_Handle, char *b, size_t c)    { str_out(asr10_module_dir(), b, c); }
static size_t ui_machine_state(LV2_Handle h, uint8_t *b, size_t cap) {
    std::vector<uint8_t> st = ((Asr10Lv2 *)h)->engine.machine_state();
    if (b && cap >= st.size()) memcpy(b, st.data(), st.size());
    return st.size();
}
static void ui_restore_state(LV2_Handle h, const char *floppy, const uint8_t *m, size_t n) {
    auto *s = (Asr10Lv2 *)h;
    s->floppy_path = floppy ? floppy : "";
    s->engine.restore(s->floppy_path, s->engine.scsi_paths(),
                      m && n ? std::vector<uint8_t>(m, m + n) : std::vector<uint8_t>());
}

static const void *extension_data(const char *uri) {
    static const LV2_State_Interface state_iface = { save, restore };
    static const Asr10UiIface ui_iface = {
        ui_snapshot, ui_button, ui_analog, ui_insert, ui_eject,
        ui_in_level, ui_set_in_level, ui_colour, ui_lcd, ui_reset, ui_check,
        ui_volume, ui_data, ui_set_volume, ui_set_data,
        ui_save_floppy, ui_mount, ui_unmount, ui_floppy_path, ui_scsi_bus,
        ui_folder, ui_user_dir, ui_module_dir, ui_machine_state, ui_restore_state
    };
    if (!strcmp(uri, LV2_STATE__interface)) return &state_iface;
    if (!strcmp(uri, ASR10_UI_IFACE_URI)) return &ui_iface;
    return nullptr;
}

static const LV2_Descriptor descriptor = {
    ASR10_URI, instantiate, connect_port, activate, run, deactivate, cleanup, extension_data
};

extern "C" LV2_SYMBOL_EXPORT const LV2_Descriptor *lv2_descriptor(uint32_t index) {
    return index == 0 ? &descriptor : nullptr;
}
