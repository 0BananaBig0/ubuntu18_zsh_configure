function clean_vim_undo() {
    emulate -L zsh
    # Let Vim evaluate computed settings instead of parsing Vimscript in the shell.
    command vim -N -n -i NONE --noplugin -es -u NONE -S /dev/stdin <<'VIM'
try
    if !exists('*readdir')
        throw 'Vim with readdir() support is required'
    endif
    let &undodir = ''
    execute 'source ' . fnameescape(expand('~/.vim/vimrc'))
    if empty(&undodir)
        throw 'No undodir configured in ~/.vim/vimrc'
    endif
    function! s:UndoDirectory(path) abort
        " Resolve the last directory as a path component, including chained links.
        let resolved = resolve(a:path . '/.')
        " Vim preserves a leading // even though Linux treats it as /.
        let normalized = substitute(resolved, '/\+', '/', 'g')
        return substitute(normalized, '/$', '', '')
    endfunction
    let directories = []
    let seen = {}
    let home = s:UndoDirectory(expand('~'))
    for directory in split(&undodir, '\\\@<!,')
        let directory = substitute(substitute(directory, '^\s*', '', ''), '\\,', ',', 'g')
        if directory !~# '^/'
            throw 'undodir must use absolute paths: ' . directory
        endif
        " resolve() can collapse a missing component followed by ..
        if !isdirectory(directory)
            continue
        endif
        let directory = s:UndoDirectory(directory)
        if empty(directory) || directory ==# home
            throw 'Unsafe undodir: ' . directory
        endif
        if !has_key(seen, directory) && isdirectory(directory)
            let seen[directory] = 1
            call add(directories, directory)
        endif
    endfor
    let cutoff = localtime() - 30 * 24 * 60 * 60
    let deleted = 0
    for directory in directories
        for name in readdir(directory)
            let file = directory . '/' . name
            let modified = getftime(file)
            if modified >= 0 && modified < cutoff && getftype(file) ==# 'file'
                if delete(file) != 0
                    throw 'Cannot delete ' . file
                endif
                let deleted += 1
            endif
        endfor
    endfor
    call writefile(['Deleted ' . deleted . ' Vim undo file(s).'], '/dev/stdout', 'a')
catch
    call writefile(['clean_vim_undo: ' . v:exception], '/dev/stderr', 'a')
    cquit 1
endtry
qa!
VIM
}

function _clean_vim_undo_weekly() {
    emulate -L zsh
    [[ -o interactive ]] || return 0
    (
        [[ -r "${HOME}/.vim/vimrc" ]] || return 0
        local state_dir="${XDG_STATE_HOME:-${HOME}/.local/state}/ubuntu18_zsh_configure"
        local stamp="${state_dir}/vim-undo-cleanup"
        local state_file
        for state_file in "$stamp" "$stamp.lock"; do
            [[ ! -L "$state_file" && ( ! -e "$state_file" || -f "$state_file" ) ]] || return 0
        done
        # Zsh's mtime qualifier checks seven days in seconds without a subprocess.
        local -a recent=("${stamp}"(Nms-604800))
        (( ${#recent} )) && return 0
        zmodload zsh/system || return 1
        umask 077
        command mkdir -p -- "${state_dir}" || return 1
        : >> "${stamp}.lock" || return 1
        local lock_fd
        zsystem flock -t 0 -f lock_fd "${stamp}.lock" 2>/dev/null || return 0
        # Another terminal may have finished cleanup before we acquired the lock.
        recent=("${stamp}"(Nms-604800))
        (( ${#recent} )) && return 0
        clean_vim_undo || return 1
        if [[ -e "$stamp" ]]; then
            command touch -h -- "$stamp"
        else
            setopt noclobber
            : > "$stamp"
        fi
    ) </dev/null >/dev/null 2>&1 &!
}
