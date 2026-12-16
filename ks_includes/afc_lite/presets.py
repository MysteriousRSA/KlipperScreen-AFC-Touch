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
