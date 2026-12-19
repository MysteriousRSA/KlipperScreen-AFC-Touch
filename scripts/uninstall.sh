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
    [[ -f "$target" ]] || return 0
    local tmp
    target="$(readlink -f "$target")"
    tmp="$(mktemp "${target}.XXXXXX")"
    if [[ "$1" == "$KS_CONF" ]]; then
        awk -v line="$INCLUDE_LINE" '$0 != line' "$target" > "$tmp"
    elif [[ "$1" == "$MOONRAKER_CONF" ]]; then
        awk -v line="$MOONRAKER_INC_LINE" '$0 != line' "$target" > "$tmp"
    else
        awk '$0 != "panels/afc_lite.py" && $0 != "ks_includes/afc_lite" &&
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
                    cp -a "$UNMOD_DIR/$rel" "$(readlink -f "$target")"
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
