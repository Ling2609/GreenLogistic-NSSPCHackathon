#!/bin/sh
# Saves the database once at start and then every night at 2 am Malaysia time, into /backups.
# Copies older than BACKUP_KEEP_DAYS are removed, but only after a new one has been written.
KEEP=${BACKUP_KEEP_DAYS:-14}
export TZ=MYT-8

while :; do
  file=/backups/greenlogistics-$(date +%F).dump
  if pg_dump -Fc -f "$file.part" && pg_restore --list "$file.part" > /dev/null && mv "$file.part" "$file"; then
    echo "Saved $file"
    find /backups -name 'greenlogistics-*.dump' -mtime "+$KEEP" -delete
    now=$(( $(date +%s) + 8 * 3600 ))
    pause=$(( (2 * 3600 - now % 86400 + 86400) % 86400 ))
    [ "$pause" -lt 60 ] && pause=86400
  else
    echo "Backup failed. Trying again in 10 minutes." >&2
    rm -f "$file.part"
    pause=600
  fi
  sleep "$pause" &
  trap 'kill $!; exit 0' TERM INT
  wait $!
done
