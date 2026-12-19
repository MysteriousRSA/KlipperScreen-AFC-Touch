"""User-editable CSV preset files under `<klipper_config>/AFC_Touch/`.

Creates and reads:
- `brands.csv`    (`brand`)
- `materials.csv` (`material,extruder_temp,bed_temp`)
- `colors.csv`    (`name,hex`)

Users can edit these files directly from Mainsail/Fluidd's `/config/AFC_Touch`
folder, and `+ Add Brand` on the touchscreen appends to `brands.csv`.
"""

from __future__ import annotations

import csv
import logging
import os
import re
import tempfile
from typing import Dict, Iterable, Optional, Tuple

from ks_includes.afc_lite.afc_data import valid_material
from ks_includes.afc_lite.presets import (
    BRAND_PRESETS,
    COLOR_PRESETS,
    MATERIAL_DEFAULT_TEMPS,
    MATERIAL_PRESETS,
    MORE_BRAND_PRESETS,
    MORE_MATERIAL_PRESETS,
    default_temps_for_material,
)

_HEX6_RE = re.compile(r"^#?([0-9A-Fa-f]{6})$")
_CSV_CACHE: Dict[Tuple[str, str], Tuple[Tuple[int, int, int], object]] = {}


def _file_sig(path: str) -> Optional[Tuple[int, int, int]]:
    try:
        st = os.stat(path)
        return (int(st.st_mtime_ns), int(st.st_size), int(st.st_ino))
    except OSError:
        return None


def default_afc_touch_config_dir() -> str:
    """Return `<klipper_config>/AFC_Touch` (or `AFC_TOUCH_CONFIG_DIR` override)."""
    override = os.environ.get("AFC_TOUCH_CONFIG_DIR")
    if override:
        return override
    config = os.environ.get("PRINTER_CONFIG_DIR")
    if config:
        return os.path.join(config, "AFC_Touch")

    # Keep the KlipperScreen package's symlink path so each installation can
    # select its own presets even when several screens share one checkout.
    includes = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    try:
        with open(os.path.join(includes, ".afc-touch-config"), encoding="utf-8") as stream:
            installed = stream.read().rstrip("\n")
        if os.path.isabs(installed):
            return installed
    except FileNotFoundError:
        pass
    except (OSError, UnicodeError) as exc:
        logging.warning("AFC Touch could not read the installed config path: %s", exc)

    home = os.path.expanduser("~")
    for candidate in (
        os.path.join(home, "printer_data", "config"),
        os.path.join(home, "klipper_config"),
    ):
        if os.path.isdir(candidate):
            return os.path.join(candidate, "AFC_Touch")

    return os.path.join(home, ".config", "afc-lite", "AFC_Touch")


def brands_csv_path(config_dir: Optional[str] = None) -> str:
    return os.path.join(config_dir or default_afc_touch_config_dir(), "brands.csv")


def materials_csv_path(config_dir: Optional[str] = None) -> str:
    return os.path.join(config_dir or default_afc_touch_config_dir(), "materials.csv")


def colors_csv_path(config_dir: Optional[str] = None) -> str:
    return os.path.join(config_dir or default_afc_touch_config_dir(), "colors.csv")


def _atomic_write_text(target: str, text: str) -> bool:
    tmp_path = None
    try:
        directory = os.path.dirname(target) or "."
        os.makedirs(directory, exist_ok=True)
        fd, tmp_path = tempfile.mkstemp(prefix=".afc-touch-", suffix=".tmp", dir=directory)
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            handle.write(text)
        try:
            os.chmod(tmp_path, 0o644)
        except OSError:
            pass
        os.replace(tmp_path, target)
        return True
    except OSError as exc:
        logging.warning("AFC Touch: could not write %s: %s", target, exc)
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        return False


def _format_brands_csv(brands: Iterable[str]) -> str:
    lines = ["brand"]
    seen = set()
    for raw in brands:
        name = str(raw).strip()[:32]
        if not name or name.lower() in seen:
            continue
        seen.add(name.lower())
        if "," in name or '"' in name:
            escaped = name.replace('"', '""')
            lines.append(f'"{escaped}"')
        else:
            lines.append(name)
    return "\n".join(lines) + "\n"


def _format_materials_csv(
    materials: Iterable[str],
    temps: Optional[Dict[str, Tuple[int, int]]] = None,
) -> str:
    lines = ["material,extruder_temp,bed_temp"]
    seen = set()
    for raw in materials:
        mat = str(raw).strip().upper()[:16]
        if not mat or mat in seen:
            continue
        seen.add(mat)
        ext_t, bed_t = (
            temps[mat]
            if temps and mat in temps
            else default_temps_for_material(mat)
        )
        lines.append(f"{mat},{int(ext_t)},{int(bed_t)}")
    return "\n".join(lines) + "\n"


def _format_colors_csv(colors: Iterable[Tuple[str, str]]) -> str:
    lines = ["name,hex"]
    seen = set()
    for raw_name, raw_hex in colors:
        name = str(raw_name).strip()[:24]
        norm_hex = _normalize_hex(raw_hex)
        if not name or not norm_hex or name.lower() in seen:
            continue
        seen.add(name.lower())
        if "," in name or '"' in name:
            escaped = name.replace('"', '""')
            lines.append(f'"{escaped}",{norm_hex}')
        else:
            lines.append(f"{name},{norm_hex}")
    return "\n".join(lines) + "\n"


def _normalize_hex(raw: str) -> Optional[str]:
    match = _HEX6_RE.match(str(raw).strip())
    if not match:
        return None
    return f"#{match.group(1).upper()}"


def ensure_config_csvs(
    extra_brands: Tuple[str, ...] = (),
    config_dir: Optional[str] = None,
) -> Tuple[str, str, str]:
    """Create `brands.csv`, `materials.csv`, and `colors.csv` if missing."""
    b_path = brands_csv_path(config_dir)
    m_path = materials_csv_path(config_dir)
    c_path = colors_csv_path(config_dir)

    if not os.path.exists(b_path):
        seed_brands = BRAND_PRESETS + extra_brands + MORE_BRAND_PRESETS
        _atomic_write_text(b_path, _format_brands_csv(seed_brands))

    if not os.path.exists(m_path):
        seed_materials = MATERIAL_PRESETS + MORE_MATERIAL_PRESETS
        _atomic_write_text(m_path, _format_materials_csv(seed_materials, MATERIAL_DEFAULT_TEMPS))

    if not os.path.exists(c_path):
        _atomic_write_text(c_path, _format_colors_csv(COLOR_PRESETS))

    return b_path, m_path, c_path


def load_brands_csv(config_dir: Optional[str] = None) -> Tuple[str, ...]:
    """Read brands from `brands.csv`. Returns empty tuple if missing/empty."""
    path = brands_csv_path(config_dir)
    sig = _file_sig(path)
    if sig is None:
        return ()
    cached = _CSV_CACHE.get(("brands", path))
    if cached is not None and cached[0] == sig:
        return cached[1]  # type: ignore[return-value]

    out = []
    seen = set()
    try:
        with open(path, "r", encoding="utf-8-sig", errors="replace", newline="") as handle:
            reader = csv.reader(handle)
            for idx, row in enumerate(reader):
                if not row:
                    continue
                first = row[0].strip()
                if not first or first.startswith("#"):
                    continue
                if idx == 0 and first.lower() in ("brand", "brands", "name"):
                    continue
                cleaned = first[:32]
                if cleaned.lower() not in seen:
                    seen.add(cleaned.lower())
                    out.append(cleaned)
    except OSError as exc:
        logging.warning("AFC Touch: could not read %s: %s", path, exc)
        return ()
    result = tuple(out)
    _CSV_CACHE[("brands", path)] = (sig, result)
    return result


def append_brand_csv(brand_name: str, config_dir: Optional[str] = None) -> bool:
    """Append a brand to `brands.csv` if not already present."""
    cleaned = str(brand_name).strip()[:32]
    if not cleaned:
        return False

    ensure_config_csvs(config_dir=config_dir)
    existing = list(load_brands_csv(config_dir))
    if cleaned.lower() in {b.lower() for b in existing}:
        return True
    existing.append(cleaned)
    return _atomic_write_text(brands_csv_path(config_dir), _format_brands_csv(existing))


def load_materials_csv(
    config_dir: Optional[str] = None,
) -> Tuple[Tuple[str, ...], Dict[str, Tuple[int, int]]]:
    """Read `(materials, temp_map)` from `materials.csv`.

    Returns `((), {})` if the file is missing or has no valid rows.
    """
    path = materials_csv_path(config_dir)
    sig = _file_sig(path)
    if sig is None:
        return (), {}
    cached = _CSV_CACHE.get(("materials", path))
    if cached is not None and cached[0] == sig:
        mats, temps_tuple = cached[1]  # type: ignore[misc]
        return mats, dict(temps_tuple)

    materials = []
    temps: Dict[str, Tuple[int, int]] = {}
    seen = set()
    try:
        with open(path, "r", encoding="utf-8-sig", errors="replace", newline="") as handle:
            reader = csv.reader(handle)
            for idx, row in enumerate(reader):
                if not row:
                    continue
                first = row[0].strip()
                if not first or first.startswith("#"):
                    continue
                if idx == 0 and first.lower() in ("material", "materials", "name"):
                    continue
                if not valid_material(first):
                    logging.warning("AFC Touch: skipped unsupported material %r in %s line %d", first, path, idx + 1)
                    continue
                mat = first.upper()
                if not mat or mat in seen:
                    continue
                seen.add(mat)
                materials.append(mat)

                d_ext, d_bed = default_temps_for_material(mat)
                ext_val = _parse_temp_cell(row[1] if len(row) > 1 else "", d_ext, 150, 450)
                bed_val = _parse_temp_cell(row[2] if len(row) > 2 else "", d_bed, 0, 160)
                temps[mat] = (ext_val, bed_val)
    except OSError as exc:
        logging.warning("AFC Touch: could not read %s: %s", path, exc)
        return (), {}
    result_mats = tuple(materials)
    _CSV_CACHE[("materials", path)] = (sig, (result_mats, tuple(temps.items())))
    return result_mats, temps


def _parse_temp_cell(raw: str, fallback: int, lo: int, hi: int) -> int:
    text = str(raw).strip()
    if not text:
        return fallback
    try:
        val = int(round(float(text)))
    except ValueError:
        return fallback
    return max(lo, min(hi, val))


def load_colors_csv(config_dir: Optional[str] = None) -> Tuple[Tuple[str, str], ...]:
    """Read `(name, #RRGGBB)` pairs from `colors.csv`. Returns `()` if missing/empty."""
    path = colors_csv_path(config_dir)
    sig = _file_sig(path)
    if sig is None:
        return ()
    cached = _CSV_CACHE.get(("colors", path))
    if cached is not None and cached[0] == sig:
        return cached[1]  # type: ignore[return-value]

    out = []
    seen = set()
    try:
        with open(path, "r", encoding="utf-8-sig", errors="replace", newline="") as handle:
            reader = csv.reader(handle)
            for idx, row in enumerate(reader):
                if len(row) < 2:
                    continue
                first = row[0].strip()
                if not first or first.startswith("#"):
                    continue
                if idx == 0 and first.lower() in ("name", "color", "colour", "label"):
                    continue
                norm_hex = _normalize_hex(row[1])
                if not norm_hex:
                    continue
                cleaned = first[:24]
                key = cleaned.lower()
                if key not in seen:
                    seen.add(key)
                    out.append((cleaned, norm_hex))
    except OSError as exc:
        logging.warning("AFC Touch: could not read %s: %s", path, exc)
        return ()
    result = tuple(out)
    _CSV_CACHE[("colors", path)] = (sig, result)
    return result
