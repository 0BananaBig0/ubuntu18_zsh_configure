# Populate the caller's local mount map without traversing offline paths.
_eda_read_mounts() {
    emulate -L zsh
    local table line fs src target
    mounted=()
    table=$(findmnt -rn -o FSTYPE,SOURCE,TARGET) || return 1
    for line in "${(@f)table}"; do
        read -r fs src target <<< "$line"
        [[ $target == "$HOME/remote_eda/"* ]] || continue
        if (( ${+mounted[$target]} )); then
            mounted[$target]=stacked
        else
            mounted[$target]="$fs $src"
        fi
    done
    return 0
}

_eda_control() {
    emulate -L zsh
    local action=$1 host=192.168.6.20 target name unit
    local -a names units
    local -A expected mounted
    local -i failed=0
    names=(lianghuaxiao test/bak test/test_cases test/workspaces)
    local -A startup
    local files line state preset suffix=""
    if [[ $action == enable || $action == disable || $action == status ]]; then
        for name in $names; do
            units+=("sshfs-remote-eda-${name//\//-}.service")
        done
        if [[ $action != status ]]; then
            systemctl --user "$action" "${units[@]}"
            return $?
        fi
        if files=$(systemctl --user list-unit-files --no-legend --no-pager "${units[@]}"); then
            for line in "${(@f)files}"; do
                read -r unit state preset <<< "$line"
                [[ -n $unit ]] && startup[$unit]=$state
            done
        else
            failed=1
        fi
    fi
    expected=(
        lianghuaxiao "lianghuaxiao@${host}:/data/workspaces/lianghuaxiao"
        test/bak "test@${host}:/data/bak"
        test/test_cases "test@${host}:/data/test_cases"
        test/workspaces "test@${host}:/data/workspaces/test"
    )

    if [[ $action != off ]]; then
        if timeout 4 ssh-keyscan -T 3 "$host" >/dev/null 2>&1; then
            print -r -- "$host SSH online"
        else
            print -r -- "$host SSH offline"
            [[ $action == on ]] && return 1
            failed=1
        fi
    fi

    _eda_read_mounts || return 1
    if [[ $action == on ]]; then
        for name in $names; do
            target=$HOME/remote_eda/$name
            if [[ -z ${mounted[$target]} ]]; then
                units+=("sshfs-remote-eda-${name//\//-}.service")
            elif [[ $mounted[$target] != "fuse.sshfs $expected[$name]" ]]; then
                print -u2 -r -- "$name has an unexpected mount, cancelling startup"
                return 1
            fi
        done
        if (( $#units )); then
            systemctl --user start "${units[@]}" || failed=1
            _eda_read_mounts || return 1
        fi
    fi

    for name in $names; do
        target=$HOME/remote_eda/$name
        unit="sshfs-remote-eda-${name//\//-}.service"
        if [[ $action == status ]]; then
            suffix=" (startup ${startup[$unit]:-unknown})"
            [[ -n ${startup[$unit]} ]] || failed=1
        fi
        if [[ -z ${mounted[$target]} ]]; then
            if [[ $action != off ]]; then
                print -r -- "$name unmounted$suffix"
                failed=1
                continue
            fi
        elif [[ $mounted[$target] != "fuse.sshfs $expected[$name]" ]]; then
            print -u2 -r -- "$name has an unexpected mount, skipping$suffix"
            failed=1
            continue
        elif [[ $action == off ]]; then
            # Unmount first so systemd cannot kill a busy SSHFS process.
            if ! fusermount3 -u "$target"; then
                failed=1
                continue
            fi
        else
            print -r -- "$name mounted$suffix"
            continue
        fi
        systemctl --user stop "$unit" || failed=1
    done
    return $failed
}

eda-on()     { _eda_control on }
eda-off()    { _eda_control off }
eda-status() { _eda_control status }
eda-enable()  { _eda_control enable }
eda-disable() { _eda_control disable }
