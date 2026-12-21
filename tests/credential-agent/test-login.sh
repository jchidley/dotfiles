#!/usr/bin/env bash
set -euo pipefail
repo=$(cd -- "$(dirname -- "$0")/../.." && pwd)
work=$(mktemp -d /var/tmp/credential-login-test.XXXXXX)
trap 'rm -rf -- "$work"' EXIT
export HOME="$work/home" XDG_RUNTIME_DIR="$work/run" WSL_DISTRO_NAME=fixture
mkdir -p "$HOME/.ssh" "$HOME/.local/bin" "$XDG_RUNTIME_DIR"
export AK_DIR="$work/vault"
mkdir -p "$AK_DIR/secrets"
touch "$HOME/.ssh/id_ed25519"
printf 'fixture' >"$AK_DIR/secrets/ssh-key.gpg"
source "$repo/home/dot_local/lib/credential-login.sh"
unset SSH_CONNECTION SSH_TTY AK_PROFILE_REFRESH
cat >"$work/visibility" <<EOF
source '$repo/home/dot_local/lib/credential-login.sh'
if credential_login_visible; then echo LOGIN_VISIBLE; else echo LOGIN_HIDDEN; fi
if credential_login_automatic; then echo LOGIN_AUTO; else echo LOGIN_MANUAL; fi
if [[ \${TEST_EXPLICIT:-0} == 1 ]]; then
  credential_login() { echo EXPLICIT_UNLOCK; }
  credential-unlock
fi
if [[ \${TEST_RESET:-0} == 1 ]]; then
  credential_login() { printf 'RESET_ARG=%s\n' "\${1:-}"; }
  credential-reset
fi
exit
EOF
TERM=dumb script -q -e -c "bash --noprofile --norc -i $work/visibility" /dev/null </dev/null >"$work/hidden"
TERM=xterm-256color script -q -e -c "bash --noprofile --norc -i $work/visibility" /dev/null </dev/null >"$work/visible"
TERM=xterm-256color bash --noprofile --norc "$work/visibility" >"$work/headless"
grep -q LOGIN_HIDDEN "$work/hidden"
grep -q LOGIN_VISIBLE "$work/visible"
grep -q LOGIN_HIDDEN "$work/headless"
grep -q LOGIN_AUTO "$work/visible"
AK_PROFILE_REFRESH=0 TERM=xterm-256color script -q -e -c "bash --noprofile --norc -i $work/visibility" /dev/null </dev/null >"$work/cached"
grep -q LOGIN_MANUAL "$work/cached"
TERM=xterm-256color script -q -e -c "bash --noprofile --norc -li $work/visibility" /dev/null </dev/null >"$work/login"
grep -q LOGIN_AUTO "$work/login"
TERM=dumb script -q -e -c "bash --noprofile --norc -li $work/visibility" /dev/null </dev/null >"$work/hidden-login"
grep -q LOGIN_MANUAL "$work/hidden-login"
SSH_CONNECTION=fixture TERM=xterm-256color TEST_EXPLICIT=1 script -q -e -c "bash --noprofile --norc -li $work/visibility" /dev/null </dev/null >"$work/ssh"
grep -q LOGIN_MANUAL "$work/ssh"
grep -q EXPLICIT_UNLOCK "$work/ssh"
TERM=xterm-256color TEST_EXPLICIT=1 script -q -e -c "bash --noprofile --norc -i $work/visibility" /dev/null </dev/null >"$work/explicit"
grep -q EXPLICIT_UNLOCK "$work/explicit"
TERM=xterm-256color TEST_RESET=1 script -q -e -c "bash --noprofile --norc -i $work/visibility" /dev/null </dev/null >"$work/reset-visible"
grep -q RESET_ARG=reset "$work/reset-visible"
TERM=dumb TEST_RESET=1 script -q -c "bash --noprofile --norc -i $work/visibility" /dev/null </dev/null >"$work/reset-hidden"
grep -q 'credential-reset requires a visible interactive Linux terminal' "$work/reset-hidden"
if grep -q RESET_ARG "$work/reset-hidden"; then echo "hidden reset accepted" >&2; exit 1; fi

credential_login_visible() { return 0; }
credential_login_seconds() { printf '%s\n' "$TEST_NOW"; }
tty() { printf '/dev/pts/fixture\n'; }
credential_agent_start() { return 0; }
credential_agent_key_loaded() { [[ -f $work/loaded ]]; }
credential_agent_load_ssh_key() {
  [[ ${AK_INTERACTIVE_UNLOCK:-} == 0 ]] || return 1
  printf '%s\n' "$SSH_KEY_CACHE_TTL" >>"$work/loads"
  touch "$work/loaded"
}
ssh-add() { [[ $1 == -d ]] || return 1; rm -f "$work/loaded"; }
gpgconf() {
  [[ $* == '--kill gpg-agent' ]] || return 1
  echo reset >>"$work/resets"
  printf '%s\n' "$(wc -l <"$work/resets")" >"$work/agent-generation"
}
gpg-connect-agent() { printf 'D %s\nOK\n' "$$"; }
awk() {
  if [[ ${2:-} == /proc/*/stat ]]; then
    if [[ -f $work/agent-generation ]]; then
      command cat "$work/agent-generation"
    else
      printf '0\n'
    fi
  else
    command awk "$@"
  fi
}
export TEST_WORK="$work" TEST_UNLOCK_FAIL=0 TEST_UNLOCK_SLEEP=0
cat >"$HOME/.local/bin/ak" <<'AK'
#!/usr/bin/env bash
[[ $* == 'get ssh-key' ]] || exit 1
if [[ ${AK_INTERACTIVE_UNLOCK:-} == 0 ]]; then
  echo probe >>"$TEST_WORK/probes"
  exit 0
fi
[[ ${AK_INTERACTIVE_UNLOCK:-} == 1 ]] || exit 1
echo unlock >>"$TEST_WORK/unlocks"
sleep "$TEST_UNLOCK_SLEEP"
[[ $TEST_UNLOCK_FAIL == 0 ]] || exit 1
printf 'synthetic-password\n'
AK
chmod 700 "$HOME/.local/bin/ak"
SSH_KEY_CACHE_TTL=20
TEST_NOW=100
credential_login
[[ $(<"$work/loads") == 20 ]]
TEST_NOW=110
credential_login
[[ $(wc -l <"$work/loads") == 1 && $(wc -l <"$work/unlocks") == 1 ]]
[[ $(wc -l <"$work/probes") == 1 ]]
rm "$work/loaded"
TEST_NOW=115
credential_login
[[ $(tail -n 1 "$work/loads") == 5 ]]
TEST_NOW=121
credential_login
[[ $(wc -l <"$work/unlocks") == 2 && $(tail -n 1 "$work/loads") == 20 ]]
TEST_NOW=125
credential-reset
[[ $(wc -l <"$work/unlocks") == 3 && $(wc -l <"$work/resets") == 3 ]]
[[ $(tail -n 1 "$work/loads") == 20 ]]
TEST_NOW=135
credential_login
[[ $(wc -l <"$work/unlocks") == 3 ]]

TEST_NOW=146
TEST_UNLOCK_FAIL=1
if credential_login; then echo 'cancelled unlock accepted' >&2; exit 1; fi
[[ ! -e $work/loaded && ! -e $XDG_RUNTIME_DIR/credential-session ]]
TEST_UNLOCK_FAIL=0
credential_login
[[ -f $work/loaded ]]

TEST_NOW=167
TEST_UNLOCK_SLEEP=1
before=$(wc -l <"$work/unlocks")
credential_login & first=$!
credential_login & second=$!
wait "$first"; wait "$second"
[[ $(wc -l <"$work/unlocks") == $((before+1)) ]]

# Validate shared session helpers directly (valid, margins, expired, missing).
record="$XDG_RUNTIME_DIR/credential-session"
TEST_NOW=170
[[ $(credential_session_deadline "$record") == 187 ]]
[[ $(credential_session_remaining "$record") == 17 ]]
[[ $(credential_session_remaining "$record" 1) == 16 ]]
TEST_NOW=186
[[ $(credential_session_remaining "$record") == 1 ]]
if credential_session_remaining "$record" 1 >/dev/null; then echo 'margin-expired session accepted' >&2; exit 1; fi
TEST_NOW=187
if credential_session_remaining "$record" >/dev/null; then echo 'expired session accepted' >&2; exit 1; fi
if credential_session_deadline "$work/nonexistent" >/dev/null; then echo 'missing session accepted' >&2; exit 1; fi
if credential_session_remaining "$work/nonexistent" >/dev/null; then echo 'missing session remaining accepted' >&2; exit 1; fi
printf 'PASS: hidden/headless refusal, explicit reset, fixed deadline, remaining SSH TTL, expiry, cancellation, concurrent login and session helpers\n'
