"""Pure-Python geometry for the AMS-style filament spool graphic.

Kept free of GTK/cairo so the exact same numbers can be unit tested and
mirrored in the browser preview. The GTK widget in `panels/afc_lite.py` only
translates these values into cairo drawing calls.

The spool is drawn as a front view of a reel:
  * an outer translucent plastic flange (the rim you see around the filament),
  * filament windings whose thickness follows how much filament is left,
  * a plastic core with three cut-outs that rotate while the lane is busy,
  * a small gloss highlight for depth.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional, Tuple

# Spool is never drawn thinner than this so a nearly-empty spool stays visible.
MIN_FILL = 0.10
# Reference spool size (g) used when a lane only reports remaining weight.
REFERENCE_SPOOL_G = 1000
# Below this pixel size the reel drops fine detail (winding lines, cut-outs).
DETAIL_MIN_SIZE = 30
SPOKE_COUNT = 3
# Spin speed while a lane is busy (degrees per second) and redraw interval (ms).
SPIN_DEG_PER_SEC = 150.0
SPIN_INTERVAL_MS = 80


@dataclass(frozen=True)
class SpoolGeometry:
    """Radii (px) for one spool draw, all measured from the spool centre."""

    flange_r: float
    wind_outer_r: float
    core_r: float
    axle_r: float
    cutout_orbit_r: float
    cutout_r: float
    winding_lines: Tuple[float, ...]
    detailed: bool
    has_filament: bool


def fill_fraction(
    weight_g: Optional[int],
    initial_g: Optional[int] = None,
) -> float:
    """Return how full the spool looks (``MIN_FILL``..1.0).

    * Unknown weight -> 1.0 (draw a full spool rather than guessing low).
    * ``initial_g`` known (Spoolman) -> exact ratio.
    * Otherwise the reference is 1 kg, or the next whole kg above the weight
      for larger spools (so a 2 kg spool reporting 1.5 kg shows 75 %).
    """
    if weight_g is None:
        return 1.0
    weight = max(0, int(weight_g))
    if initial_g is not None and int(initial_g) > 0:
        ref = float(max(int(initial_g), weight))
    else:
        ref = float(max(REFERENCE_SPOOL_G, math.ceil(weight / 1000.0) * 1000))
    return max(MIN_FILL, min(1.0, weight / ref))


def spool_geometry(radius: float, fill: float, empty: bool = False, size: Optional[int] = None) -> SpoolGeometry:
    """Compute reel radii for a spool of the given outer ``radius``."""
    r = max(4.0, float(radius))
    pixel_size = size if size is not None else int(round(r * 2))
    detailed = pixel_size >= DETAIL_MIN_SIZE

    core_r = r * 0.36
    axle_r = core_r * 0.30
    flange_r = r
    if empty:
        wind_outer = core_r
    else:
        f = max(MIN_FILL, min(1.0, float(fill)))
        inner = core_r * 1.12
        outer = r * 0.90
        wind_outer = inner + (outer - inner) * f

    lines: Tuple[float, ...] = ()
    if detailed and not empty and wind_outer - core_r > 4.0:
        count = max(2, min(6, int((wind_outer - core_r) // 3.0)))
        step = (wind_outer - core_r) / (count + 1)
        lines = tuple(core_r + step * (i + 1) for i in range(count))

    return SpoolGeometry(
        flange_r=flange_r,
        wind_outer_r=wind_outer,
        core_r=core_r,
        axle_r=axle_r,
        cutout_orbit_r=core_r * 0.64,
        cutout_r=core_r * 0.20,
        winding_lines=lines,
        detailed=detailed,
        has_filament=not empty,
    )


def spoke_angles(rotation_rad: float, count: int = SPOKE_COUNT) -> Tuple[float, ...]:
    """Angles (radians) of the core cut-outs for the current rotation."""
    n = max(1, int(count))
    step = 2.0 * math.pi / n
    return tuple((rotation_rad + step * i) % (2.0 * math.pi) for i in range(n))


def advance_rotation(rotation_rad: float, elapsed_ms: float) -> float:
    """Advance the spin angle by ``elapsed_ms`` at ``SPIN_DEG_PER_SEC``."""
    delta = math.radians(SPIN_DEG_PER_SEC) * (max(0.0, elapsed_ms) / 1000.0)
    return (rotation_rad + delta) % (2.0 * math.pi)
