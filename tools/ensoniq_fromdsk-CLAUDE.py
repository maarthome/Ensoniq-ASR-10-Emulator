#!/usr/bin/env python3
"""Turns a SAMdisk .dsk into the plain image the ASR-10 tools read.

    python3 ensoniq_fromdsk-CLAUDE.py CEES.dsk CEES.img

SAMdisk writes a CPC DSK file by default: the sector data wrapped in per-track headers
that record what it found on each track, including which sectors gave trouble. That is
the right thing to read into, because it keeps the detail - but the ASR-10 tools want a
plain image, 512 bytes a sector one after another and nothing else.

This unwraps it: sectors ordered by cylinder, then head, then sector number, with a run
of zeros standing in for anything unreadable so nothing after it shifts. It reports the
geometry it found and any sector the controller flagged, so a disk that read badly cannot
be mistaken for one that read well.
"""
import argparse
import sys

EXT = b"EXTENDED CPC DSK File"
STD = b"MV - CPC"


def tracks_of(d):
    """Yields (cylinder, head, [(sector id, bytes, flagged)]) for every track block."""
    extended = d[:len(EXT)] == EXT
    if not extended and d[:len(STD)] != STD:
        sys.exit("this is not a SAMdisk/CPC .dsk file - its first bytes are %r.\n"
                 "If it already starts with Ensoniq data it may be a plain image "
                 "already: try ensoniq_probe-CLAUDE.py on it." % d[:16])
    ncyl, nside = d[0x30], d[0x31]
    if extended:
        sizes = [d[0x34 + i] * 256 for i in range(ncyl * nside)]
    else:
        sizes = [int.from_bytes(d[0x32:0x34], "little")] * (ncyl * nside)

    off = 0x100
    for i in range(ncyl * nside):
        if sizes[i] == 0:                      # an unformatted track
            yield (i // nside, i % nside, [])
            continue
        h = d[off:off + sizes[i]]
        nsec = h[0x15]
        sectors, pos = [], 0x100
        for s in range(nsec):
            e = h[0x18 + s * 8:0x18 + s * 8 + 8]
            sid, st1, st2 = e[2], e[4], e[5]
            length = int.from_bytes(e[6:8], "little") if sizes[i] else 0
            if not length:                     # a standard DSK stores no actual length
                length = 128 << e[3]
            sectors.append((sid, h[pos:pos + length], bool(st1 or st2)))
            pos += length
        yield (h[0x10], h[0x11], sectors)
        off += sizes[i]


def main():
    ap = argparse.ArgumentParser(description="SAMdisk .dsk to a plain Ensoniq image.")
    ap.add_argument("dsk")
    ap.add_argument("image")
    ap.add_argument("--size", type=int, default=512, metavar="N",
                    help="bytes a sector (default 512)")
    a = ap.parse_args()

    with open(a.dsk, "rb") as f:
        d = f.read()

    # Read every track first. A track with no sectors at all still has to take up its
    # share of the image, or every sector after it moves and the whole thing is useless -
    # so the usual sectors-a-track is worked out from the tracks that did read, and a
    # missing one is filled with that many blank sectors.
    found = list(tracks_of(d))
    counts = [len(s) for _, _, s in found if s]
    usual = max(set(counts), key=counts.count) if counts else 0

    out = bytearray()
    flagged, empty, cyls, heads = [], [], set(), set()
    for cyl, head, sectors in found:
        cyls.add(cyl)
        heads.add(head)
        if not sectors:
            empty.append((cyl, head))
            out += bytes(usual * a.size)
            continue
        for sid, data, bad in sorted(sectors, key=lambda s: s[0]):
            if bad or len(data) < a.size:
                flagged.append((cyl, head, sid))
                out += bytes(a.size)           # hold the place so nothing after it shifts
            else:
                out += data[:a.size]
        if len(sectors) < usual:               # a short track shifts the rest too
            out += bytes((usual - len(sectors)) * a.size)
            flagged.append((cyl, head, -1))

    with open(a.image, "wb") as f:
        f.write(out)

    print("%s -> %s" % (a.dsk, a.image))
    print("  %d cylinders, %d head(s), %d sectors a track, %d bytes a sector"
          % (len(cyls), len(heads), usual, a.size))
    print("  %d bytes, %d sectors" % (len(out), len(out) // a.size))
    if len(out) == 1638400:
        print("  a whole ASR-10 high density disk. Good.")
    elif len(out) == 819200:
        print("  a whole EPS double density disk. Good.")
    else:
        print("  NOT the size of a whole disk - check the geometry above.")
    if empty:
        print("  %d track(s) had no sectors at all, filled with blanks to keep the rest in\n"
              "  place: %s" % (len(empty), ", ".join("c%dh%d" % e for e in empty[:20])
                               + (" ..." if len(empty) > 20 else "")))
    if flagged:
        print("  %d sector(s) the controller flagged, zero-filled: %s"
              % (len(flagged), ", ".join("c%dh%ds%d" % f for f in flagged[:20])
                 + (" ..." if len(flagged) > 20 else "")))
        print("  Read the disk again and merge the tries with ensoniq_merge-CLAUDE.py.")
    else:
        print("  every sector read cleanly.")

    ens = len(out) > 2 * 512 and out[512 + 0x26:512 + 0x28] == b"ID"
    print("  Ensoniq volume: %s" % ("yes" if ens else "no - the ID mark is not at block 1"))
    if ens:
        label = "".join(chr(c) if 32 <= c < 127 else " " for c in out[512 + 0x1F:512 + 0x26])
        print("  label: %s" % label.strip())
    return 0


if __name__ == "__main__":
    sys.exit(main())
