#!/usr/bin/env bash
set -euo pipefail
[[ $# -eq 1 ]] || { echo 'usage: test-login-real.sh AK_BINARY' >&2; exit 1; }
repo=$(cd -- "$(dirname -- "$0")/../.." && pwd)
work=$(mktemp -d /var/tmp/credential-login-real.XXXXXX)
export HOME="$work/home" GNUPGHOME="$work/gnupg" XDG_RUNTIME_DIR="$work/run"
export AK_DIR="$work/vault" TEST_WORK="$work" TEST_REPO="$repo" TEST_AK_BINARY
TEST_AK_BINARY=$(realpath -e "$1")
cleanup() {
  gpgconf --kill gpg-agent
  if [[ -f $work/ssh-pid ]]; then kill "$(<"$work/ssh-pid")" 2>/dev/null || true; fi
  rm -rf -- "$work"
}
trap cleanup EXIT
mkdir -p "$HOME/.ssh" "$HOME/.local/bin" "$GNUPGHOME" "$XDG_RUNTIME_DIR" "$AK_DIR/secrets"
chmod 700 "$HOME" "$HOME/.ssh" "$GNUPGHOME" "$XDG_RUNTIME_DIR" "$AK_DIR" "$AK_DIR/secrets"
unset SSH_AUTH_SOCK SSH_AGENT_PID SSH_KEY_PATH SSH_AGENT_SOCKET SSH_KEY_ASKPASS
unset AK_PROFILE_REFRESH AK_INTERACTIVE_UNLOCK SSH_CONNECTION SSH_TTY
unset DIRENV_DIR DIRENV_DIFF DIRENV_FILE DIRENV_WATCHES DIRENV_CONFIG
export XDG_DATA_HOME="$HOME/.local/share" XDG_CONFIG_HOME="$HOME/.config" HISTFILE="$HOME/.bash_history"
cat >"$work/pinentry" <<'PIN'
#!/usr/bin/env bash
printf 'OK\n'
while IFS= read -r request; do
  case "$request" in
    GETPIN*) echo prompt >>"$TEST_WORK/prompts"; printf 'D synthetic-gpg-passphrase\nOK\n' ;;
    BYE*) printf 'OK\n'; exit 0 ;;
    *) printf 'OK\n' ;;
  esac
done
PIN
chmod 700 "$work/pinentry"
printf 'pinentry-program %s\ndefault-cache-ttl 5\nmax-cache-ttl 5\n' "$work/pinentry" >"$GNUPGHOME/gpg-agent.conf"
printf 'synthetic-gpg-passphrase\n' | gpg --batch --pinentry-mode loopback --passphrase-fd 0 \
  --quick-generate-key 'Disposable Login Test' rsa2048 encr 0 >/dev/null 2>&1
ssh-keygen -q -t ed25519 -N synthetic-ssh-passphrase -f "$HOME/.ssh/id_ed25519"
printf 'synthetic-ssh-passphrase\n' | gpg --batch --trust-model always --recipient 'Disposable Login Test' \
  --encrypt --output "$AK_DIR/secrets/ssh-key.gpg"
printf 'synthetic-api-key' | gpg --batch --trust-model always --recipient 'Disposable Login Test' \
  --encrypt --output "$AK_DIR/secrets/api.gpg"
ln -s "$repo/home/dot_local/lib" "$HOME/.local/lib"
cat >"$HOME/.envrc" <<'ENVRC'
value=$(ak get api) || exit 1
export TEST_AK_API="$value"
ENVRC
direnv allow "$HOME"
cat >"$HOME/.local/bin/ak" <<'AK'
#!/usr/bin/env bash
exec bash "$TEST_AK_BINARY" "$@"
AK
cat >"$HOME/.local/bin/ak-ssh-askpass" <<'ASK'
#!/usr/bin/env bash
exec bash "$TEST_AK_BINARY" get ssh-key
ASK
chmod 700 "$HOME/.local/bin/ak" "$HOME/.local/bin/ak-ssh-askpass"
cat >"$work/login" <<'LOGIN'
set -euo pipefail
source "$TEST_REPO/home/dot_local/lib/credential-agent.sh"
source "$TEST_REPO/home/dot_local/lib/credential-login.sh"
export WSL_DISTRO_NAME=fixture SSH_KEY_CACHE_TTL=5
credential_login
printf '%s\n' "$SSH_AGENT_PID" >"$TEST_WORK/ssh-pid"
credential_agent_key_loaded
[[ $(wc -l <"$TEST_WORK/prompts") == 1 ]]
sleep 1
credential_login
[[ $(wc -l <"$TEST_WORK/prompts") == 1 ]]
sleep 5
if credential_agent_key_loaded; then echo 'SSH survived its login deadline' >&2; exit 1; fi
if "$HOME/.local/bin/ak" get ssh-key >/dev/null 2>&1; then echo 'GPG survived its cache deadline' >&2; exit 1; fi
[[ $(wc -l <"$TEST_WORK/prompts") == 1 ]]
set +eu
export SSH_KEY_CACHE_TTL=30
printf 'pinentry-program %s\ndefault-cache-ttl 30\nmax-cache-ttl 30\n' "$TEST_WORK/pinentry" >"$GNUPGHOME/gpg-agent.conf" || exit 1
cd "$HOME" || exit 1
path_prepend() { export PATH="$1:$PATH"; }
source "$TEST_REPO/home/dot_bashrc_custom"
credential_agent_key_loaded || exit 1
[[ $(wc -l <"$TEST_WORK/prompts") == 2 && $TEST_AK_API == synthetic-api-key ]] || exit 1
session=$(<"$XDG_RUNTIME_DIR/credential-session")
[[ -n $session ]] || exit 1
for mode in default cached-only; do
  if [[ $mode == cached-only ]]; then export AK_PROFILE_REFRESH=0; fi
  export TEST_AK_API=stale
  source "$TEST_REPO/home/dot_bashrc_custom"
  [[ $(wc -l <"$TEST_WORK/prompts") == 2 && $TEST_AK_API == synthetic-api-key ]] || exit 1
  [[ $(<"$XDG_RUNTIME_DIR/credential-session") == "$session" ]] || exit 1
done
unset AK_PROFILE_REFRESH TEST_AK_API
read -r _ deadline pid _ <"$XDG_RUNTIME_DIR/credential-session"
gpg-connect-agent RELOADAGENT /bye >/dev/null || { echo 'reload failed' >&2; exit 1; }
[[ $(gpg-connect-agent 'GETINFO pid' /bye | awk '$1=="D" {print $2}') == "$pid" ]] || {
  echo 'agent restarted during cache flush' >&2
  exit 1
}
if AK_INTERACTIVE_UNLOCK=0 ak get ssh-key >/dev/null 2>&1; then echo 'cache was not cleared' >&2; exit 1; fi
credential_agent_key_loaded || { echo 'SSH missing before early cache test' >&2; exit 1; }
(( $(credential_login_seconds) < deadline )) || { echo 'session expired before cache test' >&2; exit 1; }
source "$TEST_REPO/home/dot_bashrc_custom"
[[ $(wc -l <"$TEST_WORK/prompts") == 3 && $TEST_AK_API == synthetic-api-key ]] || {
  echo 'profile failed to recover from early GPG cache loss' >&2
  exit 1
}
credential_agent_key_loaded || exit 1
printf 'PASS: real GPG, SSH and direnv; expiry, cached reuse, unchanged deadline and early cache loss\n'
set -e
mv "$HOME/.ssh/id_ed25519" "$TEST_WORK/saved-key"
if credential-unlock; then echo 'empty AK login succeeded' >&2; exit 1; fi
echo 'Disposable Login Test' >"$AK_DIR/.gpg-key-id"
cp "$AK_DIR/secrets/api.gpg" "$AK_DIR/secrets/git.gpg"
check="$TEST_REPO/scripts/bootstrap/check-credentials.sh"
if bash "$check" >"$TEST_WORK/check" 2>&1; then echo 'git mistaken for github' >&2; exit 1; fi
grep -q 'separate git entry' "$TEST_WORK/check"
cp "$AK_DIR/secrets/api.gpg" "$AK_DIR/secrets/github.gpg"
bash "$check" >"$TEST_WORK/check"
grep -q 'passphrase cached' "$TEST_WORK/check"
gpg-connect-agent RELOADAGENT /bye >/dev/null
bash "$check" >"$TEST_WORK/check"
grep -q 'no AK passphrase cache confirmed' "$TEST_WORK/check"
credential_agent_start() { echo 'GitHub-only login started SSH' >&2; return 1; }
credential_agent_load_ssh_key() { echo 'GitHub-only login loaded SSH' >&2; return 1; }
credential-reset
AK_INTERACTIVE_UNLOCK=0 ak get github >/dev/null
session=$(<"$XDG_RUNTIME_DIR/credential-session")
credential-unlock
[[ $(<"$XDG_RUNTIME_DIR/credential-session") == "$session" ]]
[[ $(wc -l <"$TEST_WORK/prompts") == 4 ]]
printf 'PASS: GitHub-only unlock and cached reuse without an SSH key\n'
exit
LOGIN
TERM=xterm-256color script -q -e -c "bash --noprofile --norc -i $work/login" /dev/null </dev/null
