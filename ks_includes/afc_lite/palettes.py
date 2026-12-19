"""Color palettes of the KlipperScreen themes AFC Lite targets, plus a WCAG audit.

The GTK stylesheet deliberately inherits theme colors, so these values mirror
what the built-in themes provide. `audit_palette` returns the contrast ratio of
every text/background pair the UI renders; the unit tests require >= 4.5:1
(WCAG AA for normal text) for all of them.
"""

from __future__ import annotations

from typing import Dict, List, Tuple

from ks_includes.afc_lite.afc_data import blend_hex, contrast_ratio
from ks_includes.afc_lite.css_builder import TEXT_OPACITY

AA_NORMAL_TEXT = 4.5

THEME_PALETTES: Dict[str, Dict[str, str]] = {
    "material-dark":   {"bg": "#121212", "btn": "#1E1E1E", "text": "#F5F5F5", "muted": "#A8A8A8"},
    "material-darker": {"bg": "#000000", "btn": "#141414", "text": "#FFFFFF", "muted": "#9E9E9E"},
    "z-bolt":          {"bg": "#000000", "btn": "#262626", "text": "#FFFFFF", "muted": "#BDBDBD"},
    "material-light":  {"bg": "#EFEFEF", "btn": "#FFFFFF", "text": "#1F1F1F", "muted": "#616161"},
}

# Fixed semantic colors (identical in every theme).
BADGE_COLORS = {
    "loaded": ("#FFFFFF", "#2E7D32"),
    "next": ("#FFFFFF", "#00695C"),
    "error": ("#FFFFFF", "#C62828"),
    "busy": ("#FFFFFF", "#0277BD"),
}
DANGER_BUTTON = ("#FFFFFF", "#C62828")
FILTER_ACTIVE = ("#FFFFFF", "#1976D2")

# Tinted overlays (rgb, alpha) used for card states, badges and notices.
TINTS = {
    "loaded": ("#4CAF50", 0.14),
    "next": ("#009688", 0.16),
    "error": ("#EF5350", 0.14),
    "busy": ("#29B6F6", 0.14),
    "ready_badge": ("#2196F3", 0.20),
    "empty_badge": ("#7F7F7F", 0.18),
    "notice_info": ("#2196F3", 0.15),
    "notice_warn": ("#FF9800", 0.16),
    "notice_error": ("#E53935", 0.18),
    "notice_ok": ("#4CAF50", 0.16),
}

# High-contrast mode: pure black/white with bright state colors.
HIGH_CONTRAST_PAIRS: List[Tuple[str, str, str]] = [
    ("hc text on black", "#FFFFFF", "#000000"),
    ("hc loaded badge", "#000000", "#00E676"),
    ("hc next badge", "#000000", "#1DE9B6"),
    ("hc ready badge", "#000000", "#FFFFFF"),
    ("hc error badge", "#000000", "#FF5252"),
    ("hc busy badge", "#000000", "#40C4FF"),
    ("hc empty badge", "#FFFFFF", "#000000"),
    ("hc primary button", "#000000", "#00E676"),
    ("hc warn button", "#000000", "#FFAB00"),
    ("hc danger button", "#000000", "#FF5252"),
    ("hc bypass action", "#181818", "#FFB340"),
    ("hc bypass arrow", "#FFB340", "#000000"),
]


def _text_at_opacity(text: str, bg: str, opacity: float) -> str:
    return blend_hex(text, bg, opacity)


def audit_palette(name: str) -> List[Tuple[str, float]]:
    """Return [(description, contrast_ratio)] for every rendered text pair."""
    pal = THEME_PALETTES[name]
    card = pal["btn"]
    text = pal["text"]
    results: List[Tuple[str, float]] = []

    def add(label: str, fg: str, bg: str) -> None:
        results.append((label, contrast_ratio(fg, bg)))

    add("text on card", text, card)
    add("text on screen background", text, pal["bg"])
    add("muted text on card", pal["muted"], card)

    # GTK layers the quick button over the tinted overview header.
    header = blend_hex("#7F7F7F", pal["bg"], 0.12)
    quick = blend_hex("#7F7F7F", header, 0.16)
    add("unload arrow and prep checkmark", text, quick)
    add("unload toolhead outline", blend_hex(text, quick, 0.94), quick)

    for selector, opacity in TEXT_OPACITY.items():
        add(f"text {selector} at {opacity}", _text_at_opacity(text, card, opacity), card)

    for state in ("loaded", "next", "error", "busy"):
        tint, alpha = TINTS[state]
        add(f"text on {state} card", text, blend_hex(tint, card, alpha))
        add(f"muted on {state} card", pal["muted"], blend_hex(tint, card, alpha))

    tint, alpha = TINTS["ready_badge"]
    add("ready badge", text, blend_hex(tint, card, alpha))
    tint, alpha = TINTS["empty_badge"]
    add("empty badge", pal["muted"], blend_hex(tint, card, alpha))

    for key in ("notice_info", "notice_warn", "notice_error", "notice_ok"):
        tint, alpha = TINTS[key]
        add(key, text, blend_hex(tint, pal["bg"], alpha))

    for state, (fg, bg) in BADGE_COLORS.items():
        add(f"{state} badge", fg, bg)
    add("danger button", *DANGER_BUTTON)
    add("bypass button and edit action", "#181818", "#FFB340")
    add("pressed bypass edit action", "#181818", "#FFCA77")
    add("bypass title", "#FFFFFF", "#222428")
    add("bypass caption", "#C7CBD1", "#222428")
    add("bypass arrow", "#FFB340", "#222428")
    add("active filter chip", *FILTER_ACTIVE)
    return results


def audit_high_contrast() -> List[Tuple[str, float]]:
    return [(label, contrast_ratio(fg, bg)) for label, fg, bg in HIGH_CONTRAST_PAIRS]
