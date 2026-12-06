# Debian NUC SSH routing and Herdr

## Managed configuration

`private_dot_ssh/private_config` manages `~/.ssh/config` on Windows and Linux.

| SSH alias | Router DNS name | Debian interface |
| --- | --- | --- |
| `wykh32j-deb` (default), `wykh32j-deb-wifi` | `wykh32j-deb.chidley.home` | Wi-Fi, `10.0.1.124` |
| `wykh32j-deb-eth` (manual fallback) | `wykh32j-deb-eth.chidley.home` | Ethernet, `10.0.1.104` |

The Alpine router at `10.0.0.1` owns those DNS records and DHCP reservations
in `/etc/dnsmasq-nucs.conf`. Unbound forwards `chidley.home` to dnsmasq. Keep
the generic and other OS names on their existing addresses. Validate config
changes with `dnsmasq --test`, reload by restarting dnsmasq, verify DNS and SSH,
then review `lbu status` before saving with `lbu commit`.

The older SSH aliases, including `wykh32j-deb.local`, also select the default
Wi-Fi route. SSH does not depend on mDNS or a Node proxy. Ethernet fallback
requires explicitly selecting `wykh32j-deb-eth`; an existing connection can
drop when its interface goes down. The obsolete `debian-nuc` alias is not
configured.

Prerequisites remain machine-local and are not copied into this repository:

- The private identity `~/.ssh/id_ed25519`.
- The independently verified Debian host key under
  `wykh32j-deb.chidley.home` in `~/.ssh/nuc-known_hosts`.
- Optional additional OS-specific aliases in `~/.ssh/nuc-names.conf`, included
  after the managed Debian block. Keep the Debian entry in the managed config
  only. OpenSSH ignores a missing include file.

Do not disable host-key checking or automatically trust a newly observed key to
make a route work. Provision verified host trust separately on a new machine.

Apply only the managed SSH config:

```bash
chezmoi diff ~/.ssh/config
chezmoi apply ~/.ssh/config
```

Existing installations may still have an unused `~/.ssh/wykh32j-route.cjs`
from before the migration.

## Herdr machine-local state

The saved machine has label **and SSH target** `wykh32j-deb`, session `default`,
and remains enabled. Its existing ID is `b5c5f769131f7ff7c9adbf8c458221d0`.
The target was updated in both:

- `~/.local/state/herdr/client/endpoints.json`
- `~/.local/state/herdr/client/ssh-metadata/b5c5f769131f7ff7c9adbf8c458221d0.json`

These runtime records are intentionally not managed by chezmoi: synchronizing
whole files could overwrite another machine's saved endpoints. Herdr's rename
command changes only the label, not the SSH target. Avoid using `machine add`
just to rename a target: it prepares the remote server and has remote effects.
No remote Herdr server start, restart, or installation was needed for this change.

## Verification

```bash
node --test tests/ssh-routing.test.mjs
bash scripts/bootstrap/test-bootstrap.sh
herdr machine list
ssh -o BatchMode=yes wykh32j-deb hostname
ssh -o BatchMode=yes wykh32j-deb-wifi hostname
ssh -o BatchMode=yes wykh32j-deb-eth hostname
```

The configuration tests check that every Debian alias connects directly and
keeps the pinned host key. To verify either link works alone, make a fresh
connection through Ethernet with Wi-Fi down, then through Wi-Fi with Ethernet
down.
