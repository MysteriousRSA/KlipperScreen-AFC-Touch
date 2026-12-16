"""Fixed filament presets for keyboard-free editing and Spoolman creation."""

from __future__ import annotations

from typing import Dict, Optional, Tuple

BRAND_PRESETS: Tuple[str, ...] = (
    "Generic",
    "Bambu",
    "Polymaker",
    "Prusament",
    "eSUN",
    "Overture",
    "Sunlu",
    "Creality",
    "Elegoo",
    "Hatchbox",
    "Eryone",
    "3DXTech",
)

MORE_BRAND_PRESETS: Tuple[str, ...] = (
    "Anycubic",
    "ColorFabb",
    "Duramic",
    "Fiberlogy",
    "Fillamentum",
    "Flashforge",
    "FormFutura",
    "Geeetech",
    "Jayo",
    "MatterHackers",
    "Proto-pasta",
    "Qidi",
    "Raise3D",
    "Sainsmart",
    "Siraya Tech",
    "Voxelab",
)


def ordered_brands(
    recent_brands: Tuple[str, ...] = (),
    custom_brands: Tuple[str, ...] = (),
    csv_brands: Tuple[str, ...] = (),
) -> Tuple[str, ...]:
    """Return deduplicated brands with recently used brands first."""
    if csv_brands:
        allowed = {str(b).strip().lower() for b in csv_brands if str(b).strip()}
        recent_filtered = tuple(b for b in recent_brands if str(b).strip().lower() in allowed)
        pools: Tuple[Tuple[str, ...], ...] = (recent_filtered, csv_brands)
    else:
        pools = (recent_brands, BRAND_PRESETS, custom_brands, MORE_BRAND_PRESETS)

    seen = set()
    result = []
    for pool in pools:
        for raw in pool:
            name = str(raw).strip()
            if not name:
                continue
            key = name.lower()
            if key not in seen:
                seen.add(key)
                result.append(name)
    return tuple(result)


def top_brand_choices(
    recent_brands: Tuple[str, ...] = (),
    custom_brands: Tuple[str, ...] = (),
    slots: int = 8,
    csv_brands: Tuple[str, ...] = (),
) -> Tuple[str, ...]:
    """Return brands for the 2-row initial grid, leaving 1 slot for 'More'."""
    keep = max(1, int(slots) - 1)
    return ordered_brands(recent_brands, custom_brands, csv_brands=csv_brands)[:keep]


def ordered_materials(
    recent_materials: Tuple[str, ...] = (),
    csv_materials: Tuple[str, ...] = (),
) -> Tuple[str, ...]:
    """Return deduplicated materials with recently used materials first."""
    if csv_materials:
        allowed = {str(m).strip().upper() for m in csv_materials if str(m).strip()}
        recent_filtered = tuple(m for m in recent_materials if str(m).strip().upper() in allowed)
        pools: Tuple[Tuple[str, ...], ...] = (recent_filtered, csv_materials)
    else:
        pools = (recent_materials, MATERIAL_PRESETS, MORE_MATERIAL_PRESETS)

    seen = set()
    result = []
    for pool in pools:
        for raw in pool:
            name = str(raw).strip().upper()
            if not name or name in seen:
                continue
            seen.add(name)
            result.append(name)
    return tuple(result)


def top_material_choices(
    recent_materials: Tuple[str, ...] = (),
    slots: int = 8,
    csv_materials: Tuple[str, ...] = (),
) -> Tuple[str, ...]:
    """Return materials for the 2-row initial grid, leaving 1 slot for 'More'."""
    keep = max(1, int(slots) - 1)
    return ordered_materials(recent_materials, csv_materials=csv_materials)[:keep]

MATERIAL_PRESETS: Tuple[str, ...] = (
    "PLA", "PLA+", "PETG", "PETG-CF", "ABS", "ASA", "TPU", "PA", "PC", "HIPS", "PVA",
)

MORE_MATERIAL_PRESETS: Tuple[str, ...] = (
    "PLA-CF",
    "PLA-GF",
    "PETG-GF",
    "ABS-CF",
    "ABS-GF",
    "ASA-CF",
    "ASA-GF",
    "PA-CF",
    "PA-GF",
    "PA6-CF",
    "PA12-CF",
    "PAHT-CF",
    "PC-CF",
    "PC-ABS",
    "PET-CF",
    "PP",
    "PPS-CF",
    "PEEK",
    "PEI",
    "PVDF",
)

MATERIAL_DENSITIES: Dict[str, float] = {
    "PLA": 1.24,
    "PLA+": 1.24,
    "PLA-CF": 1.29,
    "PLA-GF": 1.32,
    "PETG": 1.27,
    "PETG-CF": 1.23,
    "PETG-GF": 1.34,
    "ABS": 1.04,
    "ABS-CF": 1.12,
    "ABS-GF": 1.18,
    "ASA": 1.07,
    "ASA-CF": 1.14,
    "ASA-GF": 1.20,
    "TPU": 1.21,
    "PA": 1.14,
    "PA-CF": 1.20,
    "PA-GF": 1.28,
    "PA6-CF": 1.20,
    "PA12-CF": 1.15,
    "PAHT-CF": 1.22,
    "PC": 1.20,
    "PC-CF": 1.25,
    "PC-ABS": 1.15,
    "PET-CF": 1.34,
    "PP": 0.90,
    "PPS-CF": 1.40,
    "PEEK": 1.30,
    "PEI": 1.27,
    "PVDF": 1.78,
    "HIPS": 1.04,
    "PVA": 1.19,
}

# Rough average (extruder_temp_c, bed_temp_c) per material; editable on screen.
MATERIAL_DEFAULT_TEMPS: Dict[str, Tuple[int, int]] = {
    "PLA": (210, 60),
    "PLA+": (215, 60),
    "PLA-CF": (220, 60),
    "PLA-GF": (220, 60),
    "PETG": (240, 80),
    "PETG-CF": (250, 80),
    "PETG-GF": (250, 80),
    "ABS": (250, 100),
    "ABS-CF": (255, 100),
    "ABS-GF": (255, 100),
    "ASA": (255, 100),
    "ASA-CF": (260, 100),
    "ASA-GF": (260, 100),
    "TPU": (225, 50),
    "PA": (270, 90),
    "PA-CF": (280, 90),
    "PA-GF": (280, 90),
    "PA6-CF": (280, 90),
    "PA12-CF": (275, 90),
    "PAHT-CF": (290, 100),
    "PC": (275, 110),
    "PC-CF": (280, 110),
    "PC-ABS": (265, 100),
    "PET-CF": (280, 85),
    "PP": (235, 90),
    "PPS-CF": (315, 110),
    "PEEK": (390, 130),
    "PEI": (360, 130),
    "PVDF": (260, 100),
    "HIPS": (240, 100),
    "PVA": (200, 60),
}


def default_temps_for_material(
    material: str,
    csv_temps: Optional[Dict[str, Tuple[int, int]]] = None,
) -> Tuple[int, int]:
    """Return rough default (extruder_temp, bed_temp) in °C for a material."""
    key = str(material).strip().upper()
    if csv_temps and key in csv_temps:
        return csv_temps[key]
    return MATERIAL_DEFAULT_TEMPS.get(key, (210, 60))

WEIGHT_PRESETS: Tuple[int, ...] = (1000, 750, 500, 250)

# (display name, hex). Names are shown next to swatches so color is never
# communicated by color alone.
COLOR_PRESETS: Tuple[Tuple[str, str], ...] = (
    ("White", "#FFFFFF"),
    ("Black", "#1A1A1A"),
    ("Gray", "#808080"),
    ("Silver", "#C0C0C0"),
    ("Red", "#E53935"),
    ("Orange", "#FB8C00"),
    ("Yellow", "#FDD835"),
    ("Green", "#43A047"),
    ("Teal", "#00897B"),
    ("Cyan", "#00ACC1"),
    ("Blue", "#1E88E5"),
    ("Navy", "#1A237E"),
    ("Purple", "#8E24AA"),
    ("Pink", "#EC407A"),
    ("Brown", "#6D4C41"),
    ("Beige", "#D7CCC8"),
)
