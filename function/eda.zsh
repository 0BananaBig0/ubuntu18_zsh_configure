typeset -g _eda_unit_helper="${${(%):-%x}:A:h}/sshfs_create.py"

function sshfs-create() {
    emulate -L zsh
    python3 "$_eda_unit_helper" create "$@"
}

# Populate the caller's local mount map without traversing offline paths.
function _eda_read_mounts() {
    emulate -L zsh
    local table line fs src target
    mounted=()
    table=$(findmnt -rn -o FSTYPE,SOURCE,TARGET) || return 1
    for line in "${(@f)table}"; do
        read -r fs src target <<< "$line"
        [[ -n $target && -n ${expected[$target]} ]] || continue
        if (( ${+mounted[$target]} )); then
            mounted[$target]=stacked
        else
            mounted[$target]="$fs $src"
        fi
    done
    return 0
}

function _eda_control() {
    emulate -L zsh
    local action=$1 endpoint port target name unit source_spec records
    local -a targets units pending
    local -A expected mounted services startup endpoints online
    local -i failed=0
    local files line state preset suffix=""

    records=$(python3 "$_eda_unit_helper" list --ports) || return 1
    if [[ -z $records ]]; then
        print -u2 "No SSHFS EDA services found"
        return 1
    fi
    for line in "${(@f)records}"; do
        read -r unit source_spec target port <<< "$line"
        targets+=("$target")
        units+=("$unit")
        services[$target]=$unit
        expected[$target]=$source_spec
        endpoints[$target]=${${source_spec#*@}%%:*}:$port
    done
    if [[ $action == enable || $action == disable || $action == status ]]; then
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

    if [[ $action != off ]]; then
        for target in $targets; do
            endpoint=$endpoints[$target]
            (( ${+online[$endpoint]} )) && continue
            if timeout 4 ssh-keyscan -T 3 -p "${endpoint##*:}" "${endpoint%:*}" >/dev/null 2>&1; then
                print -r -- "${endpoint%:22} SSH online"
                online[$endpoint]=1
            else
                print -r -- "${endpoint%:22} SSH offline"
                online[$endpoint]=0
                failed=1
            fi
        done
    fi

    _eda_read_mounts || return 1
    if [[ $action == on ]]; then
        for target in $targets; do
            endpoint=$endpoints[$target]
            [[ $online[$endpoint] == 1 ]] || continue
            if [[ -z ${mounted[$target]} ]]; then
                pending+=("$services[$target]")
            elif [[ $mounted[$target] != "fuse.sshfs $expected[$target]" ]]; then
                print -u2 -r -- "$target has an unexpected mount, cancelling startup"
                return 1
            fi
        done
        if (( $#pending )); then
            systemctl --user start "${pending[@]}" || failed=1
            _eda_read_mounts || return 1
        fi
    fi

    for target in $targets; do
        name=${target#"$HOME/remote_eda/"}
        unit=$services[$target]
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
        elif [[ $mounted[$target] != "fuse.sshfs $expected[$target]" ]]; then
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

function eda-on()     { _eda_control on }
function eda-off()    { _eda_control off }
function eda-status() { _eda_control status }
function eda-enable()  { _eda_control enable }
function eda-disable() { _eda_control disable }
