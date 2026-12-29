function _hapi_enter_log_directory() {
    local home="${HAPI_HOME:-}"
    REPLY=''
    [[ -n "$home" ]] || return 0
    # Check the original path before resolving '..' through symbolic links.
    [[ "$home" == /* && ! -d "$home" ]] && return 0
    local resolved="${home:P}"
    if [[ "$home" != /* || "$resolved" == / ]]; then
        print -u2 -r -- 'clean_hapi_logs: HAPI_HOME must be an absolute path other than /'
        return 1
    fi
    local directory="$resolved/logs"
    if [[ -L "$directory" ]]; then
        print -u2 -r -- 'clean_hapi_logs: refusing a symlinked logs directory'
        return 1
    fi
    if [[ -d "$directory" ]]; then
        # Keep deletion and weekly state in this directory even if it is renamed.
        if ! builtin cd -q -P -- "$directory" || [[ "$PWD" != "$directory" ]]; then
            print -u2 -r -- 'clean_hapi_logs: cannot enter the logs directory'
            return 1
        fi
        REPLY="$directory"
    fi
}

function clean_hapi_logs() { (
    emulate -L zsh
    local REPLY
    _hapi_enter_log_directory || return 1
    [[ -n "$REPLY" ]] || return 0
    _hapi_clean_logs_here
) }

function _hapi_clean_logs_here() {
    emulate -L zsh
    setopt extended_glob
    if [[ ! -r . || ! -x . || ! -d /proc/self ]]; then
        print -u2 -r -- 'clean_hapi_logs: cannot read the logs directory or /proc'
        return 1
    fi

    local pattern='[0-9](#c4)(-[0-9][0-9])(#c5)-pid-[1-9][0-9]#(-runner|).log'
    local file pid
    local -a expired=()
    for file in ./${~pattern}(.Nms+2592000oN); do
        pid="${${file:t}#*-pid-}"
        pid="${pid%%[-.]*}"
        # Even if HAPI has been quiet for weeks, don't unlink its open log.
        [[ -d "/proc/$pid" ]] || expired+=("$file")
    done
    if (( ${#expired} )); then
        zmodload -F zsh/files b:zf_rm || return 1
        zf_rm -f -- "${expired[@]}" || return 1
    fi
    print -r -- "Deleted ${#expired} HAPI log file(s)."
}

# Standalone interactive loads also need the plugin's weekly scheduler.
if [[ -o interactive ]] && (( ! $+functions[_run_weekly_cleanup] )); then
    source "${${(%):-%x}:A:h}/_weekly_cleanup.zsh" || return 1
fi

function _clean_hapi_logs_weekly() {
    emulate -L zsh
    [[ -o interactive ]] || return 0
    (
        local REPLY
        _hapi_enter_log_directory || return 1
        [[ -n "$REPLY" ]] || return 0
        _run_weekly_cleanup ./.hapi-log-cleanup _hapi_clean_logs_here
    ) </dev/null >/dev/null 2>&1 &!
}
