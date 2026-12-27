#!/usr/bin/env python3
"""Runs every tool, so one that cannot start never ships again.

    python3 tools/test_tools_run-CLAUDE.py

ensoniq_probe-CLAUDE.py went out with a call to os.path.expanduser and no import of os,
dead on every file, because it was edited and not run again. Each tool here is run for
real: --help, and once on a volume made for it.
"""
import importlib.util
import os
import re
import struct
import subprocess
import sys
import tempfile

TESTS = os.path.dirname(os.path.abspath(__file__))
# The tools themselves live in user_tools, next door to this folder.
HERE = os.path.join(os.path.dirname(TESTS), "user_tools")
spec = importlib.util.spec_from_file_location("ec", os.path.join(HERE, "ensoniq_copy-CLAUDE.py"))
ec = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ec)

TOOLS = ["ensoniq_copy-CLAUDE.py", "ensoniq_probe-CLAUDE.py", "ensoniq_bank-CLAUDE.py",
         "ensoniq_mkdrive-CLAUDE.py", "ensoniq_ambiguous-CLAUDE.py"]
fails = []


def ok(what, cond, extra=""):
    print("  %s  %s%s" % ("PASS" if cond else "FAIL", what, "" if cond else "   <- " + str(extra)))
    if not cond:
        fails.append(what)


def run(*args):
    return subprocess.run([sys.executable] + list(args), capture_output=True, text=True)


def main():
    tmp = tempfile.mkdtemp(prefix="enstools-")
    fdir = os.path.join(tmp, "f")
    os.mkdir(fdir)
    fl = os.path.join(fdir, "disk.img")
    ec.format_volume(fl, 1600, "DISKA")
    v = ec.Volume(fl, write=True)
    b = v.alloc(3)
    for x in b:
        v.wb(x, bytes(512))
    v.chain(b[0], b)
    v.put_entry(ec.ROOT_BLOCK, 0, ec.make_entry(3, "AN INST", 3, 3, b[0]))
    v.flush_fat()
    v.close()
    hd = os.path.join(tmp, "D.hd")
    ec.format_volume(hd, 262144, "ASRHD")

    print("every tool starts")
    for t in TOOLS:
        r = run(os.path.join(HERE, t), "--help")
        ok("%s --help" % t, r.returncode == 0 and "usage" in r.stdout.lower(),
           (r.stderr or r.stdout).strip().splitlines()[-1:] )

    print("\nand does its job on a real volume")
    r = run(os.path.join(HERE, "ensoniq_probe-CLAUDE.py"), hd)
    ok("the probe reads a drive", r.returncode == 0 and "Ensoniq   : yes" in r.stdout,
       (r.stderr or r.stdout).strip().splitlines()[-1:])
    r = run(os.path.join(HERE, "ensoniq_probe-CLAUDE.py"), fl)
    ok("and a floppy", r.returncode == 0 and "Ensoniq   : yes" in r.stdout,
       (r.stderr or r.stdout).strip().splitlines()[-1:])
    r = run(os.path.join(HERE, "ensoniq_copy-CLAUDE.py"), fdir, hd)
    ok("the copier plans a copy", r.returncode == 0 and "it fits" in r.stdout,
       (r.stderr or r.stdout).strip().splitlines()[-1:])
    r = run(os.path.join(HERE, "ensoniq_bank-CLAUDE.py"), hd)
    ok("the bank reader reads a drive with no banks",
       r.returncode == 0 and "no bank files" in r.stdout,
       (r.stderr or r.stdout).strip().splitlines()[-1:])
    r = run(os.path.join(HERE, "ensoniq_mkdrive-CLAUDE.py"), os.path.join(tmp, "M.hd"), "--mb", "8")
    ok("the drive maker makes one", r.returncode == 0 and os.path.exists(os.path.join(tmp, "M.hd")),
       (r.stderr or r.stdout).strip().splitlines()[-1:])

    print("\nchoosing the OS to put on a drive")
    bundle = os.path.join(tmp, "bundle")
    os.makedirs(os.path.join(bundle, "scsi"))
    os.makedirs(os.path.join(bundle, "floppies"))

    def disk(path, label, files):
        ec.format_volume(path, 3200, label)
        v = ec.Volume(path, write=True)
        for name, kind, n in files:
            bl = v.alloc(n)
            for x in bl:
                v.wb(x, bytes(512))
            v.chain(bl[0], bl)
            v.put_entry(ec.ROOT_BLOCK, v.free_slot(ec.ROOT_BLOCK),
                        ec.make_entry(kind, name, n, ec.contiguous_from(bl), bl[0]))
        v.flush_fat()
        v.close()

    fp = os.path.join(bundle, "floppies")
    # a decoy of an EPS-era OS type, named so it sorts first, and the real ASR-10 OS
    disk(os.path.join(fp, "aa-decoy.img"), "DECOY", [("OLD THING", 1, 4)])
    disk(os.path.join(fp, "asr10_os.img"), "OS-V350", [("ASR-10 OS", 32, 40), ("JM CLAV", 3, 9)])
    made = os.path.join(tmp, "PICK.hd")
    r = run(os.path.join(HERE, "ensoniq_mkdrive-CLAUDE.py"), made, "--mb", "50",
            "--os-dir", fp)
    ok("the ASR-10's own OS is chosen over a decoy that sorts first",
       "from asr10_os.img" in r.stdout, r.stdout)
    ok("and both candidates are named, so the choice is not silent",
       "OLD THING" in r.stdout and "ASR-10 OS" in r.stdout, r.stdout)
    pv = ec.Volume(made)
    first = [e for e in pv.dir_entries(ec.ROOT_BLOCK) if e[1] != ec.T_FREE]
    ok("and it lands in the root as the OS", len(first) == 1 and first[0][1] == 32,
       first and first[0][1])
    pv.close()

    print("\nthe drive-making script")
    sh = os.path.join(HERE, "make-asr10-drive-CLAUDE.py")
    r = run(sh, "--help")
    ok("-h explains itself", r.returncode == 0 and "floppies" in r.stdout, r.stdout[:80])
    r = run(sh, fp, os.path.join(bundle, "scsi"), "--name", "FROMPY", "--mb", "50")
    ok("it makes a drive with the OS on it, given both folders",
       r.returncode == 0 and os.path.exists(os.path.join(bundle, "scsi", "FROMPY.hd")),
       (r.stderr or r.stdout).strip()[-120:])
    ok("naming it without an extension gives a .hd", "FROMPY.hd" in r.stdout, r.stdout[-120:])
    pv2 = ec.Volume(os.path.join(bundle, "scsi", "FROMPY.hd"))
    ok("and the OS is in its root",
       any(e[1] == 32 for e in pv2.dir_entries(ec.ROOT_BLOCK)))
    pv2.close()
    r = run(sh, fp, os.path.join(bundle, "scsi"), "--name", "FROMPY", "--mb", "50")
    ok("it will not overwrite one that exists",
       r.returncode != 0 and "already exists" in (r.stdout + r.stderr))
    r = run(sh, fp, os.path.join(bundle, "scsi"), "--name", "TINY", "--mb", "10")
    ok("a size below 50 MB is refused", r.returncode != 0, (r.stdout + r.stderr)[-80:])
    r = run(sh, os.path.join(tmp, "nope"), os.path.join(bundle, "scsi"),
            "--name", "X", "--mb", "50")
    ok("a floppy folder that is not there is reported", r.returncode != 0,
       (r.stdout + r.stderr)[-80:])
    r = run(sh, fp, os.path.join(bundle, "scsi"), "--name", "WITHLIB", "--mb", "50", "--copy")
    ok("--copy puts the library on as well", r.returncode == 0 and "wrote" in r.stdout,
       r.stdout[-120:])

    # --- the floppy reader's sector retry and bad-sector reporting -------------
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "rf", os.path.join(HERE, "ensoniq_readfloppy-CLAUDE.py"))
    rf = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rf)
    ok("bad sectors are reported as ranges", rf.ranges([4, 5, 6, 9]) == "4-6, 9",
       rf.ranges([4, 5, 6, 9]))
    ok("a lone bad sector reads as itself", rf.ranges([7]) == "7")

    calls = {"n": 0}
    real_read, real_seek = os.read, os.lseek
    def _fail():
        raise OSError(22, "Invalid argument")
    def flaky(fd, n):                       # refuses twice, then hands the sector over
        calls["n"] += 1
        if calls["n"] <= 2:
            _fail()
        return b"\xa5" * 512
    try:
        os.read, os.lseek = flaky, lambda *a: 0
        chunk, err = rf.read_sector(3, 1024, 4)
    finally:
        os.read, os.lseek = real_read, real_seek
    ok("a sector that fails twice is recovered by retrying",
       chunk == b"\xa5" * 512 and err is None)

    try:
        os.read, os.lseek = (lambda fd, n: _fail()), (lambda *a: 0)
        chunk, err = rf.read_sector(3, 1024, 3)
    finally:
        os.read, os.lseek = real_read, real_seek
    ok("a sector that never comes back gives up cleanly", chunk is None and err is not None)

    # a short read has to name the files it cut short, and stay quiet on a clean one
    vol = bytearray(3200 * 512)
    vol[512 + 0x26:512 + 0x28] = b"ID"
    ent = bytearray(26)
    ent[1] = 3                                     # an instrument
    ent[2:14] = b"BIG SAMPLE  "
    ent[14:16] = (1000).to_bytes(2, "big")
    ent[18:22] = (2000).to_bytes(4, "big")
    vol[3 * 512:3 * 512 + 26] = ent
    gone = list(range(2944, 3200))
    hurt = rf.damaged_files(vol, gone)
    ok("a short read names the file it cut short",
       hurt and hurt[0][0] == "BIG SAMPLE" and hurt[0][1] == 56, hurt)
    ok("a clean read says nothing", rf.damaged_files(vol, []) == [])

    # merging partial reads: each pass contributes what the others lost, and a block that
    # is simply blank on the disk must not be counted as one the drive refused
    mg = os.path.join(HERE, "ensoniq_merge-CLAUDE.py")
    base = bytearray(3200 * 512)
    base[512 + 0x26:512 + 0x28] = b"ID"
    for b in range(3, 3200):
        if b not in (25, 28):                        # two genuinely blank blocks
            base[b * 512] = 0x5a
    paths = []
    for i, (cut, extra) in enumerate(((2944, 500), (2950, 700), (2961, 900)), 1):
        d = bytearray(base)
        lost = list(range(cut, 3200)) + [extra]
        for b in lost:
            d[b * 512:(b + 1) * 512] = bytes(512)
        q = os.path.join(tmp, "pass%d.img" % i)
        open(q, "wb").write(d)
        with open(q + ".lost", "w") as f:
            f.write("# lost\n" + "".join("%d\n" % b for b in sorted(lost)))
        paths.append(q)
    out = os.path.join(tmp, "merged.img")
    r = run(mg, *(paths + ["-o", out]))
    ok("merging recovers blocks no single pass had",
       r.returncode == 0 and "2961 with data" in r.stdout, r.stdout[-200:])
    ok("the blocks still missing are only the tail", "2961-3199" in r.stdout, r.stdout[-200:])
    ok("a blank block on the disk is not called missing",
       "25" not in r.stdout.split("still missing")[-1].split("\n")[0], r.stdout[-200:])
    merged = open(out, "rb").read()
    ok("every merged block matches what the passes read",
       all(merged[b * 512:(b + 1) * 512] == base[b * 512:(b + 1) * 512]
           for b in range(2961)))
    r = run(mg, paths[0], "-o", out)
    ok("one read alone is refused", r.returncode != 0, (r.stdout + r.stderr)[-80:])

    # unwrapping a SAMdisk .dsk: sectors in order, a flagged one zero-filled not dropped
    def edsk(ncyl, nside, nsec, bad=()):
        tsize = 0x100 + nsec * 512
        h = bytearray(0x100)
        h[0:34] = b"EXTENDED CPC DSK File\r\nDisk-Info\r\n"
        h[0x22:0x30] = b"test" + b" " * 10
        h[0x30], h[0x31] = ncyl, nside
        for i in range(ncyl * nside):
            h[0x34 + i] = tsize // 256
        out = bytearray(h)
        for c in range(ncyl):
            for sd in range(nside):
                t = bytearray(tsize)
                t[0:12] = b"Track-Info\r\n"
                t[0x10], t[0x11], t[0x14], t[0x15] = c, sd, 2, nsec
                for sec in range(nsec):
                    sid = nsec - 1 - sec          # stored out of order on purpose
                    e = 0x18 + sec * 8
                    t[e:e + 4] = bytes([c, sd, sid, 2])
                    if (c, sd, sid) in bad:
                        t[e + 4] = 0x20           # ST1: data error
                    t[e + 6:e + 8] = (512).to_bytes(2, "little")
                    at = 0x100 + sec * 512
                    t[at:at + 512] = bytes([(c * 100 + sd * 10 + sid) % 256]) * 512
                    if c == 0 and sd == 0 and sid == 1:      # block 1: the volume block
                        t[at + 0x1F:at + 0x26] = b"TESTVOL"
                        t[at + 0x26:at + 0x28] = b"ID"
                out += t
        return bytes(out)

    fd = os.path.join(HERE, "ensoniq_fromdsk-CLAUDE.py")
    src = os.path.join(tmp, "t.dsk")
    dst = os.path.join(tmp, "t.img")
    open(src, "wb").write(edsk(80, 2, 10))
    r = run(fd, src, dst)
    ok("a clean .dsk converts to a whole EPS image",
       r.returncode == 0 and "819200 bytes" in r.stdout
       and "every sector read cleanly" in r.stdout, r.stdout[-200:])
    got = open(dst, "rb").read()
    ok("sectors come out ordered by cylinder, head then sector number",
       got[0] == 0 and got[10 * 512] == 10 and got[20 * 512] == 100,
       [got[0], got[10 * 512], got[20 * 512]])

    open(src, "wb").write(edsk(80, 2, 10, bad={(3, 1, 4)}))
    r = run(fd, src, dst)
    ok("a flagged sector is reported and zero-filled, not dropped",
       "1 sector(s) the controller flagged" in r.stdout and "c3h1s4" in r.stdout
       and len(open(dst, "rb").read()) == 819200, r.stdout[-200:])

    # a folder of .dsk files, named after each disk's own label, run twice
    fold = os.path.join(tmp, "dskfolder")
    os.makedirs(fold)
    vol = bytearray(edsk(80, 2, 10))
    open(os.path.join(fold, "one.dsk"), "wb").write(bytes(vol))
    open(os.path.join(fold, "notes.txt"), "w").write("not a disk")
    out = os.path.join(tmp, "dskout")
    r = run(fd, fold, out, "--by-label")
    ok("a folder converts and skips what is not a .dsk",
       "1 file(s) to unwrap" in r.stdout, r.stdout[:200])
    made = sorted(os.listdir(out))
    ok("the image is named after the disk's label", made == ["TESTVOL.img"], made)
    r = run(fd, fold, out, "--by-label")
    ok("a second run leaves it alone instead of making a copy",
       "already there and identical" in r.stdout and sorted(os.listdir(out)) == ["TESTVOL.img"],
       sorted(os.listdir(out)))

    # --original-names: the image takes the container's name in a converted/ subfolder,
    # and the container is renamed out of the way rather than deleted
    on = os.path.join(tmp, "orignames")
    os.makedirs(on)
    open(os.path.join(on, "Cees.img"), "wb").write(edsk(80, 2, 10))
    open(os.path.join(on, "plain.img"), "wb").write(bytes(819200))
    r = run(fd, on, "--original-names")
    left = sorted(os.listdir(on))
    ok("the container is renamed and the image takes its name",
       "Cees-2-be-converted.img" in left
       and os.path.exists(os.path.join(on, "converted", "Cees.img")), left)
    ok("an image that is already plain sectors is left alone",
       "plain.img" in left, left)
    r = run(fd, on, "--original-names")
    ok("a second run finds nothing left to do",
       sorted(os.listdir(on)) == left and os.listdir(os.path.join(on, "converted"))
       == ["Cees.img"], (r.stdout + r.stderr)[-150:])
    r = run(fd, on, "--original-names", "--by-label")
    ok("asking for both naming schemes is refused", r.returncode != 0,
       (r.stdout + r.stderr)[-80:])

    open(src, "wb").write(b"not a dsk at all" + bytes(500))
    r = run(fd, src, dst)
    ok("a file that is not a .dsk is refused", r.returncode != 0,
       (r.stdout + r.stderr)[-80:])

    # the catalogue: reads a shelf, lists the files, and says which disks a bank needs
    cat = os.path.join(HERE, "ensoniq_catalog-CLAUDE.py")
    shelf = os.path.join(tmp, "shelf")
    os.makedirs(shelf)
    v = os.path.join(shelf, "one.img")
    mk = run(os.path.join(HERE, "ensoniq_mkdrive-CLAUDE.py"), v, "--mb", "50",
             "--label", "SHELF1")
    ok("a volume to catalogue is made", mk.returncode == 0 and os.path.exists(v),
       (mk.stdout + mk.stderr)[-200:])
    rep = os.path.join(tmp, "cat.md")
    r = run(cat, shelf, "-o", rep)
    ok("the catalogue reads a volume and writes its report",
       r.returncode == 0 and os.path.exists(rep), (r.stdout + r.stderr)[-200:])
    txt = open(rep, encoding="utf-8").read()
    ok("the report names the disk and has both sections",
       "SHELF1" in txt and "What is on each disk" in txt
       and "Banks, and the disks each one needs" in txt, txt[:200])

    ok("the file listing uses no pipe table, which many markdown readers cannot show",
       "| --- |" not in txt and "```" in txt, txt[:300])

    wrapped = os.path.join(shelf, "wrapped.img")
    open(wrapped, "wb").write(b"EXTENDED CPC DSK File\r\n" + bytes(2000))
    r = run(cat, shelf, "-o", rep)
    ok("a still-wrapped container is named with the way to fix it",
       "not a plain image" in open(rep, encoding="utf-8").read(), r.stdout[-200:])

    # --- sequences and songs to MIDI ------------------------------------------
    import importlib.util as _il
    _sp = _il.spec_from_file_location("em", os.path.join(HERE, "ensoniq_midi-CLAUDE.py"))
    em = _il.module_from_spec(_sp)
    _sp.loader.exec_module(em)

    def epsl(v):                                   # a pointer, two integerX16 words
        return struct.pack(">HH", (v & 0xFFF) << 4, ((v >> 12) & 0xFFF) << 4)

    def name16(txt):                               # ascii in the high byte, FF below
        b = bytearray()
        for i in range(12):
            b += bytes([ord(txt[i]) if i < len(txt) else 0x20, 0xFF])
        return bytes(b)

    def track(msgs):
        body = b"".join(msgs) + b"\x80\xe9"
        chunk = epsl(0x1C + len(body)) + bytes(0x18) + body
        return chunk

    def note(dclk, n, vel, dur):                   # short form: one data integer
        return struct.pack(">HH", 0x8000 | (dclk << 8) | n, (vel << 8) | dur)

    # one sequence: 4 bars of 4/4 at 120, two notes on track 1
    body = track([struct.pack(">HH", 0x80E6, 4 * 384)])          # info: 4 bars
    t1 = track([note(0, 0x1B, 0x40, 96), note(96, 0x1F, 0x40, 96),
                struct.pack(">HH", 0x80E6, 4 * 384 - 96)])
    hdr = bytearray(0x46)
    hdr[4:0x1C] = name16("TESTSEQ")
    struct.pack_into(">H", hdr, 0x1C, 4)                          # bars
    struct.pack_into(">H", hdr, 0x1E, (4 << 3) | 2)               # 4/4
    hdr[0x20] = 0x0F
    hdr[0x21] = 120                                               # tempo
    hdr[0x22:0x26] = epsl(0x46)                                   # info track
    hdr[0x26:0x2A] = epsl(0x46 + len(body))                       # track 1
    seq = bytes(hdr) + body + t1
    seq = epsl(len(seq)) + seq[4:]

    steps = bytearray(32)
    steps[4:0x1C] = name16("TESTSONG")
    struct.pack_into(">H", steps, 28, 1)
    steps += struct.pack(">HHHHH", 0x80E7, 1, 0, 0, 0x0002) + b"\x80\xe9"
    steps = epsl(len(steps)) + bytes(steps[4:])

    song = bytearray(0x154)
    song[8:12] = epsl(0x154)                                      # the step list
    song[0x0C:0x10] = epsl(0x154 + len(steps))                    # sequence 1
    song[0x150:0x154] = epsl(0)
    blob = bytes(song) + steps + seq

    out = os.path.join(tmp, "midiout")
    os.makedirs(out)
    made = []
    em.do_file(blob, "TESTSONG", "plus", True, out, list(range(8)), made)
    mid = os.path.join(out, "TESTSONG.mid")
    ok("a song becomes a MIDI file", os.path.exists(mid), sorted(os.listdir(out)))
    ok("the step list is written beside it",
       os.path.exists(os.path.join(out, "TESTSONG.txt")), sorted(os.listdir(out)))
    if os.path.exists(mid):
        raw = open(mid, "rb").read()
        ok("it is a type 1 MIDI file at 96 ppq",
           raw[:4] == b"MThd" and raw[8:14] == b"\x00\x01\x00\x02\x00\x60",
           raw[:14])
        ok("the two repeats of the step are both there", raw.count(b"\x90") >= 2)
        txt = open(os.path.join(out, "TESTSONG.txt"), encoding="utf-8").read()
        ok("the step list names the sequence and its repeats",
           "TESTSEQ" in txt and "x2" in txt, txt)

    # A song whose step list is empty is a container: it carries sequences but no
    # arrangement. Its sequences still have to come out - a real disk had a 70-bar
    # sequence that was being thrown away.
    nosteps = bytearray(32)
    nosteps[4:0x1C] = name16("** SONG **")
    struct.pack_into(">H", nosteps, 28, 0)
    nosteps += b"\x80\xe9"
    nosteps = epsl(len(nosteps)) + bytes(nosteps[4:])
    song2 = bytearray(0x154)
    song2[8:12] = epsl(0x154)
    song2[0x0C:0x10] = epsl(0x154 + len(nosteps))
    blob2 = bytes(song2) + nosteps + seq
    out2 = os.path.join(tmp, "nosteps")
    os.makedirs(out2)
    made2 = []
    em.do_file(blob2, "** SONG **", "plus", True, out2, list(range(8)), made2)
    ok("a song with no steps still yields the sequences inside it",
       any(f.startswith("TESTSEQ") for f in os.listdir(out2)), sorted(os.listdir(out2)))

    one = em.parse_sequence(seq, 0, True)
    ok("a sequence's clocks add up to the bars in its header",
       not one["suspect"] and one["ticks"] == 4 * 384,
       (one["ticks"], one["expect"]))
    ok("its tempo and time signature are read",
       one["tempo"] == 120 and one["num"] == 4 and one["den"] == 2,
       (one["tempo"], one["num"], one["den"]))

    # --group: the root holds 39 entries and no more, so a drive with many disks keeps
    # them inside a directory per machine, and a bank's path gains a level to reach them
    gdir = os.path.join(tmp, "gfl")
    os.makedirs(gdir)
    mkd = os.path.join(HERE, "ensoniq_mkdrive-CLAUDE.py")
    for n, (lab, mb) in enumerate((("ASRDISK", 2), ("EPSDISK", 1))):
        q = os.path.join(gdir, "d%d.img" % n)
        run(mkd, q, "--mb", str(mb), "--label", lab)
    gd = os.path.join(tmp, "grouped.hd")
    run(mkd, gd, "--mb", "60", "--label", "GRPTEST")
    r = run(os.path.join(HERE, "ensoniq_copy-CLAUDE.py"), gdir, gd, "--group", "--write")
    ok("copying with --group makes a group per machine",
       "new group" in r.stdout, r.stdout[-300:])
    pr = run(os.path.join(HERE, "ensoniq_probe-CLAUDE.py"), gd)
    rootnames = re.findall(r"^\s*\d+:\s+2 (\S[^ ]*(?: \S+)?)\s{2,}", pr.stdout, re.M)
    ok("the root holds groups rather than the disks themselves",
       rootnames and all(n.startswith(("ASR", "EPS")) for n in rootnames), rootnames)
    r2 = run(os.path.join(HERE, "ensoniq_relink-CLAUDE.py"), gd,
             "--floppies", gdir, "--id", "0", "--write")
    ok("relinking a grouped drive runs without error", r2.returncode == 0,
       (r2.stdout + r2.stderr)[-200:])

    # The ambiguity report reads the floppies only, so it must answer on a library with
    # no deletions as well as on one with them - a false alarm there would send the user
    # chasing sounds that are already right.
    print("the ambiguity report on a library with nothing deleted")
    amb = os.path.join(HERE, "ensoniq_ambiguous-CLAUDE.py")
    cdir = os.path.join(tmp, "clean")
    os.makedirs(cdir, exist_ok=True)
    cp = os.path.join(cdir, "CLEAN.img")
    ec.format_volume(cp, 1600, "CLEAN01")
    v = ec.Volume(cp, write=True)
    blk = v.alloc(2)
    for x in blk:
        v.wb(x, bytes(512))
    v.chain(blk[0], blk)
    v.put_entry(ec.ROOT_BLOCK, 0, ec.make_entry(3, "PIANO", 2, 2, blk[0]))
    v.flush_fat()
    v.close()
    r = run(amb, cdir)
    ok("a clean library reports nothing ambiguous",
       r.returncode == 0 and "Nothing ambiguous" in r.stdout, r.stdout[-300:])
    ok("a clean library says no disk has had a deletion",
       "No disk has had a file deleted" in r.stdout, r.stdout[-300:])

    print("\n%s" % ("all passed" if not fails else "FAILED: " + ", ".join(fails)))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
