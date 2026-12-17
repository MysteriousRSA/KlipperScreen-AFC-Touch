#!/usr/bin/env bash
set -euo pipefail

# AFC Touch — KlipperScreen Addon Uninstaller
# Restores every file modified by AFC Touch back to its unmodified pre-install
# state while keeping a timestamped backup of the AFC_Touch folder.

if [[ "${EUID:-$(id -u)}" -eq 0 ]]; then
    echo "Error: Please run this script as your normal printer user (not root / sudo)."
    exit 1
fi

FORCE_RESTORE=0
if [[ "${1:-}" == "--force-restore" ]]; then
    FORCE_RESTORE=1
fi

KS_DIR="${KLIPPERSCREEN_DIR:-${HOME}/KlipperScreen}"
CONFIG_DIR="${PRINTER_CONFIG_DIR:-${HOME}/printer_data/config}"
KS_CONF="${CONFIG_DIR}/KlipperScreen.conf"
MOONRAKER_CONF="${CONFIG_DIR}/moonraker.conf"
AFC_TOUCH_DIR="${AFC_TOUCH_CONFIG_DIR:-${CONFIG_DIR}/AFC_Touch}"

MENU_CONF_NAME="afc_lite_menu.conf"
INCLUDE_LINE="[include ${MENU_CONF_NAME}]"
MOONRAKER_INC_NAME="moonraker_afc_touch.conf"
MOONRAKER_INC_LINE="[include ${MOONRAKER_INC_NAME}]"

echo "=== AFC Touch for KlipperScreen — Uninstaller ==="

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

strip_afc_lines() {
    local target="$1"
    local tmp
    tmp="$(mktemp)"
    if [[ "${target}" == "${KS_CONF}" ]]; then
        grep -Fv "${INCLUDE_LINE}" "${target}" > "${tmp}" || true
    elif [[ "${target}" == "${MOONRAKER_CONF}" ]]; then
        grep -Fv "${MOONRAKER_INC_LINE}" "${target}" > "${tmp}" || true
    else
        grep -Fxv \
            -e "panels/afc_lite.py" \
            -e "ks_includes/afc_lite" \
            -e "styles/*/images/afc-lite.svg" \
            "${target}" > "${tmp}" || true
    fi
    mv "${tmp}" "${target}"
}

# 1. Back up AFC_Touch (user CSVs, settings.cfg, and unmodified snapshots) before restoring.
BACKUP_DIR=""
if [[ -d "${AFC_TOUCH_DIR}" ]]; then
    BACKUP_DIR="${CONFIG_DIR}/AFC_Touch_backup_$(date +%Y%m%d_%H%M%S)"
    mkdir -p "${BACKUP_DIR}"
    cp -a "${AFC_TOUCH_DIR}/." "${BACKUP_DIR}/"
    echo "Backed up AFC_Touch to ${BACKUP_DIR}"
fi

UNMOD_DIR=""
if [[ -n "${BACKUP_DIR}" && -f "${BACKUP_DIR}/unmodified_backups/manifest.tsv" ]]; then
    UNMOD_DIR="${BACKUP_DIR}/unmodified_backups"
elif [[ -f "${AFC_TOUCH_DIR}/unmodified_backups/manifest.tsv" ]]; then
    UNMOD_DIR="${AFC_TOUCH_DIR}/unmodified_backups"
fi

RESTORED_LIST=()

# 2. Restore files from the unmodified manifest if available.
if [[ -n "${UNMOD_DIR}" && -f "${UNMOD_DIR}/manifest.tsv" ]]; then
    while IFS=$'\t' read -r action target rel pre_sha post_sha; do
        [[ -z "${action}" || -z "${target}" ]] && continue
        case "${action}" in
            CREATED)
                rm -rf "${target}"
                RESTORED_LIST+=("${target} (removed)")
                ;;
            SYMLINK)
                rm -rf "${target}"
                if [[ -f "${UNMOD_DIR}/${rel}" ]]; then
                    orig_dest="$(head -n 1 "${UNMOD_DIR}/${rel}")"
                    ln -sfn "${orig_dest}" "${target}"
                    RESTORED_LIST+=("${target} (symlink restored)")
                fi
                ;;
            REPLACED)
                rm -rf "${target}"
                if [[ -e "${UNMOD_DIR}/${rel}" ]]; then
                    mkdir -p "$(dirname "${target}")"
                    cp -a "${UNMOD_DIR}/${rel}" "${target}"
                    RESTORED_LIST+=("${target} (original restored)")
                fi
                ;;
            MODIFIED)
                if [[ ! -f "${UNMOD_DIR}/${rel}" ]]; then
                    continue
                fi
                if [[ -n "${BACKUP_DIR}" && -f "${target}" ]]; then
                    mkdir -p "${BACKUP_DIR}/pre_uninstall_files"
                    cp -a "${target}" "${BACKUP_DIR}/pre_uninstall_files/$(basename "${target}")"
                fi
                cur_sha="$(sha256_file "${target}")"
                if [[ "${FORCE_RESTORE}" -eq 1 || "${post_sha}" == "-" || "${cur_sha}" == "${post_sha}" ]]; then
                    cp -a "${UNMOD_DIR}/${rel}" "${target}"
                    echo "Restored unmodified ${target}."
                    RESTORED_LIST+=("${target} (unmodified restored)")
                else
                    strip_afc_lines "${target}"
                    echo "Removed AFC Touch edits from ${target} (preserved your later manual changes; pre-install copy kept in ${BACKUP_DIR}/unmodified_backups/${rel})."
                    RESTORED_LIST+=("${target} (AFC lines removed)")
                fi
                ;;
        esac
    done < "${UNMOD_DIR}/manifest.tsv"
fi

# 3. Ensure any remaining AFC Touch symlinks/includes (e.g. from pre-manifest installs) are cleaned.
rm -f "${KS_DIR}/panels/afc_lite.py"
rm -rf "${KS_DIR}/ks_includes/afc_lite"

KS_EXCLUDE="${KS_DIR}/.git/info/exclude"
if [[ -f "${KS_EXCLUDE}" ]] && grep -Fq "panels/afc_lite.py" "${KS_EXCLUDE}"; then
    strip_afc_lines "${KS_EXCLUDE}"
fi

if [[ -d "${KS_DIR}/styles" ]]; then
    for img_dir in "${KS_DIR}"/styles/*/images; do
        rm -f "${img_dir}/afc-lite.svg"
    done
fi

rm -f "${CONFIG_DIR}/${MENU_CONF_NAME}"
rm -f "${CONFIG_DIR}/${MOONRAKER_INC_NAME}"

if [[ -f "${KS_CONF}" ]] && grep -Fq "${INCLUDE_LINE}" "${KS_CONF}"; then
    strip_afc_lines "${KS_CONF}"
    echo "Removed include from ${KS_CONF}."
fi

if [[ -f "${MOONRAKER_CONF}" ]] && grep -Fq "${MOONRAKER_INC_LINE}" "${MOONRAKER_CONF}"; then
    strip_afc_lines "${MOONRAKER_CONF}"
    echo "Removed include from ${MOONRAKER_CONF}."
fi

# Move active AFC_Touch out of the way now that backup is verified in BACKUP_DIR.
if [[ -n "${BACKUP_DIR}" && -d "${AFC_TOUCH_DIR}" ]]; then
    rm -rf "${AFC_TOUCH_DIR}"
fi

if command -v systemctl >/dev/null 2>&1 && [[ -n "$(systemctl list-unit-files --no-legend --no-pager moonraker.service 2>/dev/null || true)" ]]; then
    sudo systemctl restart moonraker.service || true
fi

if command -v systemctl >/dev/null 2>&1; then
    for candidate in KlipperScreen.service klipperscreen.service; do
        if [[ -n "$(systemctl list-unit-files --no-legend --no-pager "${candidate}" 2>/dev/null || true)" ]]; then
            sudo systemctl reset-failed "${candidate}" >/dev/null 2>&1 || true
            sudo systemctl kill -s SIGKILL "${candidate}" >/dev/null 2>&1 || true
            sudo systemctl restart "${candidate}"
            echo "Forcefully restarted ${candidate}."
            break
        fi
    done
fi

echo ""
echo "AFC Touch uninstalled cleanly."
if [[ -n "${BACKUP_DIR}" ]]; then
    echo "Your AFC_Touch settings, CSV presets, and unmodified backups were saved to:"
    echo "  ${BACKUP_DIR}"
fi
