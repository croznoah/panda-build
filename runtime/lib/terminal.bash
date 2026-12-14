# Keep interactive state in this sandbox's temporary filesystem.
export HOME=${PANDA_TMP:-/tmp}/home USER=panda
mkdir -p "$HOME/.cache"
HISTFILE=$HOME/.bash_history
PS1='\[\e[1;34m\]\w\[\e[0m\] \[\e[1;32m\]❯\[\e[0m\] '
alias ls='ls --color=auto'
alias grep='grep --color=auto'
if [[ -r ${PANDA_BLE:-/opt/ble}/ble.sh ]]; then
    if source "${PANDA_BLE:-/opt/ble}/ble.sh" --noattach --rcfile=/dev/null; then
        ble-face -s command_builtin fg=blue,bold
        ble-face -s command_file fg=green,bold
        ble-face -s command_alias fg=cyan,bold
        # Enter accepts wrapped commands as it does in Bash.
        blehook keymap_emacs_load+='ble-bind -m emacs -f C-m accept-line; ble-bind -m emacs -f RET accept-line'
        clear
        ble-attach
    fi
fi
