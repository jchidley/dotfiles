# Windows Terminal configuration

Windows Terminal owns and rewrites its live `settings.json`, so chezmoi does not replace the file directly. Instead, `scripts/configure-windows-terminal.ps1` reads the live file, applies a portable managed policy, preserves unrelated settings and machine-specific profiles, validates the JSON, and replaces the file atomically.

## Managed policy

- **UI & font**: copy without formatting, copy on selection, equal-width tabs, no tab-row acrylic, `SauceCodePro Nerd Font` at 12 pt, and the `Gruvbox Dark (Hard)` color scheme.
- **Core profiles (always ordered first)**:
  1. **PowerShell 7** (`pwsh.exe`) — default profile.
  2. **herdr** (`%USERPROFILE%\.herdr\packages\standalone\current\herdr.exe`) with Herdr's logo.
  3. **Debian** — resolves the machine's Debian WSL distro from `-DebianDistro` or `~/.config/ak/vault.conf` (`wsl_distro=...`), defaulting to `Debian`, adopts the existing profile GUID if present, launches `wsl.exe -d <distro> -u jack --exec bash --login`, and uses the preserved Debian swirl icon.
  4. **Command Prompt** (`cmd.exe`).
- **Hidden profiles**: Windows PowerShell 5.1 is always hidden; `LFS-Builder` is hidden only if it already exists on that machine (never created on machines without it).
- **Machine-specific profiles & settings**: actions, keybindings, menus, themes, unrelated schemes, extra WSL/SSH/custom profiles, and unmanaged profile defaults remain untouched and are preserved after the four core profiles.

## Native Herdr: stray Base64 at the prompt

On Windows Terminal with native Herdr 0.9.5, stray text like `/FBQU/xQUFP8UFBT…` can be Kitty image data drawn over the Pi prompt, not typed input (see [Herdr #5657](https://github.com/herdrdev/herdr/issues/5657)).

A normal Windows `chezmoi apply` sets `[terminal].kitty_graphics = false` in `%APPDATA%\herdr\config.toml` via [the Windows-only Herdr template](../home/AppData/Roaming/herdr/modify_config.toml). No opt-in is required. The template preserves other TOML settings; when it changes the value it reserializes the file (comments and formatting may change). If the value is already `false`, the file is left unchanged.

This disables inline Kitty rendering in native Herdr, not Pi image attachments. It does not change WSL/Linux Herdr or Windows Terminal settings. Reconnect the Herdr client to pick up the change; there is no need to restart the server or existing Pi sessions. Revisit the workaround after verifying an upstream fix on Windows.

## Source layout

```text
scripts/configure-windows-terminal.ps1        portable profile policy and atomic settings mutation
home/AppData/Local/dotfiles/icons/                 stable custom profile icons (see icons/README.md)
home/run_onchange_after_50-windows-terminal.ps1.tmpl  opt-in chezmoi hook (DOTFILES_APPLY_WSL_INTEGRATION=1)
tests/windows-terminal/                       non-live fixtures and regression tests
```

## Apply and test

PowerShell 7 (`pwsh.exe`) is required.

From Windows (PowerShell 7):

```powershell
pwsh.exe -NoProfile -File tests/windows-terminal/test-configure-windows-terminal.ps1
```

Apply from Windows (PowerShell 7):

```powershell
$env:DOTFILES_APPLY_WSL_INTEGRATION = 1
chezmoi apply -v
```

Dry-run against an alternate settings file from PowerShell 7:

```powershell
& .\scripts\configure-windows-terminal.ps1 `
  -SettingsPath C:\Temp\terminal-settings.json `
  -DebianDistro Debian `
  -WhatIf
```

`-WhatIf` performs discovery and transformation without creating directories or modifying `settings.json`.
