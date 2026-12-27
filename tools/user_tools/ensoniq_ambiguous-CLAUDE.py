#!/usr/bin/env python3
"""Report bank references that a deletion has made ambiguous.

An Ensoniq bank does not name the files it wants. It stores their *positions* in the
directory listing. Delete a file from a floppy and every later file moves up a number, so
a bank saved before the deletion now asks for the neighbour of the file it means. Nothing
in the bank says which numbering it was written against, so this cannot be decided by
reading - only reported, and judged by ear.

This reads the floppies only. It writes nothing, needs no drive, and can be run at any
time - before building a drive, or long after.
"""

import argparse
import importlib.util
import os
import sys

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


def has_deletions(vol):
    """True if a named entry has been freed: the mark that numbering has shifted."""
    return any(e[1] == ec.T_FREE and ec.shown(bytes(e[2:14])).strip()
               for e in vol.dir_entries(ec.ROOT_BLOCK))


def main():
    ap = argparse.ArgumentParser(
        description="Report bank references made ambiguous by a deleted file.")
    ap.add_argument("floppies", help="the folder of floppy images")
    ap.add_argument("--all", action="store_true",
                    help="also list every disk checked, including those with nothing wrong")
    a = ap.parse_args()
    a.floppies = os.path.expanduser(a.floppies)

    # A bank names a disk by label, except for its own disk, where the label is blank.
    # Keyed by label and by the name a copy would give the directory, so a floppy with no
    # label at all is still reachable.
    vols, order = {}, []
    for n in sorted(os.listdir(a.floppies)):
        if os.path.splitext(n)[1].lower() not in ec.RAW_EXT:
            continue
        fl = ec.Volume(os.path.join(a.floppies, n))
        if not fl.is_ensoniq():
            continue
        order.append((n, fl))
        asdir = ec.ens_name(fl.label() or os.path.splitext(n)[0]).strip() or "DISK"
        for key in (fl.label(), asdir):
            if key and key not in vols:
                vols[key] = fl

    print("floppies : %d in %s\n" % (len(order), a.floppies))

    deleted_on = {}
    ambiguous, odd, missing, past_end = [], [], [], []
    banks_seen = refs_seen = 0
    shifted = []

    for fname, fl in order:
        own = fl.label() or ec.ens_name(os.path.splitext(fname)[0]).strip()
        if own not in deleted_on:
            deleted_on[own] = has_deletions(fl)
            if deleted_on[own]:
                shifted.append("%s (%s)" % (own, fname))
        banks = []
        eb.walk(fl, ec.ROOT_BLOCK, [], banks)
        for b in banks:
            blocks = fl.follow(b["first"], b["length"])
            data = bytearray(b"".join(fl.rb(x) for x in blocks))
            kind, fib_len = eb.machine(data)
            if not fib_len:
                continue
            banks_seen += 1
            mask = data[0x20]
            for t in range(9):
                f = eb.fib(data, t, fib_len)
                if f is None:
                    break
                if (t < 8 and not (mask >> t) & 1) or f["copy"] or f["unset"] or not f["path"]:
                    continue
                if f["device"] != 0:        # already on a SCSI device: not a floppy call
                    continue
                refs_seen += 1
                who = "track %d" % (t + 1) if t < 8 else "song"
                where = "%s  %s %s" % (fname, b["name"].strip(), who)
                label = f["label"] or own
                src = vols.get(label)
                if src is None:
                    missing.append("%s: wants %s, which is not in the folder" % (where, label))
                    continue
                fits = ((lambda k: k == 3) if t < 8 else
                        (lambda k: k in (5, 6, 25, 26, 28, 29)))
                if label not in deleted_on:
                    deleted_on[label] = has_deletions(src)
                got, _ = eb.resolve(src, f["path"])
                alt, _ = eb.resolve(src, f["path"], with_deleted=True)
                if not got:
                    if alt:
                        past_end.append("%s: past the end now; before the deletion it was %s"
                                        % (where, alt[1].strip()))
                    continue
                if not fits(got[0]):
                    if alt and fits(alt[0]):
                        odd.append("%s: gives %s (%s), not %s. Before the deletion: %s"
                                   % (where, got[1].strip(), ec.type_name(got[0]),
                                      "an instrument" if t < 8 else "a song",
                                      alt[1].strip()))
                    else:
                        odd.append("%s: gives %s (%s), not %s"
                                   % (where, got[1].strip(), ec.type_name(got[0]),
                                      "an instrument" if t < 8 else "a song"))
                    continue
                if (deleted_on.get(label) and alt and fits(alt[0])
                        and alt[1].strip() != got[1].strip()):
                    ambiguous.append("%s: %s  or  %s"
                                     % (where, got[1].strip(), alt[1].strip()))

    print("checked %d bank(s), %d reference(s) that name a floppy" % (banks_seen, refs_seen))
    if shifted:
        print("\n%d disk(s) have had a file deleted, so their numbering has shifted:"
              % len(shifted))
        for s in shifted:
            print("    %s" % s)
    else:
        print("\nNo disk has had a file deleted: no reference can be ambiguous.")

    if ambiguous:
        print("\n%d reference(s) could mean either of two files, both of the right sort."
              % len(ambiguous))
        print("The FIRST is what a normal build writes. If that bank plays the wrong")
        print("sound, the second is the one it wants - rebuild with --before-deletion.")
        for m in ambiguous:
            print("    %s" % m)
    else:
        print("\nNothing ambiguous: every reference resolves to one file only.")

    if odd:
        print("\n%d reference(s) give the wrong sort of file:" % len(odd))
        for m in odd:
            print("    %s" % m)
    if past_end:
        print("\n%d reference(s) now point past the end of the directory:" % len(past_end))
        for m in past_end:
            print("    %s" % m)
    if missing:
        print("\n%d reference(s) want a disk that is not in the folder:" % len(missing))
        for m in sorted(set(missing)):
            print("    %s" % m)
    if a.all:
        print("\ndisks checked:")
        for fname, fl in order:
            print("    %-28s %s" % (fname, fl.label() or "(no label)"))


if __name__ == "__main__":
    main()
