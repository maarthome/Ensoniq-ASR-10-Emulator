# tools

Split in two, by who runs them.

## user_tools/

Everything meant to be run by hand: reading floppies, converting and repairing images,
cataloguing a shelf of disks, pulling out MIDI, and building a SCSI drive. The Windows
`.bat` wrappers and the documents live here too, because each `.bat` expects its `.py`
beside it.

**`user_tools/ASR-TOOLS-CLAUDE.md` describes every one of them** - what it does, when to
use it, and each of its options. There is a Word version of the same thing beside it.

This is the folder to copy to the Zynthian or to a Windows PC. Nothing in it needs
anything from `internal_tools/`.

## internal_tools/

Build-time and development things, not used when working with disks: the generators that
produce the panel, label, font and icon headers in `src/`, the offscreen renderers
`panelshot.cpp` and `vfdshot.cpp`, the MinGW SDK patcher, and the test suites.

The tests reach across into `user_tools/` for the tools they exercise, so the two folders
must stay beside each other for `test_*-CLAUDE.py` to run. Nothing else crosses over.

    python3 internal_tools/test_ensoniq_copy-CLAUDE.py
    python3 internal_tools/test_ensoniq_bank-CLAUDE.py
    python3 internal_tools/test_ensoniq_relink-CLAUDE.py
    python3 internal_tools/test_tools_run-CLAUDE.py

---

Host-side tools for Ensoniq volumes. Both read the published layout (Gary Giebler's
"Ensoniq Floppy Diskette Formats"): 512-byte blocks, big-endian fields, directories of
39 entries of 26 bytes at blocks 3-4, and a block allocation table of 3-byte entries
from block 5, `ceil(total_blocks / 170)` blocks long.

## make-asr10-drive-CLAUDE.py

Makes a drive in one step, asking for the name and the size. Takes the floppy folder to
take the OS from and the folder to write the drive into. Runs on Windows as well as the
Pi.

    python make-asr10-drive-CLAUDE.py D:\floppies D:\scsi
    python make-asr10-drive-CLAUDE.py FLOPPIES SCSI --name NEWDRIVE --mb 150 --copy

Give no folders and the plug-in's own are looked for. `--copy` puts the whole floppy
library on once the drive is made. The OS always goes on, and it has to be there before
the library: the ASR-10's COPY OS TO SCSI DRIVE takes root slot 0 and overwrites whatever
directory is in it.

## ensoniq_mkdrive-CLAUDE.py

Makes a formatted drive image, optionally with the OS on it.

The app already does the formatting part: SCSI > Create Formatted Drive, and New Drive
Image in the MOD GUI, both through `efe::make_scsi_image`. Use those by preference. This
tool exists for working on an image from a PC or over ssh, and writes byte for byte what
that function writes - a 64 MB image from each is identical. It leaves the rest of the
image sparse rather than writing every block, so it is quick; the app writes the whole
image on purpose, so that a full disk is found out at once rather than when the ASR-10
writes to it.

    python3 tools/user_tools/ensoniq_mkdrive-CLAUDE.py NEWDRIVE.hd --mb 128 --label ASRHD \
            --os ~/.lv2/asr10.lv2/floppies/asr10_os_v353.img

It writes what the machine's format writes: the device block with the label and the ID
signature, an empty root, and a cleared table with its own blocks marked in use. Block 0
is left blank, as the ASR-10's format leaves it, and block 2 alone. What it cannot promise
is that the machine boots from it - the OS is copied across as a file. If a drive made
here will not boot, format in the ASR-10 (COMMAND, SYSTEM-MIDI, FORMAT SCSI DRIVE, which
offers COPY OS TO SCSI DRIVE afterwards). It refuses to touch a file that already exists.

## ensoniq_copy-CLAUDE.py

Copies whole floppies into a hard disk image, one directory per floppy, named after the
floppy's own disk label (or its file name with `--name file`). Writes nothing without
`--write`; the default prints both sides - what is already on the drive, with how many
files each of its directories holds and how many of the root's 39 slots are left, and
what each floppy would add - then says whether it fits.

    python3 tools/user_tools/ensoniq_copy-CLAUDE.py ~/floppies ~/scsi/NEWDRIVE.hd
    python3 tools/user_tools/ensoniq_copy-CLAUDE.py ~/floppies ~/scsi/NEWDRIVE.hd --write

Each floppy lands once: one the drive already holds is skipped, since copying it again
spends another of the root's 39 slots on the same disk. `--again` copies it anyway, under
its own name.

Raw images only (`.img`, `.ede`, `.eda`). An `.hfe` holds flux rather than sectors and is
reported, not decoded.

A floppy that will not fit is left out whole rather than half copied, and the drive is
left exactly as it was.

An instrument too big for one disk is saved in parts, one per disk. Only the first part
has a header; a later part is the continuation of the data with nothing in front of it. A
drive has room for the whole thing, which is what the machine would have written had it
been saved to one, so the parts are chained into a single file under the first part's
entry and the later entries go. No data moves - only the chain. `--no-join-parts` keeps
them as parts. This happens during the copy because it changes file numbers, which a bank
relinked afterwards depends on.

`python3 tools/internal_tools/test_ensoniq_copy-CLAUDE.py` formats volumes, puts files on floppies,
copies them across and reads every block back.

Runs anywhere Python 3.8 or newer does, Windows included - it only opens image files, in
binary, through `os.path`. On Windows give the paths in full, or with `~`, which the
tools expand themselves since cmd and PowerShell do not:

    python tools\ensoniq_copy-CLAUDE.py D:\floppies D:\scsi\NEWDRIVE.hd

## ensoniq_relink-CLAUDE.py

Points a drive's banks at the drive, so they stop asking for the floppies. For each
reference that names a floppy now copied onto the drive, the device becomes the drive, the
label becomes the drive's label, and the path becomes the two numbers that reach the same
file in its copied directory.

    python3 tools/user_tools/ensoniq_relink-CLAUDE.py NEWDRIVE.hd --floppies ~/floppies --id 6
    python3 tools/user_tools/ensoniq_relink-CLAUDE.py NEWDRIVE.hd --floppies ~/floppies --id 6 --write

`--id` is the SCSI ID the drive is mounted on, and it matters: a reference records the
device, so the drive has to stay on the ID it was relinked for. A reference whose file
cannot be found on the drive is left alone and reported - a wrong reference is worse than
one that asks for a floppy. Nothing is written without `--write`.

## ensoniq_bank-CLAUDE.py

Shows what the banks on a volume are asking for: for each of a bank's eight tracks, the
disk label, the device and the path of file numbers. A bank holds no instruments, only
references, so a bank copied to a drive goes on asking for the floppies it was saved
against until those references are rewritten. Read-only.

    python3 tools/user_tools/ensoniq_bank-CLAUDE.py ~/.lv2/asr10.lv2/scsi/NEWDRIVE.hd
    python3 tools/user_tools/ensoniq_bank-CLAUDE.py NEWDRIVE.hd --raw

## ensoniq_readfloppy-CLAUDE.py

Reads a floppy drive into an image file, sector by sector, and says whether what came back
is an Ensoniq volume.

    python ensoniq_readfloppy-CLAUDE.py A: ASR-DISK.img          (Windows, as Administrator)
    python3 ensoniq_readfloppy-CLAUDE.py /dev/fd0 ASR-DISK.img   (Linux)

It is a plain binary copy - nothing is worked out until the whole image is read. Some USB
drives hand the disk back starting at its second sector, so everything arrives one block
early; that is detected by the device block turning up at 0 and the OS block at 1, and a
blank block is put in front to put it right. Reads go
in 64 KB chunks (`--chunk`), because 3200 separate requests are slow on a drive that works
and slower on one that does not, each waiting for its own retry; where a chunk fails the
same ground is covered a sector at a time, so a bad sector costs a sector rather than the
whole chunk. Raw device reads on Windows have to be whole sectors and sector-aligned,
which a buffered file object does not promise, so it goes through `os.open` and
`os.read`. An ordinary USB floppy drive almost certainly cannot read an Ensoniq disk whatever
asks it: its controller decodes the track with fixed parameters, and these disks have 20
sectors a track where a PC 1.44 MB disk has 18. A drive on a real floppy controller, or a
Greaseweazle reading the flux, can. This finds out in a few seconds and writes nothing to
the disk.

## ensoniq_probe-CLAUDE.py

Prints a volume's structure - blocks 0-2, every directory entry, which early blocks are
written. Opens the image read-only. For working out what a field is for.

    python3 tools/user_tools/ensoniq_probe-CLAUDE.py ~/scsi/CDR-03.iso

### `ensoniq_merge-CLAUDE.py` - combine several partial reads of one floppy

A USB floppy drive reading an Ensoniq disk fails on the inner tracks, and it fails in a
slightly different place each pass. Read the same disk three or four times, taking it out
and putting it back in between, then merge: each pass gives up the blocks the others lost.

    python ensoniq_merge-CLAUDE.py read1.img read2.img read3.img -o DISK.img

It says where every block came from, what each pass managed on its own, which blocks are
still missing and which files need them - so you can see whether another pass is worth it
or the disk is done. The reader leaves a `.lost` list beside each image naming the sectors
it could not get, and the merge uses it to tell a block that is blank on the disk from one
the drive refused.

### `ensoniq_fromdsk-CLAUDE.py` - SAMdisk .dsk to a plain image

SAMdisk writes a CPC DSK container by default: sector data wrapped in per-track headers
recording what it found. This unwraps it into the plain image the other tools read.

    python3 ensoniq_fromdsk-CLAUDE.py CEES.dsk CEES.img

Sectors come out ordered by cylinder, head then sector number. A sector the controller
flagged, and a track that read as nothing at all, are filled with blanks rather than
dropped, so nothing after them shifts - and both are named in the report, with the
geometry and the volume label, so a bad read cannot pass for a good one.

### `ensoniq_catalog-CLAUDE.py` - what is on the shelf, and what each bank needs

    python3 ensoniq_catalog-CLAUDE.py ~/floppies

Reads every image in a folder and writes CATALOG.md: one section per disk with its label
and every file on it, then a bank section naming, for each bank, the disks it asks for and
whether each is present. A bank holds references rather than sounds, so this says in
advance which floppies a bank will call for. It also lists disks the banks want that are
missing, and instruments saved in parts across disks. Read-only.

### `ensoniq_midi-CLAUDE.py` - sequences and songs as standard MIDI

    python3 ensoniq_midi-CLAUDE.py ~/floppies

A sequence becomes one type 1 MIDI file, a track per Ensoniq track. A song becomes the
arrangement flattened into one playable file, its sequences separately in a -parts
folder, and a text listing of the steps. Follows "Ensoniq EPS & ASR Sequence Structure"
by Terje Finstad; the ASR-10 writes essentially the EPS-16 Plus format, so they share a
parser. Each sequence's header states its length in bars and the tool checks the clocks
it parsed against that, reporting any that disagree. Read-only.
