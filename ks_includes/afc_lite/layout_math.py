"""Responsive layout calculator for KlipperScreen displays of all sizes.

Covers small 3.5"–4.3" displays (320x240, 480x272, 480x400), square displays
(480x480, 720x720), standard 5"–7" panels (800x480, 1024x600), wide bar screens
(800x320, 1280x400), portrait panels (320x480, 480x800, 720x1280), and large
HD displays (1280x800, 1920x1080). The text size setting (100/125/150 %) adjusts
card and sub-grid column counts so labels stay legible without overflowing.
"""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class LayoutSpec:
    """Computed responsive layout metrics for the current screen dimensions."""

    tier: str
    css_class: str
    columns: int
    rows: int
    lanes_per_page: int
    total_pages: int
    swatch_size: int
    card_spacing: int
    outer_margin: int
    show_weight: bool
    show_unit_label: bool
    compact_header: bool
    stack_detail_actions: bool
    font_size: int = 12
    spool_columns: int = 1
    edit_columns: int = 4
    brand_columns: int = 3
    material_columns: int = 4
    color_columns: int = 3
    weight_columns: int = 4
    vertical_cards: bool = False
    color_swatch_size: int = 34


def compute_layout(width: int, height: int, lane_count: int, font_size: int = 12) -> LayoutSpec:
    """Calculate grid geometry and density flags for a given screen size."""
    w = max(240, int(width or 800))
    h = max(200, int(height or 480))
    count = max(1, int(lane_count))
    raw_fs = int(font_size or 12)
    # Accept legacy percentage (100/125/150) seamlessly if passed directly.
    if raw_fs >= 80:
        pt = 18 if raw_fs >= 145 else (14 if raw_fs >= 120 else 12)
    elif raw_fs in (12, 14, 16, 18):
        pt = raw_fs
    else:
        pt = min((12, 14, 16, 18), key=lambda p: abs(p - raw_fs))
    scale_factor = pt / 12.0

    is_portrait = h > w + 20

    if is_portrait:
        tier = "portrait"
        css_class = "afc-tier-portrait"
        if w < 400:
            columns = 1
            lanes_per_page = 4
            swatch_size = 36
            card_spacing = 8
            outer_margin = 8
            compact_header = True
        elif w >= 680:
            columns = 3 if count >= 7 else (2 if count >= 2 else 1)
            lanes_per_page = 9 if columns == 3 else 8
            swatch_size = 52
            card_spacing = 12
            outer_margin = 14
            compact_header = False
        else:
            columns = 2 if count > 2 else 1
            lanes_per_page = 8 if h >= 680 else 6
            swatch_size = 44
            card_spacing = 10
            outer_margin = 10
            compact_header = False
        show_weight = True
        show_unit_label = w >= 380
        stack_detail_actions = True
    elif h <= 340 and w <= 560:
        tier = "ultra_compact"
        css_class = "afc-tier-xs"
        columns = 1 if (w < 380 or count == 1) else 2
        lanes_per_page = 2 if w < 380 else 4
        swatch_size = 28 if w < 380 else 30
        card_spacing = 6
        outer_margin = 6
        show_weight = False
        show_unit_label = False
        compact_header = True
        stack_detail_actions = False
    elif h <= 340 and w > 560:
        # Wide, short bar displays (e.g. 800x320, 1024x320) work best with 1 row.
        tier = "compact"
        css_class = "afc-tier-sm"
        columns = min(count, 4 if w >= 740 else 3)
        lanes_per_page = columns
        swatch_size = 32
        card_spacing = 8
        outer_margin = 8
        show_weight = w >= 720
        show_unit_label = False
        compact_header = True
        stack_detail_actions = False
    elif w <= 600 and h <= 560:
        tier = "compact"
        css_class = "afc-tier-sm"
        columns = 2 if count >= 2 else 1
        lanes_per_page = 6 if (h >= 460 and count > 4) else 4
        swatch_size = 38
        card_spacing = 8
        outer_margin = 8
        show_weight = True
        show_unit_label = h >= 460
        compact_header = False
        stack_detail_actions = False
    elif w < 960 and h < 760:
        tier = "standard"
        css_class = "afc-tier-md"
        if count >= 4:
            columns = 4 if w >= 700 else (3 if count > 4 else 2)
        elif count == 3:
            columns = 3 if w >= 700 else 2
        elif count == 2:
            columns = 2
        else:
            columns = 1
        lanes_per_page = 8
        swatch_size = 50 if count <= 4 else 38
        card_spacing = 10 if count <= 4 else 8
        outer_margin = 12
        show_weight = True
        show_unit_label = True
        compact_header = False
        stack_detail_actions = False
    elif w < 1260 and h < 760:
        tier = "large"
        css_class = "afc-tier-lg"
        columns = 4 if count >= 4 else count
        lanes_per_page = 12 if (h >= 640 and count > 8) else 8
        swatch_size = 56
        card_spacing = 14
        outer_margin = 16
        show_weight = True
        show_unit_label = True
        compact_header = False
        stack_detail_actions = False
    else:
        tier = "xlarge"
        css_class = "afc-tier-xl"
        columns = 4 if count >= 4 else count
        lanes_per_page = 12 if count > 8 else 8
        swatch_size = 64
        card_spacing = 16
        outer_margin = 20
        show_weight = True
        show_unit_label = True
        compact_header = False
        stack_detail_actions = False

    # Larger font sizes need bigger cards: fewer columns/lanes per page.
    if pt >= 14:
        if tier == "standard":
            columns, lanes_per_page = min(columns, 2), 4
        elif tier == "portrait":
            columns = 2 if (pt == 14 and w >= 420) else 1
            lanes_per_page = 4 if w >= 420 else 3
        elif tier in ("large", "xlarge") and pt >= 17:
            columns = min(columns, 3)
            lanes_per_page = min(lanes_per_page, 6)
    if pt >= 16:
        if tier == "ultra_compact" and count > 2:
            columns, lanes_per_page = min(columns, 2), 2
    if pt >= 18:
        if tier == "compact" and count > 2:
            columns, lanes_per_page = min(columns, 2), (2 if h < 380 else min(lanes_per_page, 4))
        elif tier in ("standard", "portrait") and h < 500:
            lanes_per_page = min(lanes_per_page, 4)

    if count <= 4 and not (pt >= 16 and tier == "ultra_compact"):
        lanes_per_page = max(lanes_per_page, min(count, 4))

    # Derive sub-grid column counts directly from effective pixel width & font size.
    eff_w = max(200, w - (2 * outer_margin))
    if tier == "xlarge" and pt == 12 and eff_w >= 1120:
        spool_columns = 3
    elif not is_portrait and eff_w >= int(640 * (1.12 if pt >= 18 else 1.0)):
        spool_columns = 2
    elif is_portrait and eff_w >= int(660 * scale_factor):
        spool_columns = 2
    else:
        spool_columns = 1

    min_bc = 1 if eff_w < int(360 * scale_factor) else 2
    brand_columns = max(min_bc, min(5, int(eff_w // (205 * scale_factor))))
    color_columns = max(min_bc, min(5, int(eff_w // (215 * scale_factor))))
    material_cap = 6 if w >= 1000 else 4
    material_columns = max(2, min(material_cap, int(eff_w // (150 * scale_factor))))
    weight_columns = max(2, min(4, int(eff_w // (115 * scale_factor))))
    edit_columns = max(2, min(8, material_columns))

    if w < 560 and pt >= 16:
        stack_detail_actions = True

    total_pages = max(1, math.ceil(count / lanes_per_page))
    visible_on_page = min(count, lanes_per_page)
    rows = max(1, math.ceil(visible_on_page / columns))

    vertical_cards = (
        (rows == 1 and columns >= 2 and h >= 420 and pt == 12 and not is_portrait)
        or (tier == "portrait" and columns == 2 and h >= 620 and rows <= 2 and pt <= 14)
    )
    if vertical_cards:
        if tier == "xlarge":
            swatch_size = 152
        elif tier == "large":
            swatch_size = 136
        elif tier == "portrait":
            swatch_size = 120
        else:
            swatch_size = 116

    color_swatch_size = 28 if tier == "ultra_compact" else (40 if tier in ("large", "xlarge") else 34)

    return LayoutSpec(
        tier=tier,
        css_class=css_class,
        columns=columns,
        rows=rows,
        lanes_per_page=lanes_per_page,
        total_pages=total_pages,
        swatch_size=swatch_size,
        card_spacing=card_spacing,
        outer_margin=outer_margin,
        show_weight=show_weight,
        show_unit_label=show_unit_label,
        compact_header=compact_header,
        stack_detail_actions=stack_detail_actions,
        font_size=pt,
        spool_columns=spool_columns,
        edit_columns=edit_columns,
        brand_columns=brand_columns,
        material_columns=material_columns,
        color_columns=color_columns,
        weight_columns=weight_columns,
        vertical_cards=vertical_cards,
        color_swatch_size=color_swatch_size,
    )
