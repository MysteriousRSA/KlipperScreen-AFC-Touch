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
    layout_mode: str = "auto"


def compute_layout(
    width: int,
    height: int,
    lane_count: int,
    font_size: int = 12,
    layout_mode: str = "auto",
) -> LayoutSpec:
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
    norm_mode = layout_mode.strip().lower() if isinstance(layout_mode, str) else "auto"
    if norm_mode not in ("auto", "vertical", "grid"):
        norm_mode = "auto"

    is_portrait = h > w + 20
    effective_mode = ("grid" if is_portrait else "vertical") if norm_mode == "auto" else norm_mode

    if is_portrait:
        tier = "portrait"
        css_class = "afc-tier-portrait"
        if w < 420:
            card_spacing = 6
            outer_margin = 6
            compact_header = True
        elif w >= 680:
            card_spacing = 12
            outer_margin = 14
            compact_header = False
        else:
            card_spacing = 8 if effective_mode == "grid" else 6
            outer_margin = 8 if effective_mode == "grid" else 6
            compact_header = False
        show_unit_label = w >= 460
        stack_detail_actions = True
    elif h <= 340 and w <= 560:
        tier = "ultra_compact"
        css_class = "afc-tier-xs"
        card_spacing = 4
        outer_margin = 4
        show_unit_label = False
        compact_header = True
        stack_detail_actions = False
    elif h <= 340 and w > 560:
        # Wide, short bar displays (e.g. 800x320, 1024x320) work best with 1 row.
        tier = "compact"
        css_class = "afc-tier-sm"
        card_spacing = 8
        outer_margin = 8
        show_unit_label = False
        compact_header = True
        stack_detail_actions = False
    elif w <= 600 and h <= 560:
        tier = "compact"
        css_class = "afc-tier-sm"
        card_spacing = 6
        outer_margin = 6
        show_unit_label = h >= 460 and w >= 500
        compact_header = False
        stack_detail_actions = False
    elif w < 960 and h < 760:
        tier = "standard"
        css_class = "afc-tier-md"
        card_spacing = 10 if count <= 4 else 8
        outer_margin = 12
        show_unit_label = True
        compact_header = False
        stack_detail_actions = False
    elif w < 1260 and h < 760:
        tier = "large"
        css_class = "afc-tier-lg"
        card_spacing = 14
        outer_margin = 16
        show_unit_label = True
        compact_header = False
        stack_detail_actions = False
    else:
        tier = "xlarge"
        css_class = "afc-tier-xl"
        card_spacing = 16
        outer_margin = 20
        show_unit_label = True
        compact_header = False
        stack_detail_actions = False

    if effective_mode == "grid":
        if w < 360 and pt >= 16:
            columns = 1
        else:
            columns = min(count, 2)
        if is_portrait and h >= 680 and count > 4 and pt == 12:
            lanes_per_page = 8
        elif h <= 340 and pt >= 14 and count > 2:
            lanes_per_page = 2
        else:
            lanes_per_page = 4
        if count <= 4 and not (h <= 340 and pt >= 14 and count > 2):
            lanes_per_page = max(lanes_per_page, min(count, 4))
    else:
        if w < 420:
            columns = min(count, 2)
            lanes_per_page = 2 if h <= 340 else min(count, 4)
        else:
            columns = min(count, 4)
            lanes_per_page = 4

        # Larger font sizes reduce column count on narrower screens to keep vertical cards legible.
        if pt >= 14 and w <= 580:
            columns = min(columns, 2)
            lanes_per_page = 2 if h <= 340 else 4
        if pt >= 16 and tier == "standard":
            columns = min(columns, 2)
            lanes_per_page = 2 if h < 380 else 4
        if pt >= 18:
            if tier == "compact" and h < 380 and count > 2:
                columns = min(columns, 2)
                lanes_per_page = 2
            elif tier == "large" and w < 900:
                columns = min(columns, 2)

        columns = max(1, min(columns, count))
        if count <= 4 and not (h <= 340 and (w < 420 or (pt >= 14 and w <= 580) or (pt >= 18 and w <= 860))):
            lanes_per_page = max(lanes_per_page, min(count, 4))

    columns = max(1, min(columns, count))

    show_weight = (tier != "ultra_compact") and not (h <= 340 and w < 720) and (w >= 540 or columns <= 2)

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

    vertical_cards = not (h <= 340 and rows >= 2)
    if vertical_cards:
        if rows == 1:
            if tier == "ultra_compact":
                swatch_size = 54 if pt == 12 else 44
            elif tier == "compact":
                swatch_size = 60 if h <= 340 else (84 if pt == 12 else 68)
            elif tier == "portrait":
                swatch_size = 56 if w < 420 else (76 if w < 680 else 112)
            elif tier == "standard":
                swatch_size = 116 if pt <= 14 else 96
            elif tier == "large":
                swatch_size = 136
            else:
                swatch_size = 152
        else:
            if tier == "portrait":
                swatch_size = 64 if rows >= 3 else (72 if h < 620 else 108)
            elif tier == "compact":
                swatch_size = 52
            elif tier == "standard":
                swatch_size = 50
            elif tier == "large":
                swatch_size = 76
            else:
                swatch_size = 88
    else:
        swatch_size = 28 if w < 380 else 30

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
        layout_mode=norm_mode,
    )
