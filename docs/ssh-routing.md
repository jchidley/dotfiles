# NUC (`wykh32j`) SSH routing and Herdr

## Router DNS (source of truth)

DHCP and LAN DNS live on the Alpine router at `root@10.0.0.1` in `/etc/dnsmasq-nucs.conf` (served by `dnsmasq` behind `unbound`, persisted across reboots with `lbu commit`):

- **Default & OS-specific names** (`wykh32j.chidley.home`, `wykh32j-deb.chidley.home`, `wykh32j-win.chidley.home`, `wykh32j-alp.chidley.home`) return **both** A records: Wi-Fi (`10.0.1.124`) and Ethernet (`10.0.1.104`).
- **Interface-specific names** pin to one link:
  - Wi-Fi only (`10.0.1.124`): `wykh32j-wifi.chidley.home`, `wykh32j-deb-wifi.chidley.home`, `wykh32j-win-wifi.chidley.home`, `wykh32j-alp-wifi.chidley.home`
  - Ethernet only (`10.0.1.104`): `wykh32j-eth.chidley.home`, `wykh32j-deb-eth.chidley.home`, `wykh32j-win-eth.chidley.home`, `wykh32j-alp-eth.chidley.home`

## Managed SSH configuration

`home/private_dot_ssh/private_config` manages `~/.ssh/config` without hardcoding NUC IPs or using a `ProxyCommand`. Ordinary `chezmoi apply` does not depend on the NUC being online.

- **`wykh32j`** (typical default) and its interface variants (`wykh32j-wifi`, `wykh32j-eth`) use `HostKeyAlias wykh32j.chidley.home`, which trusts the independently verified Debian, Windows, and Alpine host keys while failing closed on any unknown key.
- **OS-specific aliases** (`wykh32j-deb`, `wykh32j-win`, `wykh32j-alp`, and their `-wifi` / `-eth` variants) pin `HostKeyAlias` to that single OS so automation fails closed if another OS is booted.
- All `wykh32j*` aliases set `StrictHostKeyChecking yes`, `CheckHostIP no`, `UpdateHostKeys no`, `VerifyHostKeyDNS no`, `ConnectTimeout 3` (for fast failover across the two A records), and `IPQoS none` (scoped to `wykh32j*`, not globally, to avoid DSCP/QoS command-session stalls).

Apply only the managed SSH config:

```bash
chezmoi diff ~/.ssh/config
chezmoi apply ~/.ssh/config
```

## Per-client prerequisites (unmanaged)

These remain machine-local and are intentionally not stored in chezmoi:

- LAN DNS resolving `.chidley.home` via `10.0.0.1`.
- Private identity `~/.ssh/id_ed25519`.
- Independently verified host keys in `~/.ssh/nuc-known_hosts`, with `wykh32j.chidley.home` listed alongside each OS hostname so `wykh32j` accepts any verified OS on that machine while OS-specific aliases stay single-key:

  ```text
  wykh32j-win.chidley.home,wykh32j.chidley.home ssh-ed25519 <verified-windows-key>
  wykh32j-deb.chidley.home,wykh32j.chidley.home ssh-ed25519 <verified-debian-key>
  wykh32j-alp.chidley.home,wykh32j.chidley.home ssh-ed25519 <verified-alpine-key>
  ```

Do not disable host-key checking or auto-trust a newly observed key to make a route work.

## Per-client Herdr setup

Herdr's saved machines live in `~/.local/state/herdr/client/endpoints.json` and `~/.local/state/herdr/client/ssh-metadata/<id>.json`. These runtime state files are intentionally **not** managed by chezmoi so syncing dotfiles never overwrites another client's saved machines or requires the NUC to be online during `chezmoi apply`.

On each client computer, first check whether a matching profile already exists:

```bash
herdr machine list
```

If `wykh32j` (session `default`) is not yet saved, add it explicitly while the NUC is reachable:

```bash
herdr machine add wykh32j --remote-session default
```

Skip `herdr machine add` when a matching profile is already saved: `machine add` prepares the remote Herdr server and has remote effects. Herdr's `machine rename` changes only the display label, not the SSH target.

## Verification

```bash
uv run -m unittest tests/test_ssh_routing.py
bash scripts/bootstrap/test-bootstrap.sh
ssh -G wykh32j | grep -E '^(hostname|hostkeyalias|user|stricthostkeychecking|connecttimeout|ipqos) '
ssh -o BatchMode=yes wykh32j hostname
herdr machine status
herdr --machine wykh32j agent list
```
