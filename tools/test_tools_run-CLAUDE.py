#!/usr/bin/env python3
"""Runs every tool, so one that cannot start never ships again.

    python3 tools/test_tools_run-CLAUDE.py

ensoniq_probe-CLAUDE.py went out with a call to os.path.expanduser and no import of os,
dead on every file, because it was edited and not run again. Each tool here is run for
real: --help, and once on a volume made for it.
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

TOOLS = ["ensoniq_copy-CLAUDE.py", "ensoniq_probe-CLAUDE.py", "ensoniq_bank-CLAUDE.py",
         "ensoniq_mkdrive-CLAUDE.py"]
fails = []


def ok(what, cond, extra=""):
    print("  %s  %s%s" % ("PASS" if cond else "FAIL", what, "" if cond else "   <- " + str(extra)))
    if not cond:
        fails.append(what)


def run(*args):
    return subprocess.run([sys.executable] + list(args), capture_output=True, text=True)


def main():
    tmp = tempfile.mkdtemp(prefix="enstools-")
    fdir = os.path.join(tmp, "f")
    os.mkdir(fdir)
    fl = os.path.join(fdir, "disk.img")
    ec.format_volume(fl, 1600, "DISKA")
    v = ec.Volume(fl, write=True)
    b = v.alloc(3)
    for x in b:
        v.wb(x, bytes(512))
    v.chain(b[0], b)
    v.put_entry(ec.ROOT_BLOCK, 0, ec.make_entry(3, "AN INST", 3, 3, b[0]))
    v.flush_fat()
    v.close()
    hd = os.path.join(tmp, "D.hd")
    ec.format_volume(hd, 262144, "ASRHD")

    print("every tool starts")
    for t in TOOLS:
        r = run(os.path.join(HERE, t), "--help")
        ok("%s --help" % t, r.returncode == 0 and "usage" in r.stdout.lower(),
           (r.stderr or r.stdout).strip().splitlines()[-1:] )

    print("\nand does its job on a real volume")
    r = run(os.path.join(HERE, "ensoniq_probe-CLAUDE.py"), hd)
    ok("the probe reads a drive", r.returncode == 0 and "Ensoniq   : yes" in r.stdout,
       (r.stderr or r.stdout).strip().splitlines()[-1:])
    r = run(os.path.join(HERE, "ensoniq_probe-CLAUDE.py"), fl)
    ok("and a floppy", r.returncode == 0 and "Ensoniq   : yes" in r.stdout,
       (r.stderr or r.stdout).strip().splitlines()[-1:])
    r = run(os.path.join(HERE, "ensoniq_copy-CLAUDE.py"), fdir, hd)
    ok("the copier plans a copy", r.returncode == 0 and "it fits" in r.stdout,
       (r.stderr or r.stdout).strip().splitlines()[-1:])
    r = run(os.path.join(HERE, "ensoniq_bank-CLAUDE.py"), hd)
    ok("the bank reader reads a drive with no banks",
       r.returncode == 0 and "no bank files" in r.stdout,
       (r.stderr or r.stdout).strip().splitlines()[-1:])
    r = run(os.path.join(HERE, "ensoniq_mkdrive-CLAUDE.py"), os.path.join(tmp, "M.hd"), "--mb", "8")
    ok("the drive maker makes one", r.returncode == 0 and os.path.exists(os.path.join(tmp, "M.hd")),
       (r.stderr or r.stdout).strip().splitlines()[-1:])

    print("\n%s" % ("all passed" if not fails else "FAILED: " + ", ".join(fails)))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
