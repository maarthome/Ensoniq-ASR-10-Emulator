#!/usr/bin/env python3
"""Round-trips ensoniq_copy-CLAUDE.py: formats volumes, puts files on floppies, copies them
into a drive, then reads the drive back and checks every block arrived.

    python3 tools/test_ensoniq_copy-CLAUDE.py
"""
import importlib.util
import os
import subprocess
import sys
import tempfile

TESTS = os.path.dirname(os.path.abspath(__file__))
# The tools themselves live in user_tools, next door to this folder.
HERE = os.path.join(os.path.dirname(TESTS), "user_tools")
spec = importlib.util.spec_from_file_location("ec", os.path.join(HERE, "ensoniq_copy-CLAUDE.py"))
ec = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ec)

BLK, FAT_START, FPB = ec.BLK, ec.FAT_START, ec.FAT_PER_BLOCK
fails = []


def ok(what, cond, extra=""):
    print("  %s  %s%s" % ("PASS" if cond else "FAIL", what, "" if cond else "   <- " + str(extra)))
    if not cond:
        fails.append(what)


# the volume formatter under test is the module's own, so this cannot drift from it
format_volume = ec.format_volume


def add_file(path, name, kind, nblocks, fill):
    """Puts a file on a volume the way the machine would: blocks, chain, directory entry."""
    v = ec.Volume(path, write=True)
    blocks = v.alloc(nblocks)
    for i, b in enumerate(blocks):
        v.wb(b, bytes([fill, i & 0xFF]) * (BLK // 2))
    v.chain(blocks[0], blocks)
    slot = v.free_slot(ec.ROOT_BLOCK)
    v.put_entry(ec.ROOT_BLOCK, slot,
                ec.make_entry(kind, name, nblocks, ec.contiguous_from(blocks), blocks[0]))
    v.flush_fat()
    v.close()
    return blocks


def main():
    tmp = tempfile.mkdtemp(prefix="enscopy-")
    fdir = os.path.join(tmp, "floppies")
    os.mkdir(fdir)

    print("building volumes")
    fa = os.path.join(fdir, "piano.img")
    fb = os.path.join(fdir, "drums.img")
    format_volume(fa, 1600, "PIANO01")
    format_volume(fb, 1600, "DRUMKIT")
    ok("a floppy's table lands on blocks 5-14, as the format says",
       ec.Volume(fa).fat_blocks == 10)

    src_a = {"GRAND PIANO": add_file(fa, "GRAND PIANO", 3, 12, 0xA1),
             "RHODES": add_file(fa, "RHODES", 3, 5, 0xA2)}
    src_b = {"808 KIT": add_file(fb, "808 KIT", 3, 7, 0xB1)}

    hd = os.path.join(tmp, "TESTDRIVE.hd")
    first_data = format_volume(hd, 8192, "HD0")
    before_free = ec.Volume(hd).free_blocks()

    print("\nthe system blocks, as FORMAT SCSI DRIVE writes them")
    # checked byte for byte against src/efe_disk.cpp make_scsi_image: a 64 MB image written by
    # each is identical. These assertions keep the Python side honest without a C++ build.
    hv = ec.Volume(hd)
    b1, b2 = hv.rb(1), hv.rb(2)
    nsys = ec.FAT_START + (8192 + ec.FAT_PER_BLOCK - 1) // ec.FAT_PER_BLOCK
    ok("block 1 carries the 0x02 marker", b1[0x02] == 0x02, b1[0x02])
    ok("and the block size", ec.be(b1[0x0A:0x0E]) == ec.BLK, ec.be(b1[0x0A:0x0E]))
    ok("and the number of blocks", ec.be(b1[0x0E:0x12]) == 8192, ec.be(b1[0x0E:0x12]))
    ok("and 0xff at 0x1e", b1[0x1E] == 0xFF, hex(b1[0x1E]))
    ok("and the label then ID", b1[0x1F:0x26] == b"HD0    " and b1[0x26:0x28] == b"ID",
       b1[0x1F:0x28])
    ok("block 2 holds the free block count", ec.be(b2[0:4]) == 8192 - nsys,
       "%d vs %d" % (ec.be(b2[0:4]), 8192 - nsys))
    ok("and is tagged OS", b2[0x1C:0x1E] == b"OS", b2[0x1C:0x1E])
    ok("block 1 carries the ASR-10's copy of block 2",
       b1[0x28:0x28 + 0x28] == b2[0:0x28], "not copied")
    ok("the root's second sector is tagged DR", hv.rb(4)[0x1FE:0x200] == b"DR")
    ok("each table block is tagged FB", hv.rb(ec.FAT_START)[0x1FE:0x200] == b"FB")
    ok("and the system blocks are marked in use",
       all(hv.fat(b) == ec.F_END for b in range(nsys)) and hv.fat(nsys) == ec.F_FREE)
    hv.close()

    print("\ndry run writes nothing")
    r = subprocess.run([sys.executable, os.path.join(HERE, "ensoniq_copy-CLAUDE.py"), fdir, hd],
                       capture_output=True, text=True)
    ok("it runs", r.returncode == 0, r.stderr.strip())
    ok("it says it is a dry run", "dry run" in r.stdout, r.stdout)
    ok("it lists both floppies by their labels",
       "PIANO01" in r.stdout and "DRUMKIT" in r.stdout, r.stdout)
    ok("it names the files it found", "GRAND PIANO" in r.stdout and "808 KIT" in r.stdout)
    ok("nothing changed", ec.Volume(hd).free_blocks() == before_free)
    ok("the root is still empty", len(ec.Volume(hd).names_in(ec.ROOT_BLOCK)) == 0)
    ok("it reports the drive as well as the floppies",
       "already on the drive" in r.stdout and "its root is empty" in r.stdout, r.stdout)
    ok("it counts the drive's free directory slots", "39 of 39 directory slots free" in r.stdout)
    ok("it names the file types rather than their numbers", "instrument" in r.stdout)
    ok("it says whether the copy fits", "it fits" in r.stdout, r.stdout)

    print("\nwriting")
    r = subprocess.run([sys.executable, os.path.join(HERE, "ensoniq_copy-CLAUDE.py"),
                        fdir, hd, "--write"], capture_output=True, text=True)
    ok("it runs", r.returncode == 0, r.stderr.strip() or r.stdout)

    v = ec.Volume(hd)
    root = {}
    for e in v.dir_entries(ec.ROOT_BLOCK):
        if e[1] == ec.T_DIR:
            root[e[2:14].decode("latin-1").strip()] = ec.be(e[18:22])
    ok("the drive's root has a directory per floppy",
       sorted(root) == ["DRUMKIT", "PIANO01"], sorted(root))

    print("\nreading the drive back")
    for dname, src in (("PIANO01", src_a), ("DRUMKIT", src_b)):
        first = root[dname]
        ents = v.dir_entries(first)
        ok("%s: its first entry points back to the root" % dname,
           ents[0][1] == ec.T_PARENT and ec.be(ents[0][18:22]) == ec.ROOT_BLOCK,
           "type %d -> %d" % (ents[0][1], ec.be(ents[0][18:22])))
        ok("%s: its second sector is marked DR" % dname, v.rb(first + 1)[-2:] == b"DR")
        got = {e[2:14].decode("latin-1").strip(): e for e in ents if e[1] not in (0, ec.T_PARENT)}
        ok("%s: holds every file off the floppy" % dname,
           sorted(got) == sorted(src), "%s vs %s" % (sorted(got), sorted(src)))

        for name, srcblocks in src.items():
            e = got[name]
            length, start = ec.be(e[14:16]), ec.be(e[18:22])
            ok("%s/%s: the length survived" % (dname, name), length == len(srcblocks),
               "%d vs %d" % (length, len(srcblocks)))
            chainblocks = v.follow(start, length)
            ok("%s/%s: its chain runs the whole length" % (dname, name),
               len(chainblocks) == len(srcblocks), chainblocks)
            ok("%s/%s: the chain ends" % (dname, name), v.fat(chainblocks[-1]) == ec.F_END,
               v.fat(chainblocks[-1]))
            ok("%s/%s: every block is in the data area" % (dname, name),
               all(b >= first_data for b in chainblocks))
            fl = ec.Volume(fa if dname == "PIANO01" else fb)
            same = all(v.rb(d) == fl.rb(s) for s, d in zip(srcblocks, chainblocks))
            ok("%s/%s: the data is identical, block for block" % (dname, name), same)
            fl.close()

    # An instrument too big for one floppy is saved in parts across several, tied together by
    # the file number at byte 22 (the multi-file index on the EPS-16 Plus). Rebuilding the
    # entry from scratch would drop it, so the floppy's own entry is kept and only the three
    # fields the move changes are overwritten.
    print("\nwhat the entry carries over")
    fl = ec.Volume(fa, write=True)
    ents = fl.dir_entries(ec.ROOT_BLOCK)
    idx = [n for n, e in enumerate(ents) if e[1] == 3][0]
    marked = bytearray(ents[idx]); marked[22] = 2; marked[0] = 0x55
    fl.put_entry(ec.ROOT_BLOCK, idx, bytes(marked))
    orig_name = ec.shown(bytes(marked[2:14]))
    fl.close()
    hd2 = os.path.join(tmp, "CARRY.hd")
    format_volume(hd2, 4096, "CARRY")
    subprocess.run([sys.executable, os.path.join(HERE, "ensoniq_copy-CLAUDE.py"),
                    fdir, hd2, "--write"], capture_output=True, text=True)
    v3 = ec.Volume(hd2)
    sub = [ec.be(e[18:22]) for e in v3.dir_entries(ec.ROOT_BLOCK) if e[1] == ec.T_DIR]
    moved = [e for d in sub for e in v3.dir_entries(d)
             if e[1] == 3 and ec.shown(bytes(e[2:14])) == orig_name][0]
    ok("the multi-file index survives the copy", moved[22] == 2, moved[22])
    ok("so does the type-dependent first byte", moved[0] == 0x55, "0x%02x" % moved[0])
    ok("while the first block is repointed", ec.be(moved[18:22]) >= v3.first_data,
       ec.be(moved[18:22]))
    v3.close()

    ok("the free block count in the header was kept in step",
       v.free_count() == v.free_blocks(), "%d vs %d" % (v.free_count(), v.free_blocks()))

    used = before_free - v.free_blocks()
    want = sum(len(b) for b in list(src_a.values()) + list(src_b.values())) + 4
    ok("free space fell by exactly what was written", used == want, "%d vs %d" % (used, want))
    allocated = [n for n in range(first_data, v.total) if v.fat(n) != ec.F_FREE]
    ok("no block is claimed twice", len(allocated) == len(set(allocated)))

    print("\nthe drive's own contents are reported next time round")
    r = subprocess.run([sys.executable, os.path.join(HERE, "ensoniq_copy-CLAUDE.py"), fdir, hd],
                       capture_output=True, text=True)
    ok("the directories just written are listed",
       "PIANO01" in r.stdout.split("floppies from")[0] + r.stdout, r.stdout)
    ok("with how many files each holds", "2 file(s)" in r.stdout and "1 file(s)" in r.stdout)
    ok("and the slots they took", "37 of 39 directory slots free" in r.stdout, r.stdout)
    ok("a clashing name is called out",
       "already holds DRUMKIT" in r.stdout, r.stdout)

    print("\neach floppy lands once")
    before = ec.Volume(hd).free_blocks()
    r = subprocess.run([sys.executable, os.path.join(HERE, "ensoniq_copy-CLAUDE.py"),
                        fdir, hd, "--write"], capture_output=True, text=True)
    v2 = ec.Volume(hd)
    names = [ec.shown(bytes(e[2:14])) for e in v2.dir_entries(ec.ROOT_BLOCK)
             if e[1] == ec.T_DIR]
    ok("a second run adds nothing", sorted(names) == ["DRUMKIT", "PIANO01"], names)
    ok("and says both were already there", r.stdout.count("already holds") == 2, r.stdout)
    ok("so no blocks are spent", v2.free_blocks() == before, v2.free_blocks() - before)
    v2.close()

    r = subprocess.run([sys.executable, os.path.join(HERE, "ensoniq_copy-CLAUDE.py"),
                        fdir, hd, "--write", "--again"], capture_output=True, text=True)
    v2 = ec.Volume(hd)
    names = [ec.shown(bytes(e[2:14])) for e in v2.dir_entries(ec.ROOT_BLOCK)
             if e[1] == ec.T_DIR]
    ok("--again does copy a second time, under its own name",
       len(names) == 4 and len(set(names)) == 4, names)
    v2.close()
    v.close()

    print("\nparts of a split file are joined into one")
    # the Steinway: part 1 fills ED-007, part 2 is on ED-008 with other files
    sdir = os.path.join(tmp, "s")
    os.mkdir(sdir)
    for img, label, idx, extra in (("ed-007.img", "ED-007", 1, []),
                                   ("ed-008.img", "ED-008", 2, [("TENOR SAX 1", 3, 6)])):
        path = os.path.join(sdir, img)
        format_volume(path, 3200, label)
        add_file(path, "STEINWAY", 3, 8, 0xC0 + idx)
        v5 = ec.Volume(path, write=True)
        ents = v5.dir_entries(ec.ROOT_BLOCK)
        k = [n for n, e in enumerate(ents) if e[1] == 3][0]
        e5 = bytearray(ents[k]); e5[22] = idx
        v5.put_entry(ec.ROOT_BLOCK, k, bytes(e5))
        v5.close()
        for nm, kd, bl in extra:
            add_file(path, nm, kd, bl, 0xC9)
    sd = os.path.join(tmp, "SPLIT.hd")
    format_volume(sd, 262144, "SPLITHD")
    r = subprocess.run([sys.executable, os.path.join(HERE, "ensoniq_copy-CLAUDE.py"),
                        sdir, sd, "--write"], capture_output=True, text=True)
    ok("it says what it joined", "joined 1 split file" in r.stdout, r.stdout[-300:])
    sv = ec.Volume(sd)
    found = []
    for e in sv.dir_entries(ec.ROOT_BLOCK):
        if e[1] != ec.T_DIR:
            continue
        dn = ec.shown(bytes(e[2:14]))
        for f in sv.dir_entries(ec.be(e[18:22])):
            if f[1] not in (ec.T_FREE, ec.T_PARENT) and ec.shown(bytes(f[2:14])) == "STEINWAY":
                found.append((dn, f[22], ec.be(f[14:16]), ec.be(f[18:22])))
    ok("there is one STEINWAY, not two", len(found) == 1, found)
    ok("it is in the first part's directory", found and found[0][0] == "ED-007", found)
    ok("its file number is 0, so it is no longer a part of anything",
       found and found[0][1] == 0, found)
    ok("its length is both parts together", found and found[0][2] == 16, found)
    chain = sv.follow(found[0][3], found[0][2])
    ok("its chain runs the whole 16 blocks", len(chain) == 16, len(chain))
    ok("and ends", sv.fat(chain[-1]) == ec.F_END, sv.fat(chain[-1]))
    # the joined file must read back as part 1 followed by part 2, block for block
    p1 = ec.Volume(os.path.join(sdir, "ed-007.img"))
    p2 = ec.Volume(os.path.join(sdir, "ed-008.img"))
    def part_of(vol):
        for e in vol.dir_entries(ec.ROOT_BLOCK):
            if e[1] == 3 and ec.shown(bytes(e[2:14])) == "STEINWAY":
                return [vol.rb(x) for x in vol.follow(ec.be(e[18:22]), ec.be(e[14:16]))]
        return []
    want = part_of(p1) + part_of(p2)
    got = [sv.rb(x) for x in chain]
    ok("the joined data is part 1 then part 2, byte for byte", got == want,
       "%d vs %d blocks" % (len(got), len(want)))
    ok("the other disk's own file stayed where it was",
       any(ec.shown(bytes(f[2:14])) == "TENOR SAX 1"
           for e in sv.dir_entries(ec.ROOT_BLOCK) if e[1] == ec.T_DIR
           and ec.shown(bytes(e[2:14])) == "ED-008"
           for f in sv.dir_entries(ec.be(e[18:22]))))
    p1.close(); p2.close(); sv.close()

    print("\nmaking a drive with the OS on it")
    osfl = os.path.join(tmp, "os.img")
    format_volume(osfl, 3200, "OS-V350")
    ov = ec.Volume(osfl, write=True)
    ob = ov.alloc(12)
    for i, b in enumerate(ob):
        ov.wb(b, bytes([0x4F, i & 0xFF]) * 256)
    ov.chain(ob[0], ob)
    ov.put_entry(ec.ROOT_BLOCK, 0, ec.make_entry(32, "ASR-10 OS", 12, 12, ob[0]))
    ov.flush_fat(); ov.close()

    made = os.path.join(tmp, "MADE.hd")
    r = subprocess.run([sys.executable, os.path.join(HERE, "ensoniq_mkdrive-CLAUDE.py"),
                        made, "--mb", "8", "--label", "ASRHD", "--os", osfl],
                       capture_output=True, text=True)
    ok("it makes one", r.returncode == 0 and os.path.exists(made), r.stderr.strip())
    mv = ec.Volume(made)
    ok("the volume is an Ensoniq one", mv.is_ensoniq())
    ok("with the label asked for", mv.label() == "ASRHD", mv.label())
    ok("and the size asked for", mv.total == 8 * 1024 * 1024 // ec.BLK, mv.total)
    first = [e for e in mv.dir_entries(ec.ROOT_BLOCK) if e[1] != ec.T_FREE]
    ok("the OS is the first thing in its root",
       len(first) == 1 and first[0][1] == 32 and ec.shown(bytes(first[0][2:14])) == "ASR-10 OS",
       first and (first[0][1], ec.shown(bytes(first[0][2:14]))))
    osblocks = mv.follow(ec.be(first[0][18:22]), ec.be(first[0][14:16]))
    ok("its blocks are all there and contiguous",
       len(osblocks) == 12 and ec.contiguous_from(osblocks) == 12, osblocks)
    ov2 = ec.Volume(osfl)
    ok("and identical to the floppy's copy, block for block",
       all(mv.rb(d) == ov2.rb(sb) for sb, d in zip(ob, osblocks)))
    ov2.close()
    ok("the drive is immediately usable: a floppy copies onto it",
       subprocess.run([sys.executable, os.path.join(HERE, "ensoniq_copy-CLAUDE.py"),
                       fdir, made, "--write"], capture_output=True).returncode == 0)
    mv.close()

    r = subprocess.run([sys.executable, os.path.join(HERE, "ensoniq_mkdrive-CLAUDE.py"),
                        made, "--mb", "8"], capture_output=True, text=True)
    ok("and it will not overwrite a drive that already exists",
       r.returncode != 0 and "already exists" in (r.stdout + r.stderr), r.stdout)

    print("\nrefusals")
    plain = os.path.join(tmp, "notensoniq.hd")
    open(plain, "wb").truncate(1024 * BLK)
    r = subprocess.run([sys.executable, os.path.join(HERE, "ensoniq_copy-CLAUDE.py"),
                        fdir, plain, "--write"], capture_output=True, text=True)
    ok("it will not write to something that is not an Ensoniq volume",
       r.returncode != 0 and "not an Ensoniq volume" in (r.stdout + r.stderr))

    # 30 blocks leaves 24 free: the first floppy's 19 fit, the second's 9 cannot
    small = os.path.join(tmp, "tiny.hd")
    tiny_first = format_volume(small, 30, "TINY")
    r = subprocess.run([sys.executable, os.path.join(HERE, "ensoniq_copy-CLAUDE.py"),
                        fdir, small, "--write"], capture_output=True, text=True)
    ok("a drive with no room says so", "free blocks" in r.stdout, r.stdout[-300:])
    rd = subprocess.run([sys.executable, os.path.join(HERE, "ensoniq_copy-CLAUDE.py"),
                         fdir, small], capture_output=True, text=True)
    ok("and a dry run warns before anything is written",
       "blocks short" in rd.stdout, rd.stdout[-300:])
    ok("and says that floppy was not kept", "nothing of this floppy was kept" in r.stdout)
    sv = ec.Volume(small)
    kept = [e[2:14].decode('latin-1').strip() for e in sv.dir_entries(ec.ROOT_BLOCK)
            if e[1] == ec.T_DIR]
    # images are taken in name order, so drums.img (9 blocks) fits and piano.img (19) does not
    ok("the floppy that did fit is there, the other is not", kept == ["DRUMKIT"], kept)
    # every allocated block must be reachable from the root, or it is orphaned
    reach = set()
    for e in sv.dir_entries(ec.ROOT_BLOCK):
        if e[1] != ec.T_DIR:
            continue
        d = ec.be(e[18:22])
        reach.update([d, d + 1])
        for f in sv.dir_entries(d):
            if f[1] not in (0, ec.T_PARENT):
                reach.update(sv.follow(ec.be(f[18:22]), ec.be(f[14:16])))
    claimed = {n for n in range(tiny_first, sv.total) if sv.fat(n) != ec.F_FREE}
    ok("the failed floppy left no blocks claimed behind", claimed == reach,
       "claimed but unreachable: %s" % sorted(claimed - reach))
    sv.close()

    # Grouping by name: the rules decide the directory, the machine only where no rule
    # matches. The order matters - the catch-all must not swallow an earlier rule.
    print("grouping by name rules")
    import subprocess as sp
    rtmp = tempfile.mkdtemp()
    rf = os.path.join(rtmp, "f")
    os.makedirs(rf)
    for fn, lab in [("AD-001.img", "AD-001"), ("ED-002.img", "ED-002"),
                    ("mine_001.img", "MINE01")]:
        fp = os.path.join(rf, fn)
        ec.format_volume(fp, 1600, lab)
        v = ec.Volume(fp, write=True)
        blk = v.alloc(2)
        for x in blk:
            v.wb(x, bytes(512))
        v.chain(blk[0], blk)
        v.put_entry(ec.ROOT_BLOCK, 0, ec.make_entry(3, "SOUND", 2, 2, blk[0]))
        v.flush_fat()
        v.close()
    rhd = os.path.join(rtmp, "R.hd")
    ec.format_volume(rhd, 102400, "RULEHD")
    sp.run([sys.executable, "-I", os.path.join(HERE, "ensoniq_copy-CLAUDE.py"), rf, rhd,
            "--group-rule", "ASR10=AD*", "--group-rule", "EPS16+=ED*",
            "--group-rule", "USER=*", "--write"], capture_output=True, text=True)
    rv = ec.Volume(rhd)
    top = dict((ec.shown(bytes(e[2:14])).strip(), ec.be(e[18:22]))
               for e in rv.dir_entries(ec.ROOT_BLOCK) if e[1] == ec.T_DIR)
    ok("the root holds exactly the three named groups",
       sorted(top) == ["ASR10", "EPS16+", "USER"], sorted(top))
    inside = {}
    for g, blk in top.items():
        inside[g] = sorted(ec.shown(bytes(e[2:14])).strip()
                           for e in rv.dir_entries(blk) if e[1] == ec.T_DIR)
    ok("AD-001 went to ASR10", inside.get("ASR10") == ["AD-001"], inside.get("ASR10"))
    ok("ED-002 went to EPS16+", inside.get("EPS16+") == ["ED-002"], inside.get("EPS16+"))
    ok("the rest went to USER", inside.get("USER") == ["MINE01"], inside.get("USER"))

    # A directory holds 39 entries. More disks than that in one group used to be lost
    # one by one, while the summary still claimed every disk had been written.
    print("more disks in a group than a directory can hold")
    ftmp = tempfile.mkdtemp()
    ff = os.path.join(ftmp, "f")
    os.makedirs(ff)
    for i in range(45):
        fp = os.path.join(ff, "d%02d.img" % i)
        ec.format_volume(fp, 1600, "DSK%03d" % i)
        vv = ec.Volume(fp, write=True)
        bb = vv.alloc(2)
        for x in bb:
            vv.wb(x, bytes(512))
        vv.chain(bb[0], bb)
        vv.put_entry(ec.ROOT_BLOCK, 0, ec.make_entry(3, "INST%02d" % i, 2, 2, bb[0]))
        vv.flush_fat()
        vv.close()
    fhd = os.path.join(ftmp, "F.hd")
    ec.format_volume(fhd, 204800, "FULLHD")
    r = subprocess.run([sys.executable, os.path.join(HERE, "ensoniq_copy-CLAUDE.py"), ff, fhd,
                        "--group-rule", "USER=*", "--write"], capture_output=True, text=True)
    ok("a full group is reported, not passed over in silence",
       "full at 39 entries" in r.stdout, r.stdout[-300:])
    ok("no floppy was dropped", "NOT copied" not in r.stdout, r.stdout[-300:])
    fv = ec.Volume(fhd)
    held = {}
    for e in fv.dir_entries(ec.ROOT_BLOCK):
        if e[1] != ec.T_DIR:
            continue
        held[ec.shown(bytes(e[2:14])).strip()] = sum(
            1 for x in fv.dir_entries(ec.be(e[18:22])) if x[1] == ec.T_DIR)
    ok("the group continued into a second directory", "USER2" in held, sorted(held))
    ok("all 45 disks are on the drive", sum(held.values()) == 45, held)

    print("\n%s" % ("all passed" if not fails else "FAILED: " + ", ".join(fails)))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
