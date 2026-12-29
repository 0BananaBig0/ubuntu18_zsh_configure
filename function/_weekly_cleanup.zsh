# Run in the caller's detached worker. Each cleanup owns its directory and stamp.
function _run_weekly_cleanup() {
    emulate -L zsh
    local stamp=$1 cleanup=$2 state_file lock_fd
    for state_file in "$stamp" "$stamp.lock"; do
        [[ ! -L "$state_file" && ( ! -e "$state_file" || -f "$state_file" ) ]] || return 0
    done
    local -a recent=("$stamp"(.Nms-604800))
    (( ${#recent} )) && return 0
    zmodload zsh/system || return 1
    umask 077
    [[ -d ${stamp:h} ]] || command mkdir -p -- "${stamp:h}" || return 1
    : >> "$stamp.lock" || return 1
    zsystem flock -t 0 -f lock_fd "$stamp.lock" || return 0
    # Another worker may have succeeded between the first check and the lock.
    recent=("$stamp"(.Nms-604800))
    (( ${#recent} )) && return 0
    "$cleanup" || return 1
    if [[ -e "$stamp" ]]; then
        command touch -h -- "$stamp"
    else
        setopt noclobber
        : > "$stamp"
    fi
}
