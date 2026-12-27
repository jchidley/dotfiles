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
assert_file "$install_root/etc/restic/home.excludes"
grep -Fxq 'EXCLUDE_FILE=/etc/restic/home.excludes' "$install_root/etc/restic/home.conf" ||
  fail 'installed configuration missing EXCLUDE_FILE'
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
printf '\n# DEPLOYMENT_EXCLUDE_MARKER\n' >> "$install_root/etc/restic/home.excludes"
PATH="$FAKEBIN:$PATH" WSL_BACKUP_DESTDIR=$install_root \
  "$ROOT/setup.sh" >/dev/null 2>/dev/null
grep -Fxq 'DEPLOYMENT_MARKER=preserve-me' "$install_root/etc/restic/home.conf" ||
  fail 'home installer overwrote existing configuration'
cmp "$ROOT/home/home.conf" "$install_root/etc/restic/home.conf.distributed" >/dev/null ||
  fail 'home installer did not publish the current configuration candidate'
grep -Fxq '# DEPLOYMENT_EXCLUDE_MARKER' "$install_root/etc/restic/home.excludes" ||
  fail 'home installer overwrote existing exclude list'
cmp "$ROOT/home/home.excludes" "$install_root/etc/restic/home.excludes.distributed" >/dev/null ||
  fail 'home installer did not publish the current exclude candidate'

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

# Exercise backup-wsl-home exclude wiring without root or real Restic.
backup_fx=$TMP/backup-fx
mkdir -p "$backup_fx/bin" "$backup_fx/source/.pi/agent/sessions" \
  "$backup_fx/source/.local/share/mcfly" "$backup_fx/source/.ssh"
printf 'session\n' > "$backup_fx/source/.pi/agent/sessions/one"
printf 'fixture key\n' > "$backup_fx/source/.ssh/id_ed25519"
chmod 600 "$backup_fx/source/.ssh/id_ed25519"
touch "$backup_fx/source/.local/share/mcfly/history.db" "$backup_fx/confirmed"
cp "$ROOT/home/home.excludes" "$backup_fx/home.excludes"
# Strip only the root guard line from the disposable copy.
# shellcheck disable=SC2016
grep -Fxq '[[ $EUID -eq 0 ]] || fail "run as root"' "$ROOT/home/backup-wsl-home" ||
  fail 'root guard changed'
# shellcheck disable=SC2016
sed '/^\[\[ $EUID -eq 0 \]\] || fail "run as root"$/d' "$ROOT/home/backup-wsl-home" > "$backup_fx/program"
chmod +x "$backup_fx/program"
cat > "$backup_fx/bin/sqlite3" <<'FAKE'
#!/usr/bin/env bash
if [[ ${2:-} == *integrity_check* ]]; then
  printf 'ok\n'
elif [[ -t 0 ]]; then
  exit 0
else
  input=$(cat)
  if [[ $input =~ \.backup\ \'([^\']+)\' ]]; then
    : > "${BASH_REMATCH[1]}"
  fi
fi
FAKE
cat > "$backup_fx/bin/restic" <<'FAKE'
#!/usr/bin/env bash
printf '%s' "$1" >> "$CALL_LOG"
shift
for arg in "$@"; do printf ' <%s>' "$arg" >> "$CALL_LOG"; done
printf '\n' >> "$CALL_LOG"
if [[ -f "$TMP_FLAG_DIR/fail" ]]; then exit 99; fi
printf '{"id":"fixture"}\n'
FAKE
chmod +x "$backup_fx/bin/"*
export TMP_FLAG_DIR=$backup_fx
cat > "$backup_fx/home.conf" <<EOF_CFG
source "$ROOT/home/home.conf"
SOURCE='$backup_fx/source'
LOCK_FILE='$backup_fx/operation.lock'
SOURCE_BASELINE_FILE='$backup_fx/baseline'
INCIDENT_HOLD_FILE='$backup_fx/hold'
LOG_DIR='$backup_fx/logs'
STAGING_DIR='$backup_fx/staging'
RESTIC_CACHE_DIR='$backup_fx/cache'
RECOVERY_CONFIRMATION_FILE='$backup_fx/confirmed'
EXCLUDE_FILE='$backup_fx/home.excludes'
RESTIC_REPOSITORY='$backup_fx/repository'
EXPECTED_REPOSITORY_ID=fixture
RESTIC_PASSWORD_COMMAND=false
EXPECTED_UID=$(id -u)
EXPECTED_GID=$(id -g)
MIN_BYTES=1
MIN_FILES=1
MIN_SESSIONS=1
REQUIRED_LANDMARKS=(.pi/agent/sessions .ssh/id_ed25519)
EOF_CFG
PATH="$backup_fx/bin:$PATH" RESTIC_HOME_CONFIG="$backup_fx/home.conf" \
  "$backup_fx/program" enroll-baseline >/dev/null
: > "$CALL_LOG"
PATH="$backup_fx/bin:$PATH" RESTIC_HOME_CONFIG="$backup_fx/home.conf" \
  "$backup_fx/program" backup >/dev/null
assert_log "backup <$backup_fx/source> <--one-file-system> <--exclude-caches> <--exclude-file> <$backup_fx/home.excludes> <--host> <Debian4> <--tag> <automatic>"

# Retention passes calendar-windowed 48h/30d-daily/18m-monthly flags (no hourly cap).
: > "$CALL_LOG"
PATH="$backup_fx/bin:$PATH" RESTIC_HOME_CONFIG="$backup_fx/home.conf" \
  "$backup_fx/program" retention >/dev/null
assert_log "forget <--host> <Debian4> <--path> <$backup_fx/source> <--keep-within> <48h> <--keep-within-daily> <30d> <--keep-within-monthly> <18m>"
if grep -q -- '--keep-hourly' "$CALL_LOG"; then
  fail 'retention still passed --keep-hourly'
fi

# Missing exclude file fails closed before invoking restic backup.
: > "$CALL_LOG"
sed -i "s|^EXCLUDE_FILE=.*|EXCLUDE_FILE='$backup_fx/does-not-exist'|" "$backup_fx/home.conf"
if PATH="$backup_fx/bin:$PATH" RESTIC_HOME_CONFIG="$backup_fx/home.conf" \
    "$backup_fx/program" backup >/dev/null 2>&1; then
  fail 'backup succeeded with missing EXCLUDE_FILE'
fi
if grep -q '^backup ' "$CALL_LOG"; then
  fail 'restic backup was invoked with missing EXCLUDE_FILE'
fi

# Empty/unset EXCLUDE_FILE fails closed.
: > "$CALL_LOG"
sed -i "s|^EXCLUDE_FILE=.*|EXCLUDE_FILE=''|" "$backup_fx/home.conf"
if PATH="$backup_fx/bin:$PATH" RESTIC_HOME_CONFIG="$backup_fx/home.conf" \
    "$backup_fx/program" backup >/dev/null 2>&1; then
  fail 'backup succeeded with empty EXCLUDE_FILE'
fi
if grep -q '^backup ' "$CALL_LOG"; then
  fail 'restic backup was invoked with empty EXCLUDE_FILE'
fi

printf 'WSL backup setup/CLI tests passed.\n'
