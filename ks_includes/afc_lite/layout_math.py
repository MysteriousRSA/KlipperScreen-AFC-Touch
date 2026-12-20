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

from .css_builder import font_sizes_for, touch_min_for

VALID_FONT_PTS = (12, 14, 16, 18)
# Conservative allowance for KlipperScreen's top titlebar (~36px on 800x480)
# and left action bar (~10% of screen width in landscape).
PANEL_CHROME_HEIGHT_PX = 36
_SPOOL_FEED_HEIGHT_RATIO = 1.18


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
    max_font_pt: int = 18
    narrow_header: bool = False
    compact_pager: bool = False
    panel_width: int = 0
    tight_card: bool = False
    unit_position: str = "badge"


def _card_padding_y(tier: str) -> int:
    if tier == "ultra_compact":
        return 2
    if tier in ("compact", "portrait"):
        return 6
    if tier == "xlarge":
        return 12
    return 8


def _card_body_spacing(tier: str, rows: int, vertical_cards: bool) -> int:
    if tier == "ultra_compact" or (rows >= 2 and tier in ("compact", "standard")):
        return 2
    if tier in ("compact", "portrait") or not vertical_cards:
        return 4
    return 6


def _estimated_card_text_height(
    tier: str,
    font_pt: int,
    rows: int,
    vertical_cards: bool,
    show_weight: bool = True,
    stack_unit: bool = False,
) -> int:
    """Conservative pixel height required by card labels, badge, padding, and borders."""
    fs = font_sizes_for(tier, font_pt)
    spacing = _card_body_spacing(tier, rows, vertical_cards)
    title_h = int(math.ceil(fs["title"] * 1.36))
    mat_h = int(math.ceil(fs["material"] * 1.36))
    badge_h = int(math.ceil(fs["badge"] * 1.32)) + 8
    card_chrome = (_card_padding_y(tier) * 2) + 4
    if vertical_cards:
        # In the 1-row Lanes layout, material and weight stack vertically so long
        # material names (e.g. ASA-CF, PETG-GF) keep the full card width.
        weight_h = int(math.ceil(fs["weight"] * 1.32)) if (rows == 1 and show_weight) else 0
        unit_h = math.ceil(fs["unit"] * 1.32) + 2 if stack_unit else 0
        # The single-row reel has 4px of packing above and below it.
        reel_padding = 8 if rows == 1 else 0
        return title_h + mat_h + weight_h + unit_h + badge_h + (spacing * 3) + card_chrome + reel_padding
    return title_h + mat_h + 2 + badge_h + spacing + card_chrome


def _available_card_height(
    height: int,
    tier: str,
    outer_margin: int,
    card_spacing: int,
    rows: int,
    font_pt: int,
    is_allocated: bool,
) -> float:
    usable_h = float(height if is_allocated else max(160, height - PANEL_CHROME_HEIGHT_PX))
    header_h = float(touch_min_for(tier, font_pt)["button"] + 12)
    chrome_y = float((outer_margin * 2) + (card_spacing * rows))
    return (usable_h - header_h - chrome_y) / float(max(1, rows))


def _font_fits_vertical(
    width: int,
    height: int,
    tier: str,
    outer_margin: int,
    card_spacing: int,
    columns: int,
    rows: int,
    vertical_cards: bool,
    font_pt: int,
    is_allocated: bool,
    show_weight: bool = True,
    stack_unit: bool = False,
) -> bool:
    card_h = _available_card_height(
        height, tier, outer_margin, card_spacing, rows, font_pt, is_allocated
    )
    text_h = _estimated_card_text_height(tier, font_pt, rows, vertical_cards, show_weight, stack_unit)
    if vertical_cards:
        if tier == "ultra_compact" or height <= 360:
            min_spool_h = 34
        elif rows >= 2:
            min_spool_h = 46
        else:
            min_spool_h = 52
        if card_h < text_h + min_spool_h:
            return False
    else:
        if card_h < text_h + 8:
            return False
    # Also ensure the smallest horizontal card keeps room for short labels.
    chrome_w = 0 if is_allocated else (0 if height > width + 20 else int(width * 0.10))
    eff_screen_w = max(200, width - chrome_w)
    usable_w = max(180, eff_screen_w - (2 * outer_margin) - (card_spacing * (columns - 1)))
    card_w = usable_w / float(max(1, columns))
    fs = font_sizes_for(tier, font_pt)
    if vertical_cards and card_w < fs["title"] * 4.4:
        return False
    return True


def compute_layout(
    width: int,
    height: int,
    lane_count: int,
    font_size: int = 12,
    layout_mode: str = "auto",
    is_allocated: bool = False,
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
    is_square_small = abs(w - h) <= 40 and max(w, h) <= 560
    # When GTK allocates the panel inside KlipperScreen's chrome (sidebar ~10%,
    # titlebar ~36px), recover approximate full-screen dimensions for tiering so
    # e.g. 1024x600 (alloc ~922x564) stays in 'large' instead of dropping to 'standard'.
    tier_w = w + (int(round(w / 9.0)) if (is_allocated and not is_portrait) else 0)
    tier_h = h + (PANEL_CHROME_HEIGHT_PX if is_allocated else 0)
    effective_mode = (
        ("grid" if (is_portrait or is_square_small) else "vertical")
        if norm_mode == "auto"
        else norm_mode
    )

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
        show_unit_label = True
        stack_detail_actions = True
    elif tier_h <= 340 and tier_w <= 560:
        tier = "ultra_compact"
        css_class = "afc-tier-xs"
        card_spacing = 4
        outer_margin = 4
        show_unit_label = False
        compact_header = True
        stack_detail_actions = False
    elif (tier_h <= 340 and tier_w > 560) or (tier_h <= 420 and tier_w >= tier_h * 2.5):
        # Wide, short bar displays (e.g. 800x320, 1280x400) work best with 1 compact row.
        tier = "compact"
        css_class = "afc-tier-sm"
        card_spacing = 8
        outer_margin = 8
        show_unit_label = False
        compact_header = True
        stack_detail_actions = False
    elif tier_w <= 600 and tier_h <= 560:
        tier = "compact"
        css_class = "afc-tier-sm"
        card_spacing = 6
        outer_margin = 6
        show_unit_label = tier_h >= 460 and tier_w >= 500
        compact_header = False
        stack_detail_actions = False
    elif tier_w < 960 and tier_h < 760:
        tier = "standard"
        css_class = "afc-tier-md"
        card_spacing = 10 if count <= 4 else 8
        outer_margin = 12
        show_unit_label = True
        compact_header = False
        stack_detail_actions = False
    elif tier_w < 1260 and tier_h < 760:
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

    panel_width = w if is_allocated or is_portrait else w - max(42 if compact_header else 52, int(w * 0.10))
    # Portrait puts the action bar below the panel. GTK allocations exclude it.
    grid_height = h - 40 if is_portrait and not is_allocated else h
    can_pack_2rows = (grid_height if is_allocated else grid_height - PANEL_CHROME_HEIGHT_PX) >= 340
    if effective_mode == "grid":
        # Keep two columns even when the panel is narrower than 320px.
        # The font budget below handles large text without adding extra rows.
        if count in (5, 6) and not is_portrait and panel_width >= 680 and can_pack_2rows:
            columns = 3
            lanes_per_page = count
        elif count == 7 and not is_portrait and panel_width >= 680 and can_pack_2rows:
            columns = 4
            lanes_per_page = 7
        else:
            columns = min(count, 2)
            lanes_per_page = 8 if is_portrait and h >= 680 and count > 4 and pt == 12 else 4
    else:
        if panel_width < 420:
            columns = min(count, 2)
            lanes_per_page = 2 if h <= 340 else 4
        elif count == 5 and panel_width >= 680:
            # Show all 5 tools/lanes in one even row instead of leaving a 1-card orphan page.
            columns = 5
            lanes_per_page = 5
        elif count == 6 and panel_width >= 680 and can_pack_2rows:
            # Symmetric 3x2 grid avoids a sparse 4+2 page split.
            columns = 3
            lanes_per_page = 6
        elif count == 7 and panel_width >= 680 and can_pack_2rows:
            # 4+3 centered on one page avoids a 2-page split with an incomplete second page.
            columns = 4
            lanes_per_page = 7
        else:
            columns = min(count, 4)
            lanes_per_page = 4

        # In Auto mode on ultra-compact 480x272, fall back to 2x1 at large print (16pt/18pt)
        # so status badges don't truncate; explicit "4 Vertical" always keeps 4 columns.
        if norm_mode == "auto" and pt >= 16 and tier == "ultra_compact" and count > 2:
            columns = min(columns, 2)
            lanes_per_page = 2

    # Four 100px cards leave 88px for the widest badge in high contrast.
    if columns == 4 and panel_width < 430:
        outer_margin = card_spacing = 4
    # At 320x240 even two horizontal rows would hide the lower badges.
    if (h if is_allocated else h - PANEL_CHROME_HEIGHT_PX) < 220:
        lanes_per_page = columns

    est_card_w = (panel_width - 2 * outer_margin - (columns - 1) * card_spacing) / max(1, columns)
    show_weight = (
        (columns <= 2 and est_card_w >= 170 and h >= 220)
        or (tier != "ultra_compact" and not (tier_h <= 340 and tier_w < 720) and (tier_w >= 540 or columns <= 2))
    )

    # Derive sub-grid column counts directly from effective panel width & font size.
    eff_w = max(200, panel_width - (2 * outer_margin))
    if tier == "xlarge" and pt == 12 and eff_w >= 1100:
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
    material_cap = 6 if tier_w >= 1000 else 4
    material_columns = max(2, min(material_cap, int(eff_w // (150 * scale_factor))))
    weight_columns = max(2, min(4, int(eff_w // (115 * scale_factor))))
    edit_columns = max(2, min(8, material_columns))

    if w < 560 and pt >= 16:
        stack_detail_actions = True

    total_pages = max(1, math.ceil(count / lanes_per_page))
    narrow_header = panel_width < 390
    compact_pager = panel_width < 560 and total_pages > 1
    visible_on_page = min(count, lanes_per_page)
    rows = max(1, math.ceil(visible_on_page / columns))

    vertical_cards = not (h <= 340 and rows >= 2)
    card_width = (panel_width - 2 * outer_margin - (columns - 1) * card_spacing) / columns
    # Narrow portrait grids can share the title row and keep their font budget.
    unit_position = "badge"
    if show_unit_label and count > 4 and vertical_cards and card_width < 212:
        unit_position = "title" if narrow_header else "stacked"
    stack_unit = unit_position == "stacked"

    # Cap font size intelligently so cards never push the GTK/Wayland window taller
    # than the display while keeping the user's chosen Lanes/Grid layout intact.
    max_font_pt = 12
    for candidate_pt in VALID_FONT_PTS:
        if _font_fits_vertical(
            w, grid_height, tier, outer_margin, card_spacing, columns, rows,
            vertical_cards, candidate_pt, is_allocated, show_weight, stack_unit,
        ):
            max_font_pt = candidate_pt
    if pt > max_font_pt:
        pt = max_font_pt
        scale_factor = pt / 12.0
        # Recompute font-dependent sub-grid counts with capped effective font size.
        if tier == "xlarge" and pt == 12 and eff_w >= 1100:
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
        material_columns = max(2, min(material_cap, int(eff_w // (150 * scale_factor))))
        weight_columns = max(2, min(4, int(eff_w // (115 * scale_factor))))
        edit_columns = max(2, min(8, material_columns))
        if w < 560 and pt >= 16:
            stack_detail_actions = True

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

        # Dynamically cap swatch height so swatch + scaled text + chrome always fits.
        card_h = _available_card_height(
            grid_height, tier, outer_margin, card_spacing, rows, pt, is_allocated
        )
        text_h = _estimated_card_text_height(tier, pt, rows, vertical_cards, show_weight, stack_unit)
        budget_swatch = int((card_h - text_h - 2) / _SPOOL_FEED_HEIGHT_RATIO)
        swatch_size = max(24, min(swatch_size, budget_swatch))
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
        narrow_header=narrow_header,
        compact_pager=compact_pager,
        panel_width=panel_width,
        tight_card=card_width < 125,
        unit_position=unit_position,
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
        max_font_pt=max_font_pt,
    )
