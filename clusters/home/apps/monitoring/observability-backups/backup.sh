#!/bin/sh
set -eu

: "${BACKUP_KIND:?}"
: "${BACKUP_ID:?}"
: "${GARAGE_BUCKET:?}"
WORK_DIR=${WORK_DIR:-/work}

case "$BACKUP_KIND" in metrics|logs) ;; *) echo 'Invalid backup kind' >&2; exit 1 ;; esac
if [ "${#BACKUP_ID}" -gt 63 ] || ! printf '%s\n' "$BACKUP_ID" | grep -Eq "^${BACKUP_KIND}-backup-[0-9]+$"; then
    echo 'Invalid backup run ID' >&2
    exit 1
fi
case "$BACKUP_ID" in *'
'*|*'/'*) echo 'Invalid backup run ID' >&2; exit 1 ;; esac
case "$GARAGE_BUCKET" in *[!a-z0-9.-]*) echo 'Invalid Garage bucket name' >&2; exit 1 ;; esac
if [ "${#GARAGE_BUCKET}" -lt 3 ] || [ "${#GARAGE_BUCKET}" -gt 63 ] || ! printf '%s\n' "$GARAGE_BUCKET" | grep -Eq '^[a-z0-9][a-z0-9.-]*[a-z0-9]$'; then
    echo 'Invalid Garage bucket name' >&2
    exit 1
fi

base="garage:${GARAGE_BUCKET}/${BACKUP_KIND}"
destination="${base}/${BACKUP_ID}"
if [ "$BACKUP_KIND" = logs ]; then
    test -s "$WORK_DIR/paths.tsv"
    tab=$(printf '\t')
    while IFS="$tab" read -r source partition; do
        rclone copy "$source" "$destination/partitions/$partition"
    done < "$WORK_DIR/paths.tsv"
    rclone copyto "$WORK_DIR/manifest.json" "$destination/manifest.json"
else
    # vmbackup is the preceding init container; only its successful exit gets here.
    printf '{"schema_version":1,"kind":"metrics","run_id":"%s"}\n' "$BACKUP_ID" \
        | rclone rcat "$destination/manifest.json"
fi

# Commit the set only after every data/manifest upload has succeeded.
printf 'complete\n' | rclone rcat "$destination/_SUCCESS"
rclone lsf "$base" --dirs-only > "$WORK_DIR/candidates.txt"
sort -t- -k3,3nr "$WORK_DIR/candidates.txt" > "$WORK_DIR/sorted.txt"
completed=0
current_id=${BACKUP_ID##*-}
while IFS= read -r entry; do
    id=${entry%/}
    if ! printf '%s\n' "$id" | grep -Eq "^${BACKUP_KIND}-backup-[0-9]+$"; then
        continue
    fi
    if rclone cat "$base/$id/_SUCCESS" > /dev/null 2>&1; then
        completed=$((completed + 1))
        if [ "$completed" -gt 7 ] && [ "$id" != "$BACKUP_ID" ]; then
            rclone purge "$base/$id"
        fi
    elif [ "$id" != "$BACKUP_ID" ] && [ "${id##*-}" -lt "$current_id" ]; then
        # Failed runs leave partial sets; drop those older than this run.
        rclone purge "$base/$id"
    fi
done < "$WORK_DIR/sorted.txt"
