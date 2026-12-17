# Windows Terminal profile icons

This directory stores the custom profile icons referenced by [`scripts/configure-windows-terminal.ps1`](../../../../../scripts/configure-windows-terminal.ps1):

- `debian-official-swirl.png`: 32×32 transparent Debian swirl icon for the managed Debian WSL profile.
- `herdr-logo.png`: Herdr icon for the managed `herdr` profile.

On Windows, chezmoi deploys the PNG assets to `%LOCALAPPDATA%\dotfiles\icons`. They are excluded from Linux deployment by `.chezmoiignore`, and this `README.md` and `openlogo-nd.svg` are source-only files excluded from deployment on all platforms.

## Debian icon attribution and license

Debian Open Use Logo (no-wordmark red swirl), Copyright © 1999 Software in the Public Interest, Inc.

- Guidance and attribution: https://www.debian.org/logos/
- Original, unchanged SVG: https://www.debian.org/logos/openlogo-nd.svg
- Upstream offers LGPL-3.0-or-later or CC-BY-SA-3.0. This copy and rendered PNG are provided under [Creative Commons Attribution-ShareAlike 3.0 Unported](https://creativecommons.org/licenses/by-sa/3.0/), not the surrounding repository's license.
- The PNG transformation only scales and centers the logo on a transparent square with padding. It does not imply Debian endorsement.

## Reproduction and identity

| File | SHA-256 |
|---|---|
| `openlogo-nd.svg` | `89a3ca1a1bc91610edcc637457e7275a159309f4621829b2a0170e28970cac20` |
| `debian-official-swirl.png` | `96396037b9f3a834be452618d764afd7ecbde6b2ab9d421dc25e15447bea035d` |

Render with `@resvg/resvg-js` 2.6.2 and its matching platform binding. Base64-encode the SVG bytes and substitute them for `ENCODED` in this wrapper:

```xml
<svg xmlns="http://www.w3.org/2000/svg" width="32" height="32" viewBox="0 0 32 32"><image x="2" y="2" width="28" height="28" preserveAspectRatio="xMidYMid meet" href="data:image/svg+xml;base64,ENCODED"/></svg>
```

Use `new Resvg(wrapper, { background: 'rgba(0,0,0,0)' }).render().asPng()` and verify the output hash. No renderer dependency is needed to use the retained PNG.
