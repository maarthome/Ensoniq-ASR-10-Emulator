# Reading Ensoniq Floppy Disks on a PC

*EPS, EPS-16 Plus and ASR-10 disks — Windows XP and later*

An Ensoniq high density disk holds 1600 KB in 20 sectors a track, where a PC disk holds
18. A USB floppy drive cannot read that, whatever software you put on top: its controller
chip only ever speaks PC format and the disk comes back as unreadable medium. A drive
plugged into a motherboard's floppy port is a different matter, because a real floppy disk
controller can be told how many sectors a track has. That is the whole difference, and the
reason this procedure needs an older PC.

## 1. What you need

| File | What it is | Where from |
| --- | --- | --- |
| `FdInstall.exe` | The fdrawcmd.sys driver, version 1.0.1.11. Lets software reach the floppy controller directly. Nothing works without it. | https://simonowen.com/fdrawcmd/FdInstall.exe |
| `SAMdisk3812.zip` | SAMdisk 3.8.12, the reader. Windows 2000 or later. | https://simonowen.com/samdisk/SAMdisk3812.zip |
| `read-ensoniq-CLAUDE.bat` | The script that drives SAMdisk and checks the result. | the `tools/` folder of this repo |

A PC with a 3.5-inch drive on the motherboard's floppy port. An internal laptop drive
counts. A USB drive does not, and no software makes it count.

## 2. Prepare a USB stick on a current machine

Windows XP will not negotiate TLS with most sites now, so it cannot download these itself.
Fetch all three on a current machine and copy them to a USB stick.

To check the two downloads survived the trip, their SHA-256 sums are:

```
76ef73ffb9bca0f6ad3d196b1de02dfe0d9e2d0ff5c0db4bcf3f0c259bf6646e  FdInstall.exe
1d55bb9307f48ce6288f75d6d9744ac2993898120cf3f7bcffaa6c7689387596  SAMdisk3812.zip
```

## 3. Install on the old PC

- Run `FdInstall.exe` and reboot. The driver only loads at startup.
- Make a folder, for example `C:\ensoniq`.
- Unzip `SAMdisk3812.zip` into it, so `SAMdisk.exe` sits there.
- Copy `read-ensoniq-CLAUDE.bat` into the same folder.

If the laptop has two floppy drives, or the drive shows as `B:`, note the letter — the
script takes it as a second argument and assumes `A:` otherwise.

## 4. Read the disks

For a whole stack, run it with no arguments. It asks for a name, reads that disk, then
asks again, until you press Enter on an empty name.

```bat
cd C:\ensoniq
read-ensoniq-CLAUDE.bat
```

Put a disk in, press Enter, and it is read and unwrapped into a plain image in one go.
With `ensoniq_fromdsk-CLAUDE.py` next to the batch and Python installed, you do not even
type a name: each image is called after the disk's own volume label. Type `q` to stop.

For a single disk, give the name, and optionally the drive letter:

```bat
read-ensoniq-CLAUDE.bat AD-003
read-ensoniq-CLAUDE.bat AD-003 b:
```

Each disk is read in two passes. The first probes every track to find how many sectors it
actually holds and writes a `.dsk` file, which records per-track detail including any
sector that gave trouble. The second flattens that into a plain `.img` that the ASR-10
tools read. Both files are kept. A disk takes a minute or two, and noise from the drive is
normal.

### If you end up with a .dsk

SAMdisk writes its own container by default, and a file that starts with the words
`EXTENDED CPC DSK File` is that, not a plain image — renaming it to `.img` changes
nothing. It is the right thing to read into, because it records what was found on every
track, but the ASR-10 tools want plain sectors. Unwrap it on the Pi or any machine with
Python:

```bash
python3 ensoniq_fromdsk-CLAUDE.py CEES.dsk CEES.img
```

That reports the geometry it found, names any sector the controller flagged, and says
whether the result is a whole disk and what the volume is called.

For a folder full of them, give it the folder. There is a batch that does nothing else,
so you can double-click it or point it at a folder — and because converting needs no
floppy drive, it runs on whichever machine holds the images, with no SAMdisk and no
driver:

```bat
convert-ensoniq-CLAUDE.bat
convert-ensoniq-CLAUDE.bat M:\Hardware\Ensoniq\Floppies
```

The reading batch does the same job with `read-ensoniq-CLAUDE.bat /convert`.

Files are picked by what is inside them rather than by their name, so a container that
somebody renamed to `.img` is still found, and an image that is already plain sectors is
left alone.

Run it over the same folder twice and it leaves the images it already made alone rather
than piling up copies. Two disks that share a label get `-2`, `-3` and so on, so nothing
is ever overwritten.

## 5. Check the result before trusting it

The script checks the image size for you, because a short read is dangerous: the volume
block, the directory and the first files all sit at the start of the disk, so a truncated
image still mounts and lists correctly while a sample near the end is cut in half.

| Size of the `.img` | What it means |
| --- | --- |
| 1,638,400 bytes | A whole ASR-10 high density disk: 1600 KB, 3200 sectors. Good. |
| 819,200 bytes | A whole EPS double density disk: 800 KB, 1600 sectors. Good. |
| anything else | Tracks were missed. Read the disk again and keep both tries. |

Two tries of a marginal disk usually fail in different places, so each holds blocks the
other lost. Combine them:

```bash
python3 ensoniq_merge-CLAUDE.py try1.img try2.img -o AD-003.img
```

The merge reports what each try managed on its own against the merged total, so you can
judge whether another pass is worth it, and names any file still short.

## 6. Back on the Pi

Copy the `.img` files over, then nothing changes from the usual routine:

```bash
cd ~/git/maarthome/Ensoniq-ASR-10-Emulator/tools
python3 ensoniq_probe-CLAUDE.py ~/floppies/AD-003.img
python3 ensoniq_copy-CLAUDE.py ~/floppies NEWDRIVE.hd --write
python3 ensoniq_relink-CLAUDE.py NEWDRIVE.hd --id 0 --write
```

The copy puts one directory on the drive per floppy, joins instruments that were split
across two disks into one file, and the relink rewrites the bank references so banks load
from the drive instead of asking for floppies.

## 7. If it will not read

| What you see | Usually means |
| --- | --- |
| SAMdisk is not on the PATH | `SAMdisk.exe` is not in the folder you ran the script from. |
| Every sector fails | fdrawcmd.sys is not installed, or the machine was not rebooted after installing it, or the drive is a USB one. |
| Reads but the size is wrong | Worn or dirty disk. Try again; keep each try and merge them. |
| Drive not found | The floppy drive is disabled in the BIOS, or it is on `B:` rather than `A:`. |

If SAMdisk balks at a particular disk, two other programs do the same job on Windows XP
and are worth trying: **OmniFlop**, which has Ensoniq formats built in, and **epslin**,
which is open source and written specifically for these disks.

## Appendix: the disk format

Useful if you ever have to configure a tool by hand — a floppy emulator, say.

| Property | ASR-10 high density |
| --- | --- |
| Encoding | MFM, 250 kbit/s, 300 rpm |
| Cylinders / heads | 80 / 2 |
| Sectors per track | 20, numbered from 0 (a PC disk has 18, numbered from 1) |
| Sector size | 512 bytes |
| Total | 3200 sectors, 1,638,400 bytes |
| EPS double density | 10 sectors a track, 1600 sectors, 819,200 bytes |

Inside the volume, block 1 carries the ID mark at offset 0x26 and the seven-character disk
label just before it, block 2 the OS block, blocks 3 and 4 the root directory of 39 entries
of 26 bytes each, and the file allocation table starts at block 5.

---

*Scripts referred to here live in the `tools` folder of
[maarthome/Ensoniq-ASR-10-Emulator](https://github.com/maarthome/Ensoniq-ASR-10-Emulator),
branch `My_Changes`.*
