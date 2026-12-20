#!/usr/bin/env bash
set -euo pipefail

# AFC Touch — KlipperScreen Addon Installer
# Safely backs up unmodified originals of every file touched, then links the
# simplified AFC panel, helper package, icons, and config includes.

if [[ "${EUID:-$(id -u)}" -eq 0 ]]; then
    echo "Error: Please run this script as your normal printer user (not root / sudo)."
    exit 1
fi

OFFICIAL_MODE="ask" # ask | disable
while [[ $# -gt 0 ]]; do
    case "$1" in
        --disable-official)
            OFFICIAL_MODE="disable"
            ;;
        --remove-official)
            # Legacy flag alias — now backs up and disables without deleting originals.
            OFFICIAL_MODE="disable"
            ;;
        -h|--help)
            echo "Usage: $0 [--disable-official]"
            echo "  --disable-official  Back up & disable ArmoredTurtle AFC-Klipper-Screen-Add-On (keeps its files in place)"
            echo "  --remove-official   Alias for --disable-official (kept for compatibility)"
            exit 0
            ;;
        *)
            echo "Unknown option: $1"
            echo "Usage: $0 [--disable-official]"
            exit 1
            ;;
    esac
    shift
done

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"

source "${SCRIPT_DIR}/common.sh"
UNMOD_DIR="${AFC_TOUCH_DIR}/unmodified_backups"
UNMOD_FILES_DIR="${UNMOD_DIR}/files"
MANIFEST="${UNMOD_DIR}/manifest.tsv"

echo "=== AFC Touch for KlipperScreen — Installer ==="
echo "Repository:    ${REPO_DIR}"
echo "KlipperScreen: ${KS_DIR}"
echo "Config Dir:    ${CONFIG_DIR}"
echo "Backup Dir:    ${UNMOD_DIR}"
echo ""

if [[ ! -d "${KS_DIR}/panels" || ! -d "${KS_DIR}/ks_includes" ]]; then
    echo "Error: KlipperScreen directory not found at '${KS_DIR}'."
    echo "Set KLIPPERSCREEN_DIR=/path/to/KlipperScreen and try again."
    exit 1
fi

handle_official_afc_addon() {
    local -a found=() icons=() backup_targets=()
    local has_active_include=0
    local state_file="${AFC_TOUCH_DIR}/${OFFICIAL_STATE_NAME}"

    if [[ -f "${KS_CONF}" ]]; then
        local preserve=false line
        while IFS= read -r line || [[ -n "${line}" ]]; do
            if [[ "${line}" == "#~# --- Do not edit below this line. This section is auto generated --- #~#" ]]; then
                preserve=true
            fi
            if [[ "${preserve}" == "false" && "${line}" == "${OFFICIAL_INCLUDE_LINE}" ]]; then
                has_active_include=1
                break
            fi
        done < "${KS_CONF}"
    fi

    # Already backed up and disabled by an earlier AFC Touch install — leave it intact.
    if [[ -f "${state_file}" && "${has_active_include}" -eq 0 ]]; then
        echo "Official AFC-Klipper-Screen-Add-On is already backed up and disabled; keeping originals in place."
        echo ""
        return 0
    fi

    for p in "${KS_DIR}/panels/AFC.py" "${KS_DIR}/afc_icons" "${CONFIG_DIR}/AFC_menu.conf"; do
        if [[ -e "${p}" || -L "${p}" ]]; then
            found+=("${p}")
            backup_targets+=("${p}")
        fi
    done
    if [[ "${has_active_include}" -eq 1 ]]; then
        found+=("${KS_CONF} (${OFFICIAL_INCLUDE_LINE})")
    fi

    if [[ -d "${KS_DIR}/styles" ]]; then
        for img_dir in "${KS_DIR}"/styles/*/images; do
            [[ -d "${img_dir}" ]] || continue
            for icon in "${img_dir}"/*; do
                [[ -L "${icon}" ]] || continue
                local dest
                dest="$(readlink "${icon}" || true)"
                if [[ "${dest}" == *"AFC-Klipper-Screen-Add-On"* || "${dest}" == *"/afc_icons/"* ]]; then
                    found+=("${icon}")
                    icons+=("${icon}")
                    backup_targets+=("${icon}")
                fi
            done
        done
    fi

    if [[ "${#found[@]}" -eq 0 ]]; then
        return 0
    fi

    echo "Detected official ArmoredTurtle AFC-Klipper-Screen-Add-On installed:"
    for item in "${found[@]}"; do
        echo "  - ${item}"
    done
    echo ""

    if [[ "${OFFICIAL_MODE}" != "disable" ]]; then
        local answer=""
        if [[ -t 0 ]]; then
            read -r -p "Back up and disable the official AFC UI (keeping its files in place) to continue installing AFC Touch? [y/N]: " answer || true
        elif [[ -r /dev/tty ]] && (exec </dev/tty) 2>/dev/null; then
            read -r -p "Back up and disable the official AFC UI (keeping its files in place) to continue installing AFC Touch? [y/N]: " answer </dev/tty || true
        elif read -r answer; then
            :
        else
            echo "Non-interactive shell detected and official AFC UI is still enabled."
            echo "Re-run interactively or pass --disable-official to back up and disable it."
            echo "Aborting installation."
            exit 1
        fi
        case "${answer}" in
            [yY]|[yY][eE][sS])
                ;;
            *)
                echo "Official AFC UI was not disabled. Aborting AFC Touch installation."
                exit 1
                ;;
        esac
    fi

    local off_bkp
    mkdir -p "${AFC_TOUCH_DIR}"
    off_bkp="$(mktemp -d "${AFC_TOUCH_DIR}/official_addon_backup_$(date +%Y%m%d_%H%M%S)_XXXXXX")"
    chmod 700 "${off_bkp}"
    local log_file="${off_bkp}/official_backup.log"
    local tmp_state
    tmp_state="$(mktemp "${off_bkp}/state.XXXXXX")"
    : > "${log_file}"
    printf "BACKUP_DIR\t%s\t-\t-\n" "$(basename "${off_bkp}")" >> "${tmp_state}"

    # Stage and verify a backup of every official file and shared config BEFORE
    # modifying KlipperScreen.conf. Original official files stay in place.
    local p rel
    for p in "${KS_CONF}" "${KS_DIR}/.git/info/exclude" "${backup_targets[@]}"; do
        [[ -e "$p" || -L "$p" ]] || continue
        case "$p" in
            "${KS_DIR}/.git/info/exclude") rel=git_info_exclude ;;
            "${KS_DIR}"/styles/*) rel="${p#"${KS_DIR}/"}" ;;
            *) rel="$(basename "$p")" ;;
        esac
        mkdir -p "${off_bkp}/$(dirname "$rel")"
        if [[ -L "$p" ]]; then
            local link_dest
            link_dest="$(readlink "$p")"
            printf "%s -> %s\n" "$p" "$link_dest" >> "$log_file"
        fi
        if ! cp -aL -- "$p" "${off_bkp}/$rel" || ! diff -qr -- "$p" "${off_bkp}/$rel"; then
            rm -rf -- "${off_bkp}"
            echo "Backup verification failed for $p. Original installation left intact." >&2
            exit 1
        fi
        if [[ "$p" != "${KS_CONF}" && "$p" != "${KS_DIR}/.git/info/exclude" ]]; then
            if [[ -L "$p" ]]; then
                printf "SYMLINK\t%s\t%s\t%s\n" "$p" "$rel" "$(readlink "$p")" >> "${tmp_state}"
            else
                printf "FILE\t%s\t%s\t-\n" "$p" "$rel" >> "${tmp_state}"
            fi
        fi
    done

    # Only disable the official menu include in KlipperScreen.conf; keep all
    # official files, symlinks, and .git/info/exclude rules intact in place.
    if [[ "${has_active_include}" -eq 1 && -f "${KS_CONF}" ]]; then
        local tmp_ks
        tmp_ks="$(mktemp "${KS_CONF}.XXXXXX")"
        local preserve=false line
        while IFS= read -r line || [[ -n "${line}" ]]; do
            if [[ "${line}" == "#~# --- Do not edit below this line. This section is auto generated --- #~#" ]]; then
                preserve=true
            fi
            if [[ "${preserve}" == "true" ]]; then
                printf "%s\n" "${line}" >> "${tmp_ks}"
                continue
            fi
            if [[ "${line}" == "${OFFICIAL_INCLUDE_LINE}" ]]; then
                printf "%s\n" "${OFFICIAL_DISABLED_LINE}" >> "${tmp_ks}"
                continue
            fi
            printf "%s\n" "${line}" >> "${tmp_ks}"
        done < "${KS_CONF}"
        chmod --reference="$KS_CONF" "$tmp_ks"
        mv "${tmp_ks}" "$(readlink -f "${KS_CONF}")"
        printf "INCLUDE_DISABLED\t%s\t-\t-\n" "${KS_CONF}" >> "${tmp_state}"
        echo "Disabled ${OFFICIAL_INCLUDE_LINE} in ${KS_CONF}" >> "${log_file}"
    fi

    mv "${tmp_state}" "${state_file}"
    chmod 600 "${state_file}"

    echo "Backed up official addon files to: ${off_bkp}"
    echo "Disabled official AFC-Klipper-Screen-Add-On (original files kept in place)."
    echo ""
}

# Check for the official AFC UI BEFORE modifying or creating any files.
handle_official_afc_addon

mkdir -p "${CONFIG_DIR}"

# If reinstalling after a previous uninstall, restore the newest AFC_Touch backup first.
if [[ ! -d "${AFC_TOUCH_DIR}" ]]; then
    LATEST_BACKUP="$(ls -dt "${CONFIG_DIR}"/AFC_Touch_backup_* 2>/dev/null | head -n 1 || true)"
    if [[ -n "${LATEST_BACKUP}" && -d "${LATEST_BACKUP}" ]]; then
        mkdir -p "${AFC_TOUCH_DIR}"
        for fname in brands.csv materials.csv colors.csv settings.cfg; do
            if [[ -f "${LATEST_BACKUP}/${fname}" ]]; then
                cp -a "${LATEST_BACKUP}/${fname}" "${AFC_TOUCH_DIR}/${fname}"
            fi
        done
        echo "Restored AFC_Touch presets/settings from ${LATEST_BACKUP}."
    fi
fi

mkdir -p "${UNMOD_FILES_DIR}"
chmod 700 "$UNMOD_DIR"
touch "${MANIFEST}"

manifest_has_target() {
    local target="$1"
    awk -F'\t' -v t="$target" '$2 == t { found=1 } END { exit (found ? 0 : 1) }' "${MANIFEST}" 2>/dev/null
}

next_backup_rel() {
    local idx
    idx="$(wc -l < "${MANIFEST}" | tr -d ' ')"
    printf "files/%s_%s" "$((idx + 1))" "$(basename "$1")"
}

# Older CREATED records have no digest. Do not bless later edits on reinstall.
prior_manifest_lines="$(wc -l < "$MANIFEST")"

# Record unmodified baseline once before touching any file or symlink.
backup_unmodified_target() {
    local target="$1"
    local mode="$2" # SYMLINK | MODIFY

    if manifest_has_target "${target}"; then
        if [[ "$mode" == SYMLINK && ( -e "$target" || -L "$target" ) ]] &&
           [[ ! -L "$target" || "$(readlink "$target")" != "$REPO_DIR/"* ]]; then
            echo "Refusing to overwrite a replacement at $target. Back it up first." >&2
            exit 1
        fi
        return 0
    fi

    if [[ ! -e "${target}" && ! -L "${target}" ]]; then
        printf "CREATED\t%s\t-\t-\t-\n" "${target}" >> "${MANIFEST}"
        return 0
    fi

    if [[ "${mode}" == "SYMLINK" && -L "${target}" ]]; then
        local link_dest
        link_dest="$(readlink "${target}" || true)"
        if [[ "${link_dest}" == "${REPO_DIR}/"* ]]; then
            printf "CREATED\t%s\t-\t-\t-\n" "${target}" >> "${MANIFEST}"
        else
            local rel
            rel="$(next_backup_rel "${target}").symlink"
            printf "%s\n" "${link_dest}" > "${UNMOD_DIR}/${rel}"
            printf "SYMLINK\t%s\t%s\t-\t-\n" "${target}" "${rel}" >> "${MANIFEST}"
        fi
        return 0
    fi

    if [[ "${mode}" == "SYMLINK" ]]; then
        local rel pre_sha
        rel="$(next_backup_rel "${target}")"
        cp -a "${target}" "${UNMOD_DIR}/${rel}"
        pre_sha="$(sha256_file "${UNMOD_DIR}/${rel}")"
        rm -rf "${target}"
        printf "REPLACED\t%s\t%s\t%s\t-\n" "${target}" "${rel}" "${pre_sha}" >> "${MANIFEST}"
        return 0
    fi

    # MODIFY mode (regular file)
    local rel pre_sha
    rel="$(next_backup_rel "${target}")"
    cp -aL "${target}" "${UNMOD_DIR}/${rel}"
    # If upgrading from a pre-backup install where AFC Touch already edited this file,
    # strip AFC Touch's lines from the saved baseline so uninstall restores cleanly.
    if [[ "${target}" == "${KS_CONF}" ]] && grep -Fq "${INCLUDE_LINE}" "${UNMOD_DIR}/${rel}"; then
        awk -v line="${INCLUDE_LINE}" '
            $0 == line { skip_blank = 1; next }
            skip_blank && $0 == "" { skip_blank = 0; next }
            { skip_blank = 0; print }
        ' "${UNMOD_DIR}/${rel}" > "${UNMOD_DIR}/${rel}.clean" && mv "${UNMOD_DIR}/${rel}.clean" "${UNMOD_DIR}/${rel}"
    elif [[ "${target}" == "${MOONRAKER_CONF}" ]] && grep -Fq "${MOONRAKER_INC_LINE}" "${UNMOD_DIR}/${rel}"; then
        awk -v line="${MOONRAKER_INC_LINE}" '
            { lines[NR] = $0 }
            END {
                for (i = 1; i <= NR; i++) {
                    if (lines[i] == "" && i < NR && lines[i + 1] == line) continue;
                    if (lines[i] == line) continue;
                    print lines[i];
                }
            }
        ' "${UNMOD_DIR}/${rel}" > "${UNMOD_DIR}/${rel}.clean" && mv "${UNMOD_DIR}/${rel}.clean" "${UNMOD_DIR}/${rel}"
    elif [[ "${target}" == */".git/info/exclude" ]] && grep -Fqx "panels/afc_lite.py" "${UNMOD_DIR}/${rel}"; then
        grep -Fxv \
            -e "panels/afc_lite.py" \
            -e "ks_includes/afc_lite" \
            -e "ks_includes/.afc-touch-config" \
            -e "styles/*/images/afc-lite.svg" \
            "${UNMOD_DIR}/${rel}" > "${UNMOD_DIR}/${rel}.clean" || true
        mv "${UNMOD_DIR}/${rel}.clean" "${UNMOD_DIR}/${rel}"
    fi
    chmod --reference="$target" "${UNMOD_DIR}/${rel}"
    pre_sha="$(sha256_file "${UNMOD_DIR}/${rel}")"
    printf "MODIFIED\t%s\t%s\t%s\t-\n" "${target}" "${rel}" "${pre_sha}" >> "${MANIFEST}"
}

update_manifest_post_sha() {
    local target="$1" previous="${2:-}"
    # An upgrade can extend our own unchanged exclude rules. Never adopt a
    # user's changes or assume an old entry with no digest is unchanged.
    local post_sha
    post_sha="$(sha256_file "${target}")"
    local tmp
    tmp="$(mktemp)"
    awk -F'\t' -v OFS='\t' -v t="${target}" -v s="${post_sha}" -v prior="$prior_manifest_lines" -v prev="$previous" '{
        fresh = NR > prior && $5 == "-"
        unchanged = prev != "" && prev != "-" && $5 == prev
        if ((fresh || unchanged) && $2 == t && ($1 == "MODIFIED" || $1 == "CREATED")) $5 = s
        print;
    }' "${MANIFEST}" > "${tmp}"
    mv "${tmp}" "${MANIFEST}"
}

# 1. Symlink Python panel and helper package
echo "[1/6] Backing up & linking panel and helper modules into KlipperScreen..."
backup_unmodified_target "${KS_DIR}/panels/afc_lite.py" "SYMLINK"
ln -sfn "${REPO_DIR}/panels/afc_lite.py" "${KS_DIR}/panels/afc_lite.py"

backup_unmodified_target "${KS_DIR}/ks_includes/afc_lite" "SYMLINK"
ln -sfn "${REPO_DIR}/ks_includes/afc_lite" "${KS_DIR}/ks_includes/afc_lite"

patterns=("panels/afc_lite.py" "ks_includes/afc_lite" "styles/*/images/afc-lite.svg")
if [[ "$PRESET_PATH" != "$HOME/printer_data/config/AFC_Touch" ]]; then
    if [[ ! -e "$CONFIG_POINTER" ]]; then
        backup_unmodified_target "$CONFIG_POINTER" "MODIFY"
        (umask 077; printf '%s\n' "$PRESET_PATH" > "$CONFIG_POINTER")
        update_manifest_post_sha "$CONFIG_POINTER"
    fi
    patterns+=("ks_includes/.afc-touch-config")
fi

# Exclude our symlinks from KlipperScreen's local git status so Moonraker
# update_manager does not report untracked source files.
KS_EXCLUDE="${KS_DIR}/.git/info/exclude"
if [[ -d "${KS_DIR}/.git/info" ]]; then
    backup_unmodified_target "${KS_EXCLUDE}" "MODIFY"
    touch "${KS_EXCLUDE}"
    previous_exclude="$(sha256_file "$KS_EXCLUDE")"
    for pattern in "${patterns[@]}"; do
        if ! grep -Fqx "${pattern}" "${KS_EXCLUDE}"; then
            printf "%s\n" "${pattern}" >> "${KS_EXCLUDE}"
        fi
    done
    update_manifest_post_sha "${KS_EXCLUDE}" "$previous_exclude"
fi

# 2. Link menu icon into available KlipperScreen theme icon folders
echo "[2/6] Installing AFC Touch icon into KlipperScreen themes..."
ICON_SRC="${REPO_DIR}/assets/icons/afc-lite.svg"
if [[ -d "${KS_DIR}/styles" ]]; then
    for img_dir in "${KS_DIR}"/styles/*/images; do
        if [[ -d "${img_dir}" ]]; then
            backup_unmodified_target "${img_dir}/afc-lite.svg" "SYMLINK"
            ln -sfn "${ICON_SRC}" "${img_dir}/afc-lite.svg"
        fi
    done
fi

# 3. Install menu config and add include to KlipperScreen.conf
echo "[3/6] Configuring KlipperScreen menu..."
backup_unmodified_target "${CONFIG_DIR}/${MENU_CONF_NAME}" "SYMLINK"
ln -sfn "${REPO_DIR}/config/${MENU_CONF_NAME}" "${CONFIG_DIR}/${MENU_CONF_NAME}"

backup_unmodified_target "${KS_CONF}" "MODIFY"
if [[ ! -f "${KS_CONF}" ]]; then
    printf "%s\n" "${INCLUDE_LINE}" > "${KS_CONF}"
    echo "Created ${KS_CONF} with AFC Touch include."
elif ! grep -Fq "${INCLUDE_LINE}" "${KS_CONF}"; then
    TMP_FILE="$(mktemp "${KS_CONF}.XXXXXX")"
    printf "%s\n\n" "${INCLUDE_LINE}" > "${TMP_FILE}"
    cat "${KS_CONF}" >> "${TMP_FILE}"
    chmod --reference="$KS_CONF" "$TMP_FILE"
    mv "${TMP_FILE}" "$(readlink -f "${KS_CONF}")"
    echo "Added '${INCLUDE_LINE}' to ${KS_CONF}."
else
    echo "KlipperScreen.conf already includes ${MENU_CONF_NAME}."
fi
update_manifest_post_sha "${KS_CONF}"

# 4. Install Moonraker update_manager config if moonraker.conf exists
echo "[4/6] Configuring Moonraker update_manager..."
backup_unmodified_target "${CONFIG_DIR}/${MOONRAKER_INC_NAME}" "SYMLINK"
ln -sfn "${REPO_DIR}/config/${MOONRAKER_INC_NAME}" "${CONFIG_DIR}/${MOONRAKER_INC_NAME}"

if [[ -f "${MOONRAKER_CONF}" ]]; then
    backup_unmodified_target "${MOONRAKER_CONF}" "MODIFY"
    added_include=false
    if ! grep -Fq "${MOONRAKER_INC_LINE}" "${MOONRAKER_CONF}" && ! grep -Fq "[update_manager afc_touch]" "${MOONRAKER_CONF}"; then
        printf "\n%s\n" "${MOONRAKER_INC_LINE}" >> "${MOONRAKER_CONF}"
        echo "Added '${MOONRAKER_INC_LINE}' to ${MOONRAKER_CONF}."
        added_include=true
    else
        echo "Moonraker update_manager already configured."
    fi
    update_manifest_post_sha "${MOONRAKER_CONF}"
    if [[ "$added_include" == true ]] && service_installed moonraker.service; then
        restart_service moonraker.service
    fi
else
    echo "Note: ${MOONRAKER_CONF} not found; skipping Moonraker update_manager setup."
fi

# 5. Seed editable AFC_Touch config folder (brands.csv, materials.csv, colors.csv, settings.cfg)
echo "[5/6] Initializing ${AFC_TOUCH_DIR} presets and settings..."
if command -v python3 >/dev/null 2>&1; then
    AFC_TOUCH_CONFIG_DIR="${AFC_TOUCH_DIR}" PYTHONPATH="${REPO_DIR}" python3 -c \
        "from ks_includes.afc_lite.config_csv import ensure_config_csvs; from ks_includes.afc_lite.settings import ensure_settings_file; ensure_config_csvs(); ensure_settings_file()" \
        || echo "Note: Could not pre-seed ${AFC_TOUCH_DIR}; it will be created on first open."
fi

# 6. Restart KlipperScreen after the configuration and backups are complete.
echo "[6/6] Restarting KlipperScreen..."
restart_klipperscreen

echo ""
echo "Done! Unmodified file backups stored in ${UNMOD_DIR}."
echo "Tap 'AFC' on your KlipperScreen main menu to open AFC Touch."
