"""Persistent UI settings (text size, contrast, remembered view state).

Never raises: a missing or corrupt file simply yields defaults.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
from dataclasses import dataclass, replace
from typing import Any, Optional, Tuple

VALID_TEXT_SCALES = (100, 125, 150)
VALID_ANIMATIONS = ("off", "auto", "on")
MAX_RECENT_SPOOLS = 6
MAX_RECENT_BRANDS = 12
MAX_CUSTOM_BRANDS = 32
MAX_RECENT_MATERIALS = 12


@dataclass(frozen=True)
class UiSettings:
    text_scale: int = 100
    high_contrast: bool = False
    animations: str = "off"
    auto_prompt_insert: bool = True
    last_page: int = 0
    spool_filter: str = "ALL"
    recent_spools: Tuple[int, ...] = ()
    recent_brands: Tuple[str, ...] = ()
    custom_brands: Tuple[str, ...] = ()
    recent_materials: Tuple[str, ...] = ()


def default_settings_path() -> str:
    override = os.environ.get("AFC_LITE_SETTINGS")
    if override:
        return override
    return os.path.join(os.path.expanduser("~"), ".config", "afc-lite", "settings.json")


def sanitize_settings(raw: Any) -> UiSettings:
    """Coerce arbitrary decoded JSON into a valid UiSettings."""
    if not isinstance(raw, dict):
        return UiSettings()

    scale = raw.get("text_scale")
    if scale not in VALID_TEXT_SCALES:
        scale = 100

    page = raw.get("last_page")
    page = page if isinstance(page, int) and not isinstance(page, bool) and page >= 0 else 0

    flt = raw.get("spool_filter")
    flt = flt.strip().upper()[:16] if isinstance(flt, str) and flt.strip() else "ALL"

    anim = raw.get("animations")
    if anim not in VALID_ANIMATIONS:
        anim = "off"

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

    return UiSettings(
        text_scale=scale,
        high_contrast=raw.get("high_contrast") is True,
        animations=anim,
        auto_prompt_insert=raw.get("auto_prompt_insert") is not False,
        last_page=page,
        spool_filter=flt,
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


def load_settings(path: Optional[str] = None) -> UiSettings:
    target = path or default_settings_path()
    try:
        with open(target, "r", encoding="utf-8") as handle:
            return sanitize_settings(json.load(handle))
    except FileNotFoundError:
        return UiSettings()
    except (OSError, ValueError) as exc:
        logging.warning("AFC Lite: could not read settings (%s): %s", target, exc)
        return UiSettings()


def save_settings(settings: UiSettings, path: Optional[str] = None) -> bool:
    """Atomically write settings. Returns False (never raises) on failure."""
    target = path or default_settings_path()
    payload = {
        "text_scale": settings.text_scale,
        "high_contrast": settings.high_contrast,
        "animations": settings.animations,
        "auto_prompt_insert": settings.auto_prompt_insert,
        "last_page": settings.last_page,
        "spool_filter": settings.spool_filter,
        "recent_spools": list(settings.recent_spools),
        "recent_brands": list(settings.recent_brands),
        "custom_brands": list(settings.custom_brands),
        "recent_materials": list(settings.recent_materials),
    }
    tmp_path = None
    try:
        directory = os.path.dirname(target) or "."
        os.makedirs(directory, exist_ok=True)
        fd, tmp_path = tempfile.mkstemp(prefix=".afc-lite-", suffix=".tmp", dir=directory)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle)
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
