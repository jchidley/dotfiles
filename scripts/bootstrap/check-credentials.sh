#!/usr/bin/env bash
# Inspect file and agent metadata only. Never decrypt a credential or start an agent.
set -euo pipefail
vault=${AK_DIR:-$HOME/git/ak}
key=${SSH_KEY_PATH:-$HOME/.ssh/id_ed25519}
failed=0
present() { [[ -f $1 && -s $1 && -r $1 ]]; }

if present "$vault/secrets/github.gpg"; then
    echo 'GitHub: encrypted AK credential present (access not tested).'
else
    echo 'GitHub: missing or unreadable AK github credential. Provision with ak set github.' >&2
    if present "$vault/secrets/git.gpg"; then
        echo 'AK has a separate git entry; the GitHub helper requests github.' >&2
    fi
    failed=1
fi
if present "$key" && present "$vault/secrets/ssh-key.gpg"; then
    echo 'SSH: private key and encrypted AK ssh-key present.'
else
    echo 'SSH: not fully provisioned (optional for GitHub HTTPS).'
fi

# KEYINFO field 5 (after "S KEYINFO") indicates cached passphrase status.
# Only count encryption keys belonging to the configured AK identity.
if ! present "$vault/.gpg-key-id" ||
   ! grips=$(gpg --batch --no-autostart --no-auto-check-trustdb --with-colons --with-keygrip \
       --list-keys -- "$(<"$vault/.gpg-key-id")" 2>/dev/null |
       awk -F: '$1=="pub" || $1=="sub" {encrypt=($12 ~ /e/)} $1=="grp" && encrypt {print $10}') ||
   [[ -z $grips ]]; then
    echo 'GPG: configured AK encryption key not found.' >&2
    failed=1
elif gpg-connect-agent --no-autostart 'KEYINFO --list' /bye 2>/dev/null |
    awk -v grips="$grips" 'BEGIN {split(grips,a); for (i in a) keys[a[i]]=1}
        $1=="S" && $2=="KEYINFO" && ($3 in keys) && $7=="1" {cached=1}
        END {exit !cached}'; then
    echo 'GPG: AK encryption key passphrase cached.'
else
    echo 'GPG: no AK passphrase cache confirmed; run credential-unlock in a terminal.'
fi
exit "$failed"
