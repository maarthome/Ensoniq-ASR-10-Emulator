#!/usr/bin/env bash
# Makes a formatted ASR-10 SCSI drive image with the OS on it, asking for the name and the
# size. The OS always goes on: a drive without one cannot boot the machine, and putting it
# there afterwards costs root slot 0 - COPY OS TO SCSI DRIVE takes that slot and overwrites
# whatever directory is in it.
#
#   ./make-asr10-drive-CLAUDE.sh                 asks for the name and the size
#   ./make-asr10-drive-CLAUDE.sh NEWDRIVE 150    without asking
#   ./make-asr10-drive-CLAUDE.sh -?              what the options are
#
# Run it on the device that holds the drives. It finds the plug-in's own scsi and floppies
# folders, and takes the OS from the first floppy image that carries one.
set -u

SELF=$(cd "$(dirname "$0")" && pwd)
MK=""
for d in "$SELF" "$HOME" "$SELF/tools"; do
    [ -f "$d/ensoniq_mkdrive-CLAUDE.py" ] && { MK="$d/ensoniq_mkdrive-CLAUDE.py"; break; }
done

usage() {
    cat <<EOF
Makes a formatted ASR-10 SCSI drive image with the OS on it.

  $(basename "$0") [NAME [SIZE_MB]]

  NAME       the drive's name; .hd is added if no extension is given (default NEWDRIVE)
  SIZE_MB    50 to 2048 (default 150; a whole 26-disk floppy library is about 30 MB)
  -?, -h     this text

  --bundle DIR   the plug-in folder to work in, if it is not found by itself
  --label L      the 7-character disk label (default: the name, uppercased)

The bundle folders looked for, in order:
EOF
    for b in "${BUNDLES[@]}"; do echo "  $b"; done
    cat <<EOF

The drive is formatted as it is made - the same system blocks as SCSI > Create Formatted
Drive - and the OS is copied into its root. Whether the machine boots from a drive whose
OS arrived as a file copy is for the machine to say; if it will not, format it with the
ASR-10's own FORMAT SCSI DRIVE, which offers COPY OS TO SCSI DRIVE after.

Put the OS on first and the library second, never the other way round.
EOF
}

BUNDLES=("$HOME/.lv2/asr10.lv2" "/usr/local/lib/lv2/asr10.lv2" "/usr/lib/lv2/asr10.lv2" \
         "$HOME/.lv2/asr10.lv2" "$SELF/..")

BUNDLE=""
LABEL=""
ARGS=()
while [ $# -gt 0 ]; do
    case "$1" in
        -\?|-h|--help) usage; exit 0 ;;
        --bundle) BUNDLE="${2:-}"; shift 2 || exit 1 ;;
        --label)  LABEL="${2:-}";  shift 2 || exit 1 ;;
        -*) echo "Unknown option: $1 (-? for help)" >&2; exit 1 ;;
        *) ARGS+=("$1"); shift ;;
    esac
done

[ -n "$MK" ] || { echo "ensoniq_mkdrive-CLAUDE.py is not next to this script or in $HOME" >&2; exit 1; }

if [ -z "$BUNDLE" ]; then
    for b in "${BUNDLES[@]}"; do
        if [ -d "$b/scsi" ] && [ -d "$b/floppies" ]; then BUNDLE="$b"; break; fi
    done
fi
if [ -z "$BUNDLE" ]; then
    echo "No plug-in folder with scsi and floppies in it was found. Give one with --bundle." >&2
    exit 1
fi
SCSI="$BUNDLE/scsi"
FLOPPIES="$BUNDLE/floppies"
echo "drives   : $SCSI"
echo "floppies : $FLOPPIES"

NAME="${ARGS[0]:-}"
SIZE="${ARGS[1]:-}"
if [ -z "$NAME" ]; then
    printf 'Name of the new drive [NEWDRIVE]: '
    read -r NAME
    [ -n "$NAME" ] || NAME=NEWDRIVE
fi
case "$NAME" in *.*) ;; *) NAME="$NAME.hd" ;; esac       # always a hard disk, and the name says so

if [ -z "$SIZE" ]; then
    printf 'Size in MB, 50 to 2048 [150]: '
    read -r SIZE
    [ -n "$SIZE" ] || SIZE=150
fi
case "$SIZE" in ''|*[!0-9]*) echo "The size must be a whole number of MB" >&2; exit 1 ;; esac
if [ "$SIZE" -lt 50 ] || [ "$SIZE" -gt 2048 ]; then
    echo "The size must be between 50 and 2048 MB" >&2; exit 1
fi

if [ -z "$LABEL" ]; then
    LABEL=$(basename "$NAME" | sed 's/\.[^.]*$//' | tr '[:lower:]' '[:upper:]' | cut -c1-7)
fi

TARGET="$SCSI/$NAME"
if [ -e "$TARGET" ]; then
    echo "$TARGET already exists - delete or rename it first" >&2
    exit 1
fi

echo
python3 "$MK" "$TARGET" --mb "$SIZE" --label "$LABEL" --os-dir "$FLOPPIES" || exit 1
echo
echo "Mount it from the SCSI page. To put a floppy library on it:"
echo "  python3 $(dirname "$MK")/ensoniq_copy-CLAUDE.py \"$FLOPPIES\" \"$TARGET\" --write"
