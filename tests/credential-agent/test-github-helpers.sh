#!/usr/bin/env bash
set -euo pipefail

repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)
gh_wrapper="$repo/home/dot_local/bin/executable_gh"
gitconfig_tmpl="$repo/home/dot_gitconfig.tmpl"

work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
mkdir -p "$work/wrap" "$work/real" "$work/akbin" "$work/home/.local/bin"

cp "$gh_wrapper" "$work/wrap/gh"
chmod 0755 "$work/wrap/gh"

cat >"$work/real/gh" <<'SH'
#!/usr/bin/env bash
printf 'REAL_ARGS=%s\n' "$*"
printf 'REAL_GITHUB_TOKEN=%s\n' "${GITHUB_TOKEN:-}"
printf 'REAL_GH_TOKEN=%s\n' "${GH_TOKEN:-}"
SH
chmod 0755 "$work/real/gh"

cat >"$work/akbin/ak" <<'SH'
#!/usr/bin/env bash
printf '%s\n' "$*" >>"$AK_CALL_LOG"
printf 'AK_MODE=%s\n' "${AK_INTERACTIVE_UNLOCK:-unset}" >>"$AK_CALL_LOG"
if [[ "${FAKE_AK_FAIL:-0}" == "1" ]]; then
    printf 'partial-token'
    exit 1
fi
printf 'synthetic-gh-token\r\n'
SH
chmod 0755 "$work/akbin/ak"

export AK_CALL_LOG="$work/ak.calls"
export AK_BIN="$work/akbin/ak"
export HOME="$work/home"

fail() {
    printf 'FAIL: %s\n' "$1" >&2
    exit 1
}

# 1. Injects GITHUB_TOKEN from fake ak without putting it in argv
: >"$AK_CALL_LOG"
out=$(env -u GITHUB_TOKEN -u GH_TOKEN -u AK_GITHUB_DISABLED PATH="$work/wrap:$work/real:$PATH" "$work/wrap/gh" auth status)
grep -qx 'REAL_ARGS=auth status' <<<"$out" || fail "unexpected argv passthrough: $out"
grep -qx 'REAL_GITHUB_TOKEN=synthetic-gh-token' <<<"$out" || fail "GITHUB_TOKEN was not injected"
grep -qx 'get github' "$AK_CALL_LOG" || fail "ak get github was not called"
grep -qx 'AK_MODE=0' "$AK_CALL_LOG" || fail "ak was not called with AK_INTERACTIVE_UNLOCK=0"

# 2. Passes through existing GITHUB_TOKEN untouched without calling ak
: >"$AK_CALL_LOG"
out=$(env -u GH_TOKEN -u AK_GITHUB_DISABLED GITHUB_TOKEN=existing-token PATH="$work/wrap:$work/real:$PATH" "$work/wrap/gh" api user)
grep -qx 'REAL_GITHUB_TOKEN=existing-token' <<<"$out" || fail "existing GITHUB_TOKEN was overridden"
[[ ! -s "$AK_CALL_LOG" ]] || fail "ak was called despite existing GITHUB_TOKEN"

# 3. Passes through existing GH_TOKEN untouched without calling ak
: >"$AK_CALL_LOG"
out=$(env -u GITHUB_TOKEN -u AK_GITHUB_DISABLED GH_TOKEN=existing-gh-token PATH="$work/wrap:$work/real:$PATH" "$work/wrap/gh" api user)
grep -qx 'REAL_GH_TOKEN=existing-gh-token' <<<"$out" || fail "existing GH_TOKEN was overridden"
grep -qx 'REAL_GITHUB_TOKEN=' <<<"$out" || fail "GITHUB_TOKEN should remain unset when GH_TOKEN is set"
[[ ! -s "$AK_CALL_LOG" ]] || fail "ak was called despite existing GH_TOKEN"

# 4. Passes through --version / help / completion without calling ak or warning
for arg in --version -v version --help -h help completion; do
    : >"$AK_CALL_LOG"
    out=$(env -u GITHUB_TOKEN -u GH_TOKEN FAKE_AK_FAIL=1 PATH="$work/wrap:$work/real:$PATH" "$work/wrap/gh" "$arg" 2>"$work/stderr")
    [[ ! -s "$AK_CALL_LOG" ]] || fail "ak was called for $arg"
    [[ ! -s "$work/stderr" ]] || fail "unexpected stderr for $arg: $(<"$work/stderr")"
    grep -qx "REAL_ARGS=$arg" <<<"$out" || fail "unexpected args for $arg: $out"
done

# 5. Respects AK_GITHUB_DISABLED=1
: >"$AK_CALL_LOG"
out=$(env -u GITHUB_TOKEN -u GH_TOKEN AK_GITHUB_DISABLED=1 PATH="$work/wrap:$work/real:$PATH" "$work/wrap/gh" auth status 2>"$work/stderr")
grep -qx 'REAL_GITHUB_TOKEN=' <<<"$out" || fail "token injected when AK_GITHUB_DISABLED=1"
[[ ! -s "$AK_CALL_LOG" ]] || fail "ak was called when AK_GITHUB_DISABLED=1"
[[ ! -s "$work/stderr" ]] || fail "unexpected stderr when AK_GITHUB_DISABLED=1"

# 6. Prints locked hint and still runs real gh when ak fails
: >"$AK_CALL_LOG"
out=$(env -u GITHUB_TOKEN -u GH_TOKEN -u AK_GITHUB_DISABLED FAKE_AK_FAIL=1 PATH="$work/wrap:$work/real:$PATH" "$work/wrap/gh" auth status 2>"$work/stderr")
grep -qx 'REAL_GITHUB_TOKEN=' <<<"$out" || fail "token should be empty when ak fails"
grep -Fq 'credential-unlock' "$work/stderr" || fail "missing locked hint on stderr"

# 7. dot_gitconfig.tmpl rendering for Alpine, Debian, and Windows
if command -v chezmoi >/dev/null 2>&1; then
    for distro in alpine debian; do
        rendered=$(chezmoi execute-template \
            --override-data "{\"chezmoi\":{\"os\":\"linux\",\"osRelease\":{\"id\":\"${distro}\"}}}" \
            --file "$gitconfig_tmpl")
        grep -qxF $'\tinteractive = never' <<<"$rendered" || fail "$distro gitconfig missing interactive = never"
        grep -qxF $'\thelper = !"$HOME/.local/bin/ak-git-credential"' <<<"$rendered" || fail "$distro gitconfig missing ak-git-credential"
    done
    rendered_win=$(chezmoi execute-template \
        --override-data '{"chezmoi":{"os":"windows"}}' \
        --file "$gitconfig_tmpl")
    grep -qxF $'\tselected = manager' <<<"$rendered_win" || fail "windows gitconfig missing selected = manager"
    if grep -q 'ak-git-credential' <<<"$rendered_win"; then
        fail "windows gitconfig should not reference ak-git-credential"
    fi
fi

printf 'github helper and gitconfig template tests passed\n'
