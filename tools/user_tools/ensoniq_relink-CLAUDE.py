#!/usr/bin/env python3
"""Points a drive's banks at the drive, so they stop asking for the floppies.

    python3 tools/ensoniq_relink-CLAUDE.py NEWDRIVE.hd --floppies ~/floppies --id 6
    python3 tools/ensoniq_relink-CLAUDE.py NEWDRIVE.hd --floppies ~/floppies --id 6 --write

A bank holds no instruments, only references: each names a device, a disk by its
7-character label, and the path of file numbers down to the file. Copying the floppies
onto a drive leaves those references pointing at the floppies, so the machine asks for
them by name.

This rewrites each reference that points at a floppy whose contents are now on the drive:
the device becomes the drive, the label becomes the drive's label, and the path becomes
the two numbers that reach the same file in its copied directory - the directory's number
in the root, then the file's number inside it.

    --id   the SCSI ID the drive is mounted on. A reference records the device, so the
           drive has to be on the ID it was relinked for. Device 0 is the floppy drive and
           1 to 8 are SCSI IDs 0 to 7.

A reference is left alone, and said to be, when the file it wants cannot be found on the
drive: a wrong reference is worse than one that asks for a floppy. Nothing is written
without --write.
"""
import argparse
import importlib.util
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


HERE = os.path.dirname(os.path.abspath(__file__))


def _load(name):
    spec = importlib.util.spec_from_file_location(name.split("-")[0], os.path.join(HERE, name))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ec = _load("ensoniq_copy-CLAUDE.py")
eb = _load("ensoniq_bank-CLAUDE.py")


def file_number(vol, dir_first, name, kind):
    """The number the machine gives a file in a directory: its place in the listing, from 1."""
    for n, e in enumerate(eb.numbered(vol, dir_first), 1):
        if ec.shown(bytes(e[2:14])) == name and e[1] == kind:
            return n
    return None


def root_dirs(vol, first=None, prefix=(), depth=0):
    """Every directory on the drive, by name, as (the path of file numbers to it, its block).

    The root holds 39 entries and no more, so a drive with many disks keeps them inside a
    directory per machine. A disk is then two levels down, and the path written into a bank
    has to say so: a reference has room for twelve numbers on the ASR-10, six on the 16+.
    A disk found nearer the root wins, so an ungrouped drive behaves exactly as before.
    """
    out = {}
    if depth > 3:
        return out
    for n, e in enumerate(eb.numbered(vol, ec.ROOT_BLOCK if first is None else first), 1):
        if e[1] != ec.T_DIR:
            continue
        name = ec.shown(bytes(e[2:14]))
        block = ec.be(e[18:22])
        path = list(prefix) + [n]
        out.setdefault(name, (path, block))
        for k, v in root_dirs(vol, block, path, depth + 1).items():
            out.setdefault(k, v)
    return out


def set_reference(data, track, fib_len, device, label, path):
    """Writes a reference back into a bank: the device, the label and the path, the label
    and the path interleaved a byte of each from +3 and +4, as they are stored."""
    off = 0x22 + track * fib_len
    data[off + 2] = device
    text = ec.ens_name(label)[:7]
    for i in range(7):
        data[off + 3 + 2 * i] = ord(text[i])
    depth = 12 if fib_len == 28 else 6
    for i in range(depth):
        data[off + 4 + 2 * i] = path[i] if i < len(path) else 0


def main():
    ap = argparse.ArgumentParser(description="Point a drive's banks at the drive itself.")
    ap.add_argument("image", help="the drive image")
    ap.add_argument("--floppies", required=True,
                    help="the folder of floppy images the banks were saved against")
    ap.add_argument("--before-deletion", action="store_true",
                    help="on a disk that has had a file deleted, read the file numbers as "
                         "they were before the deletion. A bank saved before a file was "
                         "deleted asks for the old numbers; one saved after asks for the "
                         "new. Nothing in the file says which, so if a bank loads the "
                         "wrong sound, relink again with this and try it")
    ap.add_argument("--id", type=int, required=True,
                    help="the SCSI ID the drive is mounted on (0-7)")
    ap.add_argument("--write", action="store_true", help="write the changes")
    a = ap.parse_args()
    a.image = os.path.expanduser(a.image)
    a.floppies = os.path.expanduser(a.floppies)
    if not 0 <= a.id <= 7 or a.id == 3:
        sys.exit("a drive sits on SCSI ID 0-7, and 3 is the machine itself")

    drive = ec.Volume(a.image, write=a.write)
    if not drive.is_ensoniq():
        sys.exit("%s is not an Ensoniq volume" % a.image)
    own_label = drive.label()
    device = a.id + 1                      # 0 is the floppy drive, 1-8 are SCSI 0-7

    # A bank names the disk it wants by label, except when it means its own disk, where
    # the name to match is the directory it sits in on the drive. Those two differ for a
    # floppy with no label at all: the copy named its directory after the file instead, so
    # keying only by label leaves such a disk unreachable. Both keys are kept.
    floppies = {}
    also = {}
    taken = set()
    for n in sorted(os.listdir(a.floppies)):
        if os.path.splitext(n)[1].lower() not in ec.RAW_EXT:
            continue
        fl = ec.Volume(os.path.join(a.floppies, n))
        if not fl.is_ensoniq():
            continue
        asdir = ec.ens_name(fl.label() or os.path.splitext(n)[0]).strip() or "DISK"
        # Two floppies can carry the same label, and with --again the copy gives the
        # second one a suffixed directory - SAME01, then SAME011. A bank on that second
        # disk names its own disk with a blank label, so the only name there is to go on
        # is the directory it sits in, which is the suffixed one. Walking the folder in
        # the same order the copy did, with the same rule, gives each floppy the name it
        # actually has on the drive; without it the second disk cannot be reached at all.
        onhd, k = asdir, 1
        while onhd in taken:
            suffix = str(k)
            onhd = (asdir[:12 - len(suffix)] + suffix)
            k += 1
        taken.add(onhd)
        for key in (fl.label(), asdir, onhd):
            if key and key not in floppies:
                floppies[key] = fl
            if key:
                # Two floppies can carry one label. The first answers to it, but a bank
                # saved against the other asks for a file the first has never had, and
                # the reference fails. Keep the rest so they can be tried.
                also.setdefault(key, []).append((fl, onhd))

    dirs = root_dirs(drive)
    print("drive    : %s, label %s, on SCSI %d (device byte %d)"
          % (a.image, own_label, a.id, device))
    print("floppies : %d in %s" % (len(floppies), a.floppies))
    print("%s\n" % ("writing" if a.write else "a dry run - nothing is written"))

    banks, changed, left = [], 0, 0
    shifty = set()
    wrong = 0
    odd = []
    maybe = []
    deleted_on = {}
    eb.walk(drive, ec.ROOT_BLOCK, [], banks)
    for b in banks:
        blocks = drive.follow(b["first"], b["length"])
        data = bytearray(b"".join(drive.rb(x) for x in blocks))
        kind, fib_len = eb.machine(data)
        if not fib_len:
            print("bank %s: %s, left alone" % (b["name"], kind))
            continue
        mask = data[0x20]
        lines, touched = [], False
        for t in range(9):
            f = eb.fib(data, t, fib_len)
            if f is None:
                break
            who = "track %d" % (t + 1) if t < 8 else "song   "
            if (t < 8 and not (mask >> t) & 1) or f["copy"] or f["unset"] or not f["path"]:
                continue
            # A reference already pointing at this drive but at the wrong device is put
            # right, so running this again with the correct --id recovers from a wrong one.
            # Without that a mistyped ID could not be undone: the reference would no longer
            # look like a floppy reference and would be skipped for ever after.
            if f["device"] != 0 and f["label"] == own_label:
                if f["device"] == device:
                    continue                          # already right
                set_reference(data, t, fib_len, device, own_label, f["path"])
                lines.append("    %s  %-12s was SCSI %d  ->  SCSI %d, same path"
                             % (who, "(on this drive)", f["device"] - 1, a.id))
                touched = True
                changed += 1
                continue
            if f["device"] != 0:                      # another device: not ours to move
                continue
            # no label: the disk the bank is on, which is the directory it sits in here
            label = f["label"] or (b.get("in_dir", "") if f["own_disk"] else "")
            src = floppies.get(label)
            if src is None:
                lines.append("    %s  %s: that floppy is not in the folder"
                             % (who, label or "(no label, and not in a directory)"))
                left += 1
                continue
            # What this slot should be: the eight tracks hold instruments, the ninth a
            # song or a sequence. A reference that resolves to the wrong sort of file is
            # the sign of a numbering shifted by a deletion - the bank then loads the file
            # next to the one it means, which is heard as the wrong sound or the wrong
            # sequence rather than as an error.
            fits = ((lambda k: k == 3) if t < 8 else
                    (lambda k: k in (5, 6, 25, 26, 28, 29)))

            # Whether this disk has had a file deleted has to be known before the first
            # reference to it is looked at, not after - it decides how the numbering is
            # read. Worked out once per disk and remembered.
            if label not in deleted_on:
                deleted_on[label] = any(
                    e[1] == ec.T_FREE and ec.shown(bytes(e[2:14])).strip()
                    for e in src.dir_entries(ec.ROOT_BLOCK))
                if deleted_on[label]:
                    shifty.add(label)

            got, why = eb.resolve(src, f["path"], with_deleted=a.before_deletion)
            back = " (numbered before a deletion)" if a.before_deletion and got else ""
            if got and deleted_on.get(label):
                # Both numberings give a file of the right sort on a disk that has had
                # something deleted, so nothing in the file can say which the bank meant.
                # Rather than choose silently, both are listed for the user to judge.
                alt, _ = eb.resolve(src, f["path"], with_deleted=True)
                if alt and alt[1].strip() != got[1].strip() and fits(alt[0]):
                    maybe.append("%s %s: %s  or  %s"
                                 % (b["name"].strip(), who.strip(),
                                    got[1].strip(), alt[1].strip()))
            if got and not fits(got[0]):
                alt, _ = eb.resolve(src, f["path"], with_deleted=True)
                if alt and fits(alt[0]):
                    got = alt
                    back = " (numbered before a deletion on that disk)"
                else:
                    odd.append("%s %s: %s is %s, not %s"
                               % (b["name"].strip(), who.strip(), got[1].strip(),
                                  ec.type_name(got[0]),
                                  "an instrument" if t < 8 else "a song"))
            if not got:
                # A file deleted from the floppy since the bank was saved moved every
                # later file up a number, so the reference now points past the end. Count
                # the deleted entries, which are still there by name, and the numbering is
                # the one the bank was written against.
                got, _ = eb.resolve(src, f["path"], with_deleted=True)
                if got and got[0] not in (ec.T_FREE,):
                    back = " (numbered before a deletion on that disk)"
                else:
                    got = None
            if not got:
                # Before giving up: another floppy may answer to this same name, and the
                # bank may have been saved against that one. Take it only where it gives
                # a file of the right sort, so a wrong guess cannot pass silently.
                for other, othername in also.get(label, []):
                    if other is src:
                        continue
                    alt, _ = eb.resolve(other, f["path"])
                    if alt and fits(alt[0]):
                        got, src, label = alt, other, othername
                        back = " (on %s, the other disk of that name)" % othername
                        break
            if not got:
                lines.append("    %s  %s: %s" % (who, label, why))
                left += 1
                continue
            fkind, fname, _ = got
            # A disk label is stored as the machine was given it, lower case and all,
            # but a directory name is written through ens_name, which upper-cases. A
            # floppy labelled swing1 therefore sits in SWING1 on the drive and the raw
            # label matched nothing - the floppy was found, its own directory was not.
            dkey = ec.ens_name(label).strip()
            if dkey not in dirs:
                lines.append("    %s  %s is not a directory on the drive" % (who, label))
                left += 1
                continue
            dpath, dblock = dirs[dkey]
            fnum = file_number(drive, dblock, fname, fkind)
            note = ""
            if fnum is None:
                # An instrument split over two disks is joined into one file when it is
                # copied, and that file sits in the disk that held part 1. A reference to
                # part 2 therefore names a disk that no longer has it. Look for the file
                # elsewhere on the drive and follow it, but only where one disk has it:
                # several copies of a name is no basis for choosing.
                found = []
                for dname, (dp, db) in dirs.items():
                    hit = file_number(drive, db, fname, fkind)
                    if hit is not None:
                        found.append((dname, dp, hit))
                if len(found) == 1:
                    dname, dpath, fnum = found[0]
                    note = " (joined into %s)" % dname
                else:
                    lines.append("    %s  %s is not in %s on the drive%s"
                                 % (who, fname, label,
                                    ", and is on %d other disks" % len(found)
                                    if found else ""))
                    left += 1
                    continue
            newpath = dpath + [fnum]
            # Walk the path that is about to be written, the same way the machine will,
            # and see what it lands on. Building a path and trusting it is how a bank ends
            # up loading the file next to the one it means; this refuses to write a
            # reference that does not come back to the file it was resolved from.
            check, _ = eb.resolve(drive, newpath)
            if not check or check[1].strip() != fname.strip():
                lines.append("    %s  %s would come back as %s - left alone"
                             % (who, fname, check[1].strip() if check else "nothing"))
                left += 1
                wrong += 1
                continue
            if len(newpath) > (12 if fib_len == 28 else 6):
                lines.append("    %s  %s is nested too deep for this bank to reach"
                             % (who, fname))
                left += 1
                continue
            lines.append("    %s  %-12s %s %s  ->  %s %s%s"
                         % (who, fname, label + ("" if f["label"] else " (its own disk)"),
                            ".".join(str(n) for n in f["path"]), own_label,
                            ".".join(str(n) for n in newpath), note + back))
            set_reference(data, t, fib_len, device, own_label, newpath)
            touched = True
            changed += 1
        if lines:
            print("bank %s   (at path %s)"
                  % (b["name"], ".".join(str(n) for n in b["at"])))
            for l in lines:
                print(l)
            print()
        if touched and a.write:
            for i, blk in enumerate(blocks):
                drive.wb(blk, bytes(data[i * ec.BLK:(i + 1) * ec.BLK]).ljust(ec.BLK, b"\0"))

    print("%s %d reference%s%s"
          % ("changed" if a.write else "would change", changed, "" if changed == 1 else "s",
             "" if not left else "; %d left alone" % left))
    if maybe:
        print("\n%d reference(s) on disks that have had a file deleted could mean either"
              "\nof two files, both of the right sort. The first of each pair is what was"
              "\nwritten. If a bank plays the wrong sound, the second is the one it wants:"
              % len(maybe))
        for m in maybe[:15]:
            print("    %s" % m)
        if len(maybe) > 15:
            print("    ... and %d more" % (len(maybe) - 15))
    if odd:
        print("\n%d reference(s) point at a file of the wrong sort for the slot they are"
              "\nin - a track that is not an instrument, or a song slot that is not a song."
              "\nThat is what a numbering shifted by a deleted file looks like, and it is"
              "\nheard as the wrong sound rather than as an error:" % len(odd))
        for o in odd[:12]:
            print("    %s" % o)
        if len(odd) > 12:
            print("    ... and %d more" % (len(odd) - 12))
    if wrong:
        print("\n%d reference(s) were not written because the path built for them came "
              "back\nto a different file. That is a fault in this tool, not in your disks: "
              "please\nsay so, with the lines above." % wrong)
    if shifty:
        print("\nFiles have been deleted from these disks since their banks were saved: %s."
              "\nDeleting one moves every later file up a number, so a reference can land on"
              "\nthe file next to the one it means. Where that pushed it past the end it has"
              "\nbeen put right; where it did not, nothing in the file says which numbering"
              "\nwas meant - so if a bank loads the wrong sound, this is the reason."
              % ", ".join(sorted(shifty)))
    if not a.write and changed:
        print("run again with --write")
    for fl in floppies.values():
        fl.close()
    drive.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
