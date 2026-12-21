# shellcheck shell=bash
credential_login_visible() {
    [[ $OSTYPE == linux* && $- == *i* && -t 0 && -t 1 &&
       -n ${TERM:-} && $TERM != dumb ]]
}

credential_login_automatic() {
    credential_login_visible && [[ ${AK_PROFILE_REFRESH:-1} != 0 &&
        -z ${SSH_CONNECTION:-} && -z ${SSH_TTY:-} ]]
}

credential-unlock() {
    if ! credential_login_visible; then
        printf 'credential-unlock requires a visible interactive Linux terminal.\n' >&2
        return 1
    fi
    unset DIRENV_WATCHES
    credential_login
}

credential-reset() {
    if ! credential_login_visible; then
        printf 'credential-reset requires a visible interactive Linux terminal.\n' >&2
        return 1
    fi
    unset DIRENV_WATCHES
    credential_login reset
}

credential_login_seconds() {
    local seconds rest
    read -r seconds rest </proc/uptime
    printf '%s\n' "${seconds%%.*}"
}

credential_session_deadline() {
    local record=${1:-"${XDG_RUNTIME_DIR:-$HOME/.ssh}/credential-session"}
    local boot saved_boot='' deadline='' pid='' start='' saved_start=''
    [[ -r $record ]] && read -r saved_boot deadline pid saved_start <"$record" || return 1
    boot=$(</proc/sys/kernel/random/boot_id)
    [[ $saved_boot == "$boot" && $deadline =~ ^[0-9]+$ &&
       $pid =~ ^[0-9]+$ && -r /proc/$pid/stat ]] || return 1
    start=$(awk '{print $22}' "/proc/$pid/stat")
    [[ -n $start && $start == "$saved_start" ]] || return 1
    printf '%s\n' "$deadline"
}

credential_session_remaining() {
    local record=${1:-"${XDG_RUNTIME_DIR:-$HOME/.ssh}/credential-session"}
    local margin=${2:-0}
    local deadline now seconds
    deadline=$(credential_session_deadline "$record") || return 1
    now=$(credential_login_seconds)
    seconds=$((deadline - now - margin))
    (( seconds > 0 )) || return 1
    printf '%d\n' "$seconds"
}

credential_login() {
    credential_login_visible || return 0
    local directory=${XDG_RUNTIME_DIR:-$HOME/.ssh}
    local key=${SSH_KEY_PATH:-$HOME/.ssh/id_ed25519}
    local ttl=${SSH_KEY_CACHE_TTL:-72000}
    local now deadline=0 boot saved_boot='' pid='' start='' saved_start='' lock_fd old_pid old_start
    local record="$directory/credential-session"
    [[ $ttl =~ ^[1-9][0-9]*$ ]] && ((ttl <= 72000)) || return 1
    local secrets="${AK_DIR:-$HOME/git/ak}/secrets" service
    if [[ ! -x $HOME/.local/bin/ak ]]; then
        echo 'Cannot unlock: ~/.local/bin/ak is missing or not executable.' >&2
        return 1
    fi
    if [[ -f $key && -s $secrets/ssh-key.gpg && -r $secrets/ssh-key.gpg ]]; then
        service=ssh-key
    elif [[ -s $secrets/github.gpg && -r $secrets/github.gpg ]]; then
        service=github
    else
        echo 'Cannot unlock: no provisioned SSH key pair with AK ssh-key, or AK github credential. For GitHub HTTPS use ak set github.' >&2
        return 1
    fi
    export GPG_TTY
    GPG_TTY=$(tty)
    if [[ $service == ssh-key ]]; then
        credential_agent_start || return 1
    else
        mkdir -p -m 0700 "$directory" || return 1
    fi
    exec {lock_fd}>"$directory/credential-login.lock"
    if ! flock -n "$lock_fd"; then
        printf 'Another terminal is unlocking credentials; waiting for it (Ctrl-C to cancel).\n' >&2
        flock "$lock_fd" || { exec {lock_fd}>&-; return 1; }
    fi
    (
        boot=$(</proc/sys/kernel/random/boot_id)
        now=$(credential_login_seconds)
        if deadline=$(credential_session_deadline "$record"); then
            read -r _ _ pid start <"$record" || { deadline=0; pid=''; start=''; }
        else
            deadline=0
        fi
        if [[ ${1:-} == reset ]] || ((now >= deadline)) ||
           ! AK_INTERACTIVE_UNLOCK=0 "$HOME/.local/bin/ak" get "$service" >/dev/null 2>&1; then
            if [[ $service == ssh-key ]] && credential_agent_key_loaded "$key"; then ssh-add -d "$key.pub" >/dev/null 2>&1 || exit 1; fi
            rm -f -- "$record" || exit 1
            old_pid=$(gpg-connect-agent 'GETINFO pid' /bye | awk '$1=="D" {print $2}') || exit 1
            [[ $old_pid =~ ^[0-9]+$ ]] || exit 1
            old_start=$(awk '{print $22}' "/proc/$old_pid/stat") || exit 1
            gpgconf --kill gpg-agent || exit 1
            for ((attempt=0; attempt<50; attempt++)); do
                [[ -r /proc/$old_pid/stat ]] || break
                [[ $(awk '{print $22}' "/proc/$old_pid/stat" 2>/dev/null) == "$old_start" ]] || break
                sleep 0.1
            done
            if [[ -r /proc/$old_pid/stat && $(awk '{print $22}' "/proc/$old_pid/stat" 2>/dev/null) == "$old_start" ]]; then
                printf 'GPG agent did not exit; credential window was not reset.\n' >&2
                exit 1
            fi
            now=$(credential_login_seconds)
            deadline=$((now + ttl))
            printf 'Unlock GPG for %s (maximum %s seconds).\n' "$service" "$ttl" >&2
            AK_INTERACTIVE_UNLOCK=1 "$HOME/.local/bin/ak" get "$service" >/dev/null || exit 1
            pid=$(gpg-connect-agent 'GETINFO pid' /bye | awk '$1=="D" {print $2}') || exit 1
            [[ $pid =~ ^[0-9]+$ && -r /proc/$pid/stat ]] || exit 1
            start=$(awk '{print $22}' "/proc/$pid/stat")
        fi
        now=$(credential_login_seconds)
        ((deadline > now)) || { printf 'Unlock window expired; try a new login.\n' >&2; exit 1; }
        if [[ $service == ssh-key ]] && ! credential_agent_key_loaded "$key"; then
            AK_INTERACTIVE_UNLOCK=0 SSH_KEY_CACHE_TTL=$((deadline - now)) credential_agent_load_ssh_key || exit 1
        fi
        temporary=$(mktemp "$directory/credential-session.XXXXXX") || exit 1
        chmod 600 "$temporary" || exit 1
        printf '%s %s %s %s\n' "$boot" "$deadline" "$pid" "$start" >"$temporary" || exit 1
        mv -f -- "$temporary" "$record" || exit 1
    )
    local status=$?
    flock -u "$lock_fd"
    exec {lock_fd}>&-
    return "$status"
}
