// Front-end settings - see settings.h.
#include "settings.h"
#include "display_colours.h"
#include <cstdio>
#include <cstdlib>
#include <cstring>

static std::string trim(std::string s) {
    while (!s.empty() && (s.back() == '\n' || s.back() == '\r' || s.back() == ' ')) s.pop_back();
    size_t i = 0; while (i < s.size() && s[i] == ' ') i++;
    return s.substr(i);
}

bool Settings::load(const std::string &file) {
    path = file;
    FILE *f = fopen(file.c_str(), "r");
    if (!f) return false;
    char line[1024];
    while (fgets(line, sizeof line, f)) {
        std::string l = trim(line);
        if (l.empty() || l[0] == '#') continue;
        size_t eq = l.find('=');
        if (eq == std::string::npos) continue;
        std::string k = trim(l.substr(0, eq)), v = trim(l.substr(eq + 1));
        int n = atoi(v.c_str());
        if (k == "audio_driver") audio_api = v;
        else if (k == "audio_out") audio_out = v;
        else if (k == "audio_in") audio_in = v;
        else if (k == "sample_rate") rate = (unsigned)n;
        else if (k == "buffer") buffer = (unsigned)n;
        else if (k == "input_left") in_left = n - 1;
        else if (k == "input_right") in_right = n - 1;
        else if (k == "main_out") main_pair = n > 0 ? (n - 1) / 2 : 0;
        else if (k == "aux1_out" || k == "aux2_out" || k == "aux3_out") aux_pair[k[3] - '1'] = n > 0 ? (n - 1) / 2 : -1;
        else if (k == "midi_in") { midi_in = v; midi_in_set = true; }
        else if (k == "midi_out") midi_out = v;
        else if (k == "show_keyboard") show_keyboard = n != 0;
        else if (k == "input_level") { float f = (float)atof(v.c_str()); input_level = f < 0 ? 0 : f > 1 ? 1 : f; }
        else if (k == "display") lcd = (v == "lcd");
        else if (k == "notice_seen") notice_seen = v;
        else if (k == "colour") colour = display_colour_index(v);
        else if (k == "dac") {}                // (no longer a choice: always the TDA1541A)
        else if (k == "scsi_dir") scsi_dir = v;
        else if (k == "floppy_dir") floppy_dir = v;
        else if (k == "labels_dir") labels_dir = v;
        else if (k == "scsi_library") scsi_library = v;
        else if (k.size() == 11 && k.compare(0, 10, "scsi_mount") == 0 && k[10] >= '0' && k[10] <= '7') scsi_mount[k[10] - '0'] = v;
        else if (k == "scsi_type") { size_t b = v.find('|'); if (b != std::string::npos) scsi_type[v.substr(b + 1)] = atoi(v.c_str()); }
        else if (k == "app_dir") app_dir = v;
        else if (k == "rom_dir") rom_dir = v;
        else if (k == "boot") boot_scsi = v == "scsi";
        else if (k == "fast_disk") fast_disk = v != "0";
        else if (k == "spdif_in") spdif_in = n > 0 ? n - 1 : -1;
        else if (k == "spdif_out") spdif_out = n > 0 ? (n - 1) / 2 : -1;
    }
    fclose(f);
    if (in_left < 0) in_left = 0;
    if (in_right < 0) in_right = 0;
    return true;
}

bool Settings::save() const {
    FILE *f = fopen(path.c_str(), "w");
    if (!f) return false;
    fprintf(f, "# Ensoniq ASR-10 emulator settings\n");
    fprintf(f, "audio_driver=%s\naudio_out=%s\naudio_in=%s\n", audio_api.c_str(), audio_out.c_str(), audio_in.c_str());
    fprintf(f, "sample_rate=%u\nbuffer=%u\n", rate, buffer);
    fprintf(f, "# input channels for the sampler (1 = first input of the device)\ninput_left=%d\ninput_right=%d\n", in_left + 1, in_right + 1);
    fprintf(f, "# first output of each stereo pair (1 = outs 1-2, 3 = outs 3-4 ...); 0 = AUX mixed into main\n");
    fprintf(f, "main_out=%d\n", main_pair * 2 + 1);
    for (int i = 0; i < 3; i++) fprintf(f, "aux%d_out=%d\n", i + 1, aux_pair[i] < 0 ? 0 : aux_pair[i] * 2 + 1);
    fprintf(f, "midi_in=%s\nmidi_out=%s\n", midi_in.c_str(), midi_out.c_str());
    fprintf(f, "# 1 = show the keyboard strip below the panel (F9 / View > Show Keyboard)\nshow_keyboard=%d\n", show_keyboard ? 1 : 0);
    fprintf(f, "# Input Level pot: 0..1 (0 = off, 0.667 = 0 dB, 1 = +18 dB)\ninput_level=%.3f\n", input_level);
    fprintf(f, "# display: vfd (the original) or lcd (purple graphic LCD)\ndisplay=%s\n", lcd ? "lcd" : "vfd");
    fprintf(f, "# version whose \"free software\" notice was closed\nnotice_seen=%s\n", notice_seen.c_str());
    fprintf(f, "# colour of the display and of the blue legends: cyan (the original: cyan VFD / purple LCD), red, yellow, green, blue, pink, white, orange, purple\ncolour=%s\n", display_colour(colour).key);
    fprintf(f, "# folder of the SCSI drive images (HD0.img, CD5.iso ...); empty = \"scsi\" next to the program\nscsi_dir=%s\n", scsi_dir.c_str());
    fprintf(f, "# folder of the floppy disk images shown by the Floppy page\nfloppy_dir=%s\n", floppy_dir.c_str());
    fprintf(f, "# folder of pictures of real labels and CD covers (Floppy and SCSI pages)\nlabels_dir=%s\n", labels_dir.c_str());
    fprintf(f, "# folder shown by SCSI > Drive Library (empty = scsi_dir), and the image mounted on each SCSI ID from it\n"
               "# (empty = what scsi_dir gives, - = nothing on that ID)\nscsi_library=%s\n", scsi_library.c_str());
    for (int i = 0; i < 8; i++) if (!scsi_mount[i].empty()) fprintf(f, "scsi_mount%d=%s\n", i, scsi_mount[i].c_str());
    for (auto &t : scsi_type) fprintf(f, "scsi_type=%d|%s\n", t.second, t.first.c_str());
    fprintf(f, "# DI-10 Digital I/O (S/PDIF), fitted when either is set: spdif_in = first channel of the input pair\n"
               "# (1 = inputs 1-2 of the input device), spdif_out = first output of the pair (1 = outs 1-2); 0 = not used\n");
    fprintf(f, "spdif_in=%d\nspdif_out=%d\n", spdif_in < 0 ? 0 : spdif_in + 1, spdif_out < 0 ? 0 : spdif_out * 2 + 1);
    fprintf(f, "# start-up: floppy = load the OS disk image into the floppy drive; scsi = no floppy, boot from a SCSI drive\nboot=%s\n", boot_scsi ? "scsi" : "floppy");
    fprintf(f, "# 1 = files load and save at full speed (the machine runs as fast as it can, without sound, meanwhile)\nfast_disk=%d\n", fast_disk ? 1 : 0);
    fprintf(f, "# folder of the program (written by it; the VST3 plug-in looks for the ROMs and disks there)\napp_dir=%s\n", app_dir.c_str());
    fprintf(f, "# folder of the ROMs chosen when they were not found (empty = the \"roms\" folder next to the program)\nrom_dir=%s\n", rom_dir.c_str());
    fclose(f);
    return true;
}

// safe start (see safe_start.h): SDL's default output, no input, no MIDI ports, a roomy buffer
void Settings::reset_audio_midi() {
    const Settings d;
    audio_api = "sdl"; audio_out.clear(); audio_in.clear();
    rate = 0; buffer = 512;
    in_left = d.in_left; in_right = d.in_right; main_pair = d.main_pair;
    for (int a = 0; a < 3; a++) aux_pair[a] = d.aux_pair[a];
    spdif_in = d.spdif_in; spdif_out = d.spdif_out;
    midi_in.clear(); midi_out.clear(); midi_in_set = true;
}
