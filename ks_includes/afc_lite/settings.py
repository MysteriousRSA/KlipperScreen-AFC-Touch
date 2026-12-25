"""Persistent UI settings (font size in pt, contrast, remembered view state).

Stored by default in `<klipper_config>/AFC_Touch/settings.cfg` so users can
back up and edit their settings alongside `brands.csv` and `materials.csv` in
Fluidd or Mainsail. Also supports `.json` files for legacy migration and tests.

Never raises: a missing or corrupt file simply yields defaults.
"""

from __future__ import annotations

import configparser
import json
import logging
import os
import tempfile
from dataclasses import dataclass, replace
from typing import Any, Dict, Optional, Tuple

from ks_includes.afc_lite.config_csv import default_afc_touch_config_dir

VALID_FONT_PTS = (12, 14, 16, 18)
DEFAULT_FONT_PT = 12
_LEGACY_SCALE_TO_PT = {100: 12, 125: 14, 150: 18}

VALID_ANIMATIONS = ("off", "auto", "on")
VALID_LAYOUTS = ("auto", "vertical", "grid")
VALID_ICON_STYLES = ("auto", "spool", "toolhead")
DEFAULT_ICON_STYLE = "spool"
VALID_SPOOL_SORTS = ("id", "weight", "name")
DEFAULT_SPOOL_SORT = "id"
UNLOAD_MODES = ("keep", "last", "standby", "off")
STANDBY_MIN, STANDBY_MAX, DEFAULT_STANDBY = 50, 200, 150
DEFAULT_LAYOUT = "auto"
MACRO_SHORTCUTS = {"cut": "AFC_CUT", "brush": "AFC_BRUSH", "kick": "AFC_KICK",
                   "purge": "AFC_POOP", "park": "AFC_PARK"}
MAX_RECENT_SPOOLS = 6
MAX_RECENT_BRANDS = 12
MAX_CUSTOM_BRANDS = 32
MAX_RECENT_MATERIALS = 12

CFG_SECTION = "afc_touch"


def normalize_font_pt(raw: Any) -> int:
    """Coerce a `font_size` (pt) or legacy `text_scale` (%) into `VALID_FONT_PTS`."""
    if isinstance(raw, bool) or raw is None:
        return DEFAULT_FONT_PT
    if isinstance(raw, str):
        cleaned = raw.strip().lower().rstrip("pt").strip()
        try:
            val = int(round(float(cleaned)))
        except ValueError:
            return DEFAULT_FONT_PT
    elif isinstance(raw, (int, float)):
        val = int(round(raw))
    else:
        return DEFAULT_FONT_PT

    if val in _LEGACY_SCALE_TO_PT:
        return _LEGACY_SCALE_TO_PT[val]
    if val in VALID_FONT_PTS:
        return val
    # Snap legacy arbitrary percentages (>= 80) proportionally, or nearest pt.
    if val >= 80:
        approx_pt = round(DEFAULT_FONT_PT * (val / 100.0))
        return min(VALID_FONT_PTS, key=lambda p: abs(p - approx_pt))
    return min(VALID_FONT_PTS, key=lambda p: abs(p - val))


@dataclass(frozen=True)
class UiSettings:
    font_size: int = DEFAULT_FONT_PT
    high_contrast: bool = False
    animations: str = "off"
    layout_mode: str = DEFAULT_LAYOUT
    icon_style: str = DEFAULT_ICON_STYLE
    auto_prompt_insert: bool = True
    last_page: int = 0
    spool_filter: str = "ALL"
    spool_sort: str = DEFAULT_SPOOL_SORT
    recent_spools: Tuple[int, ...] = ()
    recent_brands: Tuple[str, ...] = ()
    custom_brands: Tuple[str, ...] = ()
    recent_materials: Tuple[str, ...] = ()
    after_unload: str = "keep"
    standby_temp: int = DEFAULT_STANDBY
    macro_shortcuts: Tuple[str, ...] = tuple(MACRO_SHORTCUTS)


def legacy_settings_path() -> str:
    return os.path.join(os.path.expanduser("~"), ".config", "afc-lite", "settings.json")


def default_settings_path() -> str:
    override = os.environ.get("AFC_LITE_SETTINGS")
    if override:
        return override
    return os.path.join(default_afc_touch_config_dir(), "settings.cfg")


def sanitize_settings(raw: Any) -> UiSettings:
    """Coerce arbitrary decoded dict into a valid UiSettings."""
    if not isinstance(raw, dict):
        return UiSettings()

    raw_size = raw.get("font_size")
    if raw_size is None:
        raw_size = raw.get("text_scale")
    font_size = normalize_font_pt(raw_size)

    page = raw.get("last_page")
    page = page if isinstance(page, int) and not isinstance(page, bool) and page >= 0 else 0

    flt = raw.get("spool_filter")
    flt = flt.strip().upper()[:16] if isinstance(flt, str) and flt.strip() else "ALL"

    spool_sort = raw.get("spool_sort")
    if isinstance(spool_sort, str):
        spool_sort = spool_sort.strip().lower()
    if spool_sort not in VALID_SPOOL_SORTS:
        spool_sort = DEFAULT_SPOOL_SORT

    anim = raw.get("animations")
    if anim not in VALID_ANIMATIONS:
        anim = "off"

    layout_mode = raw.get("layout_mode")
    if isinstance(layout_mode, str):
        layout_mode = layout_mode.strip().lower()
        if layout_mode == "lanes":
            layout_mode = "vertical"
    if layout_mode not in VALID_LAYOUTS:
        layout_mode = DEFAULT_LAYOUT

    icon_style = raw.get("icon_style")
    if isinstance(icon_style, str):
        icon_style = icon_style.strip().lower()
    if icon_style not in VALID_ICON_STYLES:
        icon_style = DEFAULT_ICON_STYLE

    after_unload = raw.get("after_unload")
    if after_unload not in UNLOAD_MODES:
        after_unload = "keep"
    standby = raw.get("standby_temp", DEFAULT_STANDBY)
    if type(standby) is not int or not STANDBY_MIN <= standby <= STANDBY_MAX:
        standby = DEFAULT_STANDBY
        if after_unload == "standby":
            after_unload = "keep"

    recent_raw = raw.get("recent_spools")
    recent = []
    if isinstance(recent_raw, list):
        for item in recent_raw:
            if isinstance(item, int) and not isinstance(item, bool) and item > 0 and item not in recent:
                recent.append(item)
    recent_brands = _sanitize_brand_list(raw.get("recent_brands"), MAX_RECENT_BRANDS)
    custom_brands = _sanitize_brand_list(raw.get("custom_brands"), MAX_CUSTOM_BRANDS)
    recent_materials = tuple(
        m.upper() for m in _sanitize_brand_list(raw.get("recent_materials"), MAX_RECENT_MATERIALS)
    )

    shortcuts = raw.get("macro_shortcuts", list(MACRO_SHORTCUTS))
    if not isinstance(shortcuts, list):
        shortcuts = []
    return UiSettings(
        font_size=font_size,
        high_contrast=raw.get("high_contrast") is True,
        animations=anim,
        layout_mode=layout_mode,
        icon_style=icon_style,
        auto_prompt_insert=raw.get("auto_prompt_insert") is not False,
        after_unload=after_unload,
        standby_temp=standby,
        macro_shortcuts=tuple(dict.fromkeys(s for s in shortcuts if isinstance(s, str) and s in MACRO_SHORTCUTS)),
        last_page=page,
        spool_filter=flt,
        spool_sort=spool_sort,
        recent_spools=tuple(recent[:MAX_RECENT_SPOOLS]),
        recent_brands=recent_brands,
        custom_brands=custom_brands,
        recent_materials=recent_materials,
    )


def _sanitize_brand_list(raw_list: Any, cap: int) -> Tuple[str, ...]:
    if not isinstance(raw_list, list):
        return ()
    out = []
    seen = set()
    for item in raw_list:
        if isinstance(item, str):
            name = item.strip()[:32]
            if name and name.lower() not in seen:
                seen.add(name.lower())
                out.append(name)
                if len(out) >= cap:
                    break
    return tuple(out)


def _parse_bool(raw: Optional[str], default: bool) -> bool:
    if raw is None:
        return default
    val = raw.strip().lower()
    if val in ("true", "1", "yes", "on"):
        return True
    if val in ("false", "0", "no", "off"):
        return False
    return default


def _parse_int(raw: Optional[str], default: int) -> int:
    if raw is None:
        return default
    try:
        return int(raw.strip())
    except ValueError:
        return default


def _parse_csv_list(raw: Optional[str]) -> list:
    if not raw:
        return []
    return [part.strip() for part in raw.split(",") if part.strip()]


def _parse_cfg_text(text: str) -> Dict[str, Any]:
    parser = configparser.ConfigParser(interpolation=None)
    parser.read_string(text)
    if CFG_SECTION not in parser:
        raise ValueError(f"Missing [{CFG_SECTION}] section")
    sec = parser[CFG_SECTION]
    recent_spools = []
    for item in _parse_csv_list(sec.get("recent_spools", "")):
        try:
            recent_spools.append(int(item))
        except ValueError:
            continue
    raw_font = sec.get("font_size")
    if raw_font is None:
        raw_font = sec.get("text_scale", str(DEFAULT_FONT_PT))
    return {
        "font_size": raw_font,
        "high_contrast": _parse_bool(sec.get("high_contrast"), False),
        "animations": sec.get("animations", "off").strip().lower(),
        "layout_mode": sec.get("layout_mode", DEFAULT_LAYOUT).strip().lower(),
        "icon_style": sec.get("icon_style", DEFAULT_ICON_STYLE).strip().lower(),
        "auto_prompt_insert": _parse_bool(sec.get("auto_prompt_insert"), True),
        "after_unload": sec.get("after_unload", "keep").strip().lower(),
        "macro_shortcuts": _parse_csv_list(sec.get("macro_shortcuts", ",".join(MACRO_SHORTCUTS)).lower()),
        "standby_temp": _parse_int(sec.get("standby_temp", str(DEFAULT_STANDBY)), -1),
        "last_page": _parse_int(sec.get("last_page"), 0),
        "spool_filter": sec.get("spool_filter", "ALL").strip(),
        "spool_sort": sec.get("spool_sort", DEFAULT_SPOOL_SORT).strip().lower(),
        "recent_spools": recent_spools,
        "recent_brands": _parse_csv_list(sec.get("recent_brands", "")),
        "custom_brands": _parse_csv_list(sec.get("custom_brands", "")),
        "recent_materials": _parse_csv_list(sec.get("recent_materials", "")),
    }


def _format_cfg_text(settings: UiSettings) -> str:
    def _join(items: Tuple[Any, ...]) -> str:
        return ", ".join(str(x).replace(",", " ").strip() for x in items if str(x).strip())

    lines = [
        "# KlipperScreen AFC Touch settings",
        "# Stored in /config/AFC_Touch so it is included in Klipper config backups.",
        "# Tip: Delete this file (or any CSV in AFC_Touch) and reopen AFC Touch to restore defaults.",
        "# Options:",
        "#   font_size = 12 | 14 | 16 | 18  (pt)",
        "#   high_contrast = true | false",
        "#   animations = off | auto | on",
        "#   layout_mode = auto | vertical | grid",
        "#   icon_style = auto | spool | toolhead",
        "#   spool_sort = id | weight | name",
        "#   auto_prompt_insert = true | false",
        "#   after_unload = keep | last | standby | off",
        f"#   standby_temp = {STANDBY_MIN}..{STANDBY_MAX} (C)",
        f"[{CFG_SECTION}]",
        f"font_size = {settings.font_size}",
        f"high_contrast = {'true' if settings.high_contrast else 'false'}",
        f"animations = {settings.animations}",
        f"layout_mode = {settings.layout_mode}",
        f"icon_style = {settings.icon_style}",
        f"auto_prompt_insert = {'true' if settings.auto_prompt_insert else 'false'}",
        f"after_unload = {settings.after_unload}",
        "# Utilities shortcuts in display order. Omit unwanted names.",
        f"macro_shortcuts = {_join(settings.macro_shortcuts)}",
        f"standby_temp = {settings.standby_temp}",
        f"last_page = {settings.last_page}",
        f"spool_filter = {settings.spool_filter}",
        f"spool_sort = {settings.spool_sort}",
        f"recent_spools = {_join(settings.recent_spools)}",
        f"recent_brands = {_join(settings.recent_brands)}",
        f"custom_brands = {_join(settings.custom_brands)}",
        f"recent_materials = {_join(settings.recent_materials)}",
        "",
    ]
    return "\n".join(lines)


def _is_json_path(path: str) -> bool:
    return path.lower().endswith(".json")


def load_settings(path: Optional[str] = None) -> UiSettings:
    target = path or default_settings_path()
    try:
        with open(target, "r", encoding="utf-8") as handle:
            content = handle.read()
        if _is_json_path(target):
            return sanitize_settings(json.loads(content))
        return sanitize_settings(_parse_cfg_text(content))
    except FileNotFoundError:
        return UiSettings()
    except (OSError, ValueError, configparser.Error) as exc:
        logging.warning("AFC Lite: could not read settings (%s): %s", target, exc)
        return UiSettings()


def ensure_settings_file(path: Optional[str] = None) -> UiSettings:
    """Ensure `settings.cfg` exists (migrating legacy JSON if present)."""
    target = path or default_settings_path()
    if os.path.exists(target):
        return load_settings(target)

    migrated = UiSettings()
    if (
        path is None
        and not os.environ.get("AFC_LITE_SETTINGS")
        and not os.environ.get("AFC_TOUCH_CONFIG_DIR")
    ):
        legacy = legacy_settings_path()
        if os.path.exists(legacy):
            migrated = load_settings(legacy)

    save_settings(migrated, target)
    return migrated


def save_settings(settings: UiSettings, path: Optional[str] = None) -> bool:
    """Atomically write settings. Returns False (never raises) on failure."""
    target = path or default_settings_path()
    tmp_path = None
    try:
        directory = os.path.dirname(target) or "."
        os.makedirs(directory, exist_ok=True)
        fd, tmp_path = tempfile.mkstemp(prefix=".afc-lite-", suffix=".tmp", dir=directory)
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            if _is_json_path(target):
                payload = {
                    "font_size": settings.font_size,
                    "high_contrast": settings.high_contrast,
                    "animations": settings.animations,
                    "layout_mode": settings.layout_mode,
                    "icon_style": settings.icon_style,
                    "auto_prompt_insert": settings.auto_prompt_insert,
                    "after_unload": settings.after_unload,
                    "macro_shortcuts": list(settings.macro_shortcuts),
                    "standby_temp": settings.standby_temp,
                    "last_page": settings.last_page,
                    "spool_filter": settings.spool_filter,
                    "spool_sort": settings.spool_sort,
                    "recent_spools": list(settings.recent_spools),
                    "recent_brands": list(settings.recent_brands),
                    "custom_brands": list(settings.custom_brands),
                    "recent_materials": list(settings.recent_materials),
                }
                json.dump(payload, handle)
            else:
                handle.write(_format_cfg_text(settings))
        try:
            os.chmod(tmp_path, 0o644)
        except OSError:
            pass
        os.replace(tmp_path, target)
        return True
    except OSError as exc:
        logging.warning("AFC Lite: could not save settings (%s): %s", target, exc)
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        return False


def push_recent_spool(settings: UiSettings, spool_id: int) -> UiSettings:
    """Move spool_id to the front of the recently-used list."""
    recent = [spool_id] + [s for s in settings.recent_spools if s != spool_id]
    return replace(settings, recent_spools=tuple(recent[:MAX_RECENT_SPOOLS]))


def push_recent_brand(settings: UiSettings, brand_name: str) -> UiSettings:
    """Move brand_name to the front of the recently-used brands list."""
    cleaned = brand_name.strip()[:32]
    if not cleaned:
        return settings
    recent = [cleaned] + [b for b in settings.recent_brands if b.lower() != cleaned.lower()]
    return replace(settings, recent_brands=tuple(recent[:MAX_RECENT_BRANDS]))


def add_custom_brand(settings: UiSettings, brand_name: str) -> UiSettings:
    """Persist a user-entered brand name and mark it most recently used."""
    cleaned = brand_name.strip()[:32]
    if not cleaned:
        return settings
    custom = list(settings.custom_brands)
    if cleaned.lower() not in {b.lower() for b in custom}:
        custom.append(cleaned)
    updated = replace(settings, custom_brands=tuple(custom[:MAX_CUSTOM_BRANDS]))
    return push_recent_brand(updated, cleaned)


def push_recent_material(settings: UiSettings, material: str) -> UiSettings:
    """Move material to the front of the recently-used materials list."""
    cleaned = material.strip().upper()[:16]
    if not cleaned:
        return settings
    recent = [cleaned] + [m for m in settings.recent_materials if m.upper() != cleaned]
    return replace(settings, recent_materials=tuple(recent[:MAX_RECENT_MATERIALS]))
