#include "state_io.h"
// Ensoniq ASR-10 machine glue.
//
// Memory map (from the boot ROM's MC68302 chip-select programming):
//   000000-xxxxxx  DRAM (OS + sample memory, shared with the OTTO), mirrored
//   F80000-FBFFFF  CS0  boot ROM (256 KB, read only)
//   FC2000-FC3FFF  CS2  ES5506 OTTO (8-bit, odd bytes, A6-A1 = register offset)
//   FC4000-FC5FFF  CS3  I/O: FC4000 uPD72069 FDC, FC4800 2681 DUART,
//                            FC5000 SCSI (WD33C93, optional), FC5800 FDC DMA port
//   FC6000-FC6FFF  MC68302 dual-port RAM + internal registers (BAR = $0FC6)
//   FF6000-FF7FFF  CS1  (write only, unknown)
#include "u8file.h"
#include "asr10.h"
#include <atomic>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <cstdlib>
#include <algorithm>
#include <mutex>
#include <map>
#include <string>

// debug switches read once from the environment (one static per call site)
#define DBG(name) ([]() { static const bool f = getenv(#name) != nullptr; return f; }())
extern "C" {
#include "m68k.h"
}

static std::atomic<Asr10 *> dasm_machine{ nullptr };
#define MACHINE(u) static_cast<Asr10 *>(u)

// --------------------------------------------------------------- Musashi glue
extern "C" {
unsigned int m68k_read_memory_8(void *u, unsigned int a) { return MACHINE(u)->read(a, 1); }
unsigned int m68k_read_memory_16(void *u, unsigned int a) { return MACHINE(u)->read16(a); }
unsigned int m68k_read_memory_32(void *u, unsigned int a) { return MACHINE(u)->read32(a); }
void m68k_write_memory_8(void *u, unsigned int a, unsigned int v) { MACHINE(u)->write(a, v, 1); }
void m68k_write_memory_16(void *u, unsigned int a, unsigned int v) { MACHINE(u)->write(a, v, 2); }
void m68k_write_memory_32(void *u, unsigned int a, unsigned int v) { MACHINE(u)->write(a, v, 4); }
// (the disassembler is only used by the command-line tool, which has one machine)
unsigned int m68k_read_disassembler_8(unsigned int a) { return dasm_machine.load()->read(a, 1); }
unsigned int m68k_read_disassembler_16(unsigned int a) { return dasm_machine.load()->read(a, 2); }
unsigned int m68k_read_disassembler_32(unsigned int a) { return dasm_machine.load()->read(a, 4); }
int asr_int_ack(void *u, int level) { return MACHINE(u)->imp.int_ack(level); }
void asr_reset_instr(void) {}
void asr_instr_hook(void *u, unsigned int pc) { if (MACHINE(u)->on_instr) MACHINE(u)->on_instr(pc); }
}

Asr10::~Asr10() {
    m68k_destroy(cpu68);
    Asr10 *me = this;
    dasm_machine.compare_exchange_strong(me, nullptr);
}

Asr10::Asr10() {
    dasm_machine = this;
    {   // (the first 68000 builds the core's opcode table)
        static std::mutex mx;
        std::lock_guard<std::mutex> g(mx);
        cpu68 = m68k_create(this);
    }
    set_ram_mb(2);
    if (getenv("ASR_NOFX")) fx_enabled = false;
    if (const char *e = getenv("ASR_SLOT")) voice_slot_offset = atoi(e);
    if (const char *e = getenv("ASR_ROUTE")) sscanf(e, "%d,%d,%d,%d,%x", &esp_route[0], &esp_route[1], &esp_route[2], &esp_route[3], &direct_mask);
    imp.mem_read8 = [this](uint32_t a) { return (uint8_t)read(a, 1); };
    imp.mem_write8 = [this](uint32_t a, uint8_t v) { write(a, v, 1); };
    imp.irq_changed = [this](int l) { m68k_set_irq(cpu68, l); };
    imp.idma_dreq = [this](int) { return (fdc.dreq() || scsi.dreq()) ? 1 : 0; };
    imp.portb_in = [this]() -> uint16_t {
        uint16_t v = 0xffff;
        if (otto.irq_pending()) v &= ~(1 << 9);   // OTTO IRQB -> PB9 (active low)
        // audio frame clock -> PB3 (polled by the OS; also TIN1). With REC SRC=DIGITAL the DUART output
        // pins select the DI-10's clock instead: the S/PDIF word clock, or nothing without the board
        // (which is how the OS finds out whether a DI-10 is fitted)
        if (!digital_selected()) { if (!lrclk) v &= ~(1 << 3); }
        else if (di10 && !dig_lrclk) v &= ~(1 << 3);
        if (audio_button[0]) v &= ~(1 << 5);       // Audio Track A button -> PB5 (function code 8)
        if (audio_button[1]) v &= ~(1 << 6);       // Audio Track B button -> PB6 (function code 9)
        if (patch_button[0]) v &= ~(1 << 10);      // Patch Select left  -> PB10 (falling edge = interrupt)
        if (patch_button[1]) v &= ~(1 << 11);      // Patch Select right -> PB11
        return v;
    };
    duart.irq = [this](bool s) { imp.set_irq_pin(6, s); };
    duart.op_changed = [this](uint8_t opr) { op_pins = (uint8_t)~opr; update_tin(); };
    imp.portb_out = [this](uint16_t dat, uint16_t ddr) {
        pb_out = dat & ddr;
        if (DBG(ASR_DBG_PB)) fprintf(stderr, "PB dat=%04x ddr=%04x t=%.4f\n", dat, ddr, total_cycles / cpu_clock);
    };
    imp.porta_out = [this](uint16_t dat, uint16_t ddr) {
        pa_dat = dat; pa_ddr = ddr;
        bool run = !(ddr & 0x10) || (dat & 0x10);
        esp.set_halt(!run);          // PA4 low asserts ESP HALT
        if (DBG(ASR_DBG_PA)) fprintf(stderr, "PA dat=%04x ddr=%04x t=%.4f\n", dat, ddr, total_cycles / cpu_clock);
    };
    duart.tx = [this](int ch, uint8_t b) {
        if (ch == 0) { midi_clock = total_cycles; if (midi_out) midi_out(b); }
        else {
            if (panel.log) fprintf(stderr, "[PANEL %.4f pc=%06x] %02x %c\n", total_cycles / cpu_clock, last_pc(), b, (b >= 0x20 && b < 0x7f) ? b : '.');
            panel.rx_from_cpu(b);
        }
    };
    panel.send = [this](uint8_t b) { duart.rx_byte(1, b); };
    otto.irq_cb = [this](bool s) {
        otto_irq = s;
        imp.pb_pin(9, !s);
    };
    // OTTO sample fetches go through a per-voice page map written by the OS into CS1
    // ($FF7F00 + 8*slot: four words = CPU 1MB chunk for OTTO address bits 21-20).
    // The slot lags the OTTO voice number by one.
    otto.read_sample = [this](int, uint32_t addr) -> uint16_t {
        int slot = (otto.cur_voice + voice_slot_offset) & 31;
        int page = (addr >> 19) & 3;
        int o = 0x1f00 + slot * 8 + page * 2;
        uint32_t chunk = ((cs1[o] << 8) | cs1[o + 1]) & 0xf;
        uint32_t ba = ((chunk << 20) | ((addr << 1) & 0xfffff)) & ram_mask;
        return (ram[ba] << 8) | ram[(ba + 1) & ram_mask];
    };
    otto.read_sample_ctx = this;
    otto.read_sample_fn = [](void *ctx, int, uint32_t addr) -> uint16_t {      // (the same, without std::function)
        Asr10 *m = (Asr10 *)ctx;
        int slot = (m->otto.cur_voice + m->voice_slot_offset) & 31;
        int page = (addr >> 19) & 3;
        int o = 0x1f00 + slot * 8 + page * 2;
        uint32_t chunk = ((m->cs1[o] << 8) | m->cs1[o + 1]) & 0xf;
        uint32_t ba = ((chunk << 20) | ((addr << 1) & 0xfffff)) & m->ram_mask;
        return (m->ram[ba] << 8) | m->ram[(ba + 1) & m->ram_mask];
    };
    // analog controllers: a 4051-style mux selected by PB2-PB0 feeds the OTTO POT A/D
    otto.read_pot = [this]() -> uint16_t {
        if (DBG(ASR_DBG_POT)) fprintf(stderr, "POT sel=%04x pc=%06x t=%.4f\n", pb_out, last_pc(), total_cycles / cpu_clock);
        return analog[pb_out & 7] & 0x3ff;
    };
    // FDC INT and the WD33C93 INTRQ share IRQ1 (the OS handler checks which device is active)
    fdc.irq_cb = [this](bool) { imp.set_irq_pin(1, fdc.irq() || (scsi_fitted && scsi.irq())); };
    scsi.irq_cb = [this](bool) { imp.set_irq_pin(1, fdc.irq() || (scsi_fitted && scsi.irq())); };
    imp.idma_done = [this]() { if (!last_dma_scsi) fdc.tc(); };
}

void Asr10::set_ram_mb(int mb) {
    uint32_t sz = (uint32_t)mb << 20;
    // round up to power of two for mirroring
    uint32_t p = 1; while (p < sz) p <<= 1;
    ram.assign(p, 0);
    ram_mask = p - 1;
}

// A 68000 reset vector: an even stack pointer and an even start address inside the 24-bit bus.
static bool rom_vector_ok(const std::vector<uint8_t> &r) {
    if (r.size() < 8) return false;
    const uint32_t ssp = (uint32_t)r[0] << 24 | r[1] << 16 | r[2] << 8 | r[3], pc = (uint32_t)r[4] << 24 | r[5] << 16 | r[6] << 8 | r[7];
    return !(ssp & 1) && !(pc & 1) && pc < 0x1000000 && pc != 0;
}

bool Asr10::load_rom(const std::string &lo, const std::string &hi) {
    FILE *fl = u8fopen(lo.c_str(), "rb"), *fh = u8fopen(hi.c_str(), "rb");
    if (!fl || !fh) { if (fl) fclose(fl); if (fh) fclose(fh); return false; }
    std::vector<uint8_t> l(0x20000), h(0x20000);
    size_t nl = fread(l.data(), 1, l.size(), fl), nh = fread(h.data(), 1, h.size(), fh);
    fclose(fl); fclose(fh);
    if (nl != nh || nl == 0) return false;
    rom.resize(nl * 2);
    for (size_t i = 0; i < nl; i++) { rom[i * 2] = h[i]; rom[i * 2 + 1] = l[i]; }
    // The two EPROMs given the wrong way round (low as high): the 68000 then fetches its reset vector
    // byte-swapped and never starts - the display stays blank. When only the other order gives a valid
    // reset vector, the two files are swapped here; when neither does, they are not ASR-10 ROMs.
    if (!rom_vector_ok(rom)) {
        std::vector<uint8_t> sw(rom.size());
        for (size_t i = 0; i < nl; i++) { sw[i * 2] = l[i]; sw[i * 2 + 1] = h[i]; }
        if (!rom_vector_ok(sw)) { fprintf(stderr, "ROM: %s / %s is not a valid ROM pair\n", lo.c_str(), hi.c_str()); rom.clear(); return false; }
        rom.swap(sw); rom_swapped = true;
        fprintf(stderr, "ROM: the low and high files are the wrong way round - used swapped\n");
    }
    return true;
}

// Try the default names in the given directory, then the original EPROM dump names.
bool Asr10::load_rom_dir(const std::string &dir) {
    static const char *pairs[][2] = {
        { "asr_lo.bin", "asr_hi.bin" },
        { "asr-648c-lo-1.5b.bin", "asr-65e0-hi-1.5b.bin" },
    };
    for (auto &p : pairs)
        if (load_rom(dir + "/" + p[0], dir + "/" + p[1])) return true;
    return load_rom_interleaved(dir + "/asr10_rom.bin");
}

bool Asr10::load_rom_interleaved(const std::string &path) {
    FILE *f = u8fopen(path.c_str(), "rb");
    if (!f) return false;
    fseek(f, 0, SEEK_END); long sz = ftell(f); rewind(f);
    rom.resize(sz);
    bool ok = sz > 0 && fread(rom.data(), 1, sz, f) == (size_t)sz;
    fclose(f);
    if (ok && !rom_vector_ok(rom)) {           // saved byte-swapped (little-endian words)?
        for (long i = 0; i + 1 < sz; i += 2) std::swap(rom[i], rom[i + 1]);
        if (rom_vector_ok(rom)) rom_swapped = true;
        else { fprintf(stderr, "ROM: %s is not a valid ROM\n", path.c_str()); rom.clear(); ok = false; }
    }
    return ok;
}

void Asr10::watch_patch_select(uint8_t b) {
    if (b >= 0xf8) return;                                  // realtime bytes keep the running status
    if (b & 0x80) { ps_status = b; ps_got = 0; return; }
    if ((ps_status & 0xf0) != 0xb0) return;
    if (ps_got == 0) { ps_ctl = b; ps_got = 1; return; }
    ps_got = 0;                                             // (running status: the next pair)
    if (ps_ctl == 70) { set_patch_select(0, (b & 0x40) != 0); set_patch_select(1, (b & 0x20) != 0); }
}

void Asr10::set_patch_select(int i, bool down) {
    if (i < 0 || i > 1 || patch_button[i] == down) return;
    patch_button[i] = down;
    imp.pb_pin(10 + i, !down);                 // a press is a falling edge: PB10/PB11 interrupt, then the OS polls the pin
}

void Asr10::reset() {
    held.clear();
    imp.reset();
    duart.reset();
    scsi.reset();
    fdc.reset();
    otto.reset();
    esp.reset();
    panel.reset();
    rebuild_map();
    m68k_set_cpu_type(cpu68, M68K_CPU_TYPE_68000);
    m68k_pulse_reset(cpu68);
    total_cycles = 0; disk_clock = 0;
    op_pins = 0xff;
    update_tin();
}

// TIN1 (PB3) counts the frame clock: the OS measures the S/PDIF input's rate with it (count over a
// delay loop: 59 or more = 48 kHz). The emulated 68000 runs that loop without the wait states of the
// real machine's DRAM (shared with the OTTO), so the edges are given in the same proportion: the
// count comes out as on the real unit.
void Asr10::update_tin() {
    const double TIN_SCALE = 59.0 / (46050.0 * 7180.0 / 16000000.0);   // 46.05 kHz -> 59 in the 7180-clock loop
    double f = !digital_selected() ? otto.sample_rate(otto_master()) : (di10 ? dig_clock() : 0);
    imp.tin_per_clock[0] = imp.tin_per_clock[1] = f * TIN_SCALE / cpu_clock;
}

// The S/PDIF stream comes from the computer's input at the device's rate. The CS8412-CP locks to
// 25-55 kHz (32, 44.1, 48 kHz): those arrive untouched. A device at 2x or 4x such a rate (88.2, 96,
// 176.4, 192 kHz) is taken down to it, as if the source sent that; anything else is a stream the
// receiver cannot lock to.
void Asr10::feed_digital(const float *lr, size_t frames, double rate) {
    auto lockable = [](double f) { return f >= 25000.0 && f <= 55000.0; };
    const double r = lockable(rate) ? rate : lockable(rate / 2) ? rate / 2 : lockable(rate / 4) ? rate / 4 : 0;
    dig_src_rate = r;
    if (r == 0) return;
    std::lock_guard<std::mutex> g(dig_mx);
    // the receiver gives 24-bit words MSB first; the SCCs keep the first 16 bits (a truncation)
    auto s16 = [](float x) -> int16_t { double v = std::floor((double)x * 32768.0); return (int16_t)(v > 32767 ? 32767 : v < -32768 ? -32768 : v); };
    if (rate == r) for (size_t i = 0; i < frames * 2; i++) dig_in.push_back(s16(lr[i]));
    else {
        double &pos = dig_rs_pos;
        for (size_t i = 0; i < frames; i++) {
            const float l = lr[i * 2], rr = lr[i * 2 + 1];
            while (pos < 1.0) {
                dig_in.push_back(s16(dig_rs_last[0] + (l - dig_rs_last[0]) * (float)pos));
                dig_in.push_back(s16(dig_rs_last[1] + (rr - dig_rs_last[1]) * (float)pos));
                pos += rate / r;                    // (input frames per output frame)
            }
            pos -= 1.0; dig_rs_last[0] = l; dig_rs_last[1] = rr;
        }
    }
    const size_t maxs = (size_t)(r * 0.25) * 2;     // at most ~250 ms queued
    while (dig_in.size() > maxs) { dig_in.pop_front(); dig_in.pop_front(); }
    dig_count = dig_in.size();
    dig_fed += frames;
}

// the CS8412 is locked while a stream it can lock to keeps arriving (no input for 50 ms: out of lock)
void Asr10::update_lock() {
    const uint64_t fed = dig_fed.load(std::memory_order_relaxed);
    if (fed != dig_fed_seen) { dig_fed_seen = fed; dig_fed_cycle = total_cycles; }
    const double src = dig_src_rate.load(std::memory_order_relaxed);
    const bool locked = src > 0 && fed > 0 && (double)(total_cycles - dig_fed_cycle) < 0.05 * cpu_clock;
    if (locked && !dig_locked) {                        // (re)locked: the queue starts from now
        std::lock_guard<std::mutex> g(dig_mx);
        dig_rate = src;
        while (dig_in.size() > (size_t)(src * 0.01) * 2) { dig_in.pop_front(); dig_in.pop_front(); }
        dig_count = dig_in.size();
    }
    if (locked) dig_rate = src;
    dig_locked = locked;
}

// one S/PDIF input frame (DI-10 fitted, REC SRC=DIGITAL): the word clock edge on PB3 and the sample,
// MSB first, into SCC1 (left) and SCC2 (right)
void Asr10::digital_frame() {
    dig_lrclk = !dig_lrclk;
    if (!dig_locked) { dig_last[0] = dig_last[1] = 0; }  // out of lock the CS8412 outputs zeros
    int16_t s[2] = { dig_last[0], dig_last[1] };        // (an error: the last good sample is repeated)
    if (dig_locked && dig_count.load(std::memory_order_relaxed) >= 2) {
        std::lock_guard<std::mutex> g(dig_mx);
        if (dig_in.size() >= 2) { s[0] = dig_in[0]; s[1] = dig_in[1]; dig_in.pop_front(); dig_in.pop_front(); }
        dig_count = dig_in.size();
    }
    dig_last[0] = s[0]; dig_last[1] = s[1];
    for (int c = 0; c < 2; c++) dig_peak[c] = std::max(dig_peak[c], std::fabs(s[c] / 32768.0f));
    for (int c = 0; c < 2; c++) if (imp.scc_sync_active(c)) { imp.scc_sync_rx(c, (uint8_t)(s[c] >> 8)); imp.scc_sync_rx(c, (uint8_t)s[c]); }
}

uint32_t Asr10::last_pc() const { return m68k_get_reg(cpu68, M68K_REG_PPC); }

void Asr10::rebuild_map() {
    for (int p = 0; p < 2048; p++) {
        uint32_t a = (uint32_t)p << 13;
        for (int w = 0; w < 2; w++) {
            PageType t;
            if (imp.is_internal(a)) t = P_INT;
            else {
                int cs = imp.chip_select(a, w != 0);
                switch (cs) {
                case 0: t = P_ROM; break;
                case 1: t = P_CS1; break;   // CS1 (write-only, $FF6000-$FF7FFF): OTTO page map
                case 2: t = P_OTTO; break;
                case 3: t = P_IO3; break;
                default: t = P_RAM; break;
                }
            }
            (w ? wmap : rmap)[p] = t;
        }
    }
}

uint8_t Asr10::cs3_read8(uint32_t a) {
    uint32_t off = a & 0x1fff;
    switch (off >> 11) {
    case 0: return fdc.read((off >> 1) & 1);
    case 1: return duart.read((off >> 1) & 15);
    case 2:   // SCSI (SP-3): $FC5001 address/aux status, $FC5003 data, $FC5401 ID latch
        if (off & 0x400) return 0xff;
        if (!scsi_fitted) return 0xff;
        { uint8_t v = scsi.read((off >> 1) & 1); if (trace_io) fprintf(stderr, "SCSI R %d = %02x pc=%06x\n", (off >> 1) & 1, v, last_pc()); return v; }
    case 3:   // DMA data port, shared by the floppy controller and the SCSI chip
        if (scsi.dma_active()) { last_dma_scsi = true; return scsi.dma_read(); }
        last_dma_scsi = false;
        return fdc.dma_read();
    }
    return 0xff;
}

void Asr10::cs3_write8(uint32_t a, uint8_t v) {
    uint32_t off = a & 0x1fff;
    switch (off >> 11) {
    case 0: fdc.write((off >> 1) & 1, v); break;
    case 1:
        if (trace_io && ((off >> 1) & 15) == 11) fprintf(stderr, "PANELTX %02x pc=%06x t=%.4f\n", v, last_pc(), cycles() / cpu_clock);
        duart.write((off >> 1) & 15, v); break;
    case 2:
        if (off & 0x400) { scsi_latch = v; break; }
        if (trace_io) fprintf(stderr, "SCSI W %d = %02x pc=%06x\n", (off >> 1) & 1, v, last_pc());
        if (scsi_fitted) scsi.write((off >> 1) & 1, v);
        break;
    case 3:
        if (scsi.dma_active()) { last_dma_scsi = true; scsi.dma_write(v); break; }
        last_dma_scsi = false;
        fdc.dma_write(v); break;
    }
}

uint32_t Asr10::io_read(PageType t, uint32_t a, int sz) {
    if (sz == 4) return (io_read(t, a, 2) << 16) | io_read(t, a + 2, 2);
    switch (t) {
    case P_INT:
        return sz == 1 ? imp.read8(a) : imp.read16(a);
    case P_OTTO: {
        // CS2: FC2000 OTTO, FC3000 ESP; 8-bit devices on D7-D0 (odd addresses)
        if (a & 0x1000) {
            uint8_t v = esp.host_r((a >> 1) & 0xff);
            if (trace_io) fprintf(stderr, "ESP R %06x (%02x) = %02x pc=%06x\n", a, (a >> 1) & 0xff, v, last_pc());
            return sz == 1 ? ((a & 1) ? v : 0xff) : (0xff00 | v);
        }
        uint8_t v = otto.read((a >> 1) & 0x3f);
        if (trace_io) fprintf(stderr, "OTTO R %06x = %02x pc=%06x\n", a, v, last_pc());
        return sz == 1 ? ((a & 1) ? v : 0xff) : (0xff00 | v);
    }
    case P_IO3: {
        uint8_t v = cs3_read8(a | 1);
        if (trace_io) fprintf(stderr, "IO3 R %06x = %02x pc=%06x\n", a, v, last_pc());
        return sz == 1 ? ((a & 1) ? v : 0xff) : (0xff00 | v);
    }
    default:
        if (trace_unknown && unknown_log_budget > 0) { unknown_log_budget--; fprintf(stderr, "?? R%d %06x pc=%06x\n", sz * 8, a, last_pc()); }
        return sz == 1 ? 0xff : 0xffff;
    }
}

void Asr10::io_write(PageType t, uint32_t a, uint32_t v, int sz) {
    if (sz == 4) { io_write(t, a, v >> 16, 2); io_write(t, a + 2, v & 0xffff, 2); return; }
    switch (t) {
    case P_INT: {
        uint32_t off = a & 0xfff;
        if (sz == 1) imp.write8(a, v); else imp.write16(a, v);
        if (off >= 0x830 && off < 0x840) rebuild_map();
        return;
    }
    case P_OTTO:
        if (a & 0x1000) {
            if (sz == 2 || (a & 1)) esp.host_w((a >> 1) & 0xff, v & 0xff);
            if (trace_io) fprintf(stderr, "ESP W %06x (%02x) = %02x pc=%06x\n", a, (a >> 1) & 0xff, v & 0xff, last_pc());
            return;
        }
        if (sz == 2 || (a & 1)) otto.write((a >> 1) & 0x3f, v & 0xff);
        if (trace_io) fprintf(stderr, "OTTO W %06x = %02x pc=%06x\n", a, v & 0xff, last_pc());
        return;
    case P_IO3:
        if (sz == 2 || (a & 1)) cs3_write8(a | 1, v & 0xff);
        if (trace_io) fprintf(stderr, "IO3 W %06x = %02x pc=%06x\n", a, v & 0xff, last_pc());
        return;
    case P_ROM:
        return;
    case P_CS1: {
        uint32_t o = a & 0x1fff;
        for (int i = 0; i < sz; i++) cs1[(o + i) & 0x1fff] = v >> (8 * (sz - 1 - i));
        {   // the same write also lands in RAM (the OS reads its page map back from there)
            uint32_t r = a & ram_mask;
            for (int i = 0; i < sz; i++) ram[(r + i) & ram_mask] = v >> (8 * (sz - 1 - i));
        }
        if (DBG(ASR_DBG_CS1)) fprintf(stderr, "CS1 W%d %06x = %x pc=%06x t=%.4f\n", sz * 8, a, v, last_pc(), total_cycles / cpu_clock);
        return;
    }
    default:
        if (trace_unknown && unknown_log_budget > 0) { unknown_log_budget--; fprintf(stderr, "?? W%d %06x = %x pc=%06x\n", sz * 8, a, v, last_pc()); }
        return;
    }
}

uint32_t Asr10::read(uint32_t a, int sz) {
    a &= 0xffffff;
    if (a < 0xf8 && a + sz > 0xf0) { uint32_t v = 0; for (int i = 0; i < sz; i++) v = (v << 8) | ((a + i >= 0xf0 && a + i < 0xf8) ? imp.sysreg_read8(a + i) : read(a + i, 1)); return v; }
    PageType t = rmap[a >> 13];
    if (t == P_RAM) {
        uint32_t o = a & ram_mask;
        if (sz == 1) return ram[o];
        if (sz == 2) return (ram[o] << 8) | ram[(o + 1) & ram_mask];
        return ((uint32_t)ram[o] << 24) | (ram[(o + 1) & ram_mask] << 16) | (ram[(o + 2) & ram_mask] << 8) | ram[(o + 3) & ram_mask];
    }
    if (t == P_ROM) {
        uint32_t m = (uint32_t)rom.size() - 1, o = a & m;
        if (sz == 1) return rom[o];
        if (sz == 2) {
            uint16_t w = (rom[o] << 8) | rom[(o + 1) & m];
            // The Load page lights an indicator for the type of the file shown, from a table in the
            // ROM ($F82546, one word per file type). It ends at type $21, so for an ASR-10 macro
            // file (type $22) the OS reads past it and lights nothing, while EPS macros (type 9)
            // light MACRO. Give type $22 the macro entry, so that ASR macros light MACRO too.
            if (a == 0xf8258a && w == 0x0004 && read(0xf82558, 2) == 0x258d) {
                uint32_t pc = last_pc() & 0xffffff;
                if (read(pc, 2) == 0x3474 && read(pc + 2, 2) == 0x2000) w = 0x258d;   // movea.w (A4,D2.w),A2
            }
            return w;
        }
        return ((uint32_t)rom[o] << 24) | (rom[(o + 1) & m] << 16) | (rom[(o + 2) & m] << 8) | rom[(o + 3) & m];
    }
    return io_read(t, a, sz);
}

void Asr10::write(uint32_t a, uint32_t v, int sz) {
    a &= 0xffffff;
    if (a < 0xf8 && a + sz > 0xf0) {
        for (int i = 0; i < sz; i++) {
            uint8_t b = v >> (8 * (sz - 1 - i));
            if (a + i >= 0xf0 && a + i < 0xf8) imp.sysreg_write8(a + i, b); else write(a + i, b, 1);
        }
        rebuild_map();
        return;
    }
    PageType t = wmap[a >> 13];
    if (t == P_RAM) {
        uint32_t o = a & ram_mask;
        if (sz == 1) ram[o] = v;
        else if (sz == 2) { ram[o] = v >> 8; ram[(o + 1) & ram_mask] = v; }
        else { ram[o] = v >> 24; ram[(o + 1) & ram_mask] = v >> 16; ram[(o + 2) & ram_mask] = v >> 8; ram[(o + 3) & ram_mask] = v; }
        return;
    }
    io_write(t, a, v, sz);
}

// --------------------------------------------------------------- scheduling
static inline int16_t to16(int32_t v20) {
    int32_t v = v20 >> 4;
    if (v > 32767) v = 32767; if (v < -32768) v = -32768;
    return (int16_t)v;
}

void Asr10::feed_input(const float *lr, size_t frames, double rate) {
    std::lock_guard<std::mutex> g(input_mx);
    input_rate = rate;
    for (size_t i = 0; i < frames * 2; i++) input.push_back(lr[i]);
    // keep at most ~1 s queued (drop the oldest if the producer runs ahead)
    size_t maxs = (size_t)(rate * 0.25) * 2;   // keep latency below ~250 ms
    while (input.size() > maxs) { input.pop_front(); input.pop_front(); }
    in_count = input.size();
}

// A/D input: one stereo sample per audio frame from the AD1879 (adc_in.h), shifted MSB first into
// SCC1 (left) and SCC2 (right), which DMA it into the sampling buffers in RAM.
void Asr10::input_frame(double frame_rate) {
    float l = in_last_l, r = in_last_r;      // on underrun hold the last value
    if (!imp.scc_sync_active(0) && !imp.scc_sync_active(1) && in_count.load() == 0) return;
    {
        std::lock_guard<std::mutex> g(input_mx);
        // the decimator's band edges follow the converter's rate (its clock is 256 x the frame rate):
        // passband to 0.4535 FS, stopband from 0.5458 FS, 115 dB; never past the computer's own band
        const double ir = input_rate;
        double cut = 0.49975 * frame_rate, tr = 0.0923 * frame_rate;
        if (cut > 0.46 * ir) { cut = 0.46 * ir; tr = 0.04 * ir; }
        in_adc.design(cut / ir, tr / ir, 115.0);
        if (input.size() >= 4) {
            float v[2];
            in_adc.read(in_pos, v, 2);
            l = v[0]; r = v[1];
            in_pos += input_rate / frame_rate;
            const float g = input_gain.load(std::memory_order_relaxed);        // the Input Level pot
            while (in_pos >= 1.0 && input.size() >= 4) {
                in_pos -= 1.0;
                // the modulator clips an overdriven input; the decimator then filters the clipped wave
                in_adc.push(std::clamp(input[0] * g, -1.0f, 1.0f), std::clamp(input[1] * g, -1.0f, 1.0f));
                input.pop_front(); input.pop_front();
            }
            // No standing delay: the queue only has to bridge one audio callback of the computer, so its
            // lowest level over ~0.25 s should be near zero. When it stays higher (after the machine was
            // held up - a long save, the window busy - or when the input device runs a little faster than
            // the output), the surplus is dropped at once. Otherwise that delay stayed for good.
            in_floor = std::min(in_floor, input.size());
            if (++in_win >= (uint32_t)(frame_rate / 4)) {
                const size_t keep = (size_t)(input_rate * 0.002) * 2;      // 2 ms of margin
                if (in_floor != SIZE_MAX && in_floor > keep + (size_t)(input_rate * 0.003) * 2) {
                    size_t drop = (in_floor - keep) & ~(size_t)1;
                    input.erase(input.begin(), input.begin() + (ptrdiff_t)drop);
                }
                in_floor = SIZE_MAX; in_win = 0;
            }
            in_count = input.size();
        }
    }
    in_last_l = l; in_last_r = r;
    in_peak = std::max(in_peak, std::max(std::fabs(l), std::fabs(r)));
    in_peak_ch[0] = std::max(in_peak_ch[0], std::fabs(l)); in_peak_ch[1] = std::max(in_peak_ch[1], std::fabs(r));
    if (DBG(ASR_DBG_IN)) { static uint64_t n = 0; if ((++n % 29760) == 0) fprintf(stderr, "IN frames=%llu t=%.3f fr=%.1f q=%zu voices=%d\n", (unsigned long long)n, total_cycles / cpu_clock, frame_rate, input.size(), otto.active_voices()); }
    // the converter's own part: noise 103 dB under full scale (its dynamic range), a midscale offset
    // and a gain mismatch between the channels (within the data sheet's typical values), 18 bits; the
    // serial ports take the upper 16 bits (the lower two are cut off, not rounded)
    const double nrm = 0.7071 * std::pow(10.0, -103.0 / 20.0);
    auto conv = [&](float x, double offs, double gain) -> int16_t {
        double v = x * gain + offs + nrm * in_noise.normal();
        long c18 = (long)std::floor(v * 131072.0);
        c18 = std::clamp(c18, -131072L, 131071L);
        return (int16_t)(c18 >> 2);
    };
    int16_t sl = conv(l, 60.0 / 131072.0, 1.0), sr = conv(r, -45.0 / 131072.0, 0.99655);   // (-0.03 dB)
    adc_out[0] = sl; adc_out[1] = sr;
    if (rec_src() == REC_INPUT) record_frame(sl, sr);   // (otherwise the SCCs take other data: rec_src())
}
void Asr10::record_frame(int16_t l, int16_t r) {
    if (imp.scc_sync_active(0)) { imp.scc_sync_rx(0, (uint8_t)(l >> 8)); imp.scc_sync_rx(0, (uint8_t)l); }
    if (imp.scc_sync_active(1)) { imp.scc_sync_rx(1, (uint8_t)(r >> 8)); imp.scc_sync_rx(1, (uint8_t)r); }
}

void Asr10::otto_frame() {
    int32_t ch[12];
    otto.generate_frame(ch);
    lrclk = !lrclk;
    adc_out[0] = adc_out[1] = 0;
    input_frame(otto.sample_rate(otto_master()));
    const RecSrc src = rec_src();
    double l = 0, r = 0;
    if (src == REC_INPUT_FX) {
        esp.ser_w(0, adc_out[0]); esp.ser_w(1, adc_out[1]);
        for (int p = 1; p < 4; p++) if (esp_route[p] >= 0) { esp.ser_w(p * 2, 0); esp.ser_w(p * 2 + 1, 0); }
        esp.run_frame();
        const bool off = esp.halted();
        if (!fx_enabled) record_frame(adc_out[0], adc_out[1]);          // (the program's "effects off")
        else record_frame(off ? 0 : esp.ser_r(2), off ? 0 : esp.ser_r(3));
        for (int c = 0; c < 6; c++)
            if (c < 3 || aux_to_main[c - 3]) { l += ch[c * 2]; r += ch[c * 2 + 1]; }
    } else if (fx_enabled) {
        // OTTO serial channels feed the ESP serial inputs; ESP SER1 drives the main DAC
        static const char *tsine = getenv("ASR_TEST_SINE");   // debug: freq[:amp] sine into ESP input 1
        if (tsine) {
            static double ph = 0; double f = atof(tsine), am = strchr(tsine, ':') ? atof(strchr(tsine, ':') + 1) : 0.25;
            int32_t v = (int32_t)(sin(ph) * am * 524287.0);
            ph += 2 * M_PI * f / otto.sample_rate(otto_master());
            for (int p = 0; p < 4; p++) if (esp_route[p] >= 0) { ch[esp_route[p] * 2] = v; ch[esp_route[p] * 2 + 1] = v; break; }
        }
        for (int p = 0; p < 4; p++) {
            int c = esp_route[p];
            if (c < 0) continue;
            esp.ser_w(p * 2, to16(ch[c * 2]));
            esp.ser_w(p * 2 + 1, to16(ch[c * 2 + 1]));
        }
        esp.run_frame();
        l = esp.ser_r(2) * 16.0; r = esp.ser_r(3) * 16.0;
        if (esp.halted()) {   // while the OS reloads the ESP the outputs are silent on the real unit
            l = r = 0;
        }
        if (src == REC_MAIN_OUT) record_frame((int16_t)(l / 16.0), (int16_t)(r / 16.0));
        for (int c = 0; c < 6; c++)
            if ((direct_mask & (1 << c)) && (c < 3 || aux_to_main[c - 3])) { l += ch[c * 2]; r += ch[c * 2 + 1]; }
    } else {
        for (int c = 0; c < 6; c++)
            if (c < 3 || aux_to_main[c - 3]) { l += ch[c * 2]; r += ch[c * 2 + 1]; }
        if (src == REC_MAIN_OUT) record_frame(to16(ch[0] + ch[2] + ch[4]), to16(ch[1] + ch[3] + ch[5]));
    }
    for (int c = 0; c < 6; c++) { chan_peak[c] = std::max(chan_peak[c], std::abs(ch[c * 2]) + 0); }
    const float k = 1.0f / 524288.0f;
    float cur[8] = { (float)l * k, (float)r * k };
    const bool sep = aux_separate();
    for (int a = 0; a < 3; a++) if (sep && !aux_to_main[a]) { cur[2 + a * 2] = ch[(3 + a) * 2] * k; cur[3 + a * 2] = ch[(3 + a) * 2 + 1] * k; }
    // the D/A converters (main, the three expander buses) and the computer's sample rate
    dac.push(cur, sep, otto.sample_rate(otto_master()), out_rate, audio, audio_aux);
    // DI-10 S/PDIF output: the main DAC's data, 16 bits, when the system runs at 44.1 kHz (with the
    // 30 kHz effects the output is off: a receiver cannot lock to it); straight to out_rate (at 44.1 kHz
    // untouched)
    if (di10) {
        float dig[2] = { 0, 0 };
        if (std::fabs(otto.sample_rate(otto_master()) - 44100.0) < 200) {
            auto s16 = [](double x) { double v = std::floor(x * (32768.0 / 524288.0) + 0.5); return (float)(std::clamp(v, -32768.0, 32767.0) / 32768.0); };
            dig[0] = s16(l); dig[1] = s16(r);
        }
        const double step = otto.sample_rate(otto_master()) / out_rate;
        while (dig_out_pos < 1.0) {
            const float t = (float)dig_out_pos;
            for (int i = 0; i < 2; i++) audio_dig.push_back(last_dig[i] + (dig[i] - last_dig[i]) * t);
            dig_out_pos += step;
        }
        dig_out_pos -= 1.0;
        last_dig[0] = dig[0]; last_dig[1] = dig[1];
    }
}

bool Asr10::insert_disk(const std::string &path) {
    if (fdc.has_disk() && fdc.dirty) fdc.save();
    bool ok = fdc.load(path);
    disk_change_pulse();
    return ok;
}

// The drive's disk-change line is wired to DUART IP1; the OS looks at the IPCR
// delta bit (bit 5) after every SENSE DRIVE STATUS to notice a swapped disk.
void Asr10::disk_change_pulse() {
    dskchg_level = !dskchg_level;
    duart.set_ip(1, dskchg_level);
}

void Asr10::eject_disk() {
    if (fdc.has_disk() && fdc.dirty) fdc.save();
    fdc.eject();
    disk_change_pulse();
}

// The OS closes and opens gaps in the sample memory with two loops of its ROM, a long word at a
// time: about 2 MB per second, twice over. Copying an effect into an instrument (Command/Effects,
// COPY TO INST) with 10 MB loaded stops the panel for 10 seconds, on the real machine too, as if
// it had crashed. When the CPU is in one of these loops, 64 more long words are moved at
// once, with the registers as the loop would leave them (the interrupts still come in between).
//   move.l (A0)+,(A1)+ / dbra D0 / dbra D5      move.l -(A4),-(A5) / dbra D2 / dbra D1
void Asr10::fast_move() {
    uint32_t pc = m68k_get_reg(cpu68, M68K_REG_PC) & 0xffffff;
    if (rmap[pc >> 13] != P_ROM) return;
    uint32_t op = read(pc, 2);
    if (op == 0x51ca || op == 0x51c8) { pc -= 2; op = read(pc, 2); }   // at the first dbra: as many moves are left
    const bool up = op == 0x2b24;
    if (!up && op != 0x22d8) return;
    if (read(pc + 2, 4) != (up ? 0x51cafffcu : 0x51c8fffcu) || read(pc + 6, 4) != (up ? 0x51c9fff8u : 0x51cdfff8u)) return;
    const m68k_register_t rs = up ? M68K_REG_A4 : M68K_REG_A0, rd = up ? M68K_REG_A5 : M68K_REG_A1, rn = up ? M68K_REG_D2 : M68K_REG_D0;
    uint32_t src = m68k_get_reg(cpu68, rs), dst = m68k_get_reg(cpu68, rd), n = m68k_get_reg(cpu68, rn);
    const uint32_t k = std::min<uint32_t>(64, n & 0xffff);      // (the last one is left to the CPU)
    if (!k) return;
    for (uint32_t i = 0; i < k; i++) {
        if (up) { src -= 4; dst -= 4; write(dst, read(src, 4), 4); }
        else { write(dst, read(src, 4), 4); src += 4; dst += 4; }
    }
    m68k_set_reg(cpu68, rs, src); m68k_set_reg(cpu68, rd, dst); m68k_set_reg(cpu68, rn, n - k);
}

void Asr10::run(int64_t clocks) {
    int64_t target = total_cycles + clocks;
    if (di10) update_lock();
    update_tin();
    m68k_set_hook(cpu68, on_instr ? 1 : 0);
    while ((int64_t)total_cycles < target) {
        if (fast_moves) fast_move();
        int c = m68k_execute(cpu68, 32);
        total_cycles += c;
        imp.run(c);
        fdc.run(c);
        duart_acc += c * (duart.xtal / cpu_clock);
        if (duart_acc >= 16) { duart.run(duart_acc); duart_acc = 0; }
        otto_acc += c * (otto_master() / cpu_clock);
        double frame_clocks = 16.0 * (otto.active_voices() + 1);
        while (otto_acc >= frame_clocks) { otto_acc -= frame_clocks; otto_frame(); }
        if (di10 && digital_selected()) {        // the S/PDIF input's own clock
            dig_acc += c * (dig_clock() / cpu_clock);
            while (dig_acc >= 1.0) { dig_acc -= 1.0; digital_frame(); }
        }
        // drive READY -> DUART IP0 (change detected by the OS), HD sensor -> IP2
        if (fdc.motor & 1) { if (motor_time < 4000000) motor_time += c; } else motor_time = 0;
        bool ready = motor_time >= 3200000 && fdc.has_disk();   // ~200 ms spin-up
        if (ready != drive_ready) { drive_ready = ready; duart.set_ip(0, !ready); }
        duart.set_ip(2, fdc.is_hd());
    }
    const uint32_t act = fdc.activity + scsi.activity.load(std::memory_order_relaxed);
    if (act != disk_act) { disk_act = act; disk_clock = total_cycles; }
}

// ------------------------------------------------------------------ save states
static uint64_t rom_id(const std::vector<uint8_t> &rom) {
    uint64_t h = 1469598103934665603ull; for (uint8_t b : rom) h = (h ^ b) * 1099511628211ull; return h;
}

void Asr10::snap(StateIO &s) {
    s.tag("ASR1");
    std::vector<uint8_t> cpu(m68k_state_size());
    if (s.saving) m68k_state_save(cpu68, cpu.data());
    s(cpu);
    if (!s.saving && s.ok && cpu.size() == m68k_state_size()) m68k_state_load(cpu68, cpu.data());
    s.part(imp); s.part(duart); s.part(fdc); s.part(otto); s.part(esp); s.part(panel); s.part(scsi);
    s.tag("MEM ");
    s(ram);
    if (!s.saving) ram_mask = (uint32_t)ram.size() - 1;
    s(cs1, voice_slot_offset, otto_clock, esp_route, direct_mask, scsi_latch, last_dma_scsi);
    s(total_cycles, disk_clock, disk_act, otto_acc, duart_acc, otto_irq, drive_ready, lrclk, pb_out, op_pins);
    s(analog, motor_time, patch_button, audio_button, pa_dat, pa_ddr, dskchg_level, ps_status, ps_ctl, ps_got);
    s(dig_locked, dig_lrclk, dig_last);
    s.part(dac);
    s.tag("END ");
    if (!s.saving) {
        rebuild_map();
        // the activity counters of the drives are not part of the state: start from their current values
        // (a change would count as disk activity: the plug-in would run ahead as while loading)
        disk_act = fdc.activity + scsi.activity.load(std::memory_order_relaxed);
    }
}

std::vector<uint8_t> Asr10::save_state_raw() {
    StateIO s; s.saving = true;
    s.out.reserve(ram.size() + (1 << 20));
    uint64_t id = rom_id(rom); s(id);
    std::string disk = fdc.has_disk() ? fdc.path : std::string(); s(disk);
    snap(s);
    s.tag("HELD"); s.part(held);          // (after the end: older versions do not read it)
    return std::move(s.out);
}
std::vector<uint8_t> Asr10::pack_state(const std::vector<uint8_t> &raw) { return StateIO::pack(raw, "ASR-10"); }
std::vector<uint8_t> Asr10::save_state() { return pack_state(save_state_raw()); }

bool Asr10::load_state(const std::vector<uint8_t> &data, std::string *why) {
    auto fail = [&](const char *w) { if (why) *why = w; return false; };
    std::vector<uint8_t> raw;
    if (!StateIO::unpack(data, "ASR-10", raw)) return fail("not an ASR-10 save state (or a damaged one)");
    StateIO s; s.saving = false; s.p = raw.data(); s.e = raw.data() + raw.size();
    uint64_t id = 0; std::string disk; s(id, disk);
    if (!s.ok) return fail("damaged save state");
    if (id != rom_id(rom)) return fail("the save state was made with other ROMs");
    // the floppy: the one of the state goes back in from its file (unless it is in already)
    bool missing = false;
    if (!disk.empty() && (!fdc.has_disk() || fdc.path != disk)) missing = !insert_disk(disk);
    else if (disk.empty() && fdc.has_disk()) eject_disk();
    StateIO before; before.saving = true; snap(before);
    snap(s);
    if (!s.ok) {           // half of it may be in: the machine goes back to what it was, and restarts
        StateIO b; b.saving = false; b.p = before.out.data(); b.e = b.p + before.out.size();
        snap(b); reset();
        return fail("damaged save state, or one made on another kind of computer (the machine was restarted)");
    }
    // the notes that were held when the state was made: nobody holds them any more
    held.clear();
    if (s.p < s.e) { s.tag("HELD"); s.part(held); if (!s.ok) held.clear(); }
    else if (otto.voices_running()) held.assume_all();
    for (uint8_t b : held.release()) duart.rx_byte(0, b);
    if (why) *why = missing ? "the disk " + disk + " was not found: the drive is empty" : std::string();
    return true;
}
