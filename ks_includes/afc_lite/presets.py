"""Fixed material and color presets for keyboard-free filament editing."""

from __future__ import annotations

from typing import Tuple

MATERIAL_PRESETS: Tuple[str, ...] = (
    "PLA", "PLA+", "PETG", "ABS", "ASA", "TPU", "PA", "PC", "HIPS", "PVA",
)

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
