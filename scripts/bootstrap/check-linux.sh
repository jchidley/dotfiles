#!/usr/bin/env bash
# Compare the installed Debian workspace with the bootstrap inventory, offline.
set -euo pipefail
root=$(dirname "$(realpath "${BASH_SOURCE[0]}")")
# shellcheck source=bootstrap-versions.env
source "$root/bootstrap-versions.env"
bin="$HOME/.local/bin"
failed=0
issue() { printf '%s\n' "$*" >&2; failed=1; }

while IFS=$'\t' read -r group _kind repo dest _profiles; do
    [[ $group == foundation ]] || continue
    dest=${dest/#\~/$HOME}
    [[ -e "$dest/.git" ]] || issue "Missing repository: $repo at $dest"
done <"$root/workspace-repos.tsv"

link() {
    if [[ ! -L $1 || ! $1 -ef $2 ]]; then
        issue "Missing, broken or incorrect link: $1 -> $2"
    fi
}
link "$HOME/git/dotfiles" "$HOME/.local/share/chezmoi"
for name in ak ak-ssh-askpass ak-git-credential; do
    src="$HOME/git/ak/bin/$name"
    [[ -f $src && -x $src ]] || issue "Update ~/git/ak: missing executable $src"
    link "$bin/$name" "$src"
done
link "$HOME/.config/direnv/lib/ak.sh" "$HOME/git/ak/integrations/direnv.sh"
link "$bin/fd" /usr/bin/fdfind
for exe in /usr/bin/{delta,fdfind,gh,hx,nvim,rg} "$bin/uvx"; do
    [[ -f $exe && -x $exe ]] || issue "Missing executable: $exe"
done

version() {
    local exe=$1 expected=$2 output
    if [[ ! -f $exe || ! -x $exe ]]; then
        issue "Missing executable: $exe"
    elif ! output=$("$exe" --version 2>/dev/null); then
        issue "Cannot read version: $exe"
    elif [[ $output =~ (^|[[:space:]])v?([0-9]+\.[0-9]+\.[0-9]+)($|[[:space:],]) ]]; then
        [[ ${BASH_REMATCH[2]} == "$expected" ]] ||
            issue "Version drift: $exe is ${BASH_REMATCH[2]}, bootstrap pins $expected"
    else
        issue "Unrecognized version: $exe"
    fi
}
version "$bin/chezmoi" "$CHEZMOI_VERSION"
node_dir="$HOME/.local/share/node"
link "$node_dir/current" "$node_dir/versions/v$NODE_VERSION"
for tool in node npm npx; do
    link "$bin/$tool" "$node_dir/current/bin/$tool"
done
version "$bin/node" "$NODE_VERSION"
version "$bin/mcfly" "$MCFLY_VERSION"
version "$bin/herdr" "$HERDR_VERSION"
version "$bin/uv" "$UV_VERSION"
# shellcheck source=managed-pi.sh
source "$root/managed-pi.sh"
if actual=$(managed_pi_version); then
    if [[ $actual != "$PI_VERSION" ]]; then
        echo "Managed Pi $actual is newer than bootstrap $PI_VERSION (supported)"
    fi
else
    failed=1
fi

bash "$root/check-credentials.sh" || failed=1
if (( failed )); then exit 1; fi
echo 'Foundation repositories, links and bootstrap tools match.'
