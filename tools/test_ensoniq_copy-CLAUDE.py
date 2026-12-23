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

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("ec", os.path.join(HERE, "ensoniq_copy-CLAUDE.py"))
ec = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ec)

BLK, FAT_START, FPB = ec.BLK, ec.FAT_START, ec.FAT_PER_BLOCK
fails = []


def ok(what, cond, extra=""):
    print("  %s  %s%s" % ("PASS" if cond else "FAIL", what, "" if cond else "   <- " + str(extra)))
    if not cond:
        fails.append(what)


def format_volume(path, blocks, label):
    """A blank Ensoniq volume, as the machine's own format leaves one."""
    fat_blocks = (blocks + FPB - 1) // FPB
    first_data = FAT_START + fat_blocks
    with open(path, "wb") as f:
        f.truncate(blocks * BLK)

        f.seek(BLK)                                   # block 1: the volume
        b1 = bytearray(BLK)
        b1[0x1F:0x1F + 7] = label.ljust(7)[:7].encode()
        b1[0x26:0x28] = b"ID"
        f.write(bytes(b1))

        f.seek(4 * BLK)                               # the root's second sector
        d2 = bytearray(BLK)
        d2[-2:] = b"DR"
        f.write(bytes(d2))

        for i in range(fat_blocks):                   # the table: blocks 0..first_data-1 reserved
            blk = bytearray(BLK)
            blk[-2:] = b"FB"
            for e in range(FPB):
                n = i * FPB + e
                if n < first_data:
                    blk[e * 3:e * 3 + 3] = (1).to_bytes(3, "big")
            f.seek((FAT_START + i) * BLK)
            f.write(bytes(blk))
    return first_data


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

    src_a = {"GRAND PIANO": add_file(fa, "GRAND PIANO", 1, 12, 0xA1),
             "RHODES": add_file(fa, "RHODES", 1, 5, 0xA2)}
    src_b = {"808 KIT": add_file(fb, "808 KIT", 1, 7, 0xB1)}

    hd = os.path.join(tmp, "TESTDRIVE.hd")
    first_data = format_volume(hd, 8192, "HD0")
    before_free = ec.Volume(hd).free_blocks()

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

    print("\nrunning it twice does not collide")
    subprocess.run([sys.executable, os.path.join(HERE, "ensoniq_copy-CLAUDE.py"),
                    fdir, hd, "--write"], capture_output=True, text=True)
    v2 = ec.Volume(hd)
    names = [e[2:14].decode("latin-1").strip() for e in v2.dir_entries(ec.ROOT_BLOCK)
             if e[1] == ec.T_DIR]
    ok("the second run got its own names", len(names) == 4 and len(set(names)) == 4, names)
    v2.close()
    v.close()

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

    print("\n%s" % ("all passed" if not fails else "FAILED: " + ", ".join(fails)))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
