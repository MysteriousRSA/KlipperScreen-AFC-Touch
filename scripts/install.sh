#!/usr/bin/env bash
set -euo pipefail

# AFC Touch — KlipperScreen Addon Installer
# Safely links the simplified AFC panel, helper package, icons, and menu config.

if [[ "${EUID:-$(id -u)}" -eq 0 ]]; then
    echo "Error: Please run this script as your normal printer user (not root / sudo)."
    exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"

KS_DIR="${KLIPPERSCREEN_DIR:-${HOME}/KlipperScreen}"
CONFIG_DIR="${PRINTER_CONFIG_DIR:-${HOME}/printer_data/config}"
KS_CONF="${CONFIG_DIR}/KlipperScreen.conf"
MENU_CONF_NAME="afc_lite_menu.conf"
INCLUDE_LINE="[include ${MENU_CONF_NAME}]"

echo "=== AFC Touch for KlipperScreen — Installer ==="
echo "Repository:    ${REPO_DIR}"
echo "KlipperScreen: ${KS_DIR}"
echo "Config Dir:    ${CONFIG_DIR}"
echo ""

if [[ ! -d "${KS_DIR}/panels" || ! -d "${KS_DIR}/ks_includes" ]]; then
    echo "Error: KlipperScreen directory not found at '${KS_DIR}'."
    echo "Set KLIPPERSCREEN_DIR=/path/to/KlipperScreen and try again."
    exit 1
fi

# 1. Symlink Python panel and helper package
echo "[1/6] Linking panel and helper modules into KlipperScreen..."
ln -sfn "${REPO_DIR}/panels/afc_lite.py" "${KS_DIR}/panels/afc_lite.py"
ln -sfn "${REPO_DIR}/ks_includes/afc_lite" "${KS_DIR}/ks_includes/afc_lite"

# Exclude our symlinks from KlipperScreen's local git status so Moonraker
# update_manager does not report untracked source files.
KS_EXCLUDE="${KS_DIR}/.git/info/exclude"
if [[ -d "${KS_DIR}/.git/info" ]]; then
    touch "${KS_EXCLUDE}"
    for pattern in "panels/afc_lite.py" "ks_includes/afc_lite" "styles/*/images/afc-lite.svg"; do
        if ! grep -Fqx "${pattern}" "${KS_EXCLUDE}"; then
            printf "%s\n" "${pattern}" >> "${KS_EXCLUDE}"
        fi
    done
fi

# 2. Link menu icon into available KlipperScreen theme icon folders
echo "[2/6] Installing AFC Touch icon into KlipperScreen themes..."
ICON_SRC="${REPO_DIR}/assets/icons/afc-lite.svg"
if [[ -d "${KS_DIR}/styles" ]]; then
    for img_dir in "${KS_DIR}"/styles/*/images; do
        if [[ -d "${img_dir}" ]]; then
            ln -sfn "${ICON_SRC}" "${img_dir}/afc-lite.svg"
        fi
    done
fi

# 3. Install menu config and add include to KlipperScreen.conf
echo "[3/6] Configuring KlipperScreen menu..."
mkdir -p "${CONFIG_DIR}"
ln -sfn "${REPO_DIR}/config/${MENU_CONF_NAME}" "${CONFIG_DIR}/${MENU_CONF_NAME}"

if [[ ! -f "${KS_CONF}" ]]; then
    printf "%s\n" "${INCLUDE_LINE}" > "${KS_CONF}"
    echo "Created ${KS_CONF} with AFC Touch include."
elif ! grep -Fq "${INCLUDE_LINE}" "${KS_CONF}"; then
    cp "${KS_CONF}" "${KS_CONF}.bak.$(date +%Y%m%d%H%M%S)"
    # Prepend include so KlipperScreen registers the menu cleanly before any overrides
    TMP_FILE="$(mktemp)"
    printf "%s\n\n" "${INCLUDE_LINE}" > "${TMP_FILE}"
    cat "${KS_CONF}" >> "${TMP_FILE}"
    mv "${TMP_FILE}" "${KS_CONF}"
    echo "Added '${INCLUDE_LINE}' to ${KS_CONF} (backup created)."
else
    echo "KlipperScreen.conf already includes ${MENU_CONF_NAME}."
fi

# 4. Install Moonraker update_manager config if moonraker.conf exists
echo "[4/6] Configuring Moonraker update_manager..."
MOONRAKER_CONF="${CONFIG_DIR}/moonraker.conf"
MOONRAKER_INC_NAME="moonraker_afc_touch.conf"
MOONRAKER_INC_LINE="[include ${MOONRAKER_INC_NAME}]"
ln -sfn "${REPO_DIR}/config/${MOONRAKER_INC_NAME}" "${CONFIG_DIR}/${MOONRAKER_INC_NAME}"

if [[ -f "${MOONRAKER_CONF}" ]]; then
    if ! grep -Fq "${MOONRAKER_INC_LINE}" "${MOONRAKER_CONF}" && ! grep -Fq "[update_manager afc_touch]" "${MOONRAKER_CONF}"; then
        cp "${MOONRAKER_CONF}" "${MOONRAKER_CONF}.bak.$(date +%Y%m%d%H%M%S)"
        printf "\n%s\n" "${MOONRAKER_INC_LINE}" >> "${MOONRAKER_CONF}"
        echo "Added '${MOONRAKER_INC_LINE}' to ${MOONRAKER_CONF} (backup created)."
        if command -v systemctl >/dev/null 2>&1 && systemctl list-unit-files | grep -q "^moonraker.service"; then
            sudo systemctl restart moonraker.service
            echo "Moonraker restarted."
        fi
    else
        echo "Moonraker update_manager already configured."
    fi
else
    echo "Note: ${MOONRAKER_CONF} not found; skipping Moonraker update_manager setup."
fi

# 5. Seed editable AFC_Touch config folder (brands.csv, materials.csv, colors.csv, settings.cfg)
echo "[5/6] Initializing ${CONFIG_DIR}/AFC_Touch presets and settings..."
if command -v python3 >/dev/null 2>&1; then
    AFC_TOUCH_CONFIG_DIR="${CONFIG_DIR}/AFC_Touch" PYTHONPATH="${REPO_DIR}" python3 -c \
        "from ks_includes.afc_lite.config_csv import ensure_config_csvs; from ks_includes.afc_lite.settings import ensure_settings_file; ensure_config_csvs(); ensure_settings_file()" \
        || echo "Note: Could not pre-seed ${CONFIG_DIR}/AFC_Touch; it will be created on first open."
fi

# 6. Restart KlipperScreen service if systemd is available
echo "[6/6] Restarting KlipperScreen..."
if command -v systemctl >/dev/null 2>&1 && systemctl list-unit-files | grep -q "^KlipperScreen.service"; then
    sudo systemctl restart KlipperScreen.service
    echo "KlipperScreen restarted."
else
    echo "Note: KlipperScreen.service not detected via systemd. Please restart KlipperScreen manually."
fi

echo ""
echo "Done! Tap 'AFC' on your KlipperScreen main menu to open AFC Touch."
