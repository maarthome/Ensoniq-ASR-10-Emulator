#!/usr/bin/env python3
"""Checks the bank reader against real bytes: the file information blocks of JAZZ BANK and
PIANO BANK 1 as they are on an ASR-10 drive, copied from a dump of that drive.

    python3 tools/test_ensoniq_bank-CLAUDE.py
"""
import importlib.util
import os
import sys

TESTS = os.path.dirname(os.path.abspath(__file__))
# The tools themselves live in user_tools, next door to this folder.
HERE = os.path.join(os.path.dirname(TESTS), "user_tools")
spec = importlib.util.spec_from_file_location("eb", os.path.join(HERE, "ensoniq_bank-CLAUDE.py"))
eb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(eb)

fails = []


def ok(what, cond, extra=""):
    print("  %s  %s%s" % ("PASS" if cond else "FAIL", what, "" if cond else "   <- " + str(extra)))
    if not cond:
        fails.append(what)


def H(s):
    return bytes(int(x, 16) for x in s.split())


# JAZZ BANK, the one at the drive's root: four tracks in use, the other four never filled in
JAZZ_MASK = 0x0F
JAZZ = [
    H("02 ff 02 4c 02 54 04 42 01 50 00 48 00 41 00 54 00 00 00 00 00 00 00 00 00 00 00 00"),
    H("00 ff 00 20 03 41 0c 44 01 2d f4 30 00 30 f4 35 11 50 0f 53 01 20 f4 30 00 30 f4 34"),
    H("00 ff 00 20 04 41 00 44 00 2d 00 30 00 30 00 35 00 00 00 00 00 00 00 00 00 00 00 00"),
    H("00 ff 00 20 05 41 00 44 00 2d 00 30 00 30 00 35 00 00 00 00 00 00 00 00 00 00 00 00"),
    H("7f ff ff ff 11 50 0f 53 01 20 f4 30 00 30 f4 34 00 00 00 00 00 00 00 00 00 00 00 00"),
    H("7f ff ff ff 11 50 0c 53 01 20 f4 30 00 30 f4 34 11 50 0f 53 01 20 f4 30 00 30 f4 34"),
    H("7f ff ff ff 11 50 0f 53 01 20 f4 30 00 30 f4 34 00 00 00 00 00 00 00 00 00 00 00 00"),
    H("7f ff ff ff 11 50 09 53 01 20 f4 30 00 30 f4 34 00 00 00 00 00 00 00 00 00 00 00 00"),
]

# the other JAZZ BANK, which references the drive it is itself on, by that drive's own label
SELF = H("01 ff 07 44 02 49 01 53 01 4b f4 30 00 30 f4 30 00 00 00 00 00 00 00 00 00 00 00 00")

# AUDIO BANK 1 off a CD-ROM: a clean reference to the CD's own label
CD = H("01 ff 05 43 0b 44 04 52 01 2d ff 30 ff 30 ff 33 00 00 02 00 00 00 02 00 00 00 06 00")


def bank(mask, fibs):
    """A bank file built around given blocks, so the reader sees them as it would on a disk."""
    d = bytearray(0x22 + 28 * 8)
    d[4:8] = (0x0000C034).to_bytes(4, "little")
    d[0x20] = mask
    for i, f in enumerate(fibs):
        d[0x22 + i * 28: 0x22 + (i + 1) * 28] = f
    return bytes(d)


def a_disk(tmp, label, files):
    """A volume laid out like a real floppy: the files in listing order."""
    import importlib.util as iu
    cs = iu.spec_from_file_location("ec2", os.path.join(HERE, "ensoniq_copy-CLAUDE.py"))
    ec = iu.module_from_spec(cs)
    cs.loader.exec_module(ec)
    src = open(os.path.join(TESTS, "test_ensoniq_copy-CLAUDE.py")).read().split("if __name__")[0]
    ns = {"__file__": os.path.join(TESTS, "test_ensoniq_copy-CLAUDE.py")}
    exec(compile(src, "t", "exec"), ns)
    path = os.path.join(tmp, label + ".img")
    ns["format_volume"](path, 1600, label)
    for name, kind, blocks in files:
        ns["add_file"](path, name, kind, blocks, 0x11)
    return ec.Volume(path)


def main():
    print("the machine that wrote it")
    kind, flen = eb.machine(bank(JAZZ_MASK, JAZZ))
    ok("an ASR-10 bank is recognised by its machine ID", kind == eb.ASR, kind)
    ok("and its blocks are 28 bytes", flen == 28, flen)

    print("\nJAZZ BANK, the tracks it uses")
    d = bank(JAZZ_MASK, JAZZ)
    t1 = eb.fib(d, 0, 28)
    ok("track 1 reads the label LTBPHAT", t1["label"] == "LTBPHAT", t1["label"])
    ok("track 1 is on a SCSI device, not the floppy", t1["device"] == 2, t1["device"])
    ok("track 1 names SCSI 1", eb.device_text(t1["device"]) == "SCSI 1",
       eb.device_text(t1["device"]))
    ok("track 1 has the path 2.4.1", t1["path"] == [2, 4, 1], t1["path"])

    t2 = eb.fib(d, 1, 28)
    ok("track 2 reads the label AD-005", t2["label"] == "AD-005", t2["label"])
    ok("track 2 is on the floppy drive - why the machine asks for a disk",
       eb.device_text(t2["device"]) == "floppy", eb.device_text(t2["device"]))
    ok("track 2's path stops at the 0xf4 padding, giving 3.12.1",
       t2["path"] == [3, 12, 1], t2["path"])
    ok("a file number above 39 cannot be a directory slot, so it ends the path",
       eb.fib(bank(0x0F, [H("00 ff 00 20 03 41 28 44 00 2d 00 30 00 30 00 35"
                            " 00 00 00 00 00 00 00 00 00 00 00 00")]), 0, 28)["path"] == [3],
       "40 was taken as a slot")

    t4 = eb.fib(d, 3, 28)
    ok("track 4 is the same disk by a shorter path", t4["label"] == "AD-005" and t4["path"] == [5],
       "%s %s" % (t4["label"], t4["path"]))

    print("\na track that is a copy of another")
    # PIANO BANK 1 track 2, off the same drive: the copy bit is set and its label and path
    # bytes are stale, so it is not a disk the bank needs
    cp = eb.fib(bank(0xFF, [H("80 ff ff ff 11 50 0a 53 01 20 f4 30 00 30 f4 34"
                              " 00 30 f4 34 01 ff 02 45 11 50 0c 53")]), 0, 28)
    ok("the 0x80 flag marks it a copy", cp["copy"])
    ok("and it is not treated as a reference to a disk", cp["unset"] and cp["label"] == "",
       cp["label"])

    print("\nthe four tracks it does not use")
    for t in (4, 5, 6, 7):
        f = eb.fib(d, t, 28)
        ok("track %d is marked unset rather than read as a disk" % (t + 1), f["unset"],
           "label %r device %d" % (f["label"], f["device"]))
        ok("track %d yields no label" % (t + 1), f["label"] == "", f["label"])
        ok("track %d yields no path" % (t + 1), f["path"] == [], f["path"])
    ok("0xff is not reported as SCSI device 254", eb.device_text(0xFF) == "not set",
       eb.device_text(0xFF))

    print("\nan EPS-16 Plus bank")
    e16 = bytearray(0x22 + 16 * 9)
    e16[4:8] = (0x000020A8).to_bytes(4, "little")
    e16[0x20] = 0x01
    e16[0x22:0x22 + 16] = H("00 ff 00 44 02 49 01 53 01 4b 00 30 00 30 00 30")
    kind16, flen16 = eb.machine(bytes(e16))
    ok("it is recognised by its own machine ID", kind16 == eb.EPS16, kind16)
    ok("its blocks are 16 bytes, not 28", flen16 == 16, flen16)
    f16 = eb.fib(bytes(e16), 0, 16)
    ok("its label reads the same way", f16["label"] == "DISK000", f16["label"])
    ok("its path reads the same way", f16["path"] == [2, 1, 1], f16["path"])

    print("\na bank that references its own drive")
    s = eb.fib(bank(0x0F, [SELF]), 0, 28)
    ok("it reads the drive's own label, DISK000", s["label"] == "DISK000", s["label"])
    ok("device 7 is SCSI 6, so device is the SCSI ID plus one",
       s["device"] == 7 and eb.device_text(7) == "SCSI 6", eb.device_text(s["device"]))
    ok("its path is 2.1.1", s["path"] == [2, 1, 1], s["path"])

    print("\na CD-ROM's own bank")
    c = eb.fib(bank(0xFF, [CD]), 0, 28)
    ok("it reads the CD's label, CDR-003", c["label"] == "CDR-003", c["label"])
    ok("on SCSI 4", eb.device_text(c["device"]) == "SCSI 4", eb.device_text(c["device"]))
    ok("with the path 11.4.1", c["path"] == [11, 4, 1], c["path"])

    print("\nfollowing a path, as the machine counts")
    import tempfile
    tmp = tempfile.mkdtemp(prefix="ensbank-")
    # AD-001 as it really is: six files, in this order
    # only the order matters here, so the blocks are small; the real disks are 1.6 MB
    ad1 = a_disk(tmp, "AD-001", [("PIANO BANK 1", 4, 2), ("PIANO BANK 2", 4, 2),
                                 ("GRND PIANO 1", 3, 2), ("GRAND SONG", 29, 2),
                                 ("REVELATION", 3, 2), ("PIANO SONG", 29, 2)])
    got, why = eb.resolve(ad1, [3, 22])
    ok("PIANO BANK 1's path 3.22 lands on GRND PIANO 1",
       got is not None and got[1] == "GRND PIANO 1", why or got)
    ok("and it used only the first number, the 22 being stale",
       got is not None and got[2] == 1, got)
    ok("the numbers count from 1, so 3 is the third file not the fourth",
       eb.resolve(ad1, [4])[0][1] == "GRAND SONG", eb.resolve(ad1, [4])[0])
    ok("a number past the end of the listing is reported, not guessed at",
       eb.resolve(ad1, [9])[0] is None and "of 6" in eb.resolve(ad1, [9])[1],
       eb.resolve(ad1, [9])[1])

    # AD-005, to check a bank's four tracks and its song all land on the right kinds of file
    ad5 = a_disk(tmp, "AD-005", [("JAZZ BANK", 4, 2), ("TENOR SAX", 3, 2),
                                 ("MUTED TRMPET", 3, 2), ("ASR ORGAN", 3, 2),
                                 ("JAZZ BASS", 3, 2), ("JAZZSONG", 29, 2)])
    for n, want in ((2, "TENOR SAX"), (3, "MUTED TRMPET"), (4, "ASR ORGAN"), (5, "JAZZ BASS")):
        g, _ = eb.resolve(ad5, [n])
        ok("JAZZ BANK's track at path %d is %s" % (n, want), g and g[1] == want, g)
    g, _ = eb.resolve(ad5, [6, 12, 1])
    ok("and its song at path 6.12.1 is JAZZSONG, the rest being stale",
       g and g[1] == "JAZZSONG" and g[2] == 1, g)
    ad1.close(); ad5.close()

    print("\na disk carrying the OS, which is not counted")
    # OS-V350 as it really is, in order. ATRK TUT BNK's own references are 12, 13, 14 and a
    # song at 15: counting the OS they land on the bank itself and on an instrument for the
    # song, which cannot be right; skipping it they land on the three blues instruments and
    # on ATRK TUT SNG.
    osv = a_disk(tmp, "OS-V350", [
        ("ASR-10 OS", 32, 2), ("TUTORIAL BNK", 30, 2), ("JM DIGI SYN", 3, 2),
        ("JM DRUMS", 3, 2), ("DEMO PERCS", 3, 2), ("MOOG POP 1", 3, 2),
        ("HIGH STRINGS", 3, 2), ("JM CLAV", 3, 2), ("OB-8*", 3, 2),
        ("TUTORIAL SEQ", 28, 2), ("TUTORIAL SNG", 29, 2), ("ATRK TUT BNK", 30, 2),
        ("BLUES DRUMS", 3, 2), ("BLUES BASS", 3, 2), ("BLUES ORGAN", 3, 2),
        ("ATRK TUT SNG", 29, 2)])
    ok("the OS file gets no number, so 12 is BLUES DRUMS not the bank itself",
       eb.resolve(osv, [12])[0][1] == "BLUES DRUMS", eb.resolve(osv, [12])[0])
    ok("13 is BLUES BASS", eb.resolve(osv, [13])[0][1] == "BLUES BASS", eb.resolve(osv, [13])[0])
    ok("14 is BLUES ORGAN", eb.resolve(osv, [14])[0][1] == "BLUES ORGAN", eb.resolve(osv, [14])[0])
    got = eb.resolve(osv, [15])[0]
    ok("and the song at 15 is ATRK TUT SNG, a song and not an instrument",
       got[1] == "ATRK TUT SNG" and got[0] == 29, got)
    ok("TUTORIAL BNK's track 1 at 3 is JM DRUMS",
       eb.resolve(osv, [3])[0][1] == "JM DRUMS", eb.resolve(osv, [3])[0])
    osv.close()

    print("\n%s" % ("all passed" if not fails else "FAILED: " + ", ".join(fails)))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
