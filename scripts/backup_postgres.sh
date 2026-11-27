#!/usr/bin/env bash
set -euo pipefail
umask 077
exec python3 "$(dirname "$0")/postgres_recovery.py" backup "${BACKUP_DIR:-backups}"
