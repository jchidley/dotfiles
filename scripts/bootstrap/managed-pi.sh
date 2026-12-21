#!/usr/bin/env bash
# Sourced by the Debian bootstrap and the read-only Linux health check.
pi_node_dir="${XDG_DATA_HOME:-$HOME/.local/share}/pi-node"
pi_agent="$HOME/.pi/agent"
pi_entry="$HOME/.local/bin/pi"

pi_runtime_ok() {
  local bin="$pi_node_dir/current/bin"
  [[ -x "$bin/node" && -x "$bin/npm" ]] &&
    "$bin/node" -e 'const [major,minor] = process.versions.node.split(".").map(Number);
      process.exit(major > 22 || (major === 22 && minor >= 19) ? 0 : 1)'
}

managed_pi_version() {
  local root="$pi_agent/install" actual
  if [[ ! -L "$pi_entry" || ! -x "$pi_entry" || ! "$pi_entry" -ef "$pi_agent/bin/pi" ]]; then
    echo "Missing or incorrect managed Pi link: $pi_entry -> $pi_agent/bin/pi" >&2
    return 1
  fi
  if ! jq -e --arg path "$pi_entry" '
      .kind == "pi-managed-install" and .schemaVersion == 1 and .layout == "releases-v1"
      and .entrypoint.type == "symlink" and .entrypoint.path == $path
    ' "$root/managed-install.json" >/dev/null; then
    echo "Invalid managed Pi marker: $root/managed-install.json" >&2
    return 1
  fi
  if ! pi_runtime_ok; then
    echo "Missing or incompatible Pi runtime: $pi_node_dir/current (Node >=22.19 and npm)" >&2
    return 1
  fi
  if ! actual=$(PATH=/usr/bin:/bin "$pi_entry" --version) ||
     [[ ! $actual =~ ^[0-9]+\.[0-9]+\.[0-9]+$ || ! -r "$root/current-version" ||
        $(<"$root/current-version") != "$actual" || ! -x "$root/releases/$actual/node_modules/.bin/pi" ]]; then
    echo "Broken managed Pi release or invalid version in $root" >&2
    return 1
  fi
  if dpkg --compare-versions "$actual" lt "$PI_VERSION"; then
    echo "Pi $actual is older than $PI_VERSION; run pi update" >&2
    return 1
  fi
  printf '%s\n' "$actual"
}

install_pi_runtime() (
  if pi_runtime_ok; then return 0; fi
  local archive tmp target="$pi_node_dir/${NODE_FILE%.tar.xz}"
  [[ ! -e "$pi_node_dir/current" && ! -L "$pi_node_dir/current" ]] ||
    fail "Incompatible Pi runtime at $pi_node_dir/current"
  archive=$(fetch_locked pi-node "$NODE_FILE" "$NODE_URL" "$NODE_SHA256")
  mkdir -p "$pi_node_dir"
  tmp=$(mktemp -d "$pi_node_dir/.stage.XXXXXX")
  trap 'rm -rf "$tmp"' EXIT
  tar -xJf "$archive" -C "$tmp"
  mv -Tn "$tmp/${NODE_FILE%.tar.xz}" "$target"
  [[ $("$target/bin/node" --version) == "v$NODE_VERSION" && -x "$target/bin/npm" ]] ||
    fail "Invalid Pi Node installation at $target"
  ln -sT "$target" "$pi_node_dir/current"
)

install_pi_release() (
  local installer package lock tmp
  installer=$(fetch_locked pi-installer "pi-install-$PI_INSTALLER_SHA256.sh" "$PI_INSTALLER_URL" "$PI_INSTALLER_SHA256")
  package=$(fetch_locked pi-package "pi-$PI_VERSION-package.json" "$PI_RELEASE_URL/package.json" "$PI_PACKAGE_SHA256")
  lock=$(fetch_locked pi-lock "pi-$PI_VERSION-package-lock.json" "$PI_RELEASE_URL/package-lock.json" "$PI_LOCK_SHA256")
  tmp=$(mktemp -d)
  trap 'rm -rf "$tmp"' EXIT
  mkdir -p "$tmp/$PI_VERSION" "$HOME/.local/bin"
  printf '{"version":"%s"}\n' "$PI_VERSION" >"$tmp/latest"
  cp "$package" "$tmp/$PI_VERSION/package.json"
  cp "$lock" "$tmp/$PI_VERSION/package-lock.json"

  # Use the pinned official installer, replacing only its live release lookup.
  # Its manifest validation, npm ci, smoke test and activation run unchanged.
  [[ $(tail -n 1 "$installer") == 'pi_installer_main "$@"' ]] || fail "Unexpected Pi installer entrypoint"
  head -n -1 "$installer" >"$tmp/install.sh"
  cat >>"$tmp/install.sh" <<'SH'
download_installer_artifact() { cp "$1" "$2"; }
pi_installer_main "$@"
SH
  local offline=false
  if [[ "$BOOTSTRAP_OFFLINE" == 1 ]]; then offline=true; fi
  env -i HOME="$HOME" PATH="$HOME/.local/bin:$pi_node_dir/current/bin:/usr/bin:/bin" \
    XDG_DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}" TMPDIR="$tmp" \
    PI_INSTALLER_API_BASE="$tmp" PI_CODING_AGENT_DIR="$pi_agent" npm_config_offline="$offline" \
    setsid --wait sh "$tmp/install.sh" </dev/null
)

install_pi() {
  local actual
  if [[ "$BOOTSTRAP_DRY_RUN" == 1 ]]; then
    echo "DRY-RUN: ensure managed Pi $PI_VERSION or newer at $pi_entry"
    return
  fi
  install_pi_runtime
  if [[ ! -e "$pi_entry" && ! -L "$pi_entry" ]]; then
    if [[ -x "$pi_agent/bin/pi" && -f "$pi_agent/install/managed-install.json" ]]; then
      mkdir -p "$HOME/.local/bin"
      ln -sT "$pi_agent/bin/pi" "$pi_entry"
    elif [[ -e "$pi_agent/install" || -e "$pi_agent/bin/pi" ]]; then
      fail "Incomplete managed Pi installation at $pi_agent"
    else
      install_pi_release
    fi
  fi
  actual=$(managed_pi_version) || fail "Managed Pi verification failed"
  marker pi "$actual"
}
