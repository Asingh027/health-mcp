#!/bin/sh
# Remove stale SQLite WAL/SHM files before startup.
#
# Docker Desktop on Windows maps host NTFS paths via WSL2 DrvFS, which
# doesn't support the mmap() call SQLite needs for WAL shared-memory
# (.db-shm).  If a prior session left behind a .db-shm / .db-wal pair,
# SQLite will fail to open the database.
#
# Safety: we only delete the WAL file if it is 0 bytes — that means all
# data has already been checkpointed into the main .db file and it is safe
# to discard the journal.  A non-empty WAL (unfinished transactions) is
# left untouched so no data is ever lost.
#
# Note: if the rm fails (e.g. Windows NTFS ACL restriction), a warning is
# printed and we continue.  In that case, delete the files from Windows
# Explorer or PowerShell before starting the stack — see README migration.

DB_PATH="${HEALTH_DB_PATH:-/data/health.db}"
WAL="${DB_PATH}-wal"
SHM="${DB_PATH}-shm"

if [ -f "$WAL" ] && [ "$(wc -c < "$WAL")" -eq 0 ]; then
    echo "[entrypoint] Removing empty WAL/SHM files for $DB_PATH"
    if rm -f "$WAL" "$SHM" 2>/dev/null; then
        echo "[entrypoint] WAL/SHM removed successfully"
    else
        echo "[entrypoint] WARNING: could not remove WAL/SHM (Windows NTFS ACL)."
        echo "[entrypoint] Delete these files from Windows before starting if DB fails:"
        echo "[entrypoint]   $WAL"
        echo "[entrypoint]   $SHM"
    fi
fi

exec "$@"
