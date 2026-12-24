# ############################################################################ #
# #                         File Name: function.zsh                          # #
# #                          Author: Huaxiao Liang                           # #
# #                         Mail: hxliang666@qq.com                          # #
# #                         08/06/2026-Thu-00:01:01                          # #
# ############################################################################ #
# Define some functions:
function _valid_env_position() {
    [[ $1 == (before|前面|前|after|后面|后) ]]
}

# 函数：安全地添加路径到环境变量
# 参数：
#   $1: 环境变量名称 (如 PATH, LD_LIBRARY_PATH)
#   $2: 要添加的路径
#   $3: 添加位置，可选值 "before" 或 "after"，默认为 "before"
function add_to_env_var() {
    # 冒号是路径列表分隔符，不能作为单个路径的一部分。
    if [[ "$2" == *:* || ! -d "$2" ]]; then
        return 1
    fi

    # 用位置参数保存原值 ($4)，避免局部变量遮蔽调用方指定的变量名。
    set -- "$1" "$2" "${3:-before}" "${(P)1-}"
    _valid_env_position "$3" || return 1

    # 已存在的路径不重复添加，也不改变已有顺序
    if [[ ":$4:" == *":$2:"* ]]; then
        export "$1=$4"
    elif [[ -z "$4" ]]; then
        export "$1=$2"
    elif [[ $3 == (before|前面|前) ]]; then
        export "$1=$2:$4"
    else
        export "$1=$4:$2"
    fi
}
# 使用示例：
# add_to_env_var "PATH" "/usr/local/bin" "before"
# add_to_env_var "LD_LIBRARY_PATH" "/opt/lib" "after"
function add_to_multiple_env_vars() {
    local new_path="$1"
    local position="${2:-before}"
    _valid_env_position "$position" || return 1
    [[ "$new_path" != *:* ]] || return 1
    [[ -d "$new_path" ]] || return 0
    local variable subdir
    for variable subdir in PATH bin LIBRARY_PATH lib LD_LIBRARY_PATH lib \
                           XDG_DATA_DIRS share C_INCLUDE_PATH include CPLUS_INCLUDE_PATH include; do
        [[ $subdir == include && ( $new_path == /usr || $new_path == /usr/local ) ]] && continue
        [[ -d "$new_path/$subdir" ]] || continue
        add_to_env_var "$variable" "$new_path/$subdir" "$position" || return 1
    done
    return 0
}

# Package directories arrive in reverse order to match repeated prepends.
function _prepend_package_paths() {
    emulate -L zsh
    setopt extended_glob
    unsetopt multibyte  # Count bytes, including for non-ASCII package paths.
    local variable subdir value previous=""
    local -a prefixes=("${(@)argv:#*:*}")
    local -a candidates libraries additions existing
    (( ${#prefixes} )) || return 0
    for variable subdir in PATH bin LIBRARY_PATH lib LD_LIBRARY_PATH lib \
                           XDG_DATA_DIRS share C_INCLUDE_PATH include CPLUS_INCLUDE_PATH include; do
        if [[ $subdir != "$previous" ]]; then
            previous=$subdir
            # Expand one glob per prefix in input order. Y1 stops at the first native library per package.
            if [[ $subdir == lib ]]; then
                libraries=(${^prefixes}/lib/*.(a|so|so.<->(.<->)#)(-.NY1))
                candidates=("${(@)libraries:h}")
            else
                candidates=(${^prefixes}/$subdir(-/N))
            fi
        fi
        (( ${#candidates} )) || continue
        value=${(P)variable-}
        existing=("${(@s.:.)value}")
        additions=("${(@)candidates:|existing}")
        if (( ${#additions} )); then
            value="${(j.:.)additions}${value:+:$value}"
            # Leave headroom under Linux's 128 KiB single-string limit on 4 KiB pages.
            if (( ${#value} > 120 * 1024 )); then
                print -u2 -r -- "Skipping package additions to $variable (over 120 KiB)"
                continue
            fi
        fi
        export "$variable=$value" || return 1
    done
    return 0
}



# Personal functions
function find_root_path() {
    local REPLY result=0
    _find_root_path || result=$?
    print -r -- "$REPLY" || return 1
    return "$result"
}

# Pass the directory without command substitution, which strips trailing newlines.
function _find_root_path() {
    # Step 1: Define an array of root patterns
    local root_patterns=(".git" ".hg" ".projections.json" ".project" ".svn" ".root" ".vscode" "SConstruct")
    local current_path="$PWD" pattern

    # Step 2: Traverse up to the root
    while [[ "$current_path" != "${HOME}" && "$current_path" != "/home/${SUDO_USER-}" && "$current_path" != "/" ]]; do
        for pattern in "${root_patterns[@]}"; do
            # Check if the pattern exists as a file or directory
            if [[ -e "$current_path/$pattern" ]]; then
                REPLY="$current_path"
                return 0
            fi
        done
        # Move to the parent directory
        current_path="${current_path:h}"
    done

    # Step 3: If no match, return the current path and echo a message
    REPLY="$PWD"
    echo "Warning: You had better create a root-pattern file like .git in your project." >&2
    return 1
}

function check_and_copy_file() {
    local source_path="${HOME}/.vim/.c_cpp"
    local workspace_path="$1"
    local file_name="$2"
    local target="$workspace_path/$file_name" part="$file_name"

    [[ -d $workspace_path && -n $file_name && $file_name != /* && /$file_name/ != */../* ]] || return 1
    while [[ $part != . ]]; do
        if [[ -L "$workspace_path/$part" ]]; then
            print -u2 -r -- "Refusing linked configuration path: $workspace_path/$part"
            return 1
        fi
        part=${part:h}
    done
    if [[ -f $target ]]; then
        print -r -- "File already exists: $target"
    elif [[ -e $target ]]; then
        print -u2 -r -- "Expected a regular file: $target"
        return 1
    elif [[ -f "$source_path/$file_name" ]]; then
        mkdir -p -- "${target:h}" || return 1
        cp -Tn -- "$source_path/$file_name" "$target" || return 1
        [[ -f $target && ! -L $target ]] || return 1
    else
        # If the file doesn't exist in either location
        echo "Warning: File $source_path/$file_name and $workspace_path/$file_name file do not exist." >&2
        return 1
    fi
    return 0
}

function configure() {
    emulate -L zsh
    local action="$1"
    local REPLY workspace_path file
    local -a files
    case "$action" in
        clang)
            files=(.clangd .clang-format .clang-tidy)
            ;;
        vscode)
            files=(.vscode/launch.json)
            ;;
        vimspector)
            files=(.vimspector.json)
            ;;
        dbg)
            files=(.vscode/launch.json .vimspector.json)
            ;;
        all)
            files=(.clangd .clang-format .clang-tidy .vscode/launch.json .vimspector.json)
            ;;
        "")
            files=(.clangd .clang-format .clang-tidy .vimspector.json)
            ;;
        *)
            echo "Invalid argument: '$action'. Please specify clang, vscode, vimspector, dbg, all or \"\"." >&2
            return 1
            ;;
    esac

    _find_root_path || :  # No marker still selects the current directory.
    workspace_path="$REPLY"
    [[ -d "$workspace_path" ]] || return 1
    for file in "${files[@]}"; do
        check_and_copy_file "$workspace_path" "$file" || return 1
    done
    if [[ "${files[-1]}" == .vimspector.json ]]; then
        gvim "$workspace_path/.vimspector.json" || return 1
    fi
    return 0
}



function _konsole_qt_version() {
    local version="${1:-}" executable dynamic
    if [[ -z $version ]] && executable=$(builtin whence -p konsole); then
        # Read direct dependencies first. Qt may also be linked through another library.
        if command -v readelf >/dev/null && dynamic=$(LC_ALL=C readelf -d -- "$executable" 2>/dev/null); then
            case $dynamic in
                *'Shared library: [libQt5Core.so'(.|']')*) version=5 ;;
                *'Shared library: [libQt6Core.so'(.|']')*) version=6 ;;
            esac
        fi
        if [[ -z $version ]]; then
            version=$(ldd "$executable" 2>/dev/null | grep -oE 'libQt[56]Core\.so' | head -1) || :
        fi
    fi
    version="${version#libQt}"
    REPLY="${version%Core.so}"
}

function backup_terminal_config() {
    local base_dir="${1:-${HOME}/configuration_file}" REPLY
    _konsole_qt_version "${2:-}"
    local backup_dir="${base_dir}/terminal_backup_Qt_${REPLY}"

    [[ ! -d "${base_dir}" ]] && { echo "ERROR：${base_dir} does not exist" >&2; return 1 }
    _ensure_config_dir "${backup_dir}" || return 1

    [[ -f "${HOME}/.config/terminator/config" ]] && {
        _ensure_config_dir "${backup_dir}/terminator" || return 1
        cp -af "${HOME}/.config/terminator/config" "${backup_dir}/terminator/" || return 1
    }

    [[ -f "${HOME}/.config/konsolerc" ]] && {
        _ensure_config_dir "${backup_dir}/konsole" || return 1
        cp -af "${HOME}/.config/konsolerc" "${backup_dir}/konsole/" || return 1
    }

    [[ -d "${HOME}/.local/share/konsole" ]] && {
        _ensure_config_dir "${backup_dir}/konsole/share-konsole" || return 1
        cp -af "${HOME}/.local/share/konsole/." "${backup_dir}/konsole/share-konsole/" || return 1
    }
    return 0
}

function restore_terminal_config() {
    local base_dir="${1:-${HOME}/configuration_file}" REPLY
    _konsole_qt_version "${2:-}"
    local backup_dir="${base_dir}/terminal_backup_Qt_${REPLY}"

    [[ ! -d "${backup_dir}" ]] && { echo "ERROR：${backup_dir} does not exist" >&2; return 1 }

    [[ -f "${backup_dir}/terminator/config" ]] && {
        _ensure_config_dir "${HOME}/.config/terminator" || return 1
        cp -af "${backup_dir}/terminator/config" "${HOME}/.config/terminator/" || return 1
    }

    [[ -f "${backup_dir}/konsole/konsolerc" ]] && {
        _ensure_config_dir "${HOME}/.config" || return 1
        cp -af "${backup_dir}/konsole/konsolerc" "${HOME}/.config/" || return 1
    }

    [[ -d "${backup_dir}/konsole/share-konsole" ]] && {
        _ensure_config_dir "${HOME}/.local/share/konsole" || return 1
        cp -af "${backup_dir}/konsole/share-konsole/." "${HOME}/.local/share/konsole/" || return 1
    }
    return 0
}

# 提取 java -version 中的版本字符串，保留更新号和构建后缀
function _java_version_string() {
    emulate -L zsh
    unsetopt bash_rematch
    local MATCH MBEGIN MEND line token
    local -a match mbegin mend
    local banner='^[[:blank:]]*(openjdk|java)[[:blank:]]+(version[[:blank:]]+)?([^[:space:]]+)'
    local release_date='([[:blank:]]+[0-9]{4}-[0-9]{2}-[0-9]{2}([[:blank:]].*)?)?[[:space:]]*$'
    local build='(-[[:alnum:]]+)?[+][0-9]+(-[[:alnum:]._-]+)?'
    local suffix="[+]?-[[:alnum:]._-]+|${build}"
    for line in "${(@f)1}"; do
        [[ "$line" =~ "${banner}${release_date}" ]] || continue
        token="${match[3]}"
        [[ "$token" == \"*\" ]] && token="${token[2,-2]}"
        [[ "$token" =~ "^[0-9]+([._][0-9]+)*(${suffix})?$" ]] || continue
        print -r -- "$token"
        return 0
    done
    return 1
}

# 辅助：在 /usr/lib/jvm 中找可用的 JDK 根目录
# 优先级：目录名含 latest > 版本号最大（支持 jre-*/bin/java）
function _find_latest_jdk() {
    emulate -L zsh
    [[ -d /usr/lib/jvm ]] || return 1
    local -a preferred
    if [[ $1 == --compatible ]]; then
        # Only real directories get priority. Keep symlinks in normal alias order.
        preferred=(/usr/lib/jvm/*latest*(/N))
    else
        # Preserve the first real match in directory order, including hidden directories.
        preferred=(/usr/lib/jvm/*latest*(/NDY1))
        if (( ${#preferred} )); then
            print -r -- "${preferred[1]:P}"
            return
        fi
    fi

    local d java_bin canonical_java output ver best_ver
    local -A cached_versions homes_by_version
    # Restore already rejected this executable, including its symlink aliases.
    if [[ $1 == --compatible && -n $2 ]]; then
        cached_versions[${2:P}]=""
    fi
    for d in "${preferred[@]}" /usr/lib/jvm/*(N); do
        java_bin="$d/bin/java"
        [[ -x "$java_bin" ]] || java_bin="$d/jre/bin/java"
        [[ -x "$java_bin" ]] || continue
        canonical_java="${java_bin:A}"
        if (( ${+cached_versions[$canonical_java]} )); then
            ver="${cached_versions[$canonical_java]}"
        else
            cached_versions[$canonical_java]=""
            output=$("$java_bin" -version 2>&1) || continue
            ver=$(_java_version_string "$output") || continue
            cached_versions[$canonical_java]="$ver"
        fi
        [[ -n "$ver" ]] || continue
        if [[ $1 == --compatible ]]; then
            _java_version_supported "$ver" || continue
            if [[ ${d:t} == *latest* && ! -L $d ]]; then
                print -r -- "$d"
                return 0
            fi
        fi
        # 相同版本保留最后匹配的路径，包括原有的 JRE 链接路径
        homes_by_version[$ver]="$d"
    done

    (( ${#homes_by_version} )) || return 1
    if (( ${#homes_by_version} == 1 )); then
        print -r -- "${(@v)homes_by_version}"
        return
    fi
    # 保留 sort -V 的比较规则，所有版本只排序一次
    setopt pipefail
    best_ver=$(print -rl -- "${(@k)homes_by_version}" | sort -V | tail -1) || return 2
    [[ -n $best_ver && -n ${homes_by_version[$best_ver]-} ]] || return 2
    print -r -- "${homes_by_version[$best_ver]}"
}

# 辅助：检查 PATH 中当前 java 是否 >= 11，不受其他已安装版本影响
function _check_java_version() {
    emulate -L zsh
    local output ver
    output=$(java -version 2>&1) || return 1
    ver=$(_java_version_string "$output") || return 1
    _java_version_supported "$ver"
}

function _java_version_supported() {
    local ver="$1" major
    [[ "$ver" == 1.* ]] && ver="${ver#1.}"
    major="${ver%%[^0-9]*}"
    (( 10#$major >= 11 ))
}

# Keep the old file until both the filter and permission update succeed.
function _write_config() {
    emulate -L zsh
    local src="$1" target="$2" mode="$3" tmp
    shift 3
    if [[ -L $target ]]; then
        [[ -f $target ]] || return 1
        target="${target:P}"
    fi
    if [[ $target -ef $src || -L $target || ( -e $target && ! -f $target ) ]]; then
        print -u2 -r -- "Cannot replace configuration file: $target"
        return 1
    fi
    tmp=$(mktemp -- "${target:h}/.config.XXXXXXXX") || return 1
    {
        "$@" "$src" >| "$tmp" || return 1
        if [[ -z $mode && -f $target ]]; then
            chmod --reference="$target" "$tmp" || return 1
        elif [[ -n $mode ]]; then
            chmod "$mode" "$tmp" || return 1
        fi
        mv -fT -- "$tmp" "$target" || return 1
    } always {
        [[ ! -e $tmp ]] || rm -f -- "$tmp"
    }
}

# Edit only the top-level Java setting. Mask JSONC comments for parsing while
# keeping the original character offsets, comments and unrelated values.
function _coc_settings() {
    command python3 -IS - "$@" <<'PY'
import json
import re
import sys

java, filename = sys.argv[1:]
with open(filename, encoding="utf-8-sig", newline="") as source:
    text = source.read()
string = r'"(?:[^"\\]|\\.)*"'

def mask(match):
    token = match.group()
    return token if token.startswith('"') else " " * len(token)

uncommented = re.sub(string + r'|//[^\r\n]*|/\*.*?\*/', mask, text, flags=re.S)
# Leave commas immediately after an opening bracket for the decoder to reject.
clean = re.sub(string + r'|[{\[]\s*,|,(?=\s*[}\]])',
               lambda m: " " if m.group() == "," else m.group(), uncommented)
decoder = json.JSONDecoder(parse_constant=lambda value: sys.exit("Invalid JSON constant: " + value))
if not isinstance(decoder.decode(clean), dict):
    sys.exit("Expected a CoC settings object")

space = re.compile(r'\s*')

def skip_space(pos):
    return space.match(uncommented, pos).end()

start = clean.index("{") + 1
pos = skip_space(start)
edits = []
last_comma = None
kept = 0
while clean[pos] != "}":
    key, end = decoder.raw_decode(clean, pos)
    colon = skip_space(end)
    _, end = decoder.raw_decode(clean, skip_space(colon + 1))
    after = skip_space(end)
    comma = after if uncommented[after] == "," else None
    if key == "xml.java.home":
        edits.append((pos, end))
        if comma is not None:
            edits.append((comma, comma + 1))
        elif last_comma is not None:
            edits.append((last_comma, last_comma + 1))
    else:
        kept += 1
        last_comma = comma
    pos = skip_space(comma + 1) if comma is not None else after

for left, right in sorted(edits, reverse=True):
    text = text[:left] + text[right:]
if java:
    entry = '"xml.java.home": ' + json.dumps(java) + ("," if kept else "")
    text = text[:start] + entry + text[start:]
sys.stdout.buffer.write(text.encode("utf-8"))
PY
}

function _ensure_config_dir() {
    [[ -d "$1" ]] || command mkdir -p -- "$1"
}

function backup_linux_config() {
    local dest_dir="${1:-${HOME}/configuration_file}"

    _ensure_config_dir "$dest_dir" || return 1

    [[ -f "${HOME}/.vim/coc-settings.json" ]] && {
        _ensure_config_dir "${dest_dir}/vim" || return 1
        _write_config "${HOME}/.vim/coc-settings.json" "${dest_dir}/vim/coc-settings.json" "" _coc_settings "" || return 1
    }
    [[ -f "${HOME}/.vim/vimrc" ]] && { _ensure_config_dir "${dest_dir}/vim" || return 1; cp -aTf "${HOME}/.vim/vimrc" "${dest_dir}/vim/vimrc" || return 1; }
    [[ -d "${HOME}/.vim/.c_cpp" ]] && { _ensure_config_dir "${dest_dir}/vim" || return 1; cp -af "${HOME}/.vim/.c_cpp" "${dest_dir}/vim/" || return 1; }
    [[ -f "${HOME}/.zshrc" ]] && { _ensure_config_dir "${dest_dir}/shell" || return 1; cp -af "${HOME}/.zshrc" "${dest_dir}/shell/" || return 1; }
    [[ -f "${HOME}/.oh-my-zsh/custom/ys_modified.zsh-theme" ]] && { _ensure_config_dir "${dest_dir}/shell" || return 1; cp -af "${HOME}/.oh-my-zsh/custom/ys_modified.zsh-theme" "${dest_dir}/shell/" || return 1; }
    [[ -f "${HOME}/.config/nvim/init.vim" ]] && { _ensure_config_dir "${dest_dir}/vim" || return 1; cp -af "${HOME}/.config/nvim/init.vim" "${dest_dir}/vim/" || return 1; }
    [[ -f "${HOME}/.tessent_startup" ]] && { _ensure_config_dir "${dest_dir}/others" || return 1; cp -af "${HOME}/.tessent_startup" "${dest_dir}/others/" || return 1; }
    [[ -f "${HOME}/.config/fontconfig/fonts.conf" ]] && { _ensure_config_dir "${dest_dir}/linux" || return 1; cp -af "${HOME}/.config/fontconfig/fonts.conf" "${dest_dir}/linux/" || return 1; }
    [[ -f "${HOME}/.config/gtk-3.0/settings.ini" ]] && { _ensure_config_dir "${dest_dir}/linux/gtk-3.0" || return 1; cp -af "${HOME}/.config/gtk-3.0/settings.ini" "${dest_dir}/linux/gtk-3.0/" || return 1; }
    return 0
}

# 优先检查标准 GCC 布局，非标准安装保留原来的 find 回退
function _find_gcc_python_path() {
    emulate -L zsh
    local printer_path fallback_path
    for printer_path in /usr/share/gcc*/python/libstdcxx/v6/printers.py(-.NoN); do
        print -r -- "${printer_path%/libstdcxx/v6/printers.py}"
        return 0
    done
    printer_path=$(find /usr/share -path '*/libstdcxx/v6/printers.py' -print -quit 2>/dev/null)
    if [[ -n "$printer_path" ]]; then
        print -r -- "${printer_path%/libstdcxx/v6/printers.py}"
        return 0
    fi
    fallback_path=$(find /usr/share -maxdepth 4 -type d -name 'python' -path '*/gcc*' -print -quit 2>/dev/null)
    [[ -n "$fallback_path" ]] || return 1
    print -r -- "$fallback_path"
}

function restore_linux_config() {
    local src_dir="${1:-${HOME}/configuration_file}"

    [[ ! -d "${src_dir}" ]] && { echo "ERROR：${src_dir} does not exist" >&2; return 1 }

    [[ -f "${src_dir}/others/.gdbinit" ]] && {
        local gcc_python_path gdb_source="${src_dir}/others/.gdbinit"
        if [[ "$(< "$gdb_source")" != *__GCC_PYTHON_PATH__* ]]; then
            _write_config "$gdb_source" "${HOME}/.gdbinit" "" cat -- || return 1
        elif gcc_python_path=$(_find_gcc_python_path); then
            # Escape the Python string first, then the sed replacement.
            local literal=${gcc_python_path//\\/\\\\}
            literal=${literal//\'/\\\'}
            literal=${literal//$'\n'/\\n}
            literal=${literal//$'\r'/\\r}
            literal=${literal//\\/\\\\}
            literal=${literal//&/\\&}
            literal=${literal//\|/\\|}
            _write_config "$gdb_source" "${HOME}/.gdbinit" "" sed "s|__GCC_PYTHON_PATH__|$literal|g" || return 1
        else
            _write_config "$gdb_source" "${HOME}/.gdbinit" "" cat -- || return 1
            echo "Warning: Could not find GCC python path, using default .gdbinit" >&2
        fi
    }

    [[ -f "${src_dir}/vim/coc-settings.json" ]] && {
        _ensure_config_dir "${HOME}/.vim" || return 1
        local target_file="${HOME}/.vim/coc-settings.json" jdk_home=""
        local src_file="${src_dir}/vim/coc-settings.json"

        if ! _check_java_version; then
            local checked_java=""
            if (( ! ${+functions[java]} && ! ${+aliases[java]} )); then
                # The command hash can omit earlier relative PATH entries.
                checked_java=$(builtin whence -p java) || checked_java=""
            fi
            jdk_home=$(_find_latest_jdk --compatible "$checked_java") || {
                # No suitable JVM is optional. A failed version comparison is not.
                (( $? == 1 )) || return 1
                jdk_home=""
            }
        fi
        _write_config "$src_file" "$target_file" 644 _coc_settings "$jdk_home" || return 1
    }

    [[ -f "${src_dir}/vim/vimrc" ]] && { _ensure_config_dir "${HOME}/.vim" || return 1; cp -aTf "${src_dir}/vim/vimrc" "${HOME}/.vim/vimrc" || return 1; }
    [[ -d "${src_dir}/vim/.c_cpp" ]] && {
        _ensure_config_dir "${HOME}/.vim" || return 1
        cp -af "${src_dir}/vim/.c_cpp" "${HOME}/.vim/" || return 1
    }
    [[ -f "${src_dir}/shell/.zshrc" ]] && { cp -af "${src_dir}/shell/.zshrc" "${HOME}/" || return 1; }
    [[ -f "${src_dir}/shell/ys_modified.zsh-theme" ]] && {
        _ensure_config_dir "${HOME}/.oh-my-zsh/custom" || return 1
        cp -af "${src_dir}/shell/ys_modified.zsh-theme" "${HOME}/.oh-my-zsh/custom/" || return 1
    }
    [[ -f "${src_dir}/vim/init.vim" ]] && {
        _ensure_config_dir "${HOME}/.config/nvim" || return 1
        cp -af "${src_dir}/vim/init.vim" "${HOME}/.config/nvim/" || return 1
    }
    [[ -f "${src_dir}/others/.tessent_startup" ]] && { cp -af "${src_dir}/others/.tessent_startup" "${HOME}/" || return 1; }
    [[ -f "${src_dir}/linux/fonts.conf" ]] && {
        _ensure_config_dir "${HOME}/.config/fontconfig" || return 1
        cp -af "${src_dir}/linux/fonts.conf" "${HOME}/.config/fontconfig/" || return 1
    }
    [[ -f "${src_dir}/linux/gtk-3.0/settings.ini" ]] && {
        _ensure_config_dir "${HOME}/.config/gtk-3.0" || return 1
        cp -af "${src_dir}/linux/gtk-3.0/settings.ini" "${HOME}/.config/gtk-3.0/" || return 1
    }
    return 0
}

function ensure_dracula_konsole() {
    local target="${1:-$HOME/.local/share/konsole/Dracula.colorscheme}"

    if [[ -f "$target" ]]; then
        echo "Dracula theme already installed at: $target"
        return 0
    fi

    echo "Dracula theme not found. Installing..."

    local tmpdir
    tmpdir=$(mktemp -d) || { echo "Failed to create temp dir" >&2; return 1; }

    {
        git clone --depth 1 https://github.com/dracula/konsole "$tmpdir/konsole" 2>/dev/null || {
            echo "Failed to clone repository" >&2
            return 1
        }
        local theme="$tmpdir/konsole/Dracula.colorscheme"
        if [[ ! -f "$theme" || -L "$theme" ]]; then
            print -u2 -r -- "Expected a regular Dracula.colorscheme file"
            return 1
        fi
        mkdir -p -- "${target:h}" || return 1
        mv -T -- "$theme" "$target" || return 1
    } always {
        rm -rf -- "$tmpdir"
    }

    echo "Dracula theme installed at: $target"
}

function _codex_skills_git_context() {
    local name names
    # Resolve only existing paths so a missing component cannot hide a later symlink.
    [[ -d ${CODEX_HOME:-} ]] || return 1
    CODEX_HOME="${CODEX_HOME:P}"
    names=$(git rev-parse --local-env-vars) || return 1
    for name in ${(f)names}; do
        case "$name" in
            GIT_CONFIG_COUNT|GIT_CONFIG_PARAMETERS) ;;
            *) unset "$name" ;;
        esac
    done
}

function _codex_skills_check_target() {
    if [[ $1 == / || "$CODEX_HOME/" == "$1/"* ]]; then
        print -u2 -- "Select a separate skills directory."
        return 1
    fi
}

function _codex_skills_checkout_status() {
    local top gitdir backlink records
    _codex_skills_check_target "$PWD" || return 1
    if [[ -L .git ]]; then
        print -u2 -- "Skills Git directory is a symbolic link: $PWD/.git"
        return 1
    fi
    if ! top=$(git rev-parse --show-toplevel 2>/dev/null); then
        if [[ ! -e .git ]]; then
            return 2
        fi
        print -u2 -- "Cannot resolve skills checkout: $PWD"
        return 1
    fi
    if [[ ${top:A} != "$PWD" ]]; then
        print -u2 -- "Skills directory is inside another checkout: $top"
        return 1
    fi
    if [[ -f .git ]]; then
        gitdir=$(git rev-parse --absolute-git-dir) || return 1
        if [[ -f $gitdir/gitdir ]]; then
            IFS= read -r backlink < "$gitdir/gitdir" || return 1
            [[ $backlink == /* ]] || backlink="$gitdir/$backlink"
            [[ ${backlink:A} == "$PWD/.git" ]] && return 0
        else
            records=$(git --git-dir "$gitdir" worktree list --porcelain -z) || return 1
            [[ ${records%%$'\0'*} == "worktree $PWD" ]] && return 0
        fi
        print -u2 -- "Skills directory is not a registered worktree: $PWD"
        return 1
    fi
    return 0
}

function _codex_skills_bootstrap() { (
    emulate -L zsh
    local repo_url=$1 destination=$PWD tmpdir tracked rel parent source filemode
    local -a missing conflicts modes pairs hashes links
    tmpdir=$(mktemp -d "${destination:h}/.skills-bootstrap.XXXXXX") || return 1
    trap 'rm -rf -- "$tmpdir"' EXIT
    git clone --no-checkout -- "$repo_url" "$tmpdir" || return 1
    tracked=$(
        builtin cd -q -- "$tmpdir" || exit 1
        git read-tree HEAD && git checkout-index --all && git ls-files -z
    ) || return 1
    filemode=$(git -C "$tmpdir" config --bool --get core.filemode) || return 1
    zmodload -F zsh/stat b:zstat || return 1
    for rel in "${(@0)tracked}"; do
        [[ -n $rel ]] || continue
        source="$tmpdir/$rel"
        parent=${rel:h}
        while [[ $parent != . && ! -L $parent && ( ! -e $parent || -d $parent ) ]]; do
            parent=${parent:h}
        done
        if [[ $parent != . ]]; then
            conflicts+=("$parent")
        elif [[ ! -e $rel && ! -L $rel ]]; then
            missing+=("$rel")
        elif [[ -L $rel && -L $source ]]; then
            zstat -L -A links +link -- "$rel" "$source" || return 1
            [[ ${links[1]} == "${links[2]}" ]] || conflicts+=("$rel")
        elif [[ ! -L $rel && ! -L $source && -d $rel && -d $source ]]; then
            continue  # An existing submodule is outside this checkout's file installation.
        elif [[ ! -L $rel && ! -L $source && -f $rel && -f $source ]]; then
            # --stdin-paths reads lines. Keep unusual line endings out of that stream.
            if [[ $source == *$'\n'* || $source == *$'\r' ]]; then
                cmp -s -- "$rel" "$source" || conflicts+=("$rel")
            else
                pairs+=("./$rel" "$source")
            fi
            if [[ $filemode == true ]]; then
                zstat -A modes +mode -- "$rel" "$source" || return 1
                (( (modes[1] ^ modes[2]) & 8#100 )) && conflicts+=("$rel")
            fi
        else
            conflicts+=("$rel")
        fi
    done
    if (( ${#pairs} )); then
        # Hash the actual bytes of both files, without Git's checkout filters.
        hashes=("${(@f)$(print -rl -- "${pairs[@]}" | git hash-object --no-filters --stdin-paths)}") || return 1
        (( ${#hashes} == ${#pairs} )) || return 1
        local i
        for (( i=1; i<=${#pairs}; i+=2 )); do
            [[ ${hashes[i]} == "${hashes[i+1]}" ]] || conflicts+=("${pairs[i]#./}")
        done
    fi
    if (( ${#conflicts} )); then
        print -u2 -- "Skills initialization conflicts in $PWD"
        printf '%s\n' "${(@u)conflicts}" >&2
        return 1
    fi

    # Git refuses to overwrite a path created after preflight without --force.
    if (( ${#missing} )); then
        (builtin cd -q -- "$tmpdir" && printf '%s\0' "${missing[@]}" |
            git checkout-index -z --stdin --prefix="$destination/") || return 1
    fi
    mv -Tn -- "$tmpdir/.git" .git && [[ ! -e "$tmpdir/.git" ]] || return 1
) }

function update_codex_skills() {
    emulate -L zsh
    local msg="${1:-}"
    local repo_url="git@gitee.com:banana33/skills.git"
    (
        local result changes ahead cloned=0
        mkdir -p -- "$CODEX_HOME" || exit 1
        _codex_skills_git_context || exit 1
        local skills_dir="$CODEX_HOME/skills" lock_path
        # Keep the lock beside the physical checkout so it also covers clone and bootstrap.
        IFS= read -r -d '' lock_path < <(command realpath -m -z -- "$skills_dir") || exit 1
        _codex_skills_check_target "$lock_path" || exit 1
        lock_path="${lock_path:h}/.${lock_path:t}-update.lock"
        zmodload zsh/system || exit 1
        : >> "$lock_path" || exit 1
        zsystem flock "$lock_path" || exit 1
        if [[ ! -e $skills_dir && ! -L $skills_dir ]]; then
            git clone -- "$repo_url" "$skills_dir" || exit 1
            cloned=1
        fi
        builtin cd -q -P -- "$skills_dir" || exit 1
        result=0
        _codex_skills_checkout_status || result=$?
        if (( result == 2 )); then
            _codex_skills_bootstrap "$repo_url" || exit 1
            _codex_skills_checkout_status || exit 1
            cloned=1
            echo "Repository initialized successfully."
        elif (( result != 0 )); then
            exit "$result"
        fi
        if [[ -z "$msg" ]]; then
            if (( cloned )); then
                # A clone can succeed even if the remote has no usable default branch.
                git rev-parse --verify --quiet HEAD >/dev/null || { print -u2 -- "No checked-out skills commit."; exit 1; }
                exit 0
            fi
            echo "No commit message provided, only executing git pull..."
            git pull || { echo "git pull failed"; exit 1; }
        else
            echo "Executing full git workflow..."
            local gitdir operation
            gitdir=$(git rev-parse --absolute-git-dir) || exit 1
            for operation in rebase-merge rebase-apply MERGE_HEAD CHERRY_PICK_HEAD REVERT_HEAD BISECT_START sequencer; do
                if [[ -e "$gitdir/$operation" ]]; then
                    print -u2 -- "Cannot upload skills during a Git operation (${(L)operation}). Finish or abort it first."
                    exit 1
                fi
            done
            local branch upstream remote destination
            if ! branch=$(git symbolic-ref -q HEAD); then
                print -u2 -- "Cannot upload skills from a detached HEAD. Switch to a branch first."
                exit 1
            fi
            upstream=$(git for-each-ref --format='%(upstream:remotename) %(upstream:remoteref)' "$branch") || exit 1
            remote=${upstream%% *}
            destination=${upstream#* }
            if [[ -z $remote || $remote == . || $destination != refs/heads/* ]] ||
               ! git rev-parse -q --verify '@{upstream}' >/dev/null; then
                print -u2 -- "Cannot upload skills without a remote upstream branch."
                exit 1
            fi
            changes=$(git status --porcelain=v2 --untracked-files=normal) || { echo "git status failed"; exit 1; }
            # Porcelain v2 uses a 'u' record for each unmerged path.
            if [[ $'\n'$changes == *$'\nu '* ]]; then
                print -u2 -- "Cannot upload skills with unmerged files. Resolve conflicts first."
                exit 1
            fi
            if [[ -n "$changes" ]]; then
                git add . || { echo "git add failed"; exit 1; }
                # Stash headers and dirty submodules can leave the parent index unchanged.
                result=0
                git diff --cached --quiet --ignore-submodules=none || result=$?
                case $result in
                    0) echo "No staged changes. Skipping commit." ;;
                    1) git commit -m "$msg" || { echo "git commit failed"; exit 1; } ;;
                    *) print -u2 -- "Cannot check staged changes."; exit 1 ;;
                esac
            else
                echo "No changes detected. Skipping add/commit."
            fi
            git pull --rebase || { echo "git pull failed"; exit 1; }
            ahead=$(git rev-list --count "@{upstream}..$branch") || { echo "Cannot check upstream commits"; exit 1; }
            if (( ahead > 0 )); then
                git push --no-follow-tags -- "$remote" "${branch}:$destination" || { echo "git push failed"; exit 1; }
            fi
        fi
    )
}

function status_codex_skills() { (
    emulate -L zsh
    _codex_skills_git_context || return 1
    builtin cd -q -P -- "$CODEX_HOME/skills" || return 1
    _codex_skills_checkout_status || return 1
    git status --untracked-files=normal
) }

function is_remote_ssh() {
    # 1. 必须存在 SSH_CONNECTION 变量（SSH 会话的标志）
    [[ -z "${SSH_CONNECTION-}" ]] && return 1

    # 2. 提取客户端 IP（第一个字段）
    local client_ip="${SSH_CONNECTION%% *}"

    # 3. 去除可能的 IPv6 作用域（如 fe80::1%eth0 -> fe80::1）
    client_ip="${client_ip%\%*}"

    # 4. 检查是否为本地回环地址
    case "$client_ip" in
        127.0.0.1|::1|localhost|127.*)
            return 1  # 本地连接
            ;;
        *)
            return 0  # 远程连接
            ;;
    esac
}

function restore_stable_configuration() {
    if [[ -z ${GIT_AUTHOR_NAME-} || -z ${GIT_AUTHOR_EMAIL-} ]]; then
        print -u2 -- "Set GIT_AUTHOR_NAME and GIT_AUTHOR_EMAIL before restoring Git configuration."
        return 1
    fi
    git config --global user.name "$GIT_AUTHOR_NAME" || return 1
    git config --global user.email "$GIT_AUTHOR_EMAIL" || return 1
    git config --global alias.logline "log --graph --abbrev-commit" || return 1
    git config --global core.editor gvim || return 1
    git config --global protocol.https.allow always || return 1
    git config --global push.default "current"
}

function tcodex() {
    command codex -c 'model_provider="custom"' "$@"
}

function c_hapi() {
    # Let Zsh wait for HAPI's terminal cleanup when Ctrl-C interrupts startup.
    local launcher=${commands[hapi]-} native
    if [[ ${launcher:A} == */@twsxtd/hapi/bin/hapi.cjs ]] &&
        native=$(command node -e 'process.stdout.write(require(process.argv[1]).getBinaryPath())' "${launcher:A}" 2>/dev/null) &&
        [[ $native == /* && -f $native && -x $native ]]; then
        command "$native" codex "$@"
    else
        command hapi codex "$@"
    fi
}

function tc_hapi() {
    local -a leading_args=()

    # HAPI recognizes subcommands only as the first argument after codex.
    if [[ ${1-} == resume && -n ${2-} && $2 != -* ]]; then
        leading_args=("$1" "$2")
        shift 2
    elif [[ -n ${1-} && $1 != -* ]]; then
        leading_args=("$1")
        shift
    fi

    c_hapi "${leading_args[@]}" -c 'model_provider="custom"' "$@"
}
