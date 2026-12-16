#!/usr/bin/env bash
set -euo pipefail

# AFC Touch — KlipperScreen Addon Uninstaller

if [[ "${EUID:-$(id -u)}" -eq 0 ]]; then
    echo "Error: Please run this script as your normal printer user (not root / sudo)."
    exit 1
fi

KS_DIR="${KLIPPERSCREEN_DIR:-${HOME}/KlipperScreen}"
CONFIG_DIR="${PRINTER_CONFIG_DIR:-${HOME}/printer_data/config}"
KS_CONF="${CONFIG_DIR}/KlipperScreen.conf"
MENU_CONF_NAME="afc_lite_menu.conf"
INCLUDE_LINE="[include ${MENU_CONF_NAME}]"

echo "=== AFC Touch for KlipperScreen — Uninstaller ==="

rm -f "${KS_DIR}/panels/afc_lite.py"
rm -rf "${KS_DIR}/ks_includes/afc_lite"

KS_EXCLUDE="${KS_DIR}/.git/info/exclude"
if [[ -f "${KS_EXCLUDE}" ]]; then
    cp "${KS_EXCLUDE}" "${KS_EXCLUDE}.bak.$(date +%Y%m%d%H%M%S)"
    grep -Fxv -e "panels/afc_lite.py" -e "ks_includes/afc_lite" -e "styles/*/images/afc-lite.svg" "${KS_EXCLUDE}" > "${KS_EXCLUDE}.tmp" || true
    mv "${KS_EXCLUDE}.tmp" "${KS_EXCLUDE}"
fi

if [[ -d "${KS_DIR}/styles" ]]; then
    for img_dir in "${KS_DIR}"/styles/*/images; do
        rm -f "${img_dir}/afc-lite.svg"
    done
fi

rm -f "${CONFIG_DIR}/${MENU_CONF_NAME}"
rm -f "${CONFIG_DIR}/moonraker_afc_touch.conf"

if [[ -f "${KS_CONF}" ]] && grep -Fq "${INCLUDE_LINE}" "${KS_CONF}"; then
    cp "${KS_CONF}" "${KS_CONF}.bak.$(date +%Y%m%d%H%M%S)"
    grep -Fv "${INCLUDE_LINE}" "${KS_CONF}" > "${KS_CONF}.tmp"
    mv "${KS_CONF}.tmp" "${KS_CONF}"
    echo "Removed include from ${KS_CONF}."
fi

MOONRAKER_CONF="${CONFIG_DIR}/moonraker.conf"
MOONRAKER_INC_LINE="[include moonraker_afc_touch.conf]"
if [[ -f "${MOONRAKER_CONF}" ]] && grep -Fq "${MOONRAKER_INC_LINE}" "${MOONRAKER_CONF}"; then
    cp "${MOONRAKER_CONF}" "${MOONRAKER_CONF}.bak.$(date +%Y%m%d%H%M%S)"
    grep -Fv "${MOONRAKER_INC_LINE}" "${MOONRAKER_CONF}" > "${MOONRAKER_CONF}.tmp"
    mv "${MOONRAKER_CONF}.tmp" "${MOONRAKER_CONF}"
    echo "Removed include from ${MOONRAKER_CONF}."
fi

if command -v systemctl >/dev/null 2>&1 && systemctl list-unit-files | grep -q "^KlipperScreen.service"; then
    sudo systemctl restart KlipperScreen.service
    echo "KlipperScreen restarted."
fi

echo "AFC Touch uninstalled cleanly."
if [[ -d "${CONFIG_DIR}/AFC_Touch" ]]; then
    echo "Your custom files in ${CONFIG_DIR}/AFC_Touch were preserved."
fi
