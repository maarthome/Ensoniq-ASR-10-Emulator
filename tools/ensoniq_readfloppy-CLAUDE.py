#!/usr/bin/env python3
"""Reads a floppy drive, sector by sector, into an image file.

    python ensoniq_readfloppy-CLAUDE.py A: ASR-DISK.img          (Windows, as Administrator)
    python3 ensoniq_readfloppy-CLAUDE.py /dev/fd0 ASR-DISK.img   (Linux)

Raw device reads on Windows have to be whole sectors and sector-aligned, which a buffered
file object does not promise, so this goes through os.open and os.read in 512-byte blocks.
It reports how far it got and says whether what came back is an Ensoniq volume.

An ASR-10 HD disk is 1600 KB, an EPS double-density one 800 KB; both are read here by
asking for sectors until the drive stops giving them.

Worth knowing before you try: an ordinary USB floppy drive almost certainly cannot do
this. Its own controller decodes the track with fixed parameters and presents a standard
block device, and an Ensoniq disk has 20 sectors a track where a PC 1.44 MB disk has 18,
so the drive reports no readable medium and every read fails. A floppy drive on a real
controller inside an old PC can be told to read such a track, and a Greaseweazle reads the
magnetic flux and works the format out in software. This tool cannot conjure sectors the
drive will not hand over - but it is quick to find out, and it writes nothing to the disk.
"""
import argparse
import os
import sys
import time

BLK = 512
SIZES = {800: "EPS double density", 1600: "ASR-10 high density"}


def device_path(name):
    """A: becomes \\\\.\\A: on Windows; a path is left as it is."""
    if os.name == "nt" and len(name) == 2 and name[1] == ":":
        return "\\\\.\\" + name
    return name


def main():
    ap = argparse.ArgumentParser(description="Read a floppy drive into an image file.")
    ap.add_argument("drive", help="A: on Windows, /dev/fd0 on Linux")
    ap.add_argument("image", help="the image file to write")
    ap.add_argument("--kb", type=int, default=1600,
                    help="how much to read, in KB (1600 an ASR-10 disk, 800 an EPS one)")
    ap.add_argument("--chunk", type=int, default=64, metavar="KB",
                    help="how much to ask for at once (default 64 KB). A whole-sector "
                         "multiple; it drops to one sector at a time where a read fails, to "
                         "find out which sectors are bad rather than losing the whole chunk")
    ap.add_argument("--give-up-after", type=int, default=8, metavar="N",
                    help="stop after N sectors in a row the drive will not give (0 to keep "
                         "trying; a drive that cannot read the format fails on every one)")
    a = ap.parse_args()

    path = device_path(a.drive)
    want = a.kb * 1024 // BLK
    print("drive  : %s" % path)
    print("reading: up to %d sectors of %d bytes (%d KB)\n" % (want, BLK, a.kb))

    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0)
    try:
        fd = os.open(path, flags)
    except OSError as e:
        sys.exit("cannot open %s: %s\n"
                 "On Windows this needs an Administrator prompt." % (path, e))

    data = bytearray()
    trouble = ""
    bad = 0
    big = max(1, a.chunk) * 1024
    big -= big % BLK or 0
    if big < BLK:
        big = BLK
    t0 = last_tick = time.monotonic()
    print("Reading. A drive that cannot read the format fails on the first sector; one that\n"
          "can takes a minute or two for a whole disk. Ctrl+C stops it.\n")
    try:
        while len(data) < want * BLK:
            n = len(data) // BLK
            now = time.monotonic()
            if now - last_tick >= 0.5 or n == 0:          # a line that rewrites itself
                last_tick = now
                done = n / float(want)
                filled = int(done * 40)
                rate = (len(data) / 1024.0) / max(now - t0, 0.001)
                sys.stdout.write("\r  [%s%s] %4d/%d sectors  %4d KB  %5.1f KB/s%s"
                                 % ("#" * filled, "." * (40 - filled), n, want,
                                    len(data) // 1024, rate,
                                    "  %d refused" % bad if bad else ""))
                sys.stdout.flush()
            # Ask for a lot at once: 3200 separate requests is slow on a drive that works
            # and slower still on one that does not, since each waits for its own retry.
            # Where a big read fails, the same ground is covered a sector at a time, so one
            # bad sector costs one sector rather than the whole chunk.
            left = want * BLK - len(data)
            size = min(big, left) if bad == 0 else BLK
            try:
                chunk = os.read(fd, size)
            except OSError as e:
                if size > BLK:
                    bad = 1                       # drop to single sectors over this patch
                    continue
                bad += 1
                if a.give_up_after and bad >= a.give_up_after:
                    trouble = ("the drive refused %d reads in a row, the first at sector %d: %s"
                               % (bad, n, e))
                    break
                data += bytes(BLK)                # keep the image aligned past a bad sector
                continue
            if not chunk:
                trouble = "the drive stopped giving sectors at %d" % n
                break
            if size == BLK and bad:
                bad = 0                           # a sector came back: try big reads again
            data += chunk
    except KeyboardInterrupt:
        trouble = "stopped at sector %d" % (len(data) // BLK)
    finally:
        os.close(fd)
        sys.stdout.write("\r" + " " * 100 + "\r")
        sys.stdout.flush()
    print("took %.1f seconds" % (time.monotonic() - t0))

    # Some drives hand back the disk starting at its second sector, so everything arrives
    # one block early: the device block, which belongs at 1, turns up at 0 and the OS block,
    # which belongs at 2, at 1. That is a real read of a real disk, so a blank block is put
    # in front rather than the image being thrown away.
    shifted = (len(data) > 2 * BLK and data[0x26:0x28] == b"ID"
               and data[BLK + 0x1C:BLK + 0x1E] == b"OS")
    if shifted:
        data = bytearray(BLK) + data
        print("the drive started at the disk's second sector, so a blank block was put in\n"
              "front to put everything back where it belongs")

    if not data:
        print("nothing could be read.")
        if trouble:
            print("  %s" % trouble)
        print("\nThat is what an ordinary USB floppy drive does with an Ensoniq disk: its\n"
              "controller cannot decode a track with 20 sectors, so it reports no medium.\n"
              "A drive on a real floppy controller, or a Greaseweazle, can read these disks.")
        return 1

    with open(a.image, "wb") as f:
        f.write(data)
    kb = len(data) // 1024
    print("read %d sectors, %d KB, into %s" % (len(data) // BLK, kb, a.image))
    if trouble:
        print("  stopped early: %s" % trouble)
    if kb in SIZES:
        print("  that is the size of an %s disk" % SIZES[kb])

    ens = len(data) > 2 * BLK and data[BLK + 0x26:BLK + 0x28] == b"ID"
    print("  Ensoniq volume: %s" % ("yes" if ens else "no - the ID mark is not at block 1"))
    if ens:
        label = "".join(chr(c) if 32 <= c < 127 else " " for c in data[BLK + 0x1F:BLK + 0x26])
        print("  label: %s" % label.strip())
        print("\nIt can go straight into a drive image:\n"
              "  python ensoniq_copy-CLAUDE.py <folder holding it> <DRIVE.hd> --write")
    else:
        print("\nThe bytes came back but they are not an Ensoniq volume, so the drive read\n"
              "something it invented from a format it does not understand.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
