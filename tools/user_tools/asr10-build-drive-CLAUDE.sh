#!/usr/bin/env bash
# Builds an ASR-10 SCSI drive image from a folder of floppy images: formats it, puts the
# OS on, copies every floppy in, and rewrites the banks so they load from the drive
# instead of asking for floppies.
#
#   ./asr10-build-drive-CLAUDE.sh                 copy into the drive, then relink
#   ./asr10-build-drive-CLAUDE.sh --new           make the drive first, emptying it
#   ./asr10-build-drive-CLAUDE.sh --dry           show the plan, change nothing
#   ./asr10-build-drive-CLAUDE.sh --relink-only   leave the files, redo the references
#
#   --rule NAME=PATTERN   put matching disks in a directory called NAME instead of
#                         sorting by machine. Repeat it, most specific first, and end
#                         with a catch-all:
#                           --rule ASR10=AD* --rule EPS16+=ED* --rule USER=*
#
#   --again               copy a disk whose name another disk already took, under a
#                         modified name, instead of skipping it. Two different floppies
#                         can carry the same label; without this the second never lands.
#
# The relink must come after the copy, every time. Copying writes banks exactly as they
# were on the floppies, each still asking for a floppy; the relink is what points them at
# the drive. Run a copy after a relink and the disks it adds are back to asking.
set -u -o pipefail

FLOPPIES=/usr/local/lib/lv2/asr10.lv2/floppies
DRIVE=/usr/local/lib/lv2/asr10.lv2/scsi/1990_disk.hd
SCSI_ID=0
MB=250
LABEL=1990000
NEW=no
DRY=no
RELINK_ONLY=no
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)

RULES=()
AGAIN=()
while [ $# -gt 0 ]; do
  case "$1" in
    --floppies) FLOPPIES=$2; shift 2 ;;
    --drive)    DRIVE=$2;    shift 2 ;;
    --id)       SCSI_ID=$2;  shift 2 ;;
    --mb)       MB=$2;       shift 2 ;;
    --label)    LABEL=$2;    shift 2 ;;
    --new)      NEW=yes;     shift ;;
    --dry)      DRY=yes;     shift ;;
    --relink-only) RELINK_ONLY=yes; shift ;;
    --rule)     RULES+=(--group-rule "$2"); shift 2 ;;
    --again)    AGAIN=(--again); shift ;;
    -h|--help) awk 'NR>1 && /^#/{sub(/^# ?/,""); print; next} NR>1{exit}' "$0"; exit 0 ;;
    *) echo "unknown option: $1 (try --help)"; exit 2 ;;
  esac
done

say()  { printf '\n\033[1m%s\033[0m\n' "$*"; }
note() { printf '   %s\n' "$*"; }
die()  { printf '\n!! %s\n' "$*" >&2; exit 1; }

# A bar that fills as the copy names each floppy, so a long run does not look stuck.
bar() {
  local total=$1 n=0 width=40 line filled
  while IFS= read -r line; do
    # Exactly two spaces then a name: the copy indents a floppy that way and indents
    # everything else further, so a looser match counted lines from the duplicates list
    # too and the bar ran past the total.
    case "$line" in
      "  "[!\ ]*.img|"  "[!\ ]*.IMG|"  "[!\ ]*.eda|"  "[!\ ]*.EDA)
        n=$((n+1))
        filled=$(( n * width / (total>0?total:1) ))
        if [ -t 1 ]; then
          printf '\r   [%-*s] %d/%d  %s\033[K' "$width" \
                 "$(printf '%0.s#' $(seq 1 $((filled>0?filled:1))))" \
                 "$n" "$total" "$(echo "$line" | sed 's/^ *//')"
        else
          printf '   %d/%d  %s\n' "$n" "$total" "$(echo "$line" | sed 's/^ *//')"
        fi
        ;;
      *) printf '%s\n' "$line" >> "$LOG" ;;
    esac
  done
  [ -t 1 ] && printf '\r\033[K'
  return 0
}

for t in ensoniq_copy-CLAUDE.py ensoniq_relink-CLAUDE.py ensoniq_bank-CLAUDE.py \
         ensoniq_probe-CLAUDE.py ensoniq_mkdrive-CLAUDE.py; do
  [ -f "$HERE/$t" ] || die "$t is not next to this script, in $HERE"
done
[ -d "$FLOPPIES" ] || die "no floppy folder at $FLOPPIES"
command -v python3 >/dev/null || die "python3 is not installed"

COUNT=$(find "$FLOPPIES" -maxdepth 1 -type f \( -iname '*.img' -o -iname '*.eda' \) | wc -l)
LOG=$(mktemp); trap 'rm -f "$LOG"' EXIT

say "ASR-10 drive build"
note "floppies : $FLOPPIES  ($COUNT images)"
note "drive    : $DRIVE"
note "SCSI ID  : $SCSI_ID   (the banks are written to load from this ID)"
[ "$DRY" = yes ] && note "DRY RUN  : nothing will be written"
echo
note "Unmount the drive in the ASR-10 before going on, or it may be written to"
note "while this changes it."

STEPS=3; [ "$NEW" = yes ] && STEPS=4; [ "$RELINK_ONLY" = yes ] && STEPS=2
STEP=0

if [ "$NEW" = yes ] && [ "$RELINK_ONLY" = no ]; then
  STEP=$((STEP+1))
  say "Step $STEP of $STEPS: formatting the drive and putting the OS on it"
  note "$MB MB, label $LABEL. This empties $DRIVE."
  if [ "$DRY" = yes ]; then
    note "(dry run, skipped)"
  else
    # No floppy in the folder carries an OS on some libraries. The drive is still worth
    # making - the machine can put the OS on itself with COPY OS TO SCSI DRIVE - so this
    # falls back rather than stopping, and says what is missing.
    if ! python3 "$HERE/ensoniq_mkdrive-CLAUDE.py" "$DRIVE" --mb "$MB" --label "$LABEL" \
                 --os-dir "$FLOPPIES" --replace 2>"$LOG"; then
      if grep -q "holds an OS file" "$LOG"; then
        note "No floppy here carries the OS, so the drive is made without it."
        python3 "$HERE/ensoniq_mkdrive-CLAUDE.py" "$DRIVE" --mb "$MB" --label "$LABEL" \
                --replace || die "could not make the drive"
        note "Put the OS on from the machine: COMMAND, SYSTEM-MIDI, COPY OS TO SCSI DRIVE."
      else
        cat "$LOG" >&2
        die "could not make the drive"
      fi
    fi
  fi
fi

# On a dry run with --new the format was skipped, so the drive is legitimately absent:
# say what would happen rather than failing. Without --new an absent drive is a real stop.
if [ ! -f "$DRIVE" ]; then
  if [ "$DRY" = yes ] && [ "$NEW" = yes ]; then
    note "The drive does not exist yet. A real run would make it first, then copy"
    note "the floppies in and point the banks at it. Nothing further to show."
    exit 0
  fi
  die "no drive at $DRIVE - run again with --new to make one"
fi

if [ "$RELINK_ONLY" = no ]; then
  STEP=$((STEP+1))
  say "Step $STEP of $STEPS: copying the floppies onto the drive"
  note "One directory per floppy, grouped by the machine that wrote it, so the root's"
  note "39 entries are not the limit. Instruments split over two disks are joined."
  echo
  if [ "$DRY" = yes ]; then
    python3 "$HERE/ensoniq_copy-CLAUDE.py" "$FLOPPIES" "$DRIVE" --group "${RULES[@]}" "${AGAIN[@]}" | tail -25
  else
    python3 "$HERE/ensoniq_copy-CLAUDE.py" "$FLOPPIES" "$DRIVE" --group "${RULES[@]}" "${AGAIN[@]}" --write | bar "$COUNT"
    tail -4 "$LOG" | sed 's/^/   /'
  fi
fi

STEP=$((STEP+1))
say "Step $STEP of $STEPS: pointing the banks at the drive"
note "Every reference that named a floppy is rewritten to SCSI $SCSI_ID and the file's"
note "place on the drive. This is the step that stops the machine asking for floppies."
echo
if [ "$DRY" = yes ]; then
  python3 "$HERE/ensoniq_relink-CLAUDE.py" "$DRIVE" --floppies "$FLOPPIES" --id "$SCSI_ID" \
    | tail -20
else
  python3 "$HERE/ensoniq_relink-CLAUDE.py" "$DRIVE" --floppies "$FLOPPIES" --id "$SCSI_ID" \
          --write > "$LOG" 2>&1 || die "the relink failed - see the output above"
  grep -E "^(changed|would change)|^Files have been deleted|^Deleting|^the file|^been put|^numbering|^was meant" "$LOG" | sed 's/^/   /'
  grep -cE "not in the folder|wants file|not a directory|is not in" "$LOG" \
    | xargs -I{} echo "   {} reference(s) left alone - the disk they want is not here"
fi

STEP=$((STEP+1))
say "Step $STEP of $STEPS: checking the result"
python3 "$HERE/ensoniq_probe-CLAUDE.py" "$DRIVE" | sed -n '2,4p' | sed 's/^/   /'
python3 "$HERE/ensoniq_bank-CLAUDE.py" "$DRIVE" > "$LOG" 2>&1
note "$(grep -c '^bank ' "$LOG") bank(s) on the drive"
note "$(grep -c "SCSI $SCSI_ID" "$LOG") reference(s) now load from SCSI $SCSI_ID"

say "Done"
if [ "$DRY" = yes ]; then
  note "That was a dry run. Run again without --dry to write it."
else
  note "Mount $(basename "$DRIVE") on SCSI $SCSI_ID in the ASR-10 and load a bank."
  note "A reference still on floppy wants a disk that is not in your collection."
fi
