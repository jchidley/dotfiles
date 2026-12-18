#!/usr/bin/env bash
set -euo pipefail

ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
TMP=$(mktemp -d "${TMPDIR:-/tmp}/wsl-backup-shell-test.XXXXXX")
trap 'rm -rf "$TMP"' EXIT
FAKEBIN=$TMP/bin
CALL_LOG=$TMP/calls.log
mkdir -p "$FAKEBIN"
: > "$CALL_LOG"
export CALL_LOG

fail() { echo "ASSERTION FAILED: $*" >&2; exit 1; }
assert_file() { [[ -f "$1" ]] || fail "missing file: $1"; }
assert_log() { grep -F -- "$1" "$CALL_LOG" >/dev/null || fail "log does not contain: $1"; }

for name in restic sqlite3; do
  cat > "$FAKEBIN/$name" <<'FAKE'
#!/usr/bin/env bash
exit 0
FAKE
  chmod +x "$FAKEBIN/$name"
done

# Installation is isolated under DESTDIR and does not require sudo.
install_root=$TMP/install
PATH="$FAKEBIN:$PATH" WSL_BACKUP_DESTDIR=$install_root \
  "$ROOT/setup.sh" >/dev/null 2> "$TMP/setup-warning"
assert_file "$install_root/usr/local/bin/wsl-backup"
assert_file "$install_root/usr/local/sbin/backup-wsl-home"
assert_file "$install_root/usr/local/sbin/restic-home-password"
assert_file "$install_root/usr/local/sbin/test-restic-recovery-password"
assert_file "$install_root/etc/restic/home.conf"
assert_file "$install_root/usr/local/sbin/wsl-home-scheduler"
assert_file "$install_root/etc/systemd/system/wsl-home-scheduler.service"
assert_file "$install_root/etc/systemd/system/wsl-home-scheduler.timer"
grep -Fxq 'OnBootSec=2min' "$install_root/etc/systemd/system/wsl-home-scheduler.timer" ||
  fail 'installed timer lost its natural-startup opportunity'
grep -Fxq 'OnUnitActiveSec=2h' "$install_root/etc/systemd/system/wsl-home-scheduler.timer" ||
  fail 'installed timer drifted from the selected two-hour cadence'
grep -Fxq 'MAX_SNAPSHOT_AGE_SECONDS=10800' "$install_root/etc/restic/home.conf" ||
  fail 'installed configuration drifted from the selected three-hour freshness limit'
grep -F 'unset RESTIC_PASSWORD RESTIC_PASSWORD_FILE RESTIC_PASSWORD_COMMAND' \
  "$ROOT/home/test-restic-recovery-password" >/dev/null || fail 'recovery tester permits runtime credential fallback'
grep -F -- '--password-file /dev/fd/3' "$ROOT/home/test-restic-recovery-password" >/dev/null ||
  fail 'recovery tester does not use its private inherited descriptor'
! grep -F 'home.password.bitwarden-confirmed' "$ROOT/home/test-restic-recovery-password" >/dev/null ||
  fail 'recovery tester references the confirmation marker'
[[ ! -e "$ROOT/home/Register-WindowsTasks.ps1" ]] || fail 'obsolete Register-WindowsTasks.ps1 remains in active source'
! grep -Eq 'systemctl +(enable|start)|enable +--now' "$ROOT/setup.sh" || fail 'ordinary setup implicitly enables Linux scheduling'
grep -F 'timer was installed but not enabled' "$TMP/setup-warning" >/dev/null || fail 'missing timer warning'

# GPG migration must not leave systemd silently skipping backups after removal
# of the former plaintext credential. Check the installed unit, not just source.
if grep -Eq '^Condition.*(password|credential)' "$install_root/etc/systemd/system/wsl-home-scheduler.service"; then
  fail 'scheduler still skips execution based on credential-file presence'
fi

# Reinstallation preserves deployment-specific configuration while publishing
# the reviewed source candidate separately.
printf '\nDEPLOYMENT_MARKER=preserve-me\n' >> "$install_root/etc/restic/home.conf"
PATH="$FAKEBIN:$PATH" WSL_BACKUP_DESTDIR=$install_root \
  "$ROOT/setup.sh" >/dev/null 2>/dev/null
grep -Fxq 'DEPLOYMENT_MARKER=preserve-me' "$install_root/etc/restic/home.conf" ||
  fail 'home installer overwrote existing configuration'
cmp "$ROOT/home/home.conf" "$install_root/etc/restic/home.conf.distributed" >/dev/null ||
  fail 'home installer did not publish the current configuration candidate'

if PATH="$FAKEBIN:$PATH" WSL_BACKUP_DESTDIR=$TMP/bad \
    "$ROOT/setup.sh" --unknown-flag >/dev/null 2>&1; then
  fail 'unknown setup flag was accepted'
fi

cat > "$FAKEBIN/fake-home" <<'FAKE'
#!/usr/bin/env bash
printf 'home' >> "$CALL_LOG"
printf ' <%s>' "$@" >> "$CALL_LOG"
printf '\n' >> "$CALL_LOG"
exit "${HOME_EXIT:-0}"
FAKE
chmod +x "$FAKEBIN/fake-home"
cat > "$FAKEBIN/fake-sudo" <<'FAKE'
#!/usr/bin/env bash
printf 'sudo <%s>\n' "$*" >> "$CALL_LOG"
exec "$@"
FAKE
chmod +x "$FAKEBIN/fake-sudo"

run_cli() {
  PATH="$FAKEBIN:$PATH" \
  WSL_BACKUP_HOME_COMMAND="$FAKEBIN/fake-home" \
  WSL_BACKUP_SUDO="$FAKEBIN/fake-sudo" \
  "$ROOT/wsl-backup" "$@"
}

: > "$CALL_LOG"
run_cli home snapshots >/dev/null
assert_log 'home <snapshots>'
: > "$CALL_LOG"
run_cli status >/dev/null
assert_log 'home <status>'
if run_cli unknown >/dev/null 2>&1; then fail 'unknown command was accepted'; fi
if run_cli system Status >/dev/null 2>&1; then fail 'retired system command was accepted'; fi

set +e
HOME_EXIT=7 run_cli home backup >/dev/null 2>&1
code=$?
set -e
[[ $code -eq 7 ]] || fail "home exit code was not preserved: $code"

# Exercise the real dispatcher in isolation. Even a missing gate must not
# reach real tests, recurse into this suite, use sudo or query live status.
dispatch=$TMP/dispatch
mkdir -p "$dispatch"/{bin,home,tests}
cp "$ROOT/test-all" "$dispatch/"
ln -s "$(command -v bash)" "$dispatch/bin/bash"
ln -s "$(command -v dirname)" "$dispatch/bin/dirname"
cat > "$dispatch/probe" <<'PROBE'
#!/bin/bash
echo "${0##*/}" >> "$CALL_LOG"
PROBE
chmod +x "$dispatch/probe"
for stub in setup.sh bin/{restic,sudo,shellcheck,wsl-backup} tests/test-setup-and-cli.sh \
            home/{test-source-measurement,test-scheduler,test-scheduler-mutations,test-gpg-password-command}.sh; do
  ln -s "$dispatch/probe" "$dispatch/$stub"
done

check_dispatch() {
  local lane=$1 allow=$2 expected=$3 code=0
  : > "$CALL_LOG"
  (
    unset WSL_BACKUP_ALLOW_INTEGRATION
    if [[ $allow != unset ]]; then export WSL_BACKUP_ALLOW_INTEGRATION=$allow; fi
    PATH="$dispatch/bin" bash "$dispatch/test-all" "$lane"
  ) > "$TMP/dispatch-out" 2> "$TMP/dispatch-err" || code=$?
  if [[ $expected == refused ]]; then
    [[ $code == 2 && ! -s $CALL_LOG ]] || fail "$lane ($allow) did not refuse before dispatch"
    grep -Fq 'WSL_BACKUP_ALLOW_INTEGRATION=1' "$TMP/dispatch-err" || fail "missing $lane opt-in message"
  else
    [[ $code == 0 ]] || fail "$lane ($allow) exited $code"
    [[ $(<"$CALL_LOG") == "$expected" ]] || fail "unexpected $lane ($allow) dispatch: $(<"$CALL_LOG")"
  fi
}

for lane in integration all; do
  for allow in unset '' 0 true; do check_dispatch "$lane" "$allow" refused; done
done
fast_calls=$'shellcheck\ntest-setup-and-cli.sh\ntest-source-measurement.sh\ntest-scheduler.sh'
integration_calls=$'test-gpg-password-command.sh\nsudo\nsudo\nwsl-backup'
check_dispatch fast unset "$fast_calls"
check_dispatch integration 1 "$integration_calls"
check_dispatch all 1 "$fast_calls"$'\ntest-scheduler-mutations.sh\n'"$integration_calls"

printf 'WSL backup setup/CLI tests passed.\n'
