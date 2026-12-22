# Debian bootstrap

For current Debian4 backup status, see [../wsl-backup/STATUS.md](../wsl-backup/STATUS.md). Debian4 was created from the official Debian WSL distribution with default user `jack`; the retained-builder default described below uses the earlier pinned rootfs and is **not** the Debian4 installation source.

`debian-bootstrap-safe.sh` rebuilds the declared WSL workspace without relying on tools, credentials, or shell state inherited from an older installation. It is repository-only code: chezmoi does not render it into `~/scripts`.

The script must run as the target Linux user, not root. It uses `sudo` only for Debian packages and root-owned backup components. User tools, repositories, chezmoi state, and verification run as that user with an owned `HOME` and `/run/user/<uid>`.

## Reproducible inputs

`bootstrap-versions.env` pins the exact x86-64 versions, URLs, and SHA-256 hashes of chezmoi, Node.js, McFly, Herdr, uv, and Pi. Downloads enter `~/.cache/dotfiles-bootstrap` only after hash verification and are moved into place atomically.

Normal mode downloads a missing or invalid cached artifact. Offline mode accepts verified cache hits only:

```bash
BOOTSTRAP_OFFLINE=1 bash scripts/bootstrap/debian-bootstrap-safe.sh
```

Updating a tool requires updating its version, URL, filename, and hash together and then passing the clean-room test. System packages come from the Debian sources configured on the target; the bootstrap does not silently rewrite those sources. They include `gh`, `git-delta`, Helix, Neovim, ripgrep, and `fd-find` because managed Git and agent workflows depend on their commands. Bootstrap verifies their Debian paths, exposes `fd` as a user-local link to Debian's `fdfind`, installs the locked standalone Herdr and `uv`/`uvx` releases, and records relevant versions.

## Tool inventory and home links

Run `uv run --no-project --offline scripts/bootstrap/check-tools.py` in a
normal login shell on Debian, WSL or Windows. `tools.tsv` records the
expected executable directories; a dash means that platform is not checked.
The audit reports shadowed copies separately from missing or unexpected
first matches. It checks Node's major version against the version lock.
`check-linux.sh` checks the exact bootstrap versions independently of PATH.

Bootstrap installs the tool binaries and checks out the repositories.
A targeted symlink-only chezmoi apply provides fd, the workspace shortcut
and AK links before credential setup. The full home apply and host
integration remain separate.

## Development Node

Use Node 26 LTS natively on each OS. Windows uses Scoop's `nodejs-lts`.
On Debian/WSL, install or refresh just the pinned official runtime with:

```bash
BOOTSTRAP_MODE=node bash scripts/bootstrap/debian-bootstrap-safe.sh
```

`~/.local/bin/{node,npm,npx}` point through `~/.local/share/node/current`
to `versions/v<version>`. To roll back, select a previous installed version
with `ln -sfnT "$HOME/.local/share/node/versions/v<version>" "$HOME/.local/share/node/current"`.
No shell version switcher is needed. Node 26 does not bundle Corepack.

## Managed Pi

New installations use the official Pi managed installer, not an npm global
package. Bootstrap verifies the installer and release manifests against
`bootstrap-versions.env`, supplying the pinned manifests instead of querying
the latest release. The installer runs npm ci with that dependency lock.
Offline installation uses the bootstrap artifacts and npm's dependency cache.

`~/.local/bin/pi` links to `~/.pi/agent/bin/pi`. The launcher uses a private
Node runtime under `${XDG_DATA_HOME:-~/.local/share}/pi-node/current`.
Bootstrap provisions it from the locked Node archive if absent, independently of the
development runtime. On Linux, Pi's Bash command prefix puts
`~/.local/bin` first for development commands without changing the runtime
used by the managed launcher and updater.

To install or check just Pi on an existing Debian machine:

```bash
BOOTSTRAP_MODE=pi bash scripts/bootstrap/debian-bootstrap-safe.sh
```

This also restores a missing launcher link. Use `pi update` for later releases.
Bootstrap keeps a working newer release and records its actual version.

## Rust development

Rust development is included: Debian packages `rustup`, `build-essential`, and `mold`, followed by `bash scripts/bootstrap/setup-rust.sh` as the normal user. The helper installs stable Rust with the minimal profile when absent, selects it as the default, and configures `~/.cargo/config.toml` to use `cc -fuse-ld=mold` for `x86_64-unknown-linux-gnu`. Other targets are unchanged. Existing conflicting Cargo configuration is rejected, not overwritten. Offline reruns require an installed stable toolchain; ordinary reruns do not update it. Stable is a rolling channel, not an exact version lock; projects may pin their own toolchains.

## Repository selection

`workspace-repos.tsv` is the executable inventory. Each row assigns one explicit public repository to a group, destination, and profile. Initial clones use HTTPS and therefore do not require SSH keys. Existing Git checkouts are preserved. Chezmoi's authoritative dotfiles checkout remains at `~/.local/share/chezmoi`; bootstrap exposes the same checkout at `~/git/dotfiles` through a guarded symlink so normal Git work does not create a second divergent clone.

- `foundation`: dotfiles, `ak`, agent skills, and maintained tools
- `active`: actively maintained first-party projects
- `references`: deliberate upstream or fork checkouts
- `optional`: machine- or task-specific repositories

`BOOTSTRAP_MODE=core` selects `foundation`. `BOOTSTRAP_MODE=full` selects all declared groups for the selected profile; it does **not** mean every GitHub repository. The script creates repository parent directories, never a manifest-owned destination such as `~/tools`.

## Build a retained WSL distribution

Do not paste a multi-step root setup or clone an existing VHDX. From PowerShell 7 in this repository, preview the complete retained build:

```powershell
./scripts/bootstrap/New-BootstrappedDebianWsl.ps1 -Distribution DebianTest
```

The default Debian 13.5 profile owns the verified local rootfs cache path, its SHA-256, and `C:\WSL\<distribution>`. Advanced callers may override all three explicitly.

After checking the plan, repeat with `-Execute`. The builder owns the pristine import, root and user setup, bootstrap, interactive verification, failure cleanup, and final stop. It retains a successful distribution and never copies secrets or enables host-wide WSL integration.

If a prior manual command imported the exact distribution at the exact install path but did not complete setup, add `-ResumeExisting`. Preview verifies the registry path first. A resumed distribution is never unregistered automatically if setup fails; this avoids deleting an adopted VHDX.

## Run inside an existing Debian installation

From the authoritative chezmoi source checkout (`~/.local/share/chezmoi`):

```bash
BOOTSTRAP_MODE=core BOOTSTRAP_PROFILE=dev bash scripts/bootstrap/debian-bootstrap-safe.sh
```

Inspect behavior without system, network, or filesystem changes:

```bash
BOOTSTRAP_DRY_RUN=1 SKIP_SYSTEM_PACKAGES=1 bash scripts/bootstrap/debian-bootstrap-safe.sh
```

Apply the Linux home state after reviewing `chezmoi diff`:

```bash
APPLY_CHEZMOI=1 bash scripts/bootstrap/debian-bootstrap-safe.sh
```

Host-wide WSL integration is intentionally separate. It enables Windows executable interop and can modify Windows `.wslconfig` and Linux `/etc/wsl.conf`. Opt in only when that is the intended machine policy:

```bash
APPLY_CHEZMOI=1 DOTFILES_APPLY_WSL_INTEGRATION=1 bash scripts/bootstrap/debian-bootstrap-safe.sh
```

Without that variable, ordinary chezmoi application does not render or run the integration script.

Successful interactive runs also initialize AK. If no secret key exists, the bootstrap creates `Jack Chidley <jack@chidley.org>` using GnuPG's `future-default` profile (Ed25519 signing/certification key with Cv25519 encryption subkey) with no expiry, then runs `ak init`. GnuPG pinentry asks the owner to enter and confirm the passphrase; the bootstrap never receives or records it. Existing valid AK key selections are preserved. Noninteractive clean-room builders set `BOOTSTRAP_SETUP_AK=0`; use the same explicit override only when identity setup is intentionally deferred.

Successful runs emit a marker for each tool and repository and write `~/.local/state/dotfiles-bootstrap/installed-manifest.json`. The manifest records exact installed versions and commits and explicitly records that secrets were not copied.

## Tests

Fast, side-effect-free clean-home regression test:

```bash
bash scripts/bootstrap/test-bootstrap.sh
```

PowerShell 7.4+ preview and route regression tests for `Set-WindowsAkRoute.ps1` and `New-BootstrappedDebianWsl.ps1` without modifying live state:

```powershell
pwsh.exe -NoLogo -NoProfile -File scripts/bootstrap/Test-BootstrapPowerShell.ps1
```

A full clean-room test imports an explicitly hash-bound Debian rootfs as a disposable physical-host WSL distribution, runs the bootstrap, checks an interactive login, repeats it offline, and unregisters it in `finally`. Preview is the default; `-Execute` is required because WSL registration affects the physical host:

```powershell
./scripts/bootstrap/Test-PristineDebianBootstrap.ps1 `
  -RootfsPath C:\path\to\debian-rootfs.tar.gz `
  -ExpectedRootfsSha256 <64-hex-hash> `
  -InstallPath C:\WSL\Dotfiles-Bootstrap-Test `
  -Execute
```

Use only a new disposable install path and a distribution name beginning `Dotfiles-Bootstrap-Test-`.

## Check an existing Debian machine

Run `bash scripts/bootstrap/check-linux.sh` from the dotfiles checkout.
It checks foundation repositories, AK integration files, link targets, required
executables and tool versions against the bootstrap lock. It returns nonzero
for drift. For managed Pi it checks the link, install marker, private runtime
and active release. A working newer stable Pi is informational; older, missing
or broken installations fail. The credential check reports missing GitHub
provisioning as an error, and reports optional SSH and GPG cache state separately.
It does not fetch repositories or decrypt vault credentials. A full `chezmoi apply` reconciles the AK, direnv, fd and workspace
links. Bootstrap also creates them when home configuration is deferred.

## AK credential population is a separate migration

The default interactive bootstrap creates and selects the fresh AK/GnuPG identity, but it never copies GPG private keys, encrypted AK service files, SSH keys, credentials, or history. Secret transfer is a separate operation and must never place plaintext in files, arguments, environment variables, logs, or agent output. Owner passphrase interaction remains private.

`Set-WindowsAkRoute.ps1` remains the reviewed preview/`-Execute` mechanism for any later Windows AK route change.
