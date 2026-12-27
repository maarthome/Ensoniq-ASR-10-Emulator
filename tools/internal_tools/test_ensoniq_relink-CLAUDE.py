#!/usr/bin/env python3
"""Round-trips the relinking: a floppy with a bank that references its own disk, copied to a
drive, relinked, then the new references followed on the drive to see where they land.

    python3 tools/test_ensoniq_relink-CLAUDE.py
"""
import importlib.util
import os
import subprocess
import sys
import tempfile

TESTS = os.path.dirname(os.path.abspath(__file__))
# The tools themselves live in user_tools, next door to this folder.
HERE = os.path.join(os.path.dirname(TESTS), "user_tools")


def _load(name, as_name):
    spec = importlib.util.spec_from_file_location(as_name, os.path.join(HERE, name))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ec = _load("ensoniq_copy-CLAUDE.py", "ec")
eb = _load("ensoniq_bank-CLAUDE.py", "eb")
fails = []


def ok(what, cond, extra=""):
    print("  %s  %s%s" % ("PASS" if cond else "FAIL", what, "" if cond else "   <- " + str(extra)))
    if not cond:
        fails.append(what)


def add(path, name, kind, blocks, fill=0x5A):
    v = ec.Volume(path, write=True)
    b = v.alloc(blocks)
    for i, x in enumerate(b):
        v.wb(x, bytes([fill, i & 0xFF]) * 256)
    v.chain(b[0], b)
    v.put_entry(ec.ROOT_BLOCK, v.free_slot(ec.ROOT_BLOCK),
                ec.make_entry(kind, name, blocks, ec.contiguous_from(b), b[0]))
    v.flush_fat()
    v.close()


def put_bank(path, name, refs, mask):
    """A bank whose tracks reference a floppy by label and path, as a real one does."""
    data = bytearray(512)
    data[4:8] = (0x0000C034).to_bytes(4, "little")          # an ASR-10 bank
    data[0x20] = mask
    for track, label, dev, p in refs:
        off = 0x22 + track * 28
        data[off + 2] = dev
        for i, c in enumerate(ec.ens_name(label)[:7]):
            data[off + 3 + 2 * i] = ord(c)
        for i, n in enumerate(p):
            data[off + 4 + 2 * i] = n
    v = ec.Volume(path, write=True)
    b = v.alloc(1)
    v.wb(b[0], bytes(data))
    v.chain(b[0], b)
    v.put_entry(ec.ROOT_BLOCK, v.free_slot(ec.ROOT_BLOCK), ec.make_entry(30, name, 1, 1, b[0]))
    v.flush_fat()
    v.close()


def main():
    tmp = tempfile.mkdtemp(prefix="ensrelink-")
    fdir = os.path.join(tmp, "f")
    os.mkdir(fdir)
    fl = os.path.join(fdir, "ad-test.img")
    ec.format_volume(fl, 3200, "AD-TEST")
    # file 1 is the bank itself, then the instruments it points at, then its song
    put_bank(fl, "TEST BANK", [(0, "AD-TEST", 0, [2]), (1, "AD-TEST", 0, [3, 99]),
                               (8, "AD-TEST", 0, [4])], 0x03)
    add(fl, "TENOR SAX", 3, 6, 0xA1)
    add(fl, "ASR ORGAN", 3, 7, 0xA2)
    add(fl, "TESTSONG", 29, 3, 0xA3)

    hd = os.path.join(tmp, "D.hd")
    ec.format_volume(hd, 262144, "DISK000")
    subprocess.run([sys.executable, os.path.join(HERE, "ensoniq_copy-CLAUDE.py"),
                    fdir, hd, "--write"], capture_output=True, text=True)

    print("before relinking, the bank wants the floppy")
    v = ec.Volume(hd)
    banks = []
    eb.walk(v, ec.ROOT_BLOCK, [], banks)
    ok("the copied bank is on the drive", len(banks) == 1, banks)
    data = b"".join(v.rb(x) for x in v.follow(banks[0]["first"], banks[0]["length"]))
    f0 = eb.fib(data, 0, 28)
    ok("its first track points at the floppy drive", f0["device"] == 0, f0["device"])
    ok("and names the floppy by label", f0["label"] == "AD-TEST", f0["label"])
    v.close()

    print("\na dry run changes nothing")
    r = subprocess.run([sys.executable, os.path.join(HERE, "ensoniq_relink-CLAUDE.py"),
                        hd, "--floppies", fdir, "--id", "6"], capture_output=True, text=True)
    ok("it runs", r.returncode == 0, r.stderr.strip())
    ok("and would change all three references", "would change 3 references" in r.stdout,
       r.stdout.strip().splitlines()[-2:])
    v = ec.Volume(hd)
    data = b"".join(v.rb(x) for x in v.follow(banks[0]["first"], banks[0]["length"]))
    ok("nothing was written", eb.fib(data, 0, 28)["device"] == 0)
    v.close()

    print("\nafter relinking")
    r = subprocess.run([sys.executable, os.path.join(HERE, "ensoniq_relink-CLAUDE.py"),
                        hd, "--floppies", fdir, "--id", "6", "--write"],
                       capture_output=True, text=True)
    ok("it runs", r.returncode == 0, r.stderr.strip())
    v = ec.Volume(hd)
    data = b"".join(v.rb(x) for x in v.follow(banks[0]["first"], banks[0]["length"]))

    for track, want in ((0, "TENOR SAX"), (1, "ASR ORGAN"), (8, "TESTSONG")):
        f = eb.fib(data, track, 28)
        who = "track %d" % (track + 1) if track < 8 else "the song"
        ok("%s is on SCSI 6 now" % who,
           f["device"] == 7 and eb.device_text(f["device"]) == "SCSI 6", f["device"])
        ok("%s names the drive, not the floppy" % who, f["label"] == "DISK000", f["label"])
        got, why = eb.resolve(v, f["path"])
        ok("%s resolves on the drive to %s" % (who, want),
           got is not None and got[1] == want, why or got)
        ok("%s has a two-number path, directory then file" % who, len(f["path"]) == 2, f["path"])

    f1 = eb.fib(data, 1, 28)
    ok("the stale 99 left over from the floppy is gone", 99 not in f1["path"], f1["path"])
    ok("the bank no longer asks for any floppy",
       all(eb.fib(data, t, 28)["device"] != 0 for t in (0, 1, 8)))
    v.close()

    print("\na reference whose file is not on the drive is left alone")
    hd2 = os.path.join(tmp, "E.hd")
    ec.format_volume(hd2, 262144, "DISK001")
    put_bank_dir = os.path.join(tmp, "g")
    os.mkdir(put_bank_dir)
    fl2 = os.path.join(put_bank_dir, "lone.img")
    ec.format_volume(fl2, 3200, "LONE")
    put_bank(fl2, "LONE BANK", [(0, "MISSING", 0, [2])], 0x01)
    subprocess.run([sys.executable, os.path.join(HERE, "ensoniq_copy-CLAUDE.py"),
                    put_bank_dir, hd2, "--write"], capture_output=True, text=True)
    r = subprocess.run([sys.executable, os.path.join(HERE, "ensoniq_relink-CLAUDE.py"),
                        hd2, "--floppies", put_bank_dir, "--id", "6", "--write"],
                       capture_output=True, text=True)
    ok("it says which one it left", "not in the folder" in r.stdout, r.stdout)
    ok("and changed nothing", "changed 0 references" in r.stdout, r.stdout.strip().splitlines()[-1:])
    v2 = ec.Volume(hd2)
    bs = []
    eb.walk(v2, ec.ROOT_BLOCK, [], bs)
    d2 = b"".join(v2.rb(x) for x in v2.follow(bs[0]["first"], bs[0]["length"]))
    ok("the reference still points where it did", eb.fib(d2, 0, 28)["label"] == "MISSING",
       eb.fib(d2, 0, 28)["label"])
    v2.close()

    print("\na bank that references its own disk with no label at all")
    # ED-002 BANK on an EPS-16 Plus disk: device 0, an all-zero label, paths 2 to 5, which
    # are that disk's own instruments. The blank label means the disk the bank is on.
    e16 = os.path.join(tmp, "h")
    os.mkdir(e16)
    fl3 = os.path.join(e16, "ed-002.img")
    ec.format_volume(fl3, 3200, "ED-002")
    data = bytearray(512)
    data[4:8] = (0x000020A8).to_bytes(4, "little")      # an EPS-16 Plus bank, 16-byte blocks
    data[0x20] = 0x03
    for track, p in ((0, 2), (1, 3)):
        off = 0x22 + track * 16
        data[off + 2] = 0                               # the floppy drive
        data[off + 4] = p                               # and nothing in the label bytes
    v3 = ec.Volume(fl3, write=True)
    bb = v3.alloc(1)
    v3.wb(bb[0], bytes(data))
    v3.chain(bb[0], bb)
    v3.put_entry(ec.ROOT_BLOCK, v3.free_slot(ec.ROOT_BLOCK),
                 ec.make_entry(23, "ED-002 BANK", 1, 1, bb[0]))
    v3.flush_fat()
    v3.close()
    add(fl3, "ROCK DRUMS", 3, 5, 0xE1)
    add(fl3, "ROCK BASS", 3, 4, 0xE2)

    hd3 = os.path.join(tmp, "F.hd")
    ec.format_volume(hd3, 262144, "DISK000")
    subprocess.run([sys.executable, os.path.join(HERE, "ensoniq_copy-CLAUDE.py"),
                    e16, hd3, "--write"], capture_output=True, text=True)
    r = subprocess.run([sys.executable, os.path.join(HERE, "ensoniq_relink-CLAUDE.py"),
                        hd3, "--floppies", e16, "--id", "6", "--write"],
                       capture_output=True, text=True)
    ok("it reads the blank label as the bank's own disk",
       "its own disk" in r.stdout, r.stdout)
    ok("and relinks both references", "changed 2 references" in r.stdout,
       r.stdout.strip().splitlines()[-1:])
    v4 = ec.Volume(hd3)
    bs4 = []
    eb.walk(v4, ec.ROOT_BLOCK, [], bs4)
    d4 = b"".join(v4.rb(x) for x in v4.follow(bs4[0]["first"], bs4[0]["length"]))
    for track, want in ((0, "ROCK DRUMS"), (1, "ROCK BASS")):
        f = eb.fib(d4, track, 16)
        ok("track %d now names the drive" % (track + 1), f["label"] == "DISK000", f["label"])
        got, why = eb.resolve(v4, f["path"])
        ok("track %d resolves to %s" % (track + 1, want), got and got[1] == want, why or got)
    v4.close()

    print("\nrefusals")
    r = subprocess.run([sys.executable, os.path.join(HERE, "ensoniq_relink-CLAUDE.py"),
                        hd, "--floppies", fdir, "--id", "3"], capture_output=True, text=True)
    ok("ID 3 is the machine's own and is refused", r.returncode != 0,
       (r.stdout + r.stderr).strip()[-80:])

    # Two floppies with the same label: with --again the second gets a suffixed directory,
    # and a bank on it names its own disk with a blank label. The relink has to follow the
    # copy's naming or that disk is unreachable and its bank is left on floppy.
    print("two disks sharing a label, copied with --again")
    atmp = tempfile.mkdtemp()
    af = os.path.join(atmp, "f")
    os.makedirs(af)
    for fn, inst in [("Aaa_first.img", "FIRST INST"), ("zzz_second.img", "SECOND INST")]:
        fp = os.path.join(af, fn)
        ec.format_volume(fp, 1600, "SAME01")
        add(fp, inst, 3, 3)
        put_bank(fp, "ITS BANK", [(0, "", 0, [1])], 0x01)
    ahd = os.path.join(atmp, "A.hd")
    ec.format_volume(ahd, 102400, "AGAINHD")
    subprocess.run([sys.executable, os.path.join(HERE, "ensoniq_copy-CLAUDE.py"), af, ahd,
                    "--group-rule", "USER=*", "--again", "--write"],
                   capture_output=True, text=True)
    r = subprocess.run([sys.executable, os.path.join(HERE, "ensoniq_relink-CLAUDE.py"), ahd,
                        "--floppies", af, "--id", "0", "--write"],
                       capture_output=True, text=True)
    ok("the renamed disk's own bank is not left on floppy",
       "not in the folder" not in r.stdout, r.stdout[-400:])
    ok("both banks were pointed at the drive",
       "changed 2 reference" in r.stdout, r.stdout[-400:])
    rb = subprocess.run([sys.executable, os.path.join(HERE, "ensoniq_bank-CLAUDE.py"), ahd],
                        capture_output=True, text=True)
    ok("each bank points at its own disk's instrument, not both at the first",
       "FIRST INST" in rb.stdout and "SECOND INST" in rb.stdout, rb.stdout[-400:])

    # A label is kept as the machine was given it; a directory name goes through
    # ens_name, which upper-cases. A lower-case label must still match its directory.
    print("a disk whose label is lower case")
    ltmp = tempfile.mkdtemp()
    lf = os.path.join(ltmp, "f")
    os.makedirs(lf)
    lp = os.path.join(lf, "swing_001.img")
    ec.format_volume(lp, 1600, "swing1")
    add(lp, "SWING INST", 3, 3)
    put_bank(lp, "SWING BANK", [(0, "swing1", 0, [1])], 0x01)
    lhd = os.path.join(ltmp, "L.hd")
    ec.format_volume(lhd, 102400, "LOWERHD")
    subprocess.run([sys.executable, os.path.join(HERE, "ensoniq_copy-CLAUDE.py"), lf, lhd,
                    "--group-rule", "USER=*", "--write"], capture_output=True, text=True)
    r = subprocess.run([sys.executable, os.path.join(HERE, "ensoniq_relink-CLAUDE.py"), lhd,
                        "--floppies", lf, "--id", "0", "--write"],
                       capture_output=True, text=True)
    ok("a lower-case label finds its own directory on the drive",
       "not a directory" not in r.stdout and "changed 1 reference" in r.stdout,
       r.stdout[-300:])

    # Two disks can carry one label. A bank saved against the second asks for a file the
    # first has never had; the reference must follow to the disk that actually has it,
    # and only when the file there is of the right sort.
    print("a reference that means the other disk of the same name")
    dtmp = tempfile.mkdtemp()
    df = os.path.join(dtmp, "f")
    os.makedirs(df)
    dsmall = os.path.join(df, "Disk_000.img")
    ec.format_volume(dsmall, 1600, "DISK000")
    for i in range(3):
        add(dsmall, "SMALL %d" % i, 3, 2)
    dbig = os.path.join(df, "pathfinder_001.img")
    ec.format_volume(dbig, 1600, "DISK000")
    for i in range(7):
        add(dbig, "BIG %d" % i, 3, 2)
    dhost = os.path.join(df, "host_001.img")
    ec.format_volume(dhost, 1600, "HOST001")
    put_bank(dhost, "HOST BANK", [(0, "DISK000", 0, [6])], 0x01)
    dhd = os.path.join(dtmp, "D.hd")
    ec.format_volume(dhd, 204800, "DUPHD")
    subprocess.run([sys.executable, os.path.join(HERE, "ensoniq_copy-CLAUDE.py"), df, dhd,
                    "--group-rule", "USER=*", "--again", "--write"],
                   capture_output=True, text=True)
    r = subprocess.run([sys.executable, os.path.join(HERE, "ensoniq_relink-CLAUDE.py"), dhd,
                        "--floppies", df, "--id", "0", "--write"],
                       capture_output=True, text=True)
    ok("the reference followed to the other disk of that name",
       "other disk of that name" in r.stdout and "changed 1 reference" in r.stdout,
       r.stdout[-400:])
    rb = subprocess.run([sys.executable, os.path.join(HERE, "ensoniq_bank-CLAUDE.py"), dhd],
                        capture_output=True, text=True)
    ok("and landed on the file that disk actually holds",
       "BIG 5" in rb.stdout, rb.stdout[-300:])

    print("\n%s" % ("all passed" if not fails else "FAILED: " + ", ".join(fails)))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
