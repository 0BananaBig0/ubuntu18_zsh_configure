# Read the kernel mount table without looking up paths on an offline server.
_eda_control() {
    emulate -L zsh
    local action=$1 host=192.168.6.20 table line fs src target name unit
    local -a names units
    local -A expected mounted
    local -i failed=0
    names=(lianghuaxiao test/bak test/test_cases test/workspaces)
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

    for name in $names; do
        units+=("sshfs-remote-eda-${name//\//-}.service")
    done
    if [[ $action == on ]]; then
        systemctl --user start "${units[@]}" || failed=1
    fi

    table=$(findmnt -rn -o FSTYPE,SOURCE,TARGET) || return 1
    for line in "${(@f)table}"; do
        read -r fs src target <<< "$line"
        [[ $target == "$HOME/remote_eda/"* ]] || continue
        mounted[$target]="$fs $src"
    done

    for name in $names; do
        target=$HOME/remote_eda/$name
        unit=$units[1]
        shift units
        if [[ -z ${mounted[$target]} ]]; then
            if [[ $action != off ]]; then
                print -r -- "$name unmounted"
                failed=1
                continue
            fi
        elif [[ $mounted[$target] != "fuse.sshfs $expected[$name]" ]]; then
            print -u2 -r -- "$name has an unexpected mount, skipping"
            failed=1
            continue
        elif [[ $action == off ]]; then
            # Unmount first so systemd cannot kill a busy SSHFS process.
            if ! fusermount3 -u "$target"; then
                failed=1
                continue
            fi
        else
            print -r -- "$name mounted"
            continue
        fi
        systemctl --user stop "$unit" || failed=1
    done
    return $failed
}

eda-on()     { _eda_control on }
eda-off()    { _eda_control off }
eda-status() { _eda_control status }
