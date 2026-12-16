"""Fixed filament presets for keyboard-free editing and Spoolman creation."""

from __future__ import annotations

from typing import Dict, Tuple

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
) -> Tuple[str, ...]:
    """Return deduplicated brands with recently used brands first."""
    seen = set()
    result = []
    for pool in (recent_brands, BRAND_PRESETS, custom_brands, MORE_BRAND_PRESETS):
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
) -> Tuple[str, ...]:
    """Return brands for the 2-row initial grid, leaving 1 slot for 'More'."""
    keep = max(1, int(slots) - 1)
    return ordered_brands(recent_brands, custom_brands)[:keep]

MATERIAL_PRESETS: Tuple[str, ...] = (
    "PLA", "PLA+", "PETG", "PETG-CF", "ABS", "ASA", "TPU", "PA", "PC", "HIPS", "PVA",
)

MATERIAL_DENSITIES: Dict[str, float] = {
    "PLA": 1.24,
    "PLA+": 1.24,
    "PETG": 1.27,
    "PETG-CF": 1.23,
    "ABS": 1.04,
    "ASA": 1.07,
    "TPU": 1.21,
    "PA": 1.14,
    "PC": 1.20,
    "HIPS": 1.04,
    "PVA": 1.19,
}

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
