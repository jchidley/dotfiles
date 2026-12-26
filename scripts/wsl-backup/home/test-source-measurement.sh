#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
root=$(mktemp -d "${TMPDIR:-/tmp}/wsl-home-measurement-test.XXXXXX")
trap 'rm -rf "$root"' EXIT
fail() { echo "ASSERTION FAILED: $*" >&2; exit 1; }
assertions=0
assert() { assertions=$((assertions + 1)); "$@" || fail "$*"; }
candidate=${WSL_HOME_MEASUREMENT_CANDIDATE:-$SCRIPT_DIR/backup-wsl-home}
# Only the disposable copy bypasses the root guard. All paths and commands are
# fixtures; production retains its root requirement and has no new test seam.
# Match literal source, not this fixture process's EUID.
# shellcheck disable=SC2016
grep -Fxq '[[ $EUID -eq 0 ]] || fail "run as root"' "$candidate" || fail 'root guard changed'
# shellcheck disable=SC2016
sed '/^\[\[ $EUID -eq 0 \]\] || fail "run as root"$/d' "$candidate" > "$root/program"
chmod +x "$root/program"
mkdir -p "$root/bin" "$root/source/.pi/agent/sessions" "$root/source/.ssh" "$root/source/.codex"
printf 'session\n' > "$root/source/.pi/agent/sessions/one"
printf 'fixture key\n' > "$root/source/.ssh/id_ed25519"
chmod 600 "$root/source/.ssh/id_ed25519"
# Sparse and hardlinked files distinguish apparent bytes from allocated space
# and from counting each hardlink separately.
truncate -s 1048576 "$root/source/sparse"
ln "$root/source/sparse" "$root/source/hardlink"
export REAL_DU REAL_FIND TEST_ROOT=$root
REAL_DU=$(command -v du)
REAL_FIND=$(command -v find)
cat > "$root/config" <<EOF_CONFIG
source "$SCRIPT_DIR/home.conf"
SOURCE='$root/source'
LOCK_FILE='$root/operation.lock'
SOURCE_BASELINE_FILE='$root/baseline'
INCIDENT_HOLD_FILE='$root/hold'
LOG_DIR='$root/logs'
STAGING_DIR='$root/staging'
RESTIC_CACHE_DIR='$root/cache'
RECOVERY_CONFIRMATION_FILE='$root/confirmed'
EXCLUDE_FILE='$SCRIPT_DIR/home.excludes'
RESTIC_REPOSITORY='$root/repository'
EXPECTED_REPOSITORY_ID=fixture
RESTIC_PASSWORD_COMMAND=false
EXPECTED_UID=$(id -u)
EXPECTED_GID=$(id -g)
MIN_BYTES=1
MIN_FILES=1
MIN_SESSIONS=1
REQUIRED_LANDMARKS=(.pi/agent/sessions .ssh/id_ed25519)
EOF_CONFIG
cat > "$root/bin/sqlite3" <<'FAKE'
#!/usr/bin/env bash
printf 'ok\n'
FAKE
cat > "$root/bin/restic" <<'FAKE'
#!/usr/bin/env bash
printf '%s\n' "$1" >> "$TEST_ROOT/restic-calls"
[[ $1 == cat && $2 == config ]] || exit 99
printf '{"id":"fixture"}\n'
FAKE
cat > "$root/bin/du" <<'FAKE'
#!/usr/bin/env bash
set -eu
printf 'du\n' >> "$TEST_ROOT/du-calls"
calls=$(wc -l < "$TEST_ROOT/du-calls")
case ${DU_FAULT:-none} in
  transient|twice|persistent|low)
    limit=1
    [[ $DU_FAULT != twice ]] || limit=2
    [[ $DU_FAULT != persistent ]] || limit=3
    if (( calls <= limit )); then
      # Emit a genuine GNU du missing-path diagnostic, including a newline in
      # the filename. Simulate removal between enumeration and metadata lookup.
      victim="$TEST_ROOT/source/.codex/live"$'\n'"state.sqlite-wal"
      touch "$victim"
      rm "$victim"
      "$REAL_DU" -sbx "$victim" >/dev/null || :
      printf '999999999999\t%s\n' "$TEST_ROOT/source"
      exit 1
    fi
    if [[ $DU_FAULT == low ]]; then printf '1\t%s\n' "$TEST_ROOT/source"; exit 0; fi
    ;;
  permission|io|mixed|silent|unexpected)
    if (( calls == 1 )); then
      case $DU_FAULT in
        permission) printf "du: cannot read directory 'fixture': Permission denied\n" >&2 ;;
        io) printf "du: cannot access 'fixture': Input/output error\n" >&2 ;;
        mixed) printf "du: cannot access 'gone': No such file or directory\ndu: cannot access 'fixture': Input/output error\n" >&2 ;;
        unexpected) printf "du: cannot access 'gone': No such file or directory\n" >&2; exit 2 ;;
      esac
      printf '999999999999\t%s\n' "$TEST_ROOT/source"
      exit 1
    fi
    ;;
esac
exec "$REAL_DU" "$@"
FAKE
cat > "$root/bin/find" <<'FAKE'
#!/usr/bin/env bash
"$REAL_FIND" "$@"
case ${FIND_FAULT:-none}:$1 in
  files:"$TEST_ROOT/source"|sessions:"$TEST_ROOT/source/.pi/agent/sessions")
    printf 'find: fixture: Permission denied\n' >&2
    exit 1 ;;
esac
FAKE
chmod +x "$root/bin/"*
touch "$root/confirmed"
run() { PATH="$root/bin:$PATH" RESTIC_HOME_CONFIG="$root/config" "$root/program" "$@"; }
reset_case() { rm -f "$root/hold"; : > "$root/du-calls"; : > "$root/restic-calls"; }
expect_failure() {
  if run "$@" > "$root/output" 2> "$root/errors"; then fail "expected failure: $*"; fi
}
run enroll-baseline > "$root/output"
cp "$root/baseline" "$root/baseline.original"
expected_bytes=$("$REAL_DU" -sbx "$root/source" | awk '{print $1}')
assert grep -Fxq "bytes=$expected_bytes" "$root/baseline"
assert test "$expected_bytes" -ge 1048576
assert test "$expected_bytes" -lt 2097152
for mode in transient twice; do
  reset_case
  DU_FAULT=$mode run validate > "$root/output" 2> "$root/errors" || fail "$mode disappearance must recover"
  expected_calls=2
  [[ $mode != twice ]] || expected_calls=3
  assert test "$(wc -l < "$root/du-calls")" -eq "$expected_calls"
  assert grep -Fq "source_valid bytes=$expected_bytes " "$root/output"
  assert grep -Fq 'No such file or directory' "$root/errors"
  assert test ! -e "$root/hold"
done
for mode in persistent permission io mixed silent unexpected; do
  for operation in validate retention prune; do
    reset_case
    DU_FAULT=$mode expect_failure "$operation"
    expected_calls=1
    [[ $mode != persistent ]] || expected_calls=3
    assert test "$(wc -l < "$root/du-calls")" -eq "$expected_calls"
    assert grep -Fxq 'reason=could not measure source bytes' "$root/hold"
    assert grep -Fq 'could not measure source bytes' "$root/errors" "$root/output"
    assert test -z "$(grep -E '^(forget|prune)$' "$root/restic-calls" || :)"
    # A later healthy traversal must neither remove nor rewrite the hold.
    cp "$root/hold" "$root/hold.original"
    run validate > /dev/null
    assert cmp -s "$root/hold.original" "$root/hold"
    expect_failure retention
    expect_failure prune
  done
done
reset_case
DU_FAULT=low expect_failure validate
assert grep -Fq 'below 80% of baseline' "$root/hold"
for mode in files sessions; do
  reset_case
  FIND_FAULT=$mode expect_failure validate
  assert grep -Fq "could not count source $mode" "$root/hold"
done
reset_case
mv "$root/source/.ssh/id_ed25519" "$root/key"
expect_failure validate
assert grep -Fq 'required source landmark is missing' "$root/hold"
mv "$root/key" "$root/source/.ssh/id_ed25519"
reset_case
expect_failure validate "$root/nonexistent"
assert grep -Fq 'source directory does not exist' "$root/hold"
assert cmp -s "$root/baseline.original" "$root/baseline"
printf 'Source measurement tests passed (%s assertions).\n' "$assertions"
