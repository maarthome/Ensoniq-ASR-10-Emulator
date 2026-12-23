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
    try:
        while len(data) < want * BLK:
            try:
                chunk = os.read(fd, BLK)
            except OSError as e:
                trouble = "the drive refused a read at sector %d: %s" % (len(data) // BLK, e)
                break
            if not chunk:
                trouble = "the drive stopped giving sectors at %d" % (len(data) // BLK)
                break
            data += chunk
    finally:
        os.close(fd)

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
