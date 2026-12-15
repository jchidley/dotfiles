#!/bin/bash
set -euo pipefail

script_dir=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
repo_dir=$(cd "$script_dir/../.." && pwd)
repo_path=$(wslpath -w "$repo_dir")
test_path=$(wslpath -w "$script_dir")
command -v pwsh.exe >/dev/null 2>&1 || { echo "PowerShell 7 (pwsh.exe) is required" >&2; exit 1; }
{ cat "$script_dir/test-ak-profile.ps1"; printf '\n'; } |
WSLENV="${WSLENV:+$WSLENV:}DOTFILES_REPO_ROOT:DOTFILES_TEST_DIR" \
DOTFILES_REPO_ROOT="$repo_path" DOTFILES_TEST_DIR="$test_path" \
pwsh.exe -NoLogo -NoProfile -NonInteractive -Command -
