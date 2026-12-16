"""Responsive layout calculator for small KlipperScreen displays.

Covers ultra-compact 4.3" displays (480x272, 480x400), standard 4.3"/5"
displays (800x480), portrait panels (480x800), and larger screens. The text
size setting (100/125/150 %) reduces grid density so cards stay legible.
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
    text_scale: int = 100
    spool_columns: int = 1
    edit_columns: int = 4


def compute_layout(width: int, height: int, lane_count: int, text_scale: int = 100) -> LayoutSpec:
    """Calculate grid geometry and density flags for a given screen size."""
    w = max(320, int(width or 800))
    h = max(240, int(height or 480))
    count = max(1, int(lane_count))
    scale = text_scale if text_scale in (100, 125, 150) else 100

    is_portrait = h > w

    if is_portrait:
        tier = "portrait"
        css_class = "afc-tier-portrait"
        columns = 2 if count > 2 else 1
        lanes_per_page = 8
        swatch_size = 36
        card_spacing = 10
        outer_margin = 10
        show_weight = True
        show_unit_label = True
        compact_header = False
        stack_detail_actions = True
        spool_columns = 1
        edit_columns = 4
    elif w <= 520 and h <= 320:
        tier = "ultra_compact"
        css_class = "afc-tier-xs"
        columns = 2 if count >= 2 else 1
        lanes_per_page = 4
        swatch_size = 26
        card_spacing = 6
        outer_margin = 6
        show_weight = False
        show_unit_label = False
        compact_header = True
        stack_detail_actions = False
        spool_columns = 1
        edit_columns = 4
    elif w <= 560 and h <= 440:
        tier = "compact"
        css_class = "afc-tier-sm"
        columns = 2 if count >= 2 else 1
        lanes_per_page = 4
        swatch_size = 32
        card_spacing = 8
        outer_margin = 8
        show_weight = True
        show_unit_label = False
        compact_header = False
        stack_detail_actions = False
        spool_columns = 1
        edit_columns = 4
    elif w <= 860:
        tier = "standard"
        css_class = "afc-tier-md"
        columns = 4 if count > 4 else (2 if count >= 2 else 1)
        lanes_per_page = 8
        swatch_size = 38 if count <= 4 else 30
        card_spacing = 12 if count <= 4 else 8
        outer_margin = 12
        show_weight = True
        show_unit_label = True
        compact_header = False
        stack_detail_actions = False
        spool_columns = 2
        edit_columns = 8
    else:
        tier = "large"
        css_class = "afc-tier-lg"
        columns = 4 if count >= 4 else count
        lanes_per_page = 8
        swatch_size = 44
        card_spacing = 14
        outer_margin = 16
        show_weight = True
        show_unit_label = True
        compact_header = False
        stack_detail_actions = False
        spool_columns = 2
        edit_columns = 8

    # Larger text needs bigger cards: fewer columns/lanes per page.
    if scale >= 125:
        if tier == "standard":
            columns, lanes_per_page = min(columns, 2), 4
        elif tier == "portrait":
            columns = 2 if scale == 125 else 1
            lanes_per_page = 4
        elif tier == "large" and scale >= 150:
            columns = min(columns, 3)
        edit_columns = max(3, edit_columns * 3 // 4)
    if scale >= 150:
        if tier in ("ultra_compact", "compact") and count > 4:
            columns, lanes_per_page = min(columns, 2), 2
        spool_columns = 1
        edit_columns = max(2, edit_columns * 2 // 3)

    if count <= 4:
        lanes_per_page = max(lanes_per_page, count)

    total_pages = max(1, math.ceil(count / lanes_per_page))
    visible_on_page = min(count, lanes_per_page)
    rows = max(1, math.ceil(visible_on_page / columns))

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
        text_scale=scale,
        spool_columns=spool_columns,
        edit_columns=edit_columns,
    )
