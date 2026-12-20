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

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source "${REPO_DIR}/scripts/common.sh"

echo "=== AFC Touch for KlipperScreen — Uninstaller ==="

strip_afc_lines() {
    local target="$1"
    [[ -f "$target" ]] || return 0
    local tmp
    target="$(readlink -f "$target")"
    tmp="$(mktemp "${target}.XXXXXX")"
    if [[ "$1" == "$KS_CONF" ]]; then
        awk -v line="$INCLUDE_LINE" '
            $0 == line { skip_blank = 1; next }
            skip_blank && $0 == "" { skip_blank = 0; next }
            { skip_blank = 0; print }
        ' "$target" > "$tmp"
    elif [[ "$1" == "$MOONRAKER_CONF" ]]; then
        awk -v line="$MOONRAKER_INC_LINE" '$0 != line' "$target" > "$tmp"
    else
        awk '$0 != "panels/afc_lite.py" && $0 != "ks_includes/afc_lite" && $0 != "ks_includes/.afc-touch-config" &&
             $0 != "styles/*/images/afc-lite.svg"' "$target" > "$tmp"
    fi
    chmod --reference="$target" "$tmp"
    mv "${tmp}" "${target}"
}

# 1. Back up AFC_Touch (user CSVs, settings.cfg, and unmodified snapshots) before restoring.
BACKUP_DIR=""
if [[ -d "${AFC_TOUCH_DIR}" ]]; then
    BACKUP_DIR="$(mktemp -d "${CONFIG_DIR}/AFC_Touch_backup_$(date +%Y%m%d_%H%M%S)_XXXXXX")"
    cp -a "${AFC_TOUCH_DIR}/." "${BACKUP_DIR}/"
    chmod 700 "$BACKUP_DIR"
    echo "Backed up AFC_Touch to ${BACKUP_DIR}"
fi

UNMOD_DIR=""
if [[ -n "${BACKUP_DIR}" && -f "${BACKUP_DIR}/unmodified_backups/manifest.tsv" ]]; then
    UNMOD_DIR="${BACKUP_DIR}/unmodified_backups"
elif [[ -f "${AFC_TOUCH_DIR}/unmodified_backups/manifest.tsv" ]]; then
    UNMOD_DIR="${AFC_TOUCH_DIR}/unmodified_backups"
fi

KS_EXCLUDE="${KS_DIR}/.git/info/exclude"

# Never remove a user's replacement, even if the manifest names that path.
owned_link() {
    local source
    case "$1" in
        "$KS_DIR/panels/afc_lite.py") source=panels/afc_lite.py ;;
        "$KS_DIR/ks_includes/afc_lite") source=ks_includes/afc_lite ;;
        "$KS_DIR"/styles/*/images/afc-lite.svg) source=assets/icons/afc-lite.svg ;;
        "$CONFIG_DIR/$MENU_CONF_NAME") source="config/$MENU_CONF_NAME" ;;
        "$CONFIG_DIR/$MOONRAKER_INC_NAME") source="config/$MOONRAKER_INC_NAME" ;;
        *) return 1 ;;
    esac
    [[ -L "$1" && "$(readlink "$1")" == "$REPO_DIR/$source" ]]
}

# A manifest is authoritative. Never run legacy cleanup over restored originals.
if [[ -n "$UNMOD_DIR" ]]; then
    while IFS=$'\t' read -r action target rel pre_sha post_sha; do
        case "$target" in
            "$CONFIG_POINTER")
                if [[ "$action" == CREATED && -f "$target" && ! -L "$target" && "$(sha256_file "$target")" == "$post_sha" ]]; then
                    rm -- "$target"
                fi
                ;;
            "$KS_CONF"|"$MOONRAKER_CONF"|"$KS_EXCLUDE")
                [[ -f "$target" ]] || continue
                mkdir -p "$BACKUP_DIR/pre_uninstall_files"
                cp -aL "$target" "$BACKUP_DIR/pre_uninstall_files/$(basename "$target")"
                cur_sha="$(sha256_file "$target")"
                if [[ "$action" == CREATED && "$cur_sha" == "$post_sha" && ! -L "$target" ]]; then
                    rm -- "$target"
                elif [[ "$action" == MODIFIED && ( "$FORCE_RESTORE" == 1 || "$cur_sha" == "$post_sha" ) ]]; then
                    [[ -f "$UNMOD_DIR/$rel" && "$(sha256_file "$UNMOD_DIR/$rel")" == "$pre_sha" ]] ||
                        { echo "Missing or damaged backup for $target" >&2; exit 1; }
                    # Keep the live permissions even for older backups saved as 0644.
                    cp "$UNMOD_DIR/$rel" "$(readlink -f "$target")"
                elif [[ "$action" == SYMLINK && ! -L "$target" ]]; then
                    # Old manifests replaced symlinked configuration files.
                    echo "Keeping edited $target. Original link saved in $UNMOD_DIR/$rel."
                    strip_afc_lines "$target"
                else
                    # Includes older CREATED records without a post-install digest.
                    strip_afc_lines "$target"
                fi
                ;;
            *)
                owned_link "$target" || continue
                case "$action" in
                    CREATED) rm -- "$target" ;;
                    SYMLINK)
                        orig_dest="$(head -n 1 "$UNMOD_DIR/$rel")"
                        [[ -n "$orig_dest" ]] || exit 1
                        ln -sfn "$orig_dest" "$target"
                        ;;
                    REPLACED)
                        [[ -e "$UNMOD_DIR/$rel" && "$(sha256_file "$UNMOD_DIR/$rel")" == "$pre_sha" ]] ||
                            { echo "Missing or damaged backup for $target" >&2; exit 1; }
                        rm -- "$target"
                        cp -a "$UNMOD_DIR/$rel" "$target"
                        ;;
                esac
                ;;
        esac
    done < "$UNMOD_DIR/manifest.tsv"
else
    for target in "$KS_DIR/panels/afc_lite.py" "$KS_DIR/ks_includes/afc_lite" \
                  "$KS_DIR"/styles/*/images/afc-lite.svg "$CONFIG_DIR/$MENU_CONF_NAME" \
                  "$CONFIG_DIR/$MOONRAKER_INC_NAME"; do
        owned_link "$target" || continue
        case "$target" in
            "$CONFIG_DIR/$MENU_CONF_NAME") strip_afc_lines "$KS_CONF" ;;
            "$CONFIG_DIR/$MOONRAKER_INC_NAME") strip_afc_lines "$MOONRAKER_CONF" ;;
            "$KS_DIR/panels/afc_lite.py") strip_afc_lines "$KS_EXCLUDE" ;;
        esac
        rm -- "$target"
    done
fi

# Restore and re-enable the official ArmoredTurtle AFC-Klipper-Screen-Add-On if
# AFC Touch backed it up/disabled it during installation.
reenable_official_include() {
    [[ -f "${KS_CONF}" ]] || return 0
    local real_ks tmp_ks preserve=false restored=0 has_active=0 line
    real_ks="$(readlink -f "${KS_CONF}")"
    tmp_ks="$(mktemp "${real_ks}.XXXXXX")"
    while IFS= read -r line || [[ -n "${line}" ]]; do
        if [[ "${line}" == "#~# --- Do not edit below this line. This section is auto generated --- #~#" ]]; then
            preserve=true
        fi
        if [[ "${preserve}" == "false" ]]; then
            if [[ "${line}" == "${OFFICIAL_INCLUDE_LINE}" ]]; then
                has_active=1
            elif [[ "${line}" == "${OFFICIAL_DISABLED_LINE}" ]]; then
                printf "%s\n" "${OFFICIAL_INCLUDE_LINE}" >> "${tmp_ks}"
                restored=1
                has_active=1
                continue
            fi
        fi
        printf "%s\n" "${line}" >> "${tmp_ks}"
    done < "${real_ks}"
    if [[ "${restored}" -eq 1 ]]; then
        chmod --reference="${real_ks}" "${tmp_ks}"
        mv "${tmp_ks}" "${real_ks}"
        echo "Re-enabled ${OFFICIAL_INCLUDE_LINE} in ${KS_CONF}"
    elif [[ "${has_active}" -eq 0 && ( -e "${CONFIG_DIR}/AFC_menu.conf" || -L "${CONFIG_DIR}/AFC_menu.conf" ) ]]; then
        printf "%s\n\n" "${OFFICIAL_INCLUDE_LINE}" > "${tmp_ks}"
        cat "${real_ks}" >> "${tmp_ks}"
        chmod --reference="${real_ks}" "${tmp_ks}"
        mv "${tmp_ks}" "${real_ks}"
        echo "Restored ${OFFICIAL_INCLUDE_LINE} in ${KS_CONF}"
    else
        rm -f -- "${tmp_ks}"
    fi
}

restore_official_afc_addon() {
    [[ -n "${BACKUP_DIR}" && -d "${BACKUP_DIR}" ]] || return 0
    local state_file="${BACKUP_DIR}/${OFFICIAL_STATE_NAME}"
    local off_bkp=""
    if [[ -f "${state_file}" ]]; then
        local action target rel extra restore_include=0
        while IFS=$'\t' read -r action target rel extra; do
            case "${action}" in
                BACKUP_DIR)
                    off_bkp="${BACKUP_DIR}/${target}"
                    ;;
                INCLUDE_DISABLED)
                    restore_include=1
                    ;;
                SYMLINK)
                    if [[ ! -L "${target}" || "$(readlink "${target}")" != "${extra}" ]]; then
                        if [[ -n "${extra}" ]]; then
                            mkdir -p "$(dirname "${target}")"
                            rm -rf -- "${target}"
                            ln -sfn "${extra}" "${target}"
                            echo "Restored official symlink ${target}"
                        fi
                    fi
                    ;;
                FILE)
                    if [[ -n "${off_bkp}" && -e "${off_bkp}/${rel}" ]]; then
                        if [[ ! -e "${target}" ]] || ! diff -qr -- "${target}" "${off_bkp}/${rel}" >/dev/null 2>&1; then
                            mkdir -p "$(dirname "${target}")"
                            rm -rf -- "${target}"
                            cp -a -- "${off_bkp}/${rel}" "${target}"
                            echo "Restored official file ${target}"
                        fi
                    fi
                    ;;
            esac
        done < "${state_file}"
        if [[ "${restore_include}" -eq 1 ]]; then
            reenable_official_include
        fi
        return 0
    fi

    # Legacy fallback: older installers removed official files without writing a state file.
    off_bkp="$(ls -dt "${BACKUP_DIR}"/official_addon_backup_* 2>/dev/null | head -n 1 || true)"
    [[ -n "${off_bkp}" && -d "${off_bkp}" ]] || return 0
    local src dst
    for src in "${off_bkp}/AFC.py" "${off_bkp}/afc_icons" "${off_bkp}/AFC_menu.conf"; do
        [[ -e "${src}" ]] || continue
        case "$(basename "${src}")" in
            AFC.py) dst="${KS_DIR}/panels/AFC.py" ;;
            afc_icons) dst="${KS_DIR}/afc_icons" ;;
            AFC_menu.conf) dst="${CONFIG_DIR}/AFC_menu.conf" ;;
        esac
        if [[ ! -e "${dst}" && ! -L "${dst}" ]]; then
            mkdir -p "$(dirname "${dst}")"
            cp -a -- "${src}" "${dst}"
            echo "Restored official file ${dst} from legacy backup"
        fi
    done
    if [[ -f "${off_bkp}/official_backup.log" ]]; then
        local link_path link_target
        while IFS= read -r line || [[ -n "${line}" ]]; do
            if [[ "${line}" == *" -> "* ]]; then
                link_path="${line%% -> *}"
                link_target="${line#* -> }"
                if [[ ! -e "${link_path}" && ! -L "${link_path}" && -n "${link_target}" ]]; then
                    mkdir -p "$(dirname "${link_path}")"
                    ln -sfn "${link_target}" "${link_path}"
                    echo "Restored official symlink ${link_path} from legacy backup"
                fi
            fi
        done < "${off_bkp}/official_backup.log"
        if grep -Fq "Removed [include AFC_menu.conf]" "${off_bkp}/official_backup.log"; then
            reenable_official_include
        fi
    fi
    if [[ -f "${off_bkp}/git_info_exclude" && -d "${KS_DIR}/.git/info" ]]; then
        local ex_line
        touch "${KS_EXCLUDE}"
        for ex_line in "panels/AFC.py" "**/afc_icons"; do
            if grep -Fqx "${ex_line}" "${off_bkp}/git_info_exclude" && ! grep -Fqx "${ex_line}" "${KS_EXCLUDE}"; then
                printf "%s\n" "${ex_line}" >> "${KS_EXCLUDE}"
            fi
        done
    fi
}

restore_official_afc_addon

# Move active AFC_Touch out of the way now that backup is verified in BACKUP_DIR.
if [[ -n "${BACKUP_DIR}" && -d "${AFC_TOUCH_DIR}" ]]; then
    rm -rf "${AFC_TOUCH_DIR}"
fi

if service_installed moonraker.service; then
    restart_service moonraker.service
fi
restart_klipperscreen

echo ""
echo "AFC Touch uninstalled cleanly."
if [[ -n "${BACKUP_DIR}" ]]; then
    echo "Your AFC_Touch settings, CSV presets, and unmodified backups were saved to:"
    echo "  ${BACKUP_DIR}"
fi
