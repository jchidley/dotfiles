#!/usr/bin/env bash
set -euo pipefail

root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
bootstrap="$root/debian-bootstrap-safe.sh"
bash_custom="$root/../../home/dot_bashrc_custom"
gh_wrapper="$root/../../home/dot_local/bin/executable_gh"
web_search="$root/../../home/dot_local/bin/executable_web-search"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
herdr_helix="$tmp/herdr-helix"
chezmoi --source "$root/../.." execute-template --file "$root/../../home/dot_local/bin/executable_herdr-helix.tmpl" >"$herdr_helix"
hh_link="$root/../../home/dot_local/bin/symlink_hh"
template="$root/../../home/run_onchange_after_20-wsl-config.sh.tmpl"
terminal_windows_template="$root/../../home/run_onchange_after_50-windows-terminal.ps1.tmpl"

for script in "$bootstrap" "$bash_custom" "$gh_wrapper" "$web_search" "$herdr_helix" "$root/setup-rust.sh"; do
  bash -n "$script"
done
chezmoi --source "$root/../.." execute-template --file "$root/../../home/dot_profile.tmpl" | sh -n
if command -v shellcheck >/dev/null 2>&1; then
  shellcheck -x -P "$root" "$bootstrap" "$root/managed-pi.sh" "$root/check-linux.sh" "$root/check-credentials.sh" "$gh_wrapper" "$herdr_helix" "$root/setup-rust.sh"
fi

! grep -q 'releases/latest' "$bootstrap"
if grep -qi fnm "$bootstrap" "$bash_custom" "$root/bootstrap-versions.env"; then
  echo 'Development Node must not depend on fnm' >&2; exit 1
fi
! grep -q 'git@github.com' "$bootstrap"
! grep -q 'mkdir -p .*HOME/tools' "$bootstrap"
if grep -q 'npm install -g' "$bootstrap" "$root/managed-pi.sh"; then
  echo 'Pi must not be installed globally' >&2; exit 1
fi
grep -q 'DOTFILES_APPLY_WSL_INTEGRATION' "$template"
grep -q 'DOTFILES_APPLY_WSL_INTEGRATION' "$terminal_windows_template"
grep -q 'https://github.com/${repository}.git' "$bootstrap"
for package in build-essential mold rustup fd-find gh git-delta helix neovim ripgrep rsync; do
  grep -Eq "apt-get install .* ${package}( |$)" "$bootstrap"
done
grep -q 'install_herdr' "$bootstrap"
grep -q '/usr/bin/hx' "$bootstrap"
grep -qx 'herdr-helix' "$hh_link"
grep -q 'install_uv' "$bootstrap"
grep -q 'DOTFILES_WORKSPACE=.*git/dotfiles' "$bootstrap"
grep -q 'BOOTSTRAP_SETUP_AK=0' "$root/New-BootstrappedDebianWsl.ps1"
grep -q 'BOOTSTRAP_SETUP_AK=0' "$root/Test-PristineDebianBootstrap.ps1"

mkdir -p "$tmp/home/git/ak/bin" "$tmp/home/.local/share/chezmoi/.git"
printf '#!/usr/bin/env bash\nexit 0\n' >"$tmp/home/git/ak/bin/ak"
printf '#!/usr/bin/env bash\nexit 0\n' >"$tmp/home/git/ak/bin/ak-git-credential"
chmod 0755 "$tmp/home/git/ak/bin/ak" "$tmp/home/git/ak/bin/ak-git-credential"
manifest="$tmp/workspace-repos.tsv"
cat >"$manifest" <<'EOF'
# group	kind	repository	destination	profiles
foundation	git	example/tools	~/tools	all
EOF
run_clean_home() {
  HOME="$tmp/home" \
  WORKSPACE_MANIFEST="$manifest" \
  BOOTSTRAP_DRY_RUN=1 \
  SKIP_SYSTEM_PACKAGES=1 \
  APPLY_CHEZMOI=0 \
  bash "$bootstrap"
}
first=$(run_clean_home 2>&1)
second=$(run_clean_home 2>&1)
for output in "$first" "$second"; do
  grep -q 'install chezmoi 2.69.4' <<<"$output"
  grep -q 'install Node v26.15.1' <<<"$output"
  grep -q 'ensure managed Pi 1.10.0 or newer' <<<"$output"
  grep -q 'install Herdr 0.9.5' <<<"$output"
  grep -q 'install uv 0.8.18' <<<"$output"
  grep -q 'configure native Cargo mold default' <<<"$output"
  grep -q 'apply --include=symlinks .*\.local/bin/fd .*git/dotfiles .*\.local/bin/ak-git-credential' <<<"$output"
  grep -q 'git clone https://github.com/example/tools.git' <<<"$output"
  grep -q 'standard passphrase-protected GPG identity' <<<"$output"
  grep -q 'Bootstrap complete' <<<"$output"
done
[[ ! -e "$tmp/home/tools" ]]

helper="$tmp/home/git/ak/bin/ak-git-credential"
chmod 0644 "$helper"
for state in nonexecutable missing; do
  if [[ $state == missing ]]; then rm "$helper"; fi
  if run_clean_home >"$tmp/stale.log" 2>&1; then
    echo "Bootstrap accepted $state AK Git helper" >&2; exit 1
  fi
  grep -Fq "Missing executable $helper" "$tmp/stale.log"
done

cp "$tmp/home/git/ak/bin/ak" "$helper"

# A stale machine must report all problems, not stop at the first missing tool.
if HOME="$tmp/home" bash "$root/check-linux.sh" >"$tmp/health.log" 2>&1; then
  echo "Incomplete machine passed health check" >&2; exit 1
fi
grep -Fq "incorrect link: $tmp/home/.local/bin/ak-git-credential" "$tmp/health.log"
grep -Fq "Missing executable: $tmp/home/.local/bin/chezmoi" "$tmp/health.log"
grep -Fq "Missing repository: jchidley/agent-skills" "$tmp/health.log"

# A symlink-only apply does not run hooks or deploy other home files.
(
  export HOME="$tmp/link-home"
  mkdir -p "$HOME/.local/bin" "$HOME/.config/direnv/lib" "$HOME/git"
  chezmoi --source "$root/../.." apply --include=symlinks "$HOME/git/dotfiles" \
    "$HOME/.local/bin/ak" "$HOME/.local/bin/ak-git-credential" "$HOME/.config/direnv/lib/ak.sh"
  [[ $(readlink "$HOME/git/dotfiles") == "$HOME/.local/share/chezmoi" ]]
  [[ $(readlink "$HOME/.local/bin/ak") == "$HOME/git/ak/bin/ak" ]]
  [[ $(readlink "$HOME/.local/bin/ak-git-credential") == "$HOME/git/ak/bin/ak-git-credential" ]]
  [[ $(readlink "$HOME/.config/direnv/lib/ak.sh") == "$HOME/git/ak/integrations/direnv.sh" ]]
  [[ ! -e "$HOME/.bashrc" ]]
)

# Exercise the real offline installer in isolation, including reinstallation.
(
  export HOME="$tmp/node-home" BOOTSTRAP_CACHE="$tmp/cache" BOOTSTRAP_MODE=node BOOTSTRAP_OFFLINE=1
  export BOOTSTRAP_VERSION_LOCK="$tmp/node.env" PATH=/usr/bin:/bin
  mkdir -p "$HOME" "$BOOTSTRAP_CACHE" "$tmp/node-test/bin"
  for tool in node npm npx; do
    printf '#!/bin/sh\necho v26.0.0\n' >"$tmp/node-test/bin/$tool"
    chmod +x "$tmp/node-test/bin/$tool"
  done
  archive="$BOOTSTRAP_CACHE/node-test.tar.xz"
  tar -cJf "$archive" -C "$tmp" node-test
  printf 'BOOTSTRAP_LOCK_SCHEMA=1\nNODE_VERSION=26.0.0\nNODE_FILE=node-test.tar.xz\nNODE_URL=offline\nNODE_SHA256=%s\n' \
    "$(sha256sum "$archive" | cut -d' ' -f1)" >"$BOOTSTRAP_VERSION_LOCK"
  bash "$bootstrap"
  bash "$bootstrap"
  for tool in node npm npx; do
    [[ "$HOME/.local/bin/$tool" -ef "$HOME/.local/share/node/versions/v26.0.0/bin/$tool" ]]
  done
  rm "$HOME/.local/bin/npm"
  touch "$HOME/.local/bin/npm"
  if bash "$bootstrap" 2>/dev/null; then exit 1; fi
  [[ ! -L "$HOME/.local/bin/npm" ]]
)

# Managed Pi can update itself. Verify compatibility without fnm, global npm,
# any download cache, or access to the operator's installation.
(
  export HOME="$tmp/pi" PATH=/usr/bin:/bin BOOTSTRAP_MODE=pi BOOTSTRAP_OFFLINE=1
  export XDG_DATA_HOME="$HOME/.local/share"
  agent="$HOME/.pi/agent"
  runtime="$XDG_DATA_HOME/pi-node/current/bin"
  mkdir -p "$runtime" "$agent/bin" "$agent/install" "$HOME/.local/bin"
  ln -s /bin/true "$runtime/node"
  ln -s /bin/true "$runtime/npm"
  printf '#!/bin/sh\ncat "$HOME/.pi/agent/install/current-version"\n' >"$agent/bin/pi"
  chmod +x "$agent/bin/pi"
  jq -n --arg path "$HOME/.local/bin/pi" \
    '{kind:"pi-managed-install",schemaVersion:1,layout:"releases-v1",entrypoint:{type:"symlink",path:$path}}' \
    >"$agent/install/managed-install.json"
  release() {
    local bin="$agent/install/releases/$1/node_modules/.bin"
    mkdir -p "$bin"
    ln -s /bin/true "$bin/pi"
    echo "$1" >"$agent/install/current-version"
  }
  release 1.10.0
  bash "$bootstrap" | grep -qx 'bootstrap-check:pi:1.10.0'
  [[ "$HOME/.local/bin/pi" -ef "$agent/bin/pi" ]]
  release 1.11.0
  bash "$bootstrap" | grep -qx 'bootstrap-check:pi:1.11.0'
  release 1.9.0
  if bash "$bootstrap" >"$tmp/pi.log" 2>&1; then echo 'Old Pi accepted' >&2; exit 1; fi
  grep -q 'older than' "$tmp/pi.log"
  release 1.12.0
  rm "$agent/install/releases/1.12.0/node_modules/.bin/pi"
  if bash "$bootstrap" >"$tmp/pi.log" 2>&1; then echo 'Broken release accepted' >&2; exit 1; fi
  grep -q 'Broken managed Pi release' "$tmp/pi.log"
  ln -sfn /bin/true "$HOME/.local/bin/pi"
  if bash "$bootstrap" >"$tmp/pi.log" 2>&1; then echo 'Foreign Pi accepted' >&2; exit 1; fi
  grep -q 'incorrect managed Pi link' "$tmp/pi.log"
  [[ "$HOME/.local/bin/pi" -ef /bin/true ]]
)

# Exercise the actual top-level set -e caller, not setup_ak in a conditional
# (which would suppress errexit inside the function). Both skips must finish.
BOOTSTRAP_SETUP_AK=0 run_clean_home >"$tmp/ak-disabled.log" 2>&1
grep -q 'Bootstrap complete' "$tmp/ak-disabled.log"
! grep -q 'standard passphrase-protected GPG identity' "$tmp/ak-disabled.log"
chmod 0644 "$tmp/home/git/ak/bin/ak"
BOOTSTRAP_SETUP_AK=1 run_clean_home >"$tmp/ak-not-executable.log" 2>&1
grep -q 'Bootstrap complete' "$tmp/ak-not-executable.log"
! grep -q 'standard passphrase-protected GPG identity' "$tmp/ak-not-executable.log"
rm "$tmp/home/git/ak/bin/ak"
BOOTSTRAP_SETUP_AK=1 run_clean_home >"$tmp/ak-missing.log" 2>&1
grep -q 'Bootstrap complete' "$tmp/ak-missing.log"
! grep -q 'standard passphrase-protected GPG identity' "$tmp/ak-missing.log"

# Never replace operator Cargo settings, including the legacy config filename.
mkdir -p "$tmp/home/.cargo"
printf 'operator config\n' >"$tmp/home/.cargo/config.toml"
if HOME="$tmp/home" BOOTSTRAP_DRY_RUN=1 bash "$root/setup-rust.sh"; then
  echo 'Rust setup accepted conflicting Cargo configuration.' >&2; exit 1
fi
grep -qx 'operator config' "$tmp/home/.cargo/config.toml"
mv "$tmp/home/.cargo/config.toml" "$tmp/home/.cargo/config"
if HOME="$tmp/home" BOOTSTRAP_DRY_RUN=1 bash "$root/setup-rust.sh"; then
  echo 'Rust setup accepted legacy Cargo configuration.' >&2; exit 1
fi

grep -qx 'operator config' "$tmp/home/.cargo/config"

# Exercise Rust setup with disposable state and commands, never real rustup.
rust_home="$tmp/rust-home"
rust_bin="$tmp/rust-bin"
mkdir -p "$rust_home" "$rust_bin"
cat >"$rust_bin/rustup" <<'EOF'
#!/usr/bin/env bash
set -euo pipefail
printf '%s\n' "$*" >>"$HOME/rustup.calls"
case "$*" in
  'run stable rustc --version'|'run stable cargo --version') [[ -f "$HOME/stable-installed" ]] ;;
  'toolchain install stable --profile minimal') touch "$HOME/stable-installed" ;;
  'default stable') [[ -f "$HOME/stable-installed" ]] ;;
  *) echo "Unexpected rustup call: $*" >&2; exit 1 ;;
esac
EOF
printf '#!/usr/bin/env bash\nexit 0\n' >"$rust_bin/cc"
cp "$rust_bin/cc" "$rust_bin/mold"
chmod 0755 "$rust_bin/"*
run_rust() {
  HOME="$rust_home" CARGO_HOME= RUSTUP_HOME="$rust_home/.rustup" \
    PATH="$rust_bin:$PATH" BOOTSTRAP_DRY_RUN=0 BOOTSTRAP_OFFLINE="$1" \
    bash "$root/setup-rust.sh"
}
if run_rust 1; then
  echo 'Offline Rust setup accepted a missing stable toolchain.' >&2; exit 1
fi
[[ ! -e "$rust_home/.cargo/config.toml" ]]
! grep -Eq '^(toolchain install|default)' "$rust_home/rustup.calls"
run_rust 0
grep -qx 'toolchain install stable --profile minimal' "$rust_home/rustup.calls"
grep -qx 'default stable' "$rust_home/rustup.calls"
printf '%s\n' '[target.x86_64-unknown-linux-gnu]' 'linker = "cc"' \
  'rustflags = ["-C", "link-arg=-fuse-ld=mold"]' >"$tmp/expected-cargo.toml"
cmp "$tmp/expected-cargo.toml" "$rust_home/.cargo/config.toml"
: >"$rust_home/rustup.calls"
run_rust 1
run_rust 0
! grep -q '^toolchain install' "$rust_home/rustup.calls"
cmp "$tmp/expected-cargo.toml" "$rust_home/.cargo/config.toml"
printf 'operator config\n' >"$rust_home/.cargo/config.toml"
: >"$rust_home/rustup.calls"
if run_rust 0; then
  echo 'Rust setup changed a conflicting configuration.' >&2; exit 1
fi
[[ ! -s "$rust_home/rustup.calls" ]]
grep -qx 'operator config' "$rust_home/.cargo/config.toml"
if HOME="$rust_home" CARGO_HOME="$tmp/custom-cargo" BOOTSTRAP_DRY_RUN=1 \
    bash "$root/setup-rust.sh"; then
  echo 'Rust setup accepted a custom CARGO_HOME.' >&2; exit 1
fi

# A fresh shell profile must create, but never truncate, Bash history before
# McFly initialization. Stub only the path helpers supplied by dot_bashrc.tmpl.
shell_home="$tmp/shell-home"
mkdir -p "$shell_home"
(
  HOME="$shell_home"
  HISTFILE="$shell_home/.bash_history"
  export XDG_DATA_HOME="$shell_home/.local/share"
  path_prepend() { :; }
  # shellcheck source=../../home/dot_bashrc_custom
  source "$bash_custom"
)
[[ -f "$shell_home/.bash_history" ]]
[[ $(stat -c %a "$shell_home/.bash_history") == 600 ]]
printf 'retained-history\n' >"$shell_home/.bash_history"
(
  HOME="$shell_home"
  HISTFILE="$shell_home/.bash_history"
  export XDG_DATA_HOME="$shell_home/.local/share"
  path_prepend() { :; }
  # shellcheck source=../../home/dot_bashrc_custom
  source "$bash_custom"
)
grep -qx 'retained-history' "$shell_home/.bash_history"
grep -Fqx 'exec node "$HOME/git/agent-skills/skills/web-search/web-search.mjs" "$@"' "$web_search"

# Verify run_onchange_after_20-wsl-config.sh.tmpl renders valid Bash and preserves
# existing [user]/[boot] sections when updating [interop] in /etc/wsl.conf.
if command -v chezmoi >/dev/null 2>&1; then
  rendered_wsl=$(DOTFILES_APPLY_WSL_INTEGRATION=1 chezmoi execute-template \
    --override-data '{"chezmoi":{"os":"linux"}}' --file "$template")
  bash -n <<<"$rendered_wsl"
  awk_body=$(sed -n '/^wsl_conf_merge() {/,/^}/p' <<<"$rendered_wsl")
  wsl_sample=$(printf '[user]\ndefault=jack\n\n[boot]\nsystemd=true\n')
  merged_wsl=$(
    eval "$awk_body"
    wsl_conf_merge <<<"$wsl_sample"
  )
  grep -qx 'default=jack' <<<"$merged_wsl"
  grep -qx 'systemd=true' <<<"$merged_wsl"
  grep -qx 'enabled=true' <<<"$merged_wsl"
  grep -qx 'appendWindowsPath=true' <<<"$merged_wsl"
fi

echo 'Bootstrap clean-home and static regression tests passed.'
