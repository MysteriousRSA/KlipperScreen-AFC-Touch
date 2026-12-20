"""Pure-Python geometry and shading helpers for the Bambu-AMS-style spool graphic.

Kept free of GTK/cairo so every calculation can be unit tested and mirrored
in the browser preview (`preview/index.html`).

Each spool is drawn as a front-on 3D standing reel sitting inside an AMS bay:
  * an optional top PTFE feed tube + feeder collar with status LED and moving
    filament chevrons when loading/unloading,
  * left and right dark bevelled spool flanges with AMS support rollers below,
  * an inner core that shows when the spool is partially empty,
  * a 3D-shaded cylindrical filament roll whose vertical span reflects how
    much filament remains, with winding lines that scroll while busy.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional, Tuple

MIN_FILL = 0.12
REFERENCE_SPOOL_G = 1000
DETAIL_MIN_SIZE = 28
SPIN_INTERVAL_MS = 60
SCROLL_CYCLES_PER_SEC = 1.6


@dataclass(frozen=True)
class AmsSpoolGeometry:
    """Layout coordinates (px) for one 3D standing AMS spool render."""

    spool_x: float
    spool_y: float
    spool_w: float
    spool_h: float
    flange_w: float
    body_x: float
    body_w: float
    core_y: float
    core_h: float
    filament_y: float
    filament_h: float
    winding_ys: Tuple[float, ...]
    show_feed: bool
    tube_top_y: float
    feeder_y: float
    feeder_w: float
    feeder_h: float
    detailed: bool
    has_filament: bool


def fill_fraction(
    weight_g: Optional[int],
    initial_g: Optional[int] = None,
) -> float:
    """Return how full the spool looks (`MIN_FILL`..1.0)."""
    if weight_g is None:
        return 1.0
    weight = max(0, int(weight_g))
    if initial_g is not None and int(initial_g) > 0:
        ref = float(max(int(initial_g), weight))
    else:
        ref = float(max(REFERENCE_SPOOL_G, math.ceil(weight / 1000.0) * 1000))
    return max(MIN_FILL, min(1.0, weight / ref))


def mix_rgb(
    base: Tuple[float, float, float],
    target: Tuple[float, float, float],
    amount: float,
) -> Tuple[float, float, float]:
    """Linearly interpolate between two 0..1 RGB triples."""
    t = max(0.0, min(1.0, float(amount)))
    return (
        base[0] + (target[0] - base[0]) * t,
        base[1] + (target[1] - base[1]) * t,
        base[2] + (target[2] - base[2]) * t,
    )


def ams_spool_geometry(
    width: float,
    height: float,
    fill: float,
    empty: bool = False,
    show_feed: bool = True,
    phase: float = 0.0,
) -> AmsSpoolGeometry:
    """Compute bounding boxes and winding positions for an AMS standing spool."""
    w = max(16.0, float(width))
    h = max(16.0, float(height))
    detailed = min(w, h) >= DETAIL_MIN_SIZE

    use_feed = bool(show_feed and h >= 34.0)
    if use_feed:
        feed_zone = max(12.0, min(28.0, h * 0.24))
        tube_top_y = 2.0
        feeder_h = max(5.5, min(10.0, feed_zone * 0.42))
        feeder_y = feed_zone - feeder_h
        spool_top = feed_zone + 2.0
    else:
        tube_top_y = 0.0
        feeder_y = 0.0
        feeder_h = 0.0
        spool_top = 2.0

    avail_h = max(12.0, h - spool_top - 3.0)
    avail_w = max(12.0, w - 4.0)

    # Bambu standing spool is slightly narrower than tall when room permits.
    spool_h = avail_h
    spool_w = min(avail_w, max(avail_w * 0.88, spool_h * 0.88))
    if not use_feed:
        spool_w = min(avail_w, spool_h * 0.96)
    spool_x = (w - spool_w) / 2.0
    spool_y = spool_top

    flange_w = max(2.6, min(9.0, spool_w * 0.13))
    body_x = spool_x + flange_w
    body_w = max(4.0, spool_w - 2.0 * flange_w)

    core_h = spool_h * 0.56
    core_y = spool_y + (spool_h - core_h) / 2.0

    if empty:
        filament_h = 0.0
        filament_y = spool_y + spool_h / 2.0
    else:
        f = max(MIN_FILL, min(1.0, float(fill)))
        min_fh = max(core_h * 0.72, spool_h * 0.34)
        max_fh = spool_h * 0.92
        filament_h = min_fh + (max_fh - min_fh) * f
        filament_y = spool_y + (spool_h - filament_h) / 2.0

    winding_ys: Tuple[float, ...] = ()
    if detailed and not empty and filament_h >= 14.0:
        line_count = max(4, min(11, int(filament_h // 6.5)))
        spacing = filament_h / float(line_count)
        offset = (float(phase) % 1.0) * spacing
        ys = []
        for i in range(line_count + 1):
            y = filament_y + i * spacing + offset
            # Keep winding lines comfortably inside the rounded filament caps.
            if filament_y + 2.5 < y < filament_y + filament_h - 2.5:
                ys.append(y)
        winding_ys = tuple(ys)

    feeder_w = max(10.0, min(body_w * 0.65, 34.0))
    return AmsSpoolGeometry(
        spool_x=spool_x,
        spool_y=spool_y,
        spool_w=spool_w,
        spool_h=spool_h,
        flange_w=flange_w,
        body_x=body_x,
        body_w=body_w,
        core_y=core_y,
        core_h=core_h,
        filament_y=filament_y,
        filament_h=filament_h,
        winding_ys=winding_ys,
        show_feed=use_feed,
        tube_top_y=tube_top_y,
        feeder_y=feeder_y,
        feeder_w=feeder_w,
        feeder_h=feeder_h,
        detailed=detailed,
        has_filament=not empty,
    )


def advance_phase(phase: float, elapsed_ms: float) -> float:
    """Advance normalized 0..1 feed/scroll animation phase."""
    delta = SCROLL_CYCLES_PER_SEC * (max(0.0, float(elapsed_ms)) / 1000.0)
    return (float(phase) + delta) % 1.0


# Normalized StealthBurner-inspired toolhead geometry (100x118 viewbox).
# Mirrored 1:1 in preview/index.html (`toolheadSvg`).
TOOLHEAD_VIEW_W = 100.0
TOOLHEAD_VIEW_H = 118.0
TOOLHEAD_CAP_POLY = ((34, 15), (66, 15), (71, 28), (29, 28))
TOOLHEAD_SHROUD_POLY = (
    (27, 25), (73, 25), (87, 45), (82, 68),
    (69, 92), (59, 96), (55, 90), (45, 90),
    (41, 96), (31, 92), (18, 68), (13, 45),
)
TOOLHEAD_WINDOW_POLY = (
    (34, 38), (66, 38), (72, 49), (63, 70),
    (50, 77), (37, 70), (28, 49),
)
TOOLHEAD_NOZZLE_POLY = ((44, 90), (56, 90), (52, 106), (48, 106))
TOOLHEAD_VENT_LEFT_POLY = ((23, 59), (30, 62), (38, 80), (32, 83))
TOOLHEAD_VENT_RIGHT_POLY = ((77, 59), (70, 62), (62, 80), (68, 83))

