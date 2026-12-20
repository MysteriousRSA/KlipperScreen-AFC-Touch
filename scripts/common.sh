#!/usr/bin/env bash
# Shared by the installer and uninstaller.

KS_DIR="${KLIPPERSCREEN_DIR:-${HOME}/KlipperScreen}"
CONFIG_DIR="${PRINTER_CONFIG_DIR:-${HOME}/printer_data/config}"
KS_CONF="${CONFIG_DIR}/KlipperScreen.conf"
MOONRAKER_CONF="${CONFIG_DIR}/moonraker.conf"
AFC_TOUCH_DIR="${AFC_TOUCH_CONFIG_DIR:-${CONFIG_DIR}/AFC_Touch}"
CONFIG_POINTER="${KS_DIR}/ks_includes/.afc-touch-config"
PRESET_PATH="$(realpath -ms -- "$AFC_TOUCH_DIR")"

# Inline install variables are not inherited by the KlipperScreen service.
# Do not redirect another installation or overwrite a user's replacement.
if [[ -e "$CONFIG_POINTER" || -L "$CONFIG_POINTER" ]]; then
    if [[ -L "$CONFIG_POINTER" || ! -f "$CONFIG_POINTER" || "$(cat "$CONFIG_POINTER")" != "$PRESET_PATH" ]]; then
        echo "Config path differs from $CONFIG_POINTER. Use the same paths as the original installation." >&2
        exit 1
    fi
fi

MENU_CONF_NAME="afc_lite_menu.conf"
INCLUDE_LINE="[include ${MENU_CONF_NAME}]"
MOONRAKER_INC_NAME="moonraker_afc_touch.conf"
MOONRAKER_INC_LINE="[include ${MOONRAKER_INC_NAME}]"
OFFICIAL_INCLUDE_LINE="[include AFC_menu.conf]"
OFFICIAL_DISABLED_LINE="# [include AFC_menu.conf] # disabled by AFC Touch"
OFFICIAL_STATE_NAME="official_addon_state.tsv"

sha256_file() {
    local f="$1"
    if [[ ! -f "${f}" ]]; then
        printf "-"
    elif command -v sha256sum >/dev/null 2>&1; then
        sha256sum "${f}" | awk '{print $1}'
    elif command -v shasum >/dev/null 2>&1; then
        shasum -a 256 "${f}" | awk '{print $1}'
    else
        python3 -c 'import hashlib,sys; print(hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest())' "$f"
    fi
}

service_installed() {
    command -v systemctl >/dev/null 2>&1 &&
        systemctl list-unit-files --no-legend --no-pager "$1" 2>/dev/null |
            awk -v service="$1" '$1 == service { found=1 } END { exit !found }'
}

restart_service() {
    if ! sudo systemctl restart "$1"; then
        echo "Failed to restart $1. Check its status and restart it manually." >&2
        return 1
    fi
    echo "Restarted $1."
}

restart_klipperscreen() {
    local candidate
    for candidate in KlipperScreen.service klipperscreen.service; do
        if service_installed "$candidate"; then
            restart_service "$candidate"
            return
        fi
    done
    echo "Note: KlipperScreen.service not detected via systemd. Please restart KlipperScreen manually."
}
