"""Generates the size-related part of the AFC Lite stylesheet.

Font sizes, touch-target minimums and text opacity are generated here (instead
of living in style.css) so that:
  * no text is ever smaller than MIN_FONT_PX,
  * the user's text-size setting scales everything consistently,
  * the rules can be unit-tested and mirrored into the browser preview.
"""

from __future__ import annotations

from typing import Dict, List, Tuple

MIN_FONT_PX = 14
MIN_TEXT_OPACITY = 0.85

# Tier order used by every table below.
TIER_ORDER: Tuple[str, ...] = ("ultra_compact", "compact", "standard", "portrait", "large", "xlarge")

# role -> (selectors, per-tier base font px)
FONT_ROLES: Dict[str, Tuple[str, Tuple[int, int, int, int, int, int]]] = {
    "header":       (".afc-header-text",                 (14, 14, 15, 15, 18, 21)),
    "button":       ("button.afc-quick-btn, button.afc-pager-btn, button.afc-filter-chip, "
                     "button.afc-back-btn, button.afc-choice-btn", (14, 14, 14, 15, 16, 18)),
    "title":        (".afc-lane-title, .afc-bypass-title", (15, 16, 18, 18, 20, 24)),
    "material":     (".afc-lane-material",               (14, 14, 15, 15, 16, 19)),
    "weight":       (".afc-lane-weight",                 (14, 14, 14, 14, 15, 17)),
    "badge":        (".afc-status-badge",                (14, 14, 14, 14, 15, 17)),
    "pill":         (".afc-tool-pill, .afc-spool-tag",   (14, 14, 14, 14, 14, 16)),
    "unit":         (".afc-lane-unit",                   (14, 14, 14, 14, 14, 16)),
    "pager":        (".afc-pager-label",                 (14, 14, 14, 14, 15, 17)),
    "detail_title": (".afc-detail-title",                (16, 17, 18, 18, 20, 24)),
    "detail_sub":   (".afc-detail-subtitle",             (14, 14, 15, 15, 16, 19)),
    "notice":       (".afc-notice-banner, .afc-bypass-caption, .afc-bypass-edit label, .afc-settings-hint",
                     (14, 14, 14, 14, 15, 17)),
    "action":       ("button.afc-action-btn, .afc-action-label", (16, 17, 20, 20, 22, 26)),
    "trigger":      ("button.afc-spool-trigger-btn, button.afc-edit-btn", (14, 15, 16, 16, 17, 19)),
    "spool_name":   (".afc-spool-name",                  (15, 15, 16, 16, 17, 20)),
    "spool_meta":   (".afc-spool-meta",                  (14, 14, 14, 14, 15, 17)),
    "section":      (".afc-section-title",               (14, 15, 16, 16, 17, 19)),
    "setting":      (".afc-small-settings .afc-section-title, .afc-small-settings button.afc-setting-choice",
                     (14, 14, 14, 14, 14, 14)),
    "swatch_name":  (".afc-swatch-name",                 (14, 14, 14, 14, 15, 17)),
    "empty_title":  (".afc-empty-title",                 (18, 19, 20, 20, 22, 26)),
    "empty_sub":    (".afc-empty-subtitle, .afc-spool-status-label", (14, 14, 15, 15, 16, 18)),
}

# Minimum touch-target height (px) per role: (ultra_compact, standard/portrait/large, xlarge).
TOUCH_MIN: Dict[str, Tuple[int, int, int]] = {
    "button": (40, 44, 52),
    "trigger": (40, 48, 56),
    "action": (48, 56, 68),
}

# Text opacity per selector. Every value must stay >= MIN_TEXT_OPACITY.
TEXT_OPACITY: Dict[str, float] = {
    ".afc-lane-material": 0.9,
    ".afc-lane-weight": 0.85,
    ".afc-lane-unit": 0.85,
    ".afc-detail-subtitle": 0.9,
    ".afc-spool-meta": 0.85,
    ".afc-empty-subtitle": 0.9,
    ".afc-pager-label": 0.9,
    ".afc-card-empty .afc-lane-title": 0.85,
    ".afc-card-empty .afc-lane-material": 0.85,
}

_PREFIX = ".afc-lite-root "


DEFAULT_FONT_PT = 12


_MINOR_ROLES = {"pill", "unit", "badge", "pager", "notice", "setting"}


def _font_scale_ratio(font_pt: int) -> float:
    pt = int(font_pt or DEFAULT_FONT_PT)
    # Accept legacy percentage values (>= 80) if passed directly in callers/tests.
    if pt >= 80:
        if pt >= 145:
            return 1.32
        if pt >= 120:
            return 1.12
        return 1.0
    # Calibrated steps so 18pt matches ~24px CSS title size instead of exploding to 30px
    # on 800x480 panels (where KlipperScreen leaves ~720x440 usable space).
    if pt <= 12:
        return 1.0
    if pt <= 14:
        return 1.12
    if pt <= 16:
        return 1.22
    return 1.32


def scaled_font_px(base: int, font_pt: int, role: str = "") -> int:
    ratio = _font_scale_ratio(font_pt)
    if role in _MINOR_ROLES and ratio > 1.0:
        # Chrome/badges scale modestly so large titles keep room without wrapping.
        ratio = 1.0 + (ratio - 1.0) * 0.45
    return max(MIN_FONT_PX, int(round(base * ratio)))


def tier_index(tier: str) -> int:
    try:
        return TIER_ORDER.index(tier)
    except ValueError:
        return TIER_ORDER.index("standard")


def _prefixed(selectors: str) -> str:
    return ", ".join(_PREFIX + part.strip() for part in selectors.split(","))


def font_sizes_for(tier: str, font_pt: int) -> Dict[str, int]:
    idx = tier_index(tier)
    return {role: scaled_font_px(sizes[idx], font_pt, role=role) for role, (_sel, sizes) in FONT_ROLES.items()}


def touch_min_for(tier: str, font_pt: int) -> Dict[str, int]:
    idx = 0 if tier == "ultra_compact" else (2 if tier == "xlarge" else 1)
    ratio = _font_scale_ratio(font_pt)
    extra = 4 if ratio >= 1.30 else (2 if ratio >= 1.12 else 0)
    return {
        role: vals[idx] + extra
        for role, vals in TOUCH_MIN.items()
    }


def build_css(tier: str, font_pt: int = DEFAULT_FONT_PT) -> str:
    """Return GTK3 CSS for the given tier and base font size in pt."""
    rules: List[str] = []
    idx = tier_index(tier)

    for role, (selectors, sizes) in FONT_ROLES.items():
        rules.append(f"{_prefixed(selectors)} {{ font-size: {scaled_font_px(sizes[idx], font_pt, role=role)}px; }}")

    touch = touch_min_for(tier, font_pt)
    rules.append(
        f"{_PREFIX}button.afc-quick-btn, {_PREFIX}button.afc-pager-btn, "
        f"{_PREFIX}button.afc-filter-chip, {_PREFIX}button.afc-back-btn, "
        f"{_PREFIX}button.afc-choice-btn "
        f"{{ min-height: {touch['button']}px; min-width: {touch['button']}px; }}"
    )
    # GTK min-height excludes the button borders. Fit five 40 px rows
    # (including the tabs) in the 480x272 panel without a partial last row.
    rules.extend([
        ".afc-lite-root.afc-short-detail button.afc-setting-choice { min-height: 38px; }",
        ".afc-lite-root.afc-short-detail button.afc-settings-tab, "
        ".afc-lite-root.afc-hc.afc-short-detail button.afc-setting-choice { min-height: 36px; }",
    ])
    # Span both icons, including their padding, borders and the 5px gap.
    rules.append(
        f"{_PREFIX}button.afc-bypass-switch.afc-armed {{ min-width: {2 * touch['button'] + 13}px; }}"
    )
    rules.append(
        f"{_PREFIX}button.afc-spool-trigger-btn, {_PREFIX}button.afc-edit-btn "
        f"{{ min-height: {touch['trigger']}px; }}"
    )
    rules.append(f"{_PREFIX}button.afc-action-btn {{ min-height: {touch['action']}px; }}")

    for selector, opacity in TEXT_OPACITY.items():
        rules.append(f"{_PREFIX}{selector} {{ opacity: {opacity}; }}")

    if tier == "ultra_compact":
        card_padding = "2px 4px 2px 3px"
        badge_padding = "2px 4px"
    elif tier in ("compact", "portrait"):
        card_padding = "6px 5px 6px 4px"
        badge_padding = "2px 5px"
    elif tier == "xlarge":
        card_padding = "12px 12px 12px 8px"
        badge_padding = "2px 8px"
    else:
        card_padding = "8px 8px 8px 6px"
        badge_padding = "2px 8px"
    rules.append(f"{_PREFIX}button.afc-lane-card {{ padding: {card_padding}; }}")
    rules.append(f"{_PREFIX}.afc-status-badge {{ padding: {badge_padding}; }}")

    # Compact sizes must share this provider, which takes precedence over style.css.
    rules.extend((
        f"{_PREFIX}button.afc-tight-card {{ padding-left: 1px; padding-right: 1px; }}",
        ".afc-lite-root.afc-short-detail .afc-spool-header button, "
        ".afc-lite-root.afc-short-detail button.afc-filter-chip { min-height: 38px; }",
        f"{_PREFIX}button.afc-title-unit .afc-lane-title {{ font-size: 16px; }}",
        f"{_PREFIX}button.afc-title-unit .afc-lane-unit {{ font-size: {MIN_FONT_PX}px; }}",
        f"{_PREFIX}button.afc-tight-card .afc-status-badge "
        f"{{ font-size: {MIN_FONT_PX}px; padding: 2px 1px; }}",
        f"{_PREFIX}button.afc-tight-card.afc-card-empty .afc-lane-material "
        f"{{ font-size: {MIN_FONT_PX}px; }}",
        f"{_PREFIX}.afc-overview-header.afc-narrow .afc-header-text, "
        f".afc-lite-root.afc-narrow .afc-spool-header .afc-header-text "
        f"{{ font-size: {MIN_FONT_PX}px; }}",
        f"{_PREFIX}.afc-overview-header.afc-narrow button, "
        f".afc-lite-root.afc-narrow .afc-spool-header button "
        f"{{ font-size: {MIN_FONT_PX}px; min-width: 38px; }}",
        f"{_PREFIX}.afc-overview-header.afc-narrow button.afc-bypass-switch.afc-armed "
        f"{{ min-width: 85px; }}",
        f".afc-lite-root.afc-short-detail .afc-detail-subtitle {{ font-size: {MIN_FONT_PX}px; }}",
    ))

    return "\n".join(rules) + "\n"
