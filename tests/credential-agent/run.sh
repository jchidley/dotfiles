#!/bin/bash
set -euo pipefail

repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)
ak_bin=${1:-$(command -v ak || true)}
askpass_bin=$(command -v ak-ssh-askpass || true)
[[ -n $ak_bin ]] || ak_bin=$HOME/git/ak/bin/ak
[[ -n $askpass_bin ]] || askpass_bin=$HOME/git/ak/bin/ak-ssh-askpass
[[ -x $ak_bin && -x $askpass_bin ]]
work=$(mktemp -d)
agent_pid=
persistent_pid=
cleanup() {
    [[ -z ${agent_pid:-} ]] || kill "$agent_pid" 2>/dev/null || true
    [[ -z ${persistent_pid:-} ]] || kill "$persistent_pid" 2>/dev/null || true
    rm -rf "$work"
}
trap cleanup EXIT

# Exercise a real apply against a stale checkout, then the installed AK helper.
helper=$(dirname "$(readlink -f "$ak_bin")")/ak-git-credential
[[ -f "$helper" && -x "$helper" ]] || { echo "Missing executable $helper" >&2; exit 1; }
(
    export HOME="$work/apply-home" XDG_CONFIG_HOME="$work/config" XDG_DATA_HOME="$work/data"
    mkdir -p "$HOME/git/ak/bin" "$HOME/.local/share/chezmoi" "$work/source"
    ln -s "$(readlink -f "$ak_bin")" "$HOME/git/ak/bin/ak"
    ln -s "$(readlink -f "$askpass_bin")" "$HOME/git/ak/bin/ak-ssh-askpass"
    ln -s "$(dirname "$helper")/../integrations" "$HOME/git/ak/integrations"
    (
        cd "$repo/home"
        cp --parents .chezmoiignore dot_gitconfig.tmpl run_before_10-ak-git-credential.sh.tmpl \
            dot_local/bin/symlink_ak*.tmpl dot_local/bin/symlink_fd git/symlink_dotfiles.tmpl \
            dot_config/direnv/lib/symlink_ak.sh.tmpl "$work/source/"
    )
    apply() { chezmoi --source "$work/source" --destination "$HOME" apply; }
    echo '# original' >"$HOME/.gitconfig"
    if apply >"$work/log" 2>&1; then echo 'Applied with missing AK helper' >&2; exit 1; fi
    grep -Fq 'Missing executable' "$work/log"
    grep -qx '# original' "$HOME/.gitconfig"
    ln -s "$helper" "$HOME/git/ak/bin/ak-git-credential"
    apply
    [[ -L "$HOME/.local/bin/ak-git-credential" ]]
    apply
    for name in ak ak-ssh-askpass ak-git-credential; do
        [[ "$HOME/.local/bin/$name" -ef "$HOME/git/ak/bin/$name" ]]
    done
    [[ "$HOME/.config/direnv/lib/ak.sh" -ef "$HOME/git/ak/integrations/direnv.sh" ]]
    [[ "$HOME/git/dotfiles" -ef "$HOME/.local/share/chezmoi" ]]
    [[ ! -x /usr/bin/fdfind || "$HOME/.local/bin/fd" -ef /usr/bin/fdfind ]]
    for host in github.com gist.github.com; do
        if printf 'protocol=https\nhost=%s\n\n' "$host" |
            AK_GITHUB_DISABLED=1 GIT_TERMINAL_PROMPT=0 GIT_CONFIG_NOSYSTEM=1 \
            git -C "$HOME" credential fill >/dev/null 2>"$work/log"; then
            echo "Git ignored disabled AK for $host" >&2; exit 1
        fi
        grep -Fq 'AK_GITHUB_DISABLED' "$work/log"
    done
)

export HOME=$work/home
export XDG_RUNTIME_DIR=$work/run
mkdir -p "$HOME/.ssh" "$XDG_RUNTIME_DIR"
unset SSH_AUTH_SOCK SSH_AGENT_PID
source "$repo/home/dot_local/lib/credential-agent.sh"

# An agent started by a shell remains reachable after that shell exits.
mkdir -p "$work/persistent-home/.ssh" "$work/persistent-run"
persistent_state=$(HOME="$work/persistent-home" XDG_RUNTIME_DIR="$work/persistent-run" \
    SSH_AGENT_SOCKET="$work/persistent-run/ssh-agent.sock" bash -c '
        source "$1"
        credential_agent_start
        printf "%s %s" "$SSH_AGENT_PID" "$SSH_AUTH_SOCK"
    ' _ "$repo/home/dot_local/lib/credential-agent.sh")
read -r persistent_pid persistent_socket <<<"$persistent_state"
SSH_AUTH_SOCK=$persistent_socket ssh-add -l >/dev/null 2>&1 || [[ $? == 1 ]]

# A live, empty agent is healthy and must be reused rather than replaced.
credential_agent_start
agent_pid=$SSH_AGENT_PID
agent_socket=$SSH_AUTH_SOCK
[[ $(ssh-add -l >/dev/null 2>&1; printf '%s' "$?") == 1 ]]
agent_count=$(pgrep -x ssh-agent | wc -l)
credential_agent_start
[[ -z ${SSH_AGENT_PID+x} ]]
[[ $SSH_AUTH_SOCK == "$agent_socket" ]]
[[ $(pgrep -x ssh-agent | wc -l) == "$agent_count" ]]

# The OpenSSH key is loaded through the real askpass -> `ak get ssh-key` path.
ssh-keygen -q -t ed25519 -N test-passphrase -f "$HOME/.ssh/id_ed25519"
mkdir -p "$work/bin"
cat >"$work/bin/ak" <<'AK'
#!/bin/sh
[ "$1" = get ] && [ "$2" = ssh-key ]
: >"$AK_MARKER"
printf '%s\n' test-passphrase
AK
chmod 700 "$work/bin/ak"
export AK_MARKER=$work/ak-called
PATH="$work/bin:$PATH" SSH_KEY_ASKPASS=$askpass_bin SSH_KEY_CACHE_TTL=1 credential_agent_load_ssh_key
[[ -f $AK_MARKER ]]
credential_agent_key_loaded "$HOME/.ssh/id_ed25519"
# A subsequent shell refreshes an existing identity's deadline.
PATH="$work/bin:$PATH" SSH_KEY_ASKPASS=$askpass_bin SSH_KEY_CACHE_TTL=3 credential_agent_load_ssh_key
sleep 2
credential_agent_key_loaded "$HOME/.ssh/id_ed25519"
sleep 2
! credential_agent_key_loaded "$HOME/.ssh/id_ed25519"
# Without ak/GPG decryption the expired identity cannot be restored.
cat >"$work/bin/ak" <<'AK_FAIL'
#!/bin/sh
exit 1
AK_FAIL
chmod 700 "$work/bin/ak"
if PATH="$work/bin:$PATH" SSH_KEY_ASKPASS=$askpass_bin credential_agent_load_ssh_key 2>/dev/null; then
    echo 'SSH identity loaded without ak credential access' >&2
    exit 1
fi
! credential_agent_key_loaded "$HOME/.ssh/id_ed25519"

# SSH passphrases remain explicitly retrievable for askpass but are never exportable.
mkdir -p "$work/ak/services" "$work/ak/secrets"
cat >"$work/ak/services/api.yaml" <<'YAML'
name: API
env_var: API_KEY
YAML
cat >"$work/ak/services/ssh-key.yaml" <<'YAML'
name: SSH
env_var: SSH_KEY_PASSPHRASE
export: false
YAML
: >"$work/ak/secrets/api.gpg"
: >"$work/ak/secrets/ssh-key.gpg"
cat >"$work/bin/gpg" <<'GPG'
#!/bin/sh
for last do :; done
case "$last" in
  */api.gpg) printf '%s' api-secret ;;
  */ssh-key.gpg) printf '%s' ssh-secret ;;
esac
GPG
chmod 700 "$work/bin/gpg"
if bulk=$(PATH="$work/bin:$PATH" AK_DIR="$work/ak" "$ak_bin" export 2>/dev/null); then
    echo 'AK accepted a bulk export' >&2
    exit 1
fi
[[ -z $bulk ]]
api=$(PATH="$work/bin:$PATH" AK_DIR="$work/ak" "$ak_bin" export api)
[[ $api == 'export API_KEY=api-secret' ]]
if PATH="$work/bin:$PATH" AK_DIR="$work/ak" "$ak_bin" export ssh-key >/dev/null 2>&1; then
    echo 'Non-exportable SSH credential was explicitly exported' >&2
    exit 1
fi
explicit=$(PATH="$work/bin:$PATH" AK_DIR="$work/ak" "$ak_bin" get ssh-key)
[[ $explicit == ssh-secret ]]

printf '%s\n' 'credential-agent tests passed'
bash "$repo/tests/credential-agent/test-login.sh"
bash "$repo/tests/credential-agent/test-ak-prompt-policy.sh" "$ak_bin"
bash "$repo/tests/credential-agent/test-login-real.sh" "$ak_bin"
bash "$repo/tests/credential-agent/test-github-helpers.sh"
