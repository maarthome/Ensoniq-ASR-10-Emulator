# The Ensoniq ASR-10 tools

A reference to every tool in this folder: what each one does, when to reach for it, and
what its options mean.

The tools cover two jobs that have nothing much to do with each other:

1. **Getting floppies onto a PC** — reading Ensoniq disks a PC does not understand, and
   repairing or converting what comes off them.
2. **Building a SCSI drive** — taking a folder of floppy images and turning it into one
   hard disk image the ASR-10 loads from, with the banks rewritten so they stop asking
   for floppies.

Everything is plain Python 3 with no packages to install, except where a tool says
otherwise. Every file is named `...-CLAUDE.py`, `...-CLAUDE.sh` or `...-CLAUDE.bat`.

## Where the tools live

| Machine | Path |
|---|---|
| GitHub | `maarthome/Ensoniq-ASR-10-Emulator`, branch `My_Changes`, folder `tools/user_tools/` |
| Dev Pi 5 | `/home/maart/git/maarthome/Ensoniq-ASR-10-Emulator/tools/user_tools/` |
| Zynthian | `/root/my_scripts/ASR_tools/` |

The repo's `tools/` folder is split in two. `user_tools/` holds everything described
here. `internal_tools/` holds the build-time generators and the test suites, and is not
needed for any of this — there is no reason to copy it to the Zynthian.

The Zynthian copy is the one that builds the drive, because that is where the floppy
library and the drive image sit:

| What | Path on the Zynthian |
|---|---|
| Floppy images | `/usr/local/lib/lv2/asr10.lv2/floppies` |
| Drive images | `/usr/local/lib/lv2/asr10.lv2/scsi` |
| Current drive | `1990_disk.hd`, mounted on **SCSI ID 6** |

## The order things happen in

```
   floppy disk
        |  ensoniq_readfloppy   (or read-ensoniq-CLAUDE.bat on Windows)
        v
   container or partial image
        |  ensoniq_fromdsk      unwrap a SAMdisk container
        |  ensoniq_merge        join several partial reads
        v
   plain .img  --->  ensoniq_probe      look inside one
                     ensoniq_catalog    list the whole shelf
                     ensoniq_midi       pull out the music
                     ensoniq_ambiguous  which banks are in doubt
        |
        |  ensoniq_mkdrive  format a drive
        |  ensoniq_copy     put the floppies on it
        |  ensoniq_relink   point the banks at the drive
        v
   1990_disk.hd
```

**The relink must come after the copy, every time.** Copying writes each bank exactly as
it was on the floppy, still asking for a floppy. The relink is the step that points it at
the drive. Copy again after a relink and the disks you just added are back to asking.

---

# Reading and repairing floppies

## ensoniq_readfloppy-CLAUDE.py

Reads a physical floppy drive into an image file, sector by sector, and tells you which
sectors it could not get and which files those sectors belong to.

```
python3 ensoniq_readfloppy-CLAUDE.py <drive> <image>
```

`<drive>` is `A:` on Windows or `/dev/fd0` on Linux.

| Option | What it does |
|---|---|
| `--kb N` | How much to read. 1600 for an ASR-10 disk, 800 for an EPS one. |
| `--chunk N` | How much to ask for at once, 64 KB by default. Where a read fails it drops to one sector at a time, so a bad sector costs you one sector and not the whole chunk. |
| `--give-up-after N` | Stop after N refused sectors in a row. `0` keeps trying to the end — use that when you want the whole disk whatever it takes. A drive that cannot read the format at all fails on every sector. |
| `--retries N` | How many times to ask again for a refused sector, 4 by default. Between attempts the head is sent out to sector 0 and back, which is what usually recovers a marginal inner track. |

Alongside the image it writes an `<image>.lost` file listing the sectors it never got.
`ensoniq_merge` reads that file, which is how it tells a sector that is genuinely blank
from one the drive refused.

At the end it crosses the lost sectors with the directory and names the files that are
cut short, under a heading that says not to use the image as it stands. A disk that reads
with no losses prints nothing of the sort.

It also notices and corrects an image that is shifted by one block, which some drives
produce.

## ensoniq_merge-CLAUDE.py

Merges several partial reads of the same floppy into one image. Read a stubborn disk three
or four times — the bad sectors are rarely the same ones twice — then merge.

```
python3 ensoniq_merge-CLAUDE.py read1.img read2.img read3.img -o good.img
```

The images may be given in any order. Where several reads have a sector, they are checked
against each other; where none does, the hole is reported.

## ensoniq_fromdsk-CLAUDE.py

Unwraps a SAMdisk container into a plain image the ASR-10 tools can read.

This is the tool for the "the images cannot be read" problem. SAMdisk writes an EDSK
container, which holds the sectors with a header in front of each track. Renaming it
`.img` does not change that — the ASR-10 sees a header where it expects a disk.

```
python3 ensoniq_fromdsk-CLAUDE.py disk.dsk disk.img       one file
python3 ensoniq_fromdsk-CLAUDE.py M:\...\Floppies         a whole folder
```

| Option | What it does |
|---|---|
| `--by-label` | Name each image after the volume label written on the disk rather than after the file it came from. |
| `--original-names` | Give the converted image the name the container had, and rename the container to `<name>-2-be-converted`. Nothing is deleted and nothing is overwritten. |
| `--size N` | Bytes per sector, 512 by default. |

On a folder it writes into a `converted` subfolder. Running it twice is safe: output that
is already correct is left alone. Two disks sharing a label get `-2`, `-3` suffixes rather
than quietly overwriting each other. A track that was never formatted is filled with
blanks and reported, so that nothing after it shifts.

## ensoniq_probe-CLAUDE.py

Looks inside one image and prints what is there: the volume label, the directory, each
file's type, size and first block, and a scan for the allocation table.

The tool to reach for first when a disk behaves oddly.

```
python3 ensoniq_probe-CLAUDE.py AD-003.img
```

| Option | What it does |
|---|---|
| `--entries N` | How many root directory entries to show. |
| `--fat-scan N` | How many blocks to scan looking for the table. |

---

# Looking at what you have

## ensoniq_catalog-CLAUDE.py

Walks a folder of images and writes `CATALOG.md`: what is on each disk, and — the useful
part — which disks each bank needs, marked as on the shelf or missing.

```
python3 ensoniq_catalog-CLAUDE.py /usr/local/lib/lv2/asr10.lv2/floppies
```

| Option | What it does |
|---|---|
| `-o FILE` | Where to write. Default is `CATALOG.md` beside the first folder. |
| `--text` | Plain text instead of markdown. |

The report also names instruments split across two disks, and lists the sequences held
inside song files, which a plain directory listing does not show.

File listings are written as fenced blocks rather than tables, because pipe tables are a
markdown extension that many readers do not render.

## ensoniq_bank-CLAUDE.py

Reads the banks on an image and prints what each one points at: the nine slots, the device
each wants (a floppy, or a SCSI ID), the disk label, and the path through that disk's
directories.

This is how you check a relink actually took.

```
python3 ensoniq_bank-CLAUDE.py 1990_disk.hd
python3 ensoniq_bank-CLAUDE.py 1990_disk.hd --floppies ../floppies
```

| Option | What it does |
|---|---|
| `--raw` | Also print each block's bytes. |
| `--floppies DIR` | Say which of the wanted disks are in that folder. |

It is also the module the other tools use to read and write bank references, so a fix here
reaches `ensoniq_relink` as well.

## ensoniq_ambiguous-CLAUDE.py

Reports the bank references that a deleted file has made ambiguous — the ones behind a
bank that loads the wrong sound or the wrong sequence.

It reads the floppies only. It writes nothing, needs no drive, and can be run at any
time, before a build or long after one.

```
python3 ensoniq_ambiguous-CLAUDE.py /usr/local/lib/lv2/asr10.lv2/floppies
```

| Option | What it does |
|---|---|
| `--all` | Also list every disk checked, not only the ones with something wrong. |

It names the disks whose numbering has shifted, then for each affected reference prints
both candidates:

```
AD-003.img  ROADS 2 BANK track 1: CLEAN GUITAR  or  ROADS KEYS 2
```

The first is what a normal build writes. If that bank plays the wrong sound, the second
is the one it wants — rebuild the drive with `--before-deletion`.

It also reports references that give the wrong sort of file, references that now point
past the end of a directory, and references wanting a disk that is not in the folder.

Where no disk has had a file deleted, it says so plainly — then no bank can be ambiguous
and a wrong sound has some other cause.

**Why this is separate from the relink.** The relink checks for ambiguity only on the
references it rewrites. Run it on a drive that is already pointing at SCSI, and there is
nothing left to rewrite, so nothing is reported. This tool works from the floppies, so it
answers whether or not the drive has been built.

## ensoniq_midi-CLAUDE.py

Pulls the sequences and songs off floppy images as standard MIDI files.

```
python3 ensoniq_midi-CLAUDE.py /usr/local/lib/lv2/asr10.lv2/floppies
```

| Option | What it does |
|---|---|
| `-o DIR` | Where to write. Default is a `midi` folder beside the images. |
| `--channels 1,2,3,4,5,6,7,8` | MIDI channel for each of the eight tracks. |

Each sequence becomes one `.mid`; a song becomes its steps played out in order. A song
with an empty step list — which is how `** SONG **` on `Suus001.img` is stored — has each
sequence it contains written separately, which is what recovers the 70-bar `SUUS 01`.

It checks itself: every sequence's ticks are compared against the bar count the file
states, and anything that does not add up is flagged rather than written out quietly.

---

# Building a SCSI drive

## ensoniq_mkdrive-CLAUDE.py

Makes a formatted, empty Ensoniq drive image, optionally with the OS on it.

```
python3 ensoniq_mkdrive-CLAUDE.py 1990_disk.hd --mb 500 --label DISK000 --os-dir ../floppies
```

| Option | What it does |
|---|---|
| `--mb N` | Size in megabytes, 128 by default. |
| `--label L` | Disk label, 7 characters. |
| `--os FILE` | A floppy image to take the OS file from. |
| `--os-dir DIR` | A floppy folder — uses the first image in it that has an OS. |
| `--replace` | Make the drive even though the file already exists, emptying it. **Unmount the drive in the machine first.** |

Without `--replace` it refuses to touch a file that is there. That refusal is worth
knowing about: a build that looks like it ran but changed nothing is usually this.

## ensoniq_copy-CLAUDE.py

Copies every floppy image in a folder into a drive image, one directory per disk.

```
python3 ensoniq_copy-CLAUDE.py ../floppies 1990_disk.hd --group --write
```

| Option | What it does |
|---|---|
| `--write` | Actually write. Without it the plan is printed and nothing changes. |
| `--group` | Put each disk inside a directory for the machine that wrote it — ASR-10, EPS-16 PLUS, EPS. **Usually needed.** |
| `--group-rule NAME=PATTERN` | Name the directories yourself instead of sorting by machine. Repeat it, most specific first, ending with a catch-all. Implies `--group`. |
| `--no-join-parts` | Keep the parts of a split file one per disk, instead of joining them into one file. |
| `--again` | Copy a floppy the drive already holds, under a new name. Without it such a disk is skipped, so each lands once. |
| `--name label` / `--name file` | Name each directory after the disk's own label (default) or after the image's file name. |

**A directory holds 39 entries, groups included.** When a group fills, the copy continues
into a second directory of the same name with a digit on the end — `USER`, then `USER2`.
A library with fifty of your own disks will produce one. To choose the split yourself
instead, give narrower rules, for example `--rule 'USER=[a-o]*' --rule 'USER2=*'`.

**Why `--group` matters.** An Ensoniq root directory holds exactly 39 entries and no more.
Flat, a drive takes 38 disks. With `--group` the root holds only the three machine names
and each of those holds 39, which is what lets a 52-disk library fit.

Split instruments — the ones saved across two disks as `PRT 1` and `PRT 2` — are joined
back into a single file by default. Leave them split and the machine asks for part 2 and
waits, which is what the `LOAD ASR-10 OS ... PRT 1` hang was.

## ensoniq_relink-CLAUDE.py

Rewrites every bank on the drive so its nine slots load from the drive itself instead of
asking for a floppy.

```
python3 ensoniq_relink-CLAUDE.py 1990_disk.hd --floppies ../floppies --id 6 --write
```

| Option | What it does |
|---|---|
| `--floppies DIR` | The folder of floppy images the banks were saved against. Required — the paths are worked out from them. |
| `--id N` | The SCSI ID the drive is mounted on, 0 to 7. **Required, and getting it wrong is silent.** |
| `--write` | Write the changes. |
| `--before-deletion` | Read file numbers as they were before a file was deleted. See below. |

**The SCSI ID.** A bank stores which device to load from. Written as 0 when the drive is
on 6, the machine looks at ID 0 — where the CD-ROM is — and shows `INSERT 1990000 - ENTER`.
Check the ID in the machine's SCSI panel and pass that number.

**Two disks with the same label.** A bank names the disk it wants by label, and labels
are not unique — `DISK000` is whatever the machine last suggested. Where a reference
asks for a file the first disk of that name does not have, the other disks of that name
are tried, and one is taken only if the file there is of the right sort for the slot.
The line printed says when this happened.

**The deleted-file problem.** An Ensoniq bank does not name the files it wants. It stores
their *positions* in the directory listing. Delete a file from a floppy and every later
file moves up one number, so a bank saved before the deletion now asks for the neighbour
of what it means. Nothing in the file says which numbering it was saved against, so this
cannot be resolved by reading — only reported.

The tool therefore does three things:

- **Checks before writing.** Every path it builds is resolved back; if it does not come
  back to the file it was built from, it refuses to write that reference and reports it.
- **Checks the sort of file.** A track slot must hold an instrument and a song slot a song
  or sequence. Where it holds the wrong sort, the pre-deletion numbering is tried instead.
- **Reports what is ambiguous.** Where a reference on a disk with deletions could mean
  either of two files and both are the right sort, both are printed:

  ```
  ROADS 2 BANK song: GUIT ON BUY  or  GOTTA GO
  ```

  The first is what was written. If that bank plays the wrong sound, the second is what it
  wants — relink with `--before-deletion` and try again.

## asr10-build-drive-CLAUDE.sh

Does the whole build in one command: format, OS, copy, relink, verify. This is the one to
run day to day.

```
./asr10-build-drive-CLAUDE.sh --new --id 6
```

| Mode | What it does |
|---|---|
| *(no mode)* | Copy into the existing drive, then relink. |
| `--new` | Make the drive first, emptying it. |
| `--dry` | Show the plan and change nothing. |
| `--relink-only` | Leave the files alone, redo the references. |

| Option | What it does |
|---|---|
| `--floppies DIR` | Folder of floppy images. |
| `--drive FILE` | The drive image. |
| `--id N` | SCSI ID. |
| `--mb N` | Size when making a new drive. |
| `--label L` | Disk label. |
| `--rule NAME=PATTERN` | Passed to the copy as `--group-rule`. Repeat it. |

**Grouping by name.** By default a disk goes in a directory named after the machine that
wrote it. To decide the directories yourself, match on the image's file name or its disk
label:

```
./asr10-build-drive-CLAUDE.sh --new --id 6 --mb 500 \
    --rule ASR10=AD* --rule 'EPS16+=ED*' --rule 'USER=*'
```

That gives a root of three directories — `ASR10`, `EPS16+` and `USER` — with every AD
disk in the first, every ED disk in the second and everything else in the third. Rules
are tried in order and the first match wins, so the catch-all goes last. Matching ignores
case. Quote any pattern containing `*` so the shell does not expand it first.

It prints a progress bar while copying and a count of references changed at the end.
`--relink-only` is the quick one: it does not touch the files, so it is safe to run again
whenever a relink fix lands.

## make-asr10-drive-CLAUDE.py

The earlier, simpler drive maker: formats a drive, puts the OS on, and optionally copies
the floppy folder in one go. Superseded by `asr10-build-drive-CLAUDE.sh`, which also does
the relink. Kept because it is useful on its own.

```
python3 make-asr10-drive-CLAUDE.py ../floppies ../scsi --name 1990_disk --mb 500 --copy
```

| Option | What it does |
|---|---|
| `--name N` | The drive's name; `.hd` is added if no extension is given. |
| `--mb N` | Size in megabytes, 50 to 2048. |
| `--label L` | The 7-character label. Taken from the name by default. |
| `--copy` | Also copy the whole floppy folder onto it once made. |

The OS goes on first and the library second, never the other way round.

---

# The Windows batch files

Wrappers for a Windows PC, so there is nothing to type. Each one downloads or expects the
matching `.py` beside it — the `.bat` on its own does nothing.

| File | What it does |
|---|---|
| `read-ensoniq-CLAUDE.bat` | Reads floppies and leaves plain `.img` files. Containers are moved into `containers\`. Works on Windows 2000 through 11, with SAMdisk and fdrawcmd.sys. |
| `convert-ensoniq-CLAUDE.bat` | Converts disks already read into plain images. Needs no SAMdisk. |
| `catalog-ensoniq-CLAUDE.bat` | Catalogues a folder of images. |
| `midi-ensoniq-CLAUDE.bat` | Pulls the sequences and songs out as MIDI. |

All four take a folder, or run on the folder they sit in when double-clicked:

```
read-ensoniq-CLAUDE.bat                      insert a disk, press Enter, repeat
read-ensoniq-CLAUDE.bat AD-003               read one disk, saved as AD-003.img
read-ensoniq-CLAUDE.bat AD-003 b:            the same, from drive B:
catalog-ensoniq-CLAUDE.bat M:\...\Floppies   that folder
```

They are stored with Windows line endings, pinned by `.gitattributes` — `cmd.exe`
mis-parses a `goto` label in a file with Unix endings, which looks exactly like the batch
doing nothing at all.

---

# How the tools fit together

`ensoniq_copy` and `ensoniq_bank` are libraries as well as commands. `ensoniq_relink`
loads both and uses their directory walking and bank reading rather than having its own,
so a fix in either reaches the relink too. `ensoniq_catalog` and `ensoniq_midi` use the
same directory walker.

Every tool guards against `SIGPIPE`, so piping into `head` ends quietly instead of raising
`BrokenPipeError`.

## Tests

```
python3 ../internal_tools/test_ensoniq_copy-CLAUDE.py
python3 ../internal_tools/test_ensoniq_bank-CLAUDE.py
python3 ../internal_tools/test_ensoniq_relink-CLAUDE.py
python3 ../internal_tools/test_tools_run-CLAUDE.py
```

Each prints `all passed` or the first failure. They build small synthetic disks rather than
needing the real library, including the awkward cases: a split file across two disks, a
disk with a deleted entry, a full root directory.

---

# Things that bite

| Symptom | Cause |
|---|---|
| `INSERT 1990000 - ENTER` | Wrong `--id`. The drive is on SCSI 6. |
| Bank still asks for a floppy | Copy ran after the relink, or the relink never ran. |
| `LOAD ... PRT 1` hangs | Split file not joined. Do not pass `--no-join-parts`. |
| Build "ran" but nothing changed | `ensoniq_mkdrive` refused an existing file. Use `--replace`. |
| Root directory full | 39 entries is the hard limit. Use `--group`. |
| Bank plays the wrong sound | Deleted-file numbering. Run `ensoniq_ambiguous`, then rebuild with `--before-deletion`. |
| Image "cannot be read" by the ASR-10 | It is a SAMdisk container, not a plain image. Run `ensoniq_fromdsk`. |
| Disks missing from the drive after a build | A group hit 39 entries. The copy now continues into `USER2`; check the end of its output for anything it could not place. |
| `wants file N of M` | The reference points past the end of that disk's directory: either two disks share the label and it means the other one, or files were deleted and their entries cleared. |
| A disk is on the drive but its banks still ask for floppies | Its label is in lower case and the directory is upper case, or the disk was renamed by `--again`. Both are handled now; an older relink is not. |
| `curl` fetches an old version of a tool | GitHub's raw service caches per edge location for a few minutes. Fetch by commit hash instead of branch name, or `git pull` a clone. |
| Batch file does nothing | The `.py` files are not beside it, or the `.bat` has Unix line endings. |

# What cannot be fixed

Sixteen bank references on the current drive point at disks that are not in the library:
`DRUM002`, `ST 002`, `OLGA110`, `GL 014`, `eps17`, `DISK025`, `OLGA031`. They are left
pointing at a floppy, which is honest — the machine will ask for a disk that does not
exist, rather than loading the wrong sound.

`britt_007` is a separate case. It holds one file, which is its own bank, so there is
nothing on it for the bank to point at.
