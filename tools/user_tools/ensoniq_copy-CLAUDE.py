#!/usr/bin/env python3
"""Copies whole Ensoniq floppies into a hard disk image, one directory per floppy.

    python3 tools/ensoniq_copy-CLAUDE.py ~/floppies ~/scsi/NEWDRIVE.hd            # shows the plan
    python3 tools/ensoniq_copy-CLAUDE.py ~/floppies ~/scsi/NEWDRIVE.hd --write    # does it

Each floppy becomes a sub-directory of the drive's root, named after the floppy, holding
that floppy's files. Nothing is written without --write: the default prints what it would
do, so a run can be checked before it touches anything.

The layout is the published one (Gary Giebler's "Ensoniq Floppy Diskette Formats", which
the EPS/ASR tooling in the wild also follows): 512-byte blocks, big-endian fields,
directories of 39 entries of 26 bytes at blocks 3-4, and a block allocation table of
3-byte entries starting at block 5, ceil(total_blocks / 170) blocks long.

    entry  0      type-dependent (reserved here)
           1      file type: 2 a directory, 8 the pointer back to the parent, 0 free
           2-13   name, 12 characters
           14-15  length in blocks
           16-17  how many of those blocks are contiguous
           18-21  first block
           22     file number
           23-25  reserved here

    table  0      free        1  end of the file        2  bad        else the next block

Reads raw floppy images (.img, .ede, .eda). An .hfe holds flux rather than sectors and is
not decoded here; convert one first.
"""
import argparse
import fnmatch
import os
import sys

# Piping into head or less closes the pipe early; without this Python reports that as an
# error after the output the user asked for. SIGPIPE is absent on Windows, so this is
# guarded rather than assumed.
try:
    import signal
    signal.signal(signal.SIGPIPE, signal.SIG_DFL)
except (ImportError, AttributeError, ValueError):
    pass


BLK = 512
FAT_START = 5
FAT_PER_BLOCK = 170          # 170 three-byte entries, then two bytes of signature
DIR_ENTRIES = 39
ENT = 26
ROOT_BLOCK = 3

T_FREE, T_DIR, T_PARENT = 0, 2, 8
F_FREE, F_END, F_BAD = 0, 1, 2

RAW_EXT = (".img", ".ede", ".eda")


# The published type list (Giebler), with the extended codes the EPS-16 Plus and ASR-10 add
# for their own bank and sequence formats.
def type_name(t):
    # 1-9 and 22-27 are the published list; 28 and 30 are named in the EPSm notes. 29, 32 and
    # 33 are not in either, and are read off a real ASR-10 library, where type 29 files are the
    # songs beside each bank, 32 is the OS and 33 the effects beside the tutorial banks.
    return {1: "OS", 2: "dir", 3: "instrument", 4: "bank", 5: "sequence", 6: "song",
            7: "sysex", 8: "parent", 9: "macro",
            23: "bank 16+", 24: "effect 16+", 25: "sequence 16+", 26: "song 16+", 27: "OS 16+",
            28: "sequence ASR", 29: "song ASR", 30: "bank ASR", 32: "OS ASR",
            33: "effect ASR"}.get(t, "type %d" % t)


def is_bank(t):
    return t in (4, 23, 30)


def shown(raw):
    """A name off a disk, safe to print on any console: printable ASCII only."""
    return "".join(c if 32 <= ord(c) < 127 else " "
                   for c in raw.decode("latin-1")).strip()


def be(b):
    return int.from_bytes(b, "big")


def put(v, n):
    return int(v).to_bytes(n, "big")


def ens_name(s):
    """A 12-character Ensoniq name: the printable characters of s, space padded."""
    out = "".join(c if 32 <= ord(c) < 127 else " " for c in s.upper())
    return out[:12].ljust(12)


class Volume:
    """An Ensoniq volume in a file. Blocks are read and written in place."""

    def __init__(self, path, write=False):
        self.path = path
        self.write = write
        self.f = open(path, "r+b" if write else "rb")
        self.f.seek(0, 2)
        self.size = self.f.tell()
        self.total = self.size // BLK
        self.fat_blocks = (self.total + FAT_PER_BLOCK - 1) // FAT_PER_BLOCK
        self.first_data = FAT_START + self.fat_blocks
        self._fat = {}                      # block -> value, for the blocks touched
        self._hint = self.first_data

    def close(self):
        self.f.close()

    # --- blocks -------------------------------------------------------------
    def rb(self, n):
        if n >= self.total:
            raise IOError("block %d is past the end of %s" % (n, self.path))
        self.f.seek(n * BLK)
        d = self.f.read(BLK)
        return d.ljust(BLK, b"\0")

    def wb(self, n, data):
        if not self.write:
            raise IOError("not open for writing")
        if len(data) != BLK:
            raise ValueError("a block is %d bytes" % BLK)
        self.f.seek(n * BLK)
        self.f.write(data)

    def is_ensoniq(self):
        return self.total >= 5 and self.rb(1)[0x26:0x28] == b"ID"

    def label(self):
        s = "".join(chr(c) if 32 <= c < 127 else " " for c in self.rb(1)[0x1F:0x26])
        return s.strip()

    # --- the allocation table -----------------------------------------------
    def fat(self, n):
        if n in self._fat:
            return self._fat[n]
        blk, off = divmod(n, FAT_PER_BLOCK)
        return be(self.rb(FAT_START + blk)[off * 3: off * 3 + 3])

    def set_fat(self, n, v):
        self._fat[n] = v

    def set_free_count(self):
        """Writes the free block count into block 2, where the format puts it."""
        b2 = bytearray(self.rb(2))
        b2[0:4] = put(self.free_blocks(), 4)
        self.wb(2, bytes(b2))
        b1 = bytearray(self.rb(1))               # the ASR-10 keeps a copy of it in block 1
        if b1[0x26:0x28] == b"ID" and b1[0x28 + 0x1C:0x28 + 0x1E] == b"OS":
            b1[0x28:0x28 + 4] = put(self.free_blocks(), 4)
            self.wb(1, bytes(b1))

    def free_count(self):
        return be(self.rb(2)[0:4])

    def flush_fat(self):
        """Writes the touched table blocks back, keeping each block's trailing signature."""
        for blk in sorted({n // FAT_PER_BLOCK for n in self._fat}):
            cur = bytearray(self.rb(FAT_START + blk))
            for n, v in self._fat.items():
                if n // FAT_PER_BLOCK == blk:
                    off = (n % FAT_PER_BLOCK) * 3
                    cur[off:off + 3] = put(v, 3)
            self.wb(FAT_START + blk, bytes(cur))
        self._fat.clear()

    def discard_fat(self):
        """Forgets the table changes not yet written, undoing a copy that failed partway.
        The blocks it had taken stay free, so the next floppy reuses them."""
        self._fat.clear()
        self._hint = self.first_data

    def free_blocks(self):
        return sum(1 for n in range(self.first_data, self.total) if self.fat(n) == F_FREE)

    def alloc(self, count):
        """count free blocks, contiguous if the volume can manage it."""
        run, start = 0, None
        n = self._hint
        while n < self.total:
            if self.fat(n) == F_FREE:
                if run == 0:
                    start = n
                run += 1
                if run == count:
                    self._hint = n + 1
                    return list(range(start, start + count))
            else:
                run = 0
            n += 1
        got = [n for n in range(self.first_data, self.total) if self.fat(n) == F_FREE][:count]
        if len(got) < count:
            raise IOError("%s has %d free blocks, %d wanted" % (self.path, len(got), count))
        return got

    def chain(self, first, blocks):
        """Lays a file's blocks down in the table: each points at the next, the last ends it."""
        for i, b in enumerate(blocks):
            self.set_fat(b, blocks[i + 1] if i + 1 < len(blocks) else F_END)
        return first

    def follow(self, first, length):
        """The blocks of a file, by its chain, stopping at the length the entry claims."""
        out, n = [], first
        while len(out) < length:
            if n < 2 or n >= self.total or n in (F_END, F_BAD):
                break
            out.append(n)
            nxt = self.fat(n)
            if nxt in (F_END, F_BAD, F_FREE):
                break
            n = nxt
        if len(out) < length:                      # an unchained run, as a format can leave
            out = list(range(first, min(first + length, self.total)))
        return out

    # --- directories --------------------------------------------------------
    def dir_entries(self, first):
        """The 39 entries of the directory whose first block is `first`."""
        raw = self.rb(first) + self.rb(first + 1)
        return [raw[i * ENT:(i + 1) * ENT] for i in range(DIR_ENTRIES)]

    def put_entry(self, first, index, entry):
        raw = bytearray(self.rb(first) + self.rb(first + 1))
        raw[index * ENT:(index + 1) * ENT] = entry
        self.wb(first, bytes(raw[:BLK]))
        self.wb(first + 1, bytes(raw[BLK:]))

    def free_slot(self, first):
        for i, e in enumerate(self.dir_entries(first)):
            if e[1] == T_FREE:
                return i
        return None

    def names_in(self, first):
        return {shown(bytes(e[2:14]))
                for e in self.dir_entries(first) if e[1] not in (T_FREE,)}


def format_volume(path, blocks, label, asr=True):
    """Writes a blank Ensoniq volume, the same system blocks as src/efe_disk.cpp scsi_head(),
    which is what FORMAT SCSI DRIVE writes: the device block, the OS block, an empty root
    directory and a cleared allocation table with its own blocks marked in use.

    asr: the ASR-10 records the number of blocks, the EPS-16 Plus the last block number.

    Returns the first block of the data area."""
    nfat = (blocks + FAT_PER_BLOCK - 1) // FAT_PER_BLOCK
    nsys = FAT_START + nfat                     # blocks 0-4 and the table
    size_field = blocks if asr else blocks - 1
    free = size_field - nsys

    head = bytearray(nsys * BLK)
    dev = memoryview(head)[BLK:2 * BLK]         # block 1: the device block
    dev[0x02] = 0x02
    dev[0x0A:0x0E] = put(BLK, 4)
    dev[0x0E:0x12] = put(size_field, 4)
    dev[0x1E] = 0xFF
    dev[0x1F:0x26] = ens_name(label)[:7].encode("latin-1")
    dev[0x26:0x28] = b"ID"

    osb = memoryview(head)[2 * BLK:3 * BLK]     # block 2: the OS block, with no OS on the disk
    osb[0:4] = put(free, 4)
    osb[0x1C:0x1E] = b"OS"
    if asr:
        dev[0x28:0x28 + 0x28] = bytes(osb[0:0x28])      # as the ASR-10 writes it
    else:
        osb[0x1E:0x22] = put(size_field, 4)
        osb[0x22:0x26] = put(BLK, 4)

    head[4 * BLK + 0x1FE:4 * BLK + 0x200] = b"DR"       # the empty root directory
    for k in range(nfat):
        head[(FAT_START + k) * BLK + 0x1FE:(FAT_START + k) * BLK + 0x200] = b"FB"
    for b in range(nsys):                               # the system blocks are in use
        off = (FAT_START + b // FAT_PER_BLOCK) * BLK + (b % FAT_PER_BLOCK) * 3
        head[off:off + 3] = put(F_END, 3)

    with open(path, "wb") as f:
        f.truncate(blocks * BLK)
        f.write(bytes(head))
    return nsys


def make_entry(kind, name, length, contiguous, first, filenum=0):
    e = bytearray(ENT)
    e[1] = kind
    e[2:14] = ens_name(name).encode("latin-1")
    e[14:16] = put(length, 2)
    e[16:18] = put(contiguous, 2)
    e[18:22] = put(first, 4)
    e[22] = filenum
    return bytes(e)


def moved_entry(original, length, contiguous, first):
    """The floppy's own entry with only the three fields the move changes. Everything else is
    kept, including byte 0 and the file number at 22, which on the EPS-16 Plus is the
    multi-file index tying together the parts of an instrument split across disks."""
    e = bytearray(original)
    e[14:16] = put(length, 2)
    e[16:18] = put(contiguous, 2)
    e[18:22] = put(first, 4)
    return bytes(e)


def contiguous_from(blocks):
    n = 1
    while n < len(blocks) and blocks[n] == blocks[n - 1] + 1:
        n += 1
    return n


def all_files(fl, dir_first=ROOT_BLOCK, path=(), depth=0):
    """Every file on a volume, with the directory path it sits in."""
    out = []
    if depth > 8:
        return out
    for i, e in enumerate(fl.dir_entries(dir_first)):
        kind = e[1]
        if kind in (T_FREE, T_PARENT):
            continue
        name = shown(e[2:14])
        if kind == T_DIR:
            out += all_files(fl, be(e[18:22]), path + (name,), depth + 1)
        elif name:
            out.append({"name": name, "type": kind, "index": e[22],
                        "length": be(e[14:16]), "dir": "/".join(path)})
    return out


def multi_part_sets(images):
    """Instruments saved in parts across disks. The parts share a name and a type and differ
    in the file number at byte 22, the multi-file index, so they group on (name, type)."""
    groups = {}
    for p in images:
        fl = Volume(p)
        if not fl.is_ensoniq():
            fl.close()
            continue
        label = fl.label() or os.path.basename(p)
        for f in all_files(fl):
            groups.setdefault((f["name"], f["type"]), []).append(
                {"disk": label, "image": os.path.basename(p), **f})
        fl.close()
    split, dupes = {}, {}
    for key, parts in groups.items():
        indexes = {q["index"] for q in parts}
        ordered = sorted(parts, key=lambda q: (q["index"], q["disk"]))
        if len(indexes) > 1 and max(indexes) > 0:
            split[key] = ordered            # different multi-file indexes: one file in parts
        elif len({q["disk"] for q in parts}) > 1:
            dupes[key] = ordered            # the same index on several disks: the same file
    return split, dupes


def floppy_files(fl):
    """The real files in a floppy's root directory: not free, not the parent pointer."""
    out = []
    for i, e in enumerate(fl.dir_entries(ROOT_BLOCK)):
        kind = e[1]
        if kind in (T_FREE, T_PARENT):
            continue
        name = shown(e[2:14])
        if not name:
            continue
        out.append({
            "slot": i, "type": kind, "name": name,
            "length": be(e[14:16]), "first": be(e[18:22]),
            "entry": e,
        })
    return out


# Which machine wrote a disk. The file types are the sure sign: each generation added its
# own codes for banks, songs and effects. A disk holding only instruments carries no such
# code, and there the size settles it - the ASR-10 writes 1600 KB where the EPS-16 Plus
# writes 800 KB.
BY_MACHINE = (("ASR-10", (28, 29, 30, 32, 33)), ("EPS-16 PLUS", (23, 24, 25, 26, 27)),
              ("EPS", (4, 5, 6)))


def machine_of(fl, files):
    kinds = set(f["type"] for f in files)
    for name, codes in BY_MACHINE:
        if kinds & set(codes):
            return name
    return "ASR-10" if fl.total > 2400 else "EPS-16 PLUS"


def parse_rules(given):
    """--group-rule NAME=PATTERN into [(name, pattern)], in the order given."""
    out = []
    for r in given or []:
        if "=" not in r:
            raise SystemExit("a group rule looks like NAME=PATTERN, not %r" % r)
        name, pattern = r.split("=", 1)
        name = ens_name(name.strip()).strip()
        if not name:
            raise SystemExit("a group rule needs a directory name: %r" % r)
        out.append((name, pattern.strip().upper()))
    return out


def group_of(base, label, rules):
    """The directory a disk belongs in, by the first rule its file name or label matches.

    Matching is case-insensitive and uses shell globs, so AD* catches AD-003 and ad-003
    alike. A rule of * is a catch-all and should come last. Where nothing matches, None
    is returned and the caller falls back to the machine that wrote the disk.
    """
    stem = os.path.splitext(os.path.basename(base))[0].upper()
    lab = (label or "").upper()
    for name, pattern in rules:
        if fnmatch.fnmatchcase(stem, pattern) or (lab and fnmatch.fnmatchcase(lab, pattern)):
            return name
    return None


def make_group(hd, name):
    """An empty directory in the root, to hold disks. Returns its first block."""
    blocks = hd.alloc(2)
    if blocks[1] != blocks[0] + 1:
        raise IOError("could not place a directory in two blocks next to each other")
    first = bytearray(BLK)
    first[0:ENT] = make_entry(T_PARENT, "", 0, 0, ROOT_BLOCK)
    second = bytearray(BLK)
    second[-2:] = b"DR"
    hd.wb(blocks[0], bytes(first))
    hd.wb(blocks[1], bytes(second))
    hd.chain(blocks[0], blocks)
    slot = hd.free_slot(ROOT_BLOCK)
    if slot is None:
        raise IOError("the drive's root directory is full")
    hd.put_entry(ROOT_BLOCK, slot, make_entry(T_DIR, name, 2, 2, blocks[0]))
    return blocks[0]


def copy_floppy(fl, hd, dirname, do_write, log, parent=ROOT_BLOCK):
    """One floppy into one new directory of hd, inside `parent`. Returns blocks used."""
    files = floppy_files(fl)
    if not files:
        log("    nothing on it")
        return 0

    need = sum(f["length"] for f in files) + 2          # the files, and the directory itself
    log("    %-12s %2d file(s), %d blocks" % (dirname, len(files), need))
    for f in files:
        log("      %-12s %-10s %4d blocks" % (f["name"], type_name(f["type"]), f["length"]))
    if not do_write:
        return need

    # the sub-directory: two blocks, the first entry pointing back to the root
    dblocks = hd.alloc(2)
    if dblocks[1] != dblocks[0] + 1:
        raise IOError("could not place a directory in two blocks next to each other")
    first = bytearray(BLK)
    first[0:ENT] = make_entry(T_PARENT, "", 0, 0, parent)
    second = bytearray(BLK)
    second[-2:] = b"DR"
    hd.wb(dblocks[0], bytes(first))
    hd.wb(dblocks[1], bytes(second))
    hd.chain(dblocks[0], dblocks)

    used = 2
    for f in files:
        src = fl.follow(f["first"], f["length"])
        if not src:
            log("      ! %s: no blocks, skipped" % f["name"])
            continue
        dst = hd.alloc(len(src))
        for s, d in zip(src, dst):
            hd.wb(d, fl.rb(s))
        hd.chain(dst[0], dst)
        slot = hd.free_slot(dblocks[0])
        if slot is None:
            log("      ! %s: the directory is full, skipped" % f["name"])
            continue
        hd.put_entry(dblocks[0], slot,
                     moved_entry(f["entry"], len(dst), contiguous_from(dst), dst[0]))
        used += len(dst)

    slot = hd.free_slot(parent)
    if slot is None:
        raise IOError("the directory this disk goes in is full, 39 entries is the limit")
    hd.put_entry(parent, slot, make_entry(T_DIR, dirname, 2, 2, dblocks[0]))
    hd.flush_fat()
    return used


def join_parts(hd, log, do_write):
    """Joins the parts of a split file into one.

    An instrument too big for a disk is saved in parts, one per disk, and the machine asks
    for the next disk as it loads. Only the first part carries a header - the name, as
    16-bit characters, and the rest of it; a later part is the continuation of the data with
    nothing in front of it. A drive has room for the whole thing, which is what the machine
    would have written had it been saved to one, so the parts are chained into a single file
    under the first part's entry: its length becomes the total, its file number goes back to
    0, and the later parts' directory entries go. No data moves - only the chain.

    Done during the copy, because it changes the file numbers that a relinked bank uses."""
    # Every directory on the drive, not only the root's. With --group the disks sit inside
    # a directory per machine, and looking only at the root found no files at all - so
    # nothing was joined, and the machine went on asking for part 2 of a split instrument.
    def all_dirs(first, depth=0):
        out = []
        if depth > 3:
            return out
        for e in hd.dir_entries(first):
            if e[1] == T_DIR:
                blk = be(e[18:22])
                out.append((shown(e[2:14]), blk))
                out += all_dirs(blk, depth + 1)
        return out

    dirs = all_dirs(ROOT_BLOCK)
    groups = {}
    for dname, dblock in dirs:
        for i, e in enumerate(hd.dir_entries(dblock)):
            if e[1] in (T_FREE, T_PARENT):
                continue
            name = shown(e[2:14])
            if not name:
                continue
            groups.setdefault((name, e[1]), []).append(
                {"dir": dname, "block": dblock, "slot": i, "index": e[22],
                 "entry": bytes(e), "first": be(e[18:22]), "length": be(e[14:16])})

    joined = 0
    for (name, kind), parts in sorted(groups.items()):
        if len({q["index"] for q in parts}) < 2 or max(q["index"] for q in parts) == 0:
            continue                            # not a split file
        parts.sort(key=lambda q: q["index"])
        head, rest = parts[0], parts[1:]
        total = sum(q["length"] for q in parts)
        log("    %-12s %-11s %s  ->  one file of %d blocks in %s"
            % (name, type_name(kind),
               " + ".join("part %d on %s (%d)" % (q["index"], q["dir"], q["length"])
                          for q in parts), total, head["dir"]))
        if not do_write:
            joined += 1
            continue
        chain = hd.follow(head["first"], head["length"])
        for q in rest:
            nxt = hd.follow(q["first"], q["length"])
            if not nxt:
                log("      ! part %d has no blocks, left alone" % q["index"])
                continue
            hd.set_fat(chain[-1], nxt[0])       # the first part runs straight into the next
            chain += nxt
        hd.flush_fat()
        e = bytearray(moved_entry(head["entry"], len(chain), contiguous_from(chain), chain[0]))
        e[22] = 0                               # one file now, not a part of one
        hd.put_entry(head["block"], head["slot"], bytes(e))
        for q in rest:
            hd.put_entry(q["block"], q["slot"], bytes(ENT))
        joined += 1
    return joined


def main():
    ap = argparse.ArgumentParser(description="Copy Ensoniq floppies into a hard disk image.")
    ap.add_argument("floppydir", help="directory of floppy images")
    ap.add_argument("hd", help="the hard disk image to copy into")
    ap.add_argument("--write", action="store_true",
                    help="actually write; without it the plan is printed and nothing changes")
    ap.add_argument("--no-join-parts", action="store_true",
                    help="keep the parts of a split file as they were, one per disk's "
                         "directory; by default they are joined into one file")
    ap.add_argument("--again", action="store_true",
                    help="copy a floppy the drive already holds, under a new name; without "
                         "this such a floppy is skipped so each lands once")
    ap.add_argument("--group", action="store_true",
                    help="put each disk inside a directory for the machine that wrote it "
                         "(ASR-10, EPS-16 PLUS, EPS) rather than in the root. The root "
                         "holds only 39 entries, so without this a drive takes 38 disks "
                         "at most; with it, each group takes 39 and the root holds the "
                         "groups")
    ap.add_argument("--group-rule", action="append", metavar="NAME=PATTERN",
                    help="put the disks whose file name or label matches PATTERN into a "
                         "directory called NAME, instead of sorting by machine. Repeat it, "
                         "most specific first; a last rule of NAME=* catches the rest. "
                         "Implies --group. Example: --group-rule ASR10=AD* --group-rule "
                         "EPS16+=ED* --group-rule USER=*")
    ap.add_argument("--name", choices=("label", "file"), default="label",
                    help="name each directory after the floppy's own disk label (default) "
                         "or after the image's file name")
    a = ap.parse_args()
    rules = parse_rules(a.group_rule)
    if rules:
        a.group = True
    a.floppydir = os.path.expanduser(a.floppydir)   # the shell does this on Linux, not on Windows
    a.hd = os.path.expanduser(a.hd)

    groups = None                                  # filled from the drive on the first floppy
    imgs = sorted(os.path.join(a.floppydir, n) for n in os.listdir(a.floppydir)
                  if os.path.splitext(n)[1].lower() in RAW_EXT)
    skipped = sorted(n for n in os.listdir(a.floppydir)
                     if os.path.splitext(n)[1].lower() == ".hfe")
    if not imgs:
        sys.exit("no raw floppy images (%s) in %s" % (", ".join(RAW_EXT), a.floppydir))

    hd = Volume(a.hd, write=a.write)
    if not hd.is_ensoniq():
        hd.close()
        sys.exit("%s is not an Ensoniq volume - format it in the ASR-10 first" % a.hd)
    print("drive  : %s" % a.hd)
    print("         %d blocks, table at %d..%d, %d free, label %s"
          % (hd.total, FAT_START, hd.first_data - 1, hd.free_blocks(), hd.label() or "-"))
    print("floppies from %s%s\n" % (a.floppydir, "" if a.write else "   (a dry run)"))

    root = hd.dir_entries(ROOT_BLOCK)
    on_drive = [(e[1], shown(e[2:14]), be(e[14:16]), be(e[18:22]))
                for e in root if e[1] != T_FREE]
    slots_free = DIR_ENTRIES - len(on_drive)
    print("already on the drive:")
    if not on_drive:
        print("    nothing - its root is empty")
    for kind, name, length, first in on_drive:
        extra = ""
        if kind == T_DIR:
            inner = [x for x in hd.dir_entries(first) if x[1] not in (T_FREE, T_PARENT)]
            extra = ", %d file(s)" % len(inner)
        print("    %-12s %-10s %4d blocks at %d%s" % (name, type_name(kind), length, first, extra))
    print("    %d of %d directory slots free\n" % (slots_free, DIR_ENTRIES))

    # An instrument too big for one disk is saved in parts, the parts sharing a name and a
    # type and differing in the multi-file index. Copying each floppy into a directory of its
    # own puts the parts in different directories, so they are named here before anything is
    # written.
    split, dupes = multi_part_sets(imgs)
    if split:
        print("files in parts across disks - one file, split because it did not fit:")
        for (name, kind), parts in sorted(split.items()):
            print("    %-12s %-11s %s" % (name, type_name(kind),
                  ", ".join("%s part %d" % (q["disk"], q["index"]) for q in parts)))
        print("    their parts are joined into one file, as the machine would have written it\n"
              "    to a drive (--no-join-parts to keep them as parts)")
    if dupes:
        print("%sthe same file on more than one disk - copies, not parts:"
              % ("\n" if split else ""))
        for (name, kind), parts in sorted(dupes.items()):
            print("    %-12s %-11s on %s" % (name, type_name(kind),
                  ", ".join(q["disk"] for q in parts)))
    if split or dupes:
        print()

    taken = hd.names_in(ROOT_BLOCK)
    free_before = hd.free_blocks()
    total = 0
    skipped_here = 0
    to_copy = 0
    landed = 0
    dropped = []
    planned = {}
    for p in imgs:
        fl = Volume(p)
        base = os.path.basename(p)
        if a.group and groups is None:
            known = [m[0] for m in BY_MACHINE] + [r[0] for r in rules]
            groups = dict((shown(bytes(e[2:14])).strip(), be(e[18:22]))
                          for e in hd.dir_entries(ROOT_BLOCK) if e[1] == T_DIR
                          and shown(bytes(e[2:14])).strip() in known)
        if not fl.is_ensoniq():
            print("  %s\n    not an Ensoniq floppy, skipped" % base)
            fl.close()
            continue
        want = fl.label() if a.name == "label" else os.path.splitext(base)[0]
        # A disk with no label would otherwise all be called DISK and collide, so an
        # unlabelled one is named after its file instead.
        want = ens_name(want or os.path.splitext(base)[0]).strip() or "DISK"
        if want in taken and not a.again:
            # Each floppy lands once. Copying it again would spend another of the root's 39
            # slots on the same disk, which is how the drive filled up before.
            print("  %s\n    the drive already holds %s, skipped" % (base, want))
            skipped_here += 1
            fl.close()
            continue
        name, n = want, 1
        while name in taken:                       # only with --again
            suffix = str(n)
            name = (want[:12 - len(suffix)] + suffix)
            n += 1
        taken.add(name)
        print("  %s" % base)
        to_copy += 1
        if name != want:
            print("    the drive already holds %s, so this one goes in as %s" % (want, name))
        parent = ROOT_BLOCK
        if a.group:
            kind = (group_of(p, fl.label(), rules) if rules else None) \
                or machine_of(fl, floppy_files(fl))
            if kind not in groups:
                print("    new group %s" % kind)
                groups[kind] = make_group(hd, kind) if a.write else ROOT_BLOCK
            else:
                print("    into %s" % kind)
            # A directory holds 39 entries and no more. Rather than lose every disk past
            # the 39th - which is what happened before, one line of warning each, buried
            # in a long run - the group continues into USER2, USER3 and so on.
            base_kind, k = kind, 1
            while True:
                full = (planned.get(kind, 0) >= 39 if not a.write
                        else hd.free_slot(groups[kind]) is None)
                if not full:
                    break
                k += 1
                suffix = str(k)
                kind = (base_kind[:12 - len(suffix)] + suffix)
                if kind not in groups:
                    print("    %s is full at 39 entries, continuing in %s"
                          % (base_kind, kind))
                    groups[kind] = make_group(hd, kind) if a.write else ROOT_BLOCK
            planned[kind] = planned.get(kind, 0) + 1
            parent = groups[kind]
        try:
            total += copy_floppy(fl, hd, name, a.write, print, parent)
            landed += 1
        except IOError as e:
            hd.discard_fat()                       # leave the drive as it was
            print("    ! %s - nothing of this floppy was kept" % e)
            dropped.append("%s (%s)" % (base, e))
        fl.close()

    for n in skipped:
        print("  %s\n    an .hfe holds flux, not sectors: convert it first" % n)

    if not a.no_join_parts:
        gathered = join_parts(hd, print, a.write)
        if gathered:
            print("\n%s %d split file%s into one"
                  % ("joined" if a.write else "would join", gathered,
                     "" if gathered == 1 else "s"))

    # The count has to be of disks that were kept. It used to report every disk tried,
    # so a run that lost thirteen of them to a full directory still ended by saying all
    # 74 were written, and the warnings scrolled past above it.
    print("\n%s %d blocks across %d floppies%s"
          % ("wrote" if a.write else "would use", total, landed if a.write else to_copy,
             "" if not skipped_here else
             "; %d already on the drive and skipped" % skipped_here))
    if dropped:
        print("\n!! %d floppy(s) were NOT copied:" % len(dropped))
        for d in dropped:
            print("     %s" % d)
    if a.write:
        hd.set_free_count()                     # block 2 records it; keep it true
        print("%d blocks free on the drive, %d directory slots left."
              % (hd.free_blocks(), DIR_ENTRIES - len(hd.dir_entries(ROOT_BLOCK))
                 + sum(1 for e in hd.dir_entries(ROOT_BLOCK) if e[1] == T_FREE)))
        print("The free block count in the volume's own header was updated to match.")
    else:
        want_slots = to_copy
        print("the drive has %d blocks free and %d directory slots"
              % (free_before, slots_free))
        if total > free_before:
            print("  ! %d blocks short - some floppies will be left out whole"
                  % (total - free_before))
        if want_slots > slots_free:
            print("  ! %d floppies but only %d slots in the root directory"
                  % (want_slots, slots_free))
        if total <= free_before and want_slots <= slots_free:
            print("  it fits - run again with --write")
    hd.close()


if __name__ == "__main__":
    main()
