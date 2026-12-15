#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
DESTDIR=${WSL_BACKUP_DESTDIR:-${DESTDIR:-}}

usage() {
  cat <<'EOF'
Usage: ./scripts/wsl-backup/setup.sh

Install or update the Linux Restic home-backup tools and systemd units. Existing
repositories, credentials, snapshots, and home.conf are preserved. Setup installs
the scheduler and units without enabling the timer.
EOF
}

require_command() {
  local command_name=$1 message=$2
  if [[ "$command_name" == */* ]]; then
    [[ -x "$command_name" ]] || { echo "$message" >&2; exit 1; }
  else
    command -v "$command_name" >/dev/null 2>&1 || { echo "$message" >&2; exit 1; }
  fi
}

while (($#)); do
  case "$1" in
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown argument: $1" >&2; usage >&2; exit 2 ;;
  esac
done

if [[ -n "$DESTDIR" ]]; then
  privilege=()
  ownership=()
else
  require_command sudo "sudo is required"
  privilege=(sudo)
  ownership=(-o root -g root)
fi

DESTDIR=$DESTDIR "$SCRIPT_DIR/home/install.sh"
"${privilege[@]}" install -d "${ownership[@]}" -m 755 "$DESTDIR/usr/local/bin"
"${privilege[@]}" install "${ownership[@]}" -m 755 "$SCRIPT_DIR/wsl-backup" "$DESTDIR/usr/local/bin/wsl-backup"

cat >&2 <<'EOF'
The Linux systemd timer was installed but not enabled.
EOF

cat <<'EOF'
WSL home backup tools installed.
Run: wsl-backup status
Reference: scripts/wsl-backup/README.md
EOF
