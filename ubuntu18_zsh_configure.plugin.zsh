# *.plugin.zsh - Main entry point
# Get the directory where this script is located
0="${${ZERO:-${0:#$ZSH_ARGZERO}}:-${(%):-%N}}"
0="${${(M)0:#/*}:-$PWD/$0}"
PLUGIN_DIR="${0:h}"

# Keep optional-path failures, unset variables and loop counters local to startup.
() {
setopt localoptions glob extended_glob bare_glob_qual
unsetopt nounset errexit errreturn ksharrays ignorebraces shwordsplit markdirs
local script dir p OS_PATH
source "${PLUGIN_DIR}/function/eda.zsh" || return 1
for script in "${PLUGIN_DIR}"/function/*.zsh(-.N); do
    [[ ${script:t} == eda.zsh ]] && continue
    source "${script}" || return 1
done
local helper
for helper in add_to_env_var add_to_multiple_env_vars _prepend_package_paths \
              is_remote_ssh _clean_vim_undo_weekly _clean_hapi_logs_weekly; do
    if (( ! ${+functions[$helper]} )); then
        print -u2 -r -- "Missing startup function: $helper"
        return 1
    fi
done

# Initialize some envs
export LIBRARY_PATH=$LIBRARY_PATH # for compile-time linking, including static libraries and dynamic libraries
export LD_LIBRARY_PATH=$LD_LIBRARY_PATH # for load-time linking, merely including dynamic libraries
export C_INCLUDE_PATH=$C_INCLUDE_PATH
export CPLUS_INCLUDE_PATH=$CPLUS_INCLUDE_PATH
export CMAKE_PREFIX_PATH=$CMAKE_PREFIX_PATH
export XDG_DATA_DIRS=$XDG_DATA_DIRS # for showing icons
export XDG_CURRENT_DESKTOP=$XDG_CURRENT_DESKTOP # for showing icons
export PYTHONPATH=$PYTHONPATH # for python -m pip install modules
# Prevent exe files from appearing in auto-completion
FIGNORE=".exe"
alias rp='realpath'



# Congifure git
export GIT_AUTHOR_NAME="Huaxiao Liang"
export GIT_AUTHOR_EMAIL="$(git config --global --get user.email 2>/dev/null || echo hxliang666@qq.com)"
export GIT_COMMITTER_NAME="$GIT_AUTHOR_NAME"
export GIT_COMMITTER_EMAIL="$GIT_AUTHOR_EMAIL"
export GIT_EDITOR="gvim"



# Configure codex
export AGENT_HOMES="${HOME}/.local/.codex_home"
export CODEX_HOME="${AGENT_HOMES}/codex"
export CLAUDE_CONFIG_DIR="${AGENT_HOMES}/claude"
# CodeBuddy stores its configuration and data under CODEBUDDY_CONFIG_DIR.
# Keep an explicit user setting; otherwise default to the relocated home.
export CODEBUDDY_CONFIG_DIR="${CODEBUDDY_CONFIG_DIR:-${AGENT_HOMES}/codebuddy}"
alias install_codex='sh "$HOME/.local/bin/install_codex.sh"'
# Replace a previous alias or function when this plugin is reloaded.
(( $+aliases[update_agent_tool] )) && unalias update_agent_tool
typeset -g _banana_agent_updater="${PLUGIN_DIR:A}/function/update_agent_tool.py"
function update_agent_tool() {
    python3 -B "$_banana_agent_updater" "$@"
}
export HAPI_HOME="${HAPI_HOME:-${AGENT_HOMES}/hapi}"
export PI_HOME="${AGENT_HOMES}/pi"
export PI_CODING_AGENT_DIR="${PI_HOME}/agent"              # 叶子目录，值原样使用
export PI_CODING_AGENT_SESSION_DIR="${PI_HOME}/sessions"   # 会话单独拆出，备份时可跳过
export VISUAL="gvim -f"
export EDITOR="gvim -f"


# Set vi-mode of terminal
VI_MODE_RESET_PROMPT_ON_MODE_CHANGE=true
MODE_INDICATOR="%F{white}<<<%f"



# Add env
add_to_multiple_env_vars "/usr"
add_to_multiple_env_vars "/usr/local"
add_to_multiple_env_vars "${HOME}/.local"
# Prefer the session's setting. Linux may truncate process names to 15 characters.
if [[ -z "$XDG_CURRENT_DESKTOP" ]]; then
    case ${XDG_SESSION_DESKTOP:l} in
        gnome) XDG_CURRENT_DESKTOP=GNOME ;;
        xfce) XDG_CURRENT_DESKTOP=XFCE ;;
    esac
fi
if [[ -z "$XDG_CURRENT_DESKTOP" ]]; then
    local process
    for process in "${(@f)$(ps -u "$EUID" -o comm= 2>/dev/null)}"; do
        case "$process" in
            gnome-shell|gnome-session|gnome-session-b*) XDG_CURRENT_DESKTOP=GNOME; break ;;
            xfce4-session|xfwm4) XDG_CURRENT_DESKTOP=XFCE; break ;;
        esac
    done
    if [[ -z "$XDG_CURRENT_DESKTOP" ]]; then
        if command -v gnome-shell >/dev/null || command -v gnome-session >/dev/null; then
            XDG_CURRENT_DESKTOP=GNOME
        else
            XDG_CURRENT_DESKTOP=XFCE
        fi
    fi
fi



# Set ROS melodic
if [[ -f /opt/ros/melodic/setup.zsh && -r /opt/ros/melodic/setup.zsh ]]; then
    local ros_addresses ros_host ros_authority
    # Keep setup's defaults local until both the setup and address lookup succeed.
    if () {
        local -x ROS_HOSTNAME="${ROS_HOSTNAME-}" ROS_MASTER_URI="${ROS_MASTER_URI-}"
        source "/opt/ros/melodic/setup.zsh"
    } && ros_addresses=$(hostname -I); then
        IFS=$' \t' read -r ros_host _ <<< "$ros_addresses"
        if [[ $ros_host == <0-255>.<0-255>.<0-255>.<0-255> ]]; then
            ros_authority="$ros_host"
        elif [[ $ros_host == *:* ]] && command python3 -IS -c \
            'import socket, sys; socket.inet_pton(socket.AF_INET6, sys.argv[1])' "$ros_host" 2>/dev/null; then
            ros_authority="[$ros_host]"
        fi
        if [[ -n $ros_authority ]]; then
            export ROS_HOSTNAME="$ros_host" ROS_MASTER_URI="http://${ros_authority}:11311"
        fi
    fi
fi
for script in "${HOME}/catkin_ws/devel/setup.zsh" "${HOME}/study_ws/devel/setup.zsh"; do
    if [[ -f "$script" && -r "$script" ]]; then
        source "$script"
    fi
done



# Set MATLAB
if [[ -x "${HOME}/Polyspace/R2021a/bin/matlab" ]]; then
    (( $+aliases[matlab] )) && unalias matlab
    function matlab {
        "${HOME}/Polyspace/R2021a/bin/matlab" "$@" >/dev/null 2>&1 &
    }
fi



# Set CUDA
if [ -d /usr/local/cuda ]; then
    add_to_multiple_env_vars "/usr/local/cuda"
    add_to_env_var "CMAKE_PREFIX_PATH" "/usr/local/cuda/lib64/cmake"
fi



# Set vim , gvim, goneovim and gdb
alias vi='vi -p'
alias vim='vim -p'
alias gvim='gvim -p'
alias nvim='nvim -p'
alias gdb='gdb -q'
alias g++s='g++ -S -fverbose-asm'
alias gccs='gcc -S -fverbose-asm'
alias clang++s='clang++ -S -fverbose-asm'
alias clangs='clang -S -fverbose-asm'



# Set Go language
if command -v go > /dev/null 2>&1; then
    if [[ ! -d "${HOME}/.local/.go/bin" ]]; then
        mkdir -p -- "${HOME}/.local/.go/bin"
    fi
    add_to_env_var "GOPATH" "${HOME}/.local/.go"
    # Prepend unique roots in reverse so the first occurrence wins.
    for p in ${(Oaus.:.)GOPATH}; do
        add_to_env_var "PATH" "$p/bin" "before"
    done
    export GO111MODULE=on
    # Set the GOPROXY environment variable
    export GOPROXY=https://goproxy.cn,direct
    export GOSUMDB=sum.golang.google.cn
fi



# Set Cargo
export RUSTUP_DIST_SERVER="https://rsproxy.cn"
export RUSTUP_UPDATE_ROOT="https://rsproxy.cn/rustup"
export CARGO_HOME="${HOME}/.cargo"
export RUSTUP_HOME="${HOME}/.rustup"
add_to_env_var "PATH" "${HOME}/.cargo/bin"
if command -v zoxide >/dev/null 2>&1;then
    eval "$(zoxide init zsh)"
fi



# Support wsl2 gui applications
if [[ -r /proc/version && "$(< /proc/version)" == *WSL2* ]]; then
    if is_remote_ssh; then
        export DISPLAY="${DISPLAY:-localhost:10.0}"
    else
        export DISPLAY="${DISPLAY:-:0}"
    fi
    # For wsl2 vscode
    export DONT_PROMPT_WSL_INSTALL=1
    # Disable Wayland
    export GDK_BACKEND=x11
    unset WAYLAND_DISPLAY
    # To resolve dbind-WARNING **: 17:16:19.076: Couldn't connect to accessibility bus: Failed to connect to socket /tmp/dbus-ly00ASJWzY: Connection refused
    # It seems also fix the issue that wsl local forwarding and ssh X11 forwarding can't work together.
    export NO_AT_BRIDGE=1
fi



# Perl settings
if command -v perl > /dev/null 2>&1; then
    if [[ ! -d "${HOME}/.local/perl5" ]]; then
        mkdir -p -- "${HOME}/.local/perl5"
    fi
    add_to_env_var "PATH" "${HOME}/.local/perl5/bin"
    add_to_env_var "PERL5LIB" "${HOME}/.local/perl5/lib"
    add_to_env_var "PERL5LIB" "${HOME}/.local/perl5/lib/perl5"
    add_to_env_var "PERL_LOCAL_LIB_ROOT" "${HOME}/.local/perl5"
    export PERL_MB_OPT="--install_base ${(qqq)HOME}/.local/perl5"
    export PERL_MM_OPT="INSTALL_BASE=${(qqq)HOME}/.local/perl5"
    alias cpanm='cpanm --local-lib="$HOME/.local/perl5"'
    alias pldb="perl -Mdiagnostics"
fi



# Qt6 settings
if [[ -d "${HOME}/.Qt6" ]]; then
    export Qt6_DIR=${HOME}/.Qt6   # Replace with your Qt install path
    add_to_env_var "PATH" "${Qt6_DIR}/Tools/QtCreator/bin"
    for dir in "$Qt6_DIR"/*/gcc_64(-/Nn); do
        # Affect not only gcc default options but also g++ default options; Always -I all path listed in C_INCLUDE_PATH
        add_to_multiple_env_vars "${dir}"
        add_to_env_var "CMAKE_PREFIX_PATH" "${dir}/lib/cmake"
    done
    export QT_QPA_PLATFORM=xcb # Not use wayland
    if [[ -f /etc/os-release && -r /etc/os-release && "$(< /etc/os-release)" == *openSUSE* ]]; then
        export QT_XCB_GL_INTEGRATION=none
    fi
fi



# Mentor  settings
add_to_env_var "LD_LIBRARY_PATH" "/EDA/library/lib"
if [[ -d /EDA/Mentor ]]; then
    export Mentor_Dir=/EDA/Mentor
    export MGLS_LICENSE_FILE="$Mentor_Dir/license/license.dat"
    export MGC_LICENSE_FILE="$MGLS_LICENSE_FILE"
    export SALT_LICENSE_SERVER="${SALT_LICENSE_SERVER:-$MGLS_LICENSE_FILE}"
    local mentor_home="" mentor_tool=""
    for mentor_home mentor_tool in CALIBRE_HOME calibre QUESTA_HOME questasim \
                                   TESSENT_HOME tessent OASYS_HOME oasys; do
        if [[ -d ${(P)mentor_home} ]]; then
            export "$mentor_home"
        elif [[ -d "$Mentor_Dir/$mentor_tool" ]]; then
            export "$mentor_home=$Mentor_Dir/$mentor_tool"
        fi
    done
    for dir in "$Mentor_Dir"/^(*[0-9]*)/bin(-/N); do
        add_to_env_var "PATH" "${dir}"
    done
fi



# Synopsys settings
if [[ -d /EDA/Synopsys ]]; then
    export Synopsys_Dir=/EDA/Synopsys
    export SNPSLMD_LICENSE_FILE="$Synopsys_Dir/license/Synopsys.dat"
    if [[ -d $Synopsys_Dir/vcs/vcs ]]; then
        export VCS_HOME=$Synopsys_Dir/vcs/vcs
        export VCS_ARCH_OVERRIDE=linux
        export VCS_TARGET_ARCH="amd64"
        alias vcs64="vcs -full64"
    fi
    if [[ -d $Synopsys_Dir/verdi/verdi ]]; then
        export VERDI_HOME=$Synopsys_Dir/verdi/verdi
        add_to_env_var LD_LIBRARY_PATH "$VERDI_HOME/share/PLI/lib/LINUX64"
        export VERDI_DIR=$VERDI_HOME
        (( $+aliases[verdi] )) && unalias verdi
        function verdi {
            command verdi -full64 "$@" &
        }
    fi
    if [[ -d $Synopsys_Dir/scl/scl ]]; then
        export SCL_HOME=$Synopsys_Dir/scl/scl
        alias load_syn="$SCL_HOME/linux64/bin/lmgrd -c $SNPSLMD_LICENSE_FILE -l /tmp/syn.debug.log"
    fi
    for dir in "$Synopsys_Dir"/^(*[0-9]*)/^(*[0-9]*)/bin(-/N); do
        add_to_env_var PATH "$dir" || continue
    done
fi



# Alias pip3
for dir in "${HOME}"/.local/lib/python3*/site-packages(-/N); do
    if [[ -d $dir/pip ]]; then
        alias pip='python3 -m pip'
        alias pip3='python3 -m pip'
        break
    fi
done



# Ruby and rbenv configuration
if command -v rbenv > /dev/null 2>&1; then
    if [[ ! -d "${HOME}/.rbenv/bin" ]]; then
        mkdir -p -- "${HOME}/.rbenv/bin"
    fi
    add_to_env_var "PATH" "${HOME}/.rbenv/bin"
    eval "$(rbenv init - zsh)"
fi



# Set env for eda-rocky8
BOSIOS="/data/bosios"
if [ -d "${BOSIOS}" ]; then
    # Configure nvm and nodejs
    if [ -d "${BOSIOS}/nvm" ]; then
        export NVM_DIR="${BOSIOS}/nvm"
        [ -s "$NVM_DIR/nvm.sh" ] && \. "$NVM_DIR/nvm.sh"
        [ -s "$NVM_DIR/bash_completion" ] && \. "$NVM_DIR/bash_completion"
        # 优先使用 NVM 选中的版本，否则按版本号选择最新的可执行版本
        if [[ ${NVM_BIN:-} == /*/bin && $NVM_BIN != *:* && -f "$NVM_BIN/node" && -x "$NVM_BIN/node" ]]; then
            add_to_multiple_env_vars "${NVM_BIN:h}"
        else
            for dir in "${NVM_DIR}"/versions/node/*(-/NnOn); do
                [[ -f "$dir/bin/node" && -x "$dir/bin/node" ]] || continue
                add_to_multiple_env_vars "$dir"
                break
            done
        fi
    fi
    for OS_PATH in "${BOSIOS}"/*(-/N); do
        add_to_multiple_env_vars "${OS_PATH}"
    done
    if [ -d "${BOSIOS}/node_modules" ]; then
        local -a packages=("${BOSIOS}"/node_modules/[^@]*(-/NoN)
                           "${BOSIOS}"/node_modules/@*/*(-/NoN))
        if [[ -o numericglobsort ]]; then
            _prepend_package_paths "${(@On)packages}"
        else
            _prepend_package_paths "${(@O)packages}"
        fi
        add_to_env_var "PATH" "${BOSIOS}/node_modules/.bin"
    fi

    # Configure python3 pip install
    if whence -p python3.12 >/dev/null; then
        add_to_env_var "PYTHONPATH" "/data/bosios/python/lib64/python3.12/site-packages"
        add_to_env_var "PYTHONPATH" "/data/bosios/python/lib/python3.12/site-packages"
        alias python3='python3.12'
        alias pip='python3.12 -m pip'
        alias pip3='python3.12 -m pip'
    fi

    # Configure eda
    if [[ -s "/data/eda/bashrc/bashrc.eda" ]]; then
        source /data/eda/bashrc/bashrc.eda >/dev/null
    fi
fi



# Clean Vim undo files after environment setup, including the Vim PATH.
_clean_vim_undo_weekly

# Clean old HAPI logs after HAPI_HOME is configured.
_clean_hapi_logs_weekly
}
