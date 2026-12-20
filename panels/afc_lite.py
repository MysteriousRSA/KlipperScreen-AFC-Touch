"""AFC Lite — Simplified, accessible AFC panel for KlipperScreen.

Designed for small touchscreens (4.3" 480x272, 480x400, 800x480, 480x800) and
users with low vision: minimum 14px text, 100/125/150% text scaling, high
contrast mode, shape+text status badges, color names, two-tap safety guards,
Spoolman picker, and keyboard-free manual color/material editing.
"""

from __future__ import annotations

import logging
import math
import os
import re
import threading
import time
from dataclasses import dataclass, replace
from typing import Any, Dict, List, Optional, Tuple

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GLib, Gtk, Pango  # noqa: E402

try:
    import cairo  # type: ignore
except ImportError:  # pragma: no cover - headless stub tests
    cairo = None

from ks_includes.screen_panel import ScreenPanel  # noqa: E402
from ks_includes.afc_lite import afc_data  # noqa: E402
from ks_includes.afc_lite.afc_data import (  # noqa: E402
    AFCState,
    LaneInfo,
    PHYSICAL_BYPASS,
    TOOLHEAD_SWITCH,
    VIRTUAL_BYPASS,
    STATUS_BUSY,
    STATUS_EMPTY,
    STATUS_ERROR,
    gcode_eject_lane,
    gcode_load_lane,
    gcode_preheat,
    gcode_preheat_bed,
    gcode_prep,
    gcode_reset,
    gcode_select_tool,
    gcode_set_color,
    gcode_set_material,
    gcode_set_runout,
    gcode_set_spool_temp,
    gcode_set_weight,
    gcode_toolhead_smart,
    gcode_unload_tool,
    gcode_unselect_tool,
    gcode_virtual_bypass,
    hex_to_rgb_float,
    is_dark_color,
    is_very_light_color,
    parse_afc_state,
)
from ks_includes.afc_lite.config_csv import (  # noqa: E402
    append_brand_csv,
    ensure_config_csvs,
    load_brands_csv,
    load_colors_csv,
    load_materials_csv,
)
from ks_includes.afc_lite.css_builder import build_css  # noqa: E402
from ks_includes.afc_lite.layout_math import LayoutSpec, compute_layout  # noqa: E402
from ks_includes.afc_lite.maintenance import Maintenance  # noqa: E402
from ks_includes.afc_lite.value_editor import ValueEditor  # noqa: E402
from ks_includes.afc_lite.spool_art import (  # noqa: E402
    SPIN_INTERVAL_MS,
    TOOLHEAD_BODY_RECT,
    TOOLHEAD_LED_RECT,
    TOOLHEAD_NOZZLE_POLY,
    TOOLHEAD_VIEW_H,
    TOOLHEAD_VIEW_W,
    TOOLHEAD_WINDOW_RECT,
    advance_phase,
    ams_spool_geometry,
    fill_fraction,
    mix_rgb,
)
from ks_includes.afc_lite.presets import (  # noqa: E402
    COLOR_PRESETS,
    MATERIAL_DENSITIES,
    WEIGHT_PRESETS,
    default_temps_for_material,
    ordered_brands,
    ordered_materials,
    top_brand_choices,
    top_material_choices,
)
from ks_includes.afc_lite.settings import (  # noqa: E402
    STANDBY_MAX,
    STANDBY_MIN,
    UNLOAD_MODES,
    VALID_ANIMATIONS,
    VALID_FONT_PTS,
    VALID_ICON_STYLES,
    VALID_LAYOUTS,
    UiSettings,
    add_custom_brand,
    ensure_settings_file,
    load_settings,
    push_recent_brand,
    push_recent_material,
    push_recent_spool,
    save_settings,
)
from ks_includes.afc_lite.spoolman_data import (  # noqa: E402
    SpoolInfo,
    build_filament_payload,
    build_spool_payload,
    build_vendor_payload,
    extract_created_id,
    extract_materials,
    find_matching_filament_id,
    find_matching_vendor_id,
    gcode_clear_spool_id,
    gcode_set_spool_id,
    map_spools_to_lanes,
    parse_spoolman_spools,
    select_spools,
)

_STATIC_CSS_LOADED = False


def _ensure_static_css_loaded() -> None:
    """Load the base AFC Lite structural stylesheet once."""
    global _STATIC_CSS_LOADED
    if _STATIC_CSS_LOADED:
        return

    css_path = os.path.join(os.path.dirname(os.path.abspath(afc_data.__file__)), "style.css")
    if not os.path.isfile(css_path):
        logging.warning("AFC Lite stylesheet not found at %s", css_path)
        return

    try:
        provider = Gtk.CssProvider()
        provider.load_from_path(css_path)
        screen = Gdk.Screen.get_default()
        if screen is not None:
            Gtk.StyleContext.add_provider_for_screen(
                screen,
                provider,
                Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
            )
            _STATIC_CSS_LOADED = True
    except Exception as exc:
        logging.error("Failed to load AFC Lite CSS: %s", exc)


class _SpoolSwatch(Gtk.DrawingArea):
    """Cairo-rendered Bambu-AMS-style 3D standing filament spool & PTFE feed graphic.

    Draws a top PTFE feed tube + feeder collar with LED dot, left/right dark
    spool flanges on AMS support rollers, an inner core visible when partially
    empty, and a 3D cylindrical filament roll whose windings scroll and feed
    chevrons move while the lane is busy (when animations are enabled).
    """

    # Set by the panel from the Slide Animations setting (Off / Auto / On).
    animations_enabled: bool = False
    icon_style: str = "spool"

    def __init__(self, size: int = 32, show_feed: bool = False) -> None:
        super().__init__()
        self._hex_color = afc_data.DEFAULT_SPOOL_COLOR
        self._dimmed = False
        self._active = False
        self._fill = 1.0
        self._spinning = False
        self._show_feed = show_feed
        self._is_standalone = False
        self._rotation = 0.0
        self._timer_id: Optional[int] = None
        self._last_tick = 0.0
        self._size = size
        self._base_rgb: Tuple[float, float, float] = (0.5, 0.5, 0.5)
        self._grad_stops: Tuple[
            Tuple[float, float, float],
            Tuple[float, float, float],
            Tuple[float, float, float],
        ] = ((0.4, 0.4, 0.4), (0.6, 0.6, 0.6), (0.3, 0.3, 0.3))
        self._outline_rgba: Tuple[float, float, float, float] = (1.0, 1.0, 1.0, 0.22)
        self._winding_rgba: Tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.16)
        self._cached_geo_key: Optional[Tuple[Any, ...]] = None
        self._cached_geo: Any = None
        self._refresh_shade_cache()
        self._set_widget_size(size)
        self.set_valign(Gtk.Align.CENTER)
        self.set_halign(Gtk.Align.CENTER)
        self.connect("draw", self._on_draw)
        self.connect("map", self._on_map)
        self.connect("unmap", self._on_unmap)
        self.connect("destroy", self._on_unmap)

    def _set_widget_size(self, size: int) -> None:
        if self._show_feed and size >= 34:
            self.set_size_request(int(round(size * 0.96)), int(round(size * 1.18)))
        else:
            self.set_size_request(size, size)

    def set_swatch(
        self,
        hex_color: str,
        dimmed: bool = False,
        active: bool = False,
        fill: Optional[float] = None,
        spinning: bool = False,
        show_feed: Optional[bool] = None,
        is_standalone: Optional[bool] = None,
    ) -> None:
        new_fill = 1.0 if fill is None else max(0.0, min(1.0, float(fill)))
        new_feed = self._show_feed if show_feed is None else bool(show_feed)
        new_standalone = self._is_standalone if is_standalone is None else bool(is_standalone)
        changed = not (
            self._hex_color == hex_color
            and self._dimmed == dimmed
            and self._active == active
            and abs(self._fill - new_fill) < 0.005
            and self._spinning == spinning
            and self._show_feed == new_feed
            and self._is_standalone == new_standalone
        )
        if self._hex_color != hex_color:
            self._hex_color = hex_color
            self._refresh_shade_cache()
        self._dimmed = dimmed
        self._active = active
        self._fill = new_fill
        self._spinning = spinning
        self._is_standalone = new_standalone
        if self._show_feed != new_feed:
            self._show_feed = new_feed
            self._set_widget_size(self._size)
        self._sync_timer()
        if changed:
            self._cached_geo_key = None
            self.queue_draw()

    def _refresh_shade_cache(self) -> None:
        base = hex_to_rgb_float(self._hex_color)
        self._base_rgb = base
        self._grad_stops = (
            mix_rgb(base, (0.0, 0.0, 0.0), 0.26),
            mix_rgb(base, (1.0, 1.0, 1.0), 0.24),
            mix_rgb(base, (0.0, 0.0, 0.0), 0.38),
        )
        dark = is_dark_color(self._hex_color)
        very_light = is_very_light_color(self._hex_color)
        if dark:
            self._outline_rgba = (0.85, 0.88, 0.94, 0.65)
        elif very_light:
            self._outline_rgba = (0.15, 0.18, 0.24, 0.55)
        else:
            self._outline_rgba = (1.0, 1.0, 1.0, 0.22)
        if dark and not very_light:
            self._winding_rgba = (1.0, 1.0, 1.0, 0.13)
        else:
            self._winding_rgba = (0.0, 0.0, 0.0, 0.16)

    def set_diameter(self, size: int) -> None:
        if self._size != size:
            self._size = size
            self._cached_geo_key = None
            self._set_widget_size(size)
            self.queue_draw()

    # -- spin animation ---------------------------------------------------

    def _want_spin(self) -> bool:
        return self._spinning and not self._dimmed and _SpoolSwatch.animations_enabled

    def _sync_timer(self) -> None:
        get_mapped = getattr(self, "get_mapped", None)
        visible = get_mapped() if callable(get_mapped) else True
        if self._want_spin() and visible:
            if self._timer_id is None:
                self._last_tick = time.monotonic()
                self._timer_id = GLib.timeout_add(SPIN_INTERVAL_MS, self._on_spin_tick)
        else:
            self._stop_timer()

    def _stop_timer(self) -> None:
        if self._timer_id is not None:
            GLib.source_remove(self._timer_id)
            self._timer_id = None

    def _on_map(self, *_args) -> None:
        self._sync_timer()

    def _on_unmap(self, *_args) -> None:
        self._stop_timer()

    def _on_spin_tick(self) -> bool:
        if not self._want_spin():
            self._timer_id = None
            return False
        now = time.monotonic()
        self._rotation = advance_phase(self._rotation, (now - self._last_tick) * 1000.0)
        self._last_tick = now
        self.queue_draw()
        return True

    # -- drawing ----------------------------------------------------------

    @staticmethod
    def _background_rgba(widget: Gtk.Widget) -> Tuple[float, float, float, float]:
        parent = widget.get_parent()
        bg_ctx = parent.get_style_context() if parent is not None else widget.get_style_context()
        bg = bg_ctx.get_background_color(Gtk.StateFlags.NORMAL)
        if bg.alpha > 0.15:
            return bg.red, bg.green, bg.blue, 0.96
        return 0.12, 0.12, 0.12, 0.92

    @staticmethod
    def _rounded_rect(cr, x: float, y: float, w: float, h: float, r: float) -> None:
        rr = max(0.0, min(r, w / 2.0, h / 2.0))
        cr.new_sub_path()
        cr.arc(x + w - rr, y + rr, rr, -math.pi / 2.0, 0.0)
        cr.arc(x + w - rr, y + h - rr, rr, 0.0, math.pi / 2.0)
        cr.arc(x + rr, y + h - rr, rr, math.pi / 2.0, math.pi)
        cr.arc(x + rr, y + rr, rr, math.pi, 1.5 * math.pi)
        cr.close_path()

    @staticmethod
    def _trace_poly(cr, points, ox: float, oy: float, scale: float) -> None:
        cr.move_to(ox + points[0][0] * scale, oy + points[0][1] * scale)
        for px, py in points[1:]:
            cr.line_to(ox + px * scale, oy + py * scale)
        cr.close_path()

    def _draw_toolhead(self, cr, w: float, h: float) -> None:
        """Draw a simplified rounded rectangular toolhead showing filament color."""
        empty = self._dimmed
        phase = self._rotation if (self._spinning and not empty) else 0.0
        scale = min(w / TOOLHEAD_VIEW_W, h / TOOLHEAD_VIEW_H)
        ox = (w - TOOLHEAD_VIEW_W * scale) / 2.0
        oy = (h - TOOLHEAD_VIEW_H * scale) / 2.0
        base_rgb = self._base_rgb
        r, g, b = base_rgb
        lw = max(1.0, 1.8 * scale)

        def sx(x: float) -> float:
            return ox + x * scale

        def sy(y: float) -> float:
            return oy + y * scale

        # Active open-front green U-bracket wrap (picked up / on shuttle).
        if self._active and not empty:
            cr.new_sub_path()
            cr.move_to(sx(16.0), sy(28.0))
            cr.line_to(sx(16.0), sy(80.0))
            cr.curve_to(sx(16.0), sy(90.0), sx(21.0), sy(95.0), sx(31.0), sy(95.0))
            cr.line_to(sx(69.0), sy(95.0))
            cr.curve_to(sx(79.0), sy(95.0), sx(84.0), sy(90.0), sx(84.0), sy(80.0))
            cr.line_to(sx(84.0), sy(28.0))
            cr.set_source_rgba(0.13, 0.77, 0.37, 0.92)
            cr.set_line_width(max(2.0, 4.0 * scale))
            cr.set_line_cap(1)   # ROUND
            cr.set_line_join(1)  # ROUND
            cr.stroke()

        # 1. Top PTFE stub and filament strand.
        tube_w = 8.0 * scale
        self._rounded_rect(cr, sx(46.0), sy(2.0), tube_w, 16.0 * scale, tube_w / 2.0)
        cr.set_source_rgba(0.60, 0.65, 0.72, 0.16 if empty else 0.28)
        cr.fill_preserve()
        cr.set_source_rgba(0.72, 0.76, 0.82, 0.32 if empty else 0.55)
        cr.set_line_width(max(0.8, 1.2 * scale))
        cr.stroke()

        if not empty:
            cr.move_to(sx(50.0), sy(3.0))
            cr.line_to(sx(50.0), sy(28.0))
            cr.set_source_rgba(r, g, b, 0.96)
            cr.set_line_width(max(1.8, 4.2 * scale))
            cr.stroke()
            if self._spinning and _SpoolSwatch.animations_enabled:
                cr.set_dash([3.5, 4.5], -phase * 8.0)
                cr.move_to(sx(50.0), sy(3.0))
                cr.line_to(sx(50.0), sy(28.0))
                cr.set_source_rgba(1.0, 1.0, 1.0, 0.78)
                cr.set_line_width(max(1.0, 2.2 * scale))
                cr.stroke()
                cr.set_dash([], 0)

        # 2. Clean rounded rectangular toolhead body.
        bx, by, bw, bh, br = TOOLHEAD_BODY_RECT
        self._rounded_rect(cr, sx(bx), sy(by), bw * scale, bh * scale, br * scale)
        cr.set_source_rgba(0.17, 0.19, 0.24, 0.26 if empty else 0.96)
        cr.fill_preserve()
        if empty:
            cr.set_dash([3.5, 2.5], 0)
        cr.set_source_rgba(0.60, 0.65, 0.73, 0.50 if empty else 0.88)
        cr.set_line_width(lw)
        cr.stroke()
        if empty:
            cr.set_dash([], 0)

        # 3. Brow status LED bar.
        lx, ly, lw_led, lh_led, lr = TOOLHEAD_LED_RECT
        self._rounded_rect(cr, sx(lx), sy(ly), lw_led * scale, lh_led * scale, lr * scale)
        if empty:
            cr.set_source_rgba(0.45, 0.48, 0.54, 0.50)
        elif self._spinning:
            cr.set_source_rgba(0.22, 0.68, 0.98, 0.98)
        elif self._active:
            cr.set_source_rgba(0.18, 0.85, 0.44, 0.98)
        else:
            cr.set_source_rgba(0.90, 0.93, 0.98, 0.88)
        cr.fill()

        # 4. Large clean rectangular filament window (no fill-level gauge).
        wx, wy, ww, wh, wr = TOOLHEAD_WINDOW_RECT
        self._rounded_rect(cr, sx(wx), sy(wy), ww * scale, wh * scale, wr * scale)
        if empty:
            cr.set_source_rgba(0.32, 0.35, 0.40, 0.18)
            cr.fill_preserve()
            cr.set_dash([3.0, 2.5], 0)
            cr.set_source_rgba(0.55, 0.60, 0.66, 0.40)
            cr.set_line_width(max(0.8, 1.3 * scale))
            cr.stroke()
            cr.set_dash([], 0)
        else:
            if cairo is not None:
                _top_c, hi_c, bot_c = self._grad_stops
                pat = cairo.LinearGradient(0.0, sy(wy), 0.0, sy(wy + wh))
                pat.add_color_stop_rgba(0.0, *hi_c, 1.0)
                pat.add_color_stop_rgba(0.55, *base_rgb, 1.0)
                pat.add_color_stop_rgba(1.0, *bot_c, 1.0)
                cr.set_source(pat)
            else:
                cr.set_source_rgba(r, g, b, 1.0)
            cr.fill_preserve()
            cr.set_source_rgba(*self._outline_rgba)
            cr.set_line_width(max(0.9, 1.4 * scale))
            cr.stroke()

        # 5. Minimal tapered brass nozzle + filament tip bead.
        self._trace_poly(cr, TOOLHEAD_NOZZLE_POLY, ox, oy, scale)
        if empty:
            cr.set_source_rgba(0.32, 0.35, 0.40, 0.30)
        else:
            cr.set_source_rgba(0.76, 0.63, 0.34, 0.96)
        cr.fill_preserve()
        cr.set_source_rgba(0.58, 0.62, 0.70, 0.45 if empty else 0.82)
        cr.set_line_width(max(0.8, 1.3 * scale))
        cr.stroke()
        if not empty:
            cr.arc(sx(50.0), sy(109.0), max(1.6, 3.0 * scale), 0.0, 2.0 * math.pi)
            cr.set_source_rgba(r, g, b, 0.98)
            cr.fill()

    def _on_draw(self, widget: Gtk.Widget, cr) -> bool:
        alloc = widget.get_allocation()
        w, h = float(alloc.width), float(alloc.height)
        empty = self._dimmed
        full_circle = 2.0 * math.pi
        phase = self._rotation if (self._spinning and not empty) else 0.0
        show_feed = getattr(self, "_show_feed", False)
        use_toolhead = (
            _SpoolSwatch.icon_style == "toolhead"
            or (_SpoolSwatch.icon_style == "auto" and getattr(self, "_is_standalone", False))
        )
        if show_feed and use_toolhead:
            self._draw_toolhead(cr, w, h)
            return False
        geo_key = (round(w, 1), round(h, 1), round(self._fill, 3), empty, show_feed, round(phase, 3))
        if geo_key != self._cached_geo_key or self._cached_geo is None:
            self._cached_geo = ams_spool_geometry(
                w,
                h,
                self._fill,
                empty=empty,
                show_feed=show_feed,
                phase=phase,
            )
            self._cached_geo_key = geo_key
        geo = self._cached_geo
        base_rgb = self._base_rgb
        r, g, b = base_rgb
        cx = w / 2.0

        # Active loaded halo around spool bay.
        if self._active and not empty:
            self._rounded_rect(
                cr,
                geo.spool_x - 2.0,
                geo.spool_y - 2.0,
                geo.spool_w + 4.0,
                geo.spool_h + 4.0,
                min(8.0, geo.flange_w + 2.0),
            )
            cr.set_source_rgba(0.13, 0.77, 0.37, 0.90)
            cr.set_line_width(2.0)
            cr.stroke()

        # 1. Optional PTFE feed tube, feeder collar, LED, and filament path.
        if geo.show_feed:
            tube_w = max(4.0, min(8.0, geo.feeder_w * 0.28))
            tube_h = max(2.0, geo.feeder_y - geo.tube_top_y)
            self._rounded_rect(cr, cx - tube_w / 2.0, geo.tube_top_y, tube_w, tube_h, tube_w / 2.0)
            cr.set_source_rgba(0.60, 0.65, 0.72, 0.16 if empty else 0.28)
            cr.fill_preserve()
            cr.set_source_rgba(0.72, 0.76, 0.82, 0.32 if empty else 0.55)
            cr.set_line_width(1.0)
            cr.stroke()

            if not empty:
                strand_w = max(1.8, tube_w * 0.45)
                if self._active or self._spinning:
                    # Continuous colored filament strand up through the PTFE tube.
                    cr.move_to(cx, geo.filament_y + 1.0)
                    cr.line_to(cx, geo.tube_top_y + 1.0)
                    cr.set_source_rgba(r, g, b, 0.95)
                    cr.set_line_width(strand_w)
                    cr.stroke()
                    if self._spinning and _SpoolSwatch.animations_enabled:
                        # Moving bright feed pulses traveling upward toward nozzle.
                        cr.set_dash([3.5, 4.5], -phase * 8.0)
                        cr.move_to(cx, geo.feeder_y)
                        cr.line_to(cx, geo.tube_top_y + 1.0)
                        cr.set_source_rgba(1.0, 1.0, 1.0, 0.75)
                        cr.set_line_width(max(1.2, strand_w * 0.65))
                        cr.stroke()
                        cr.set_dash([], 0)
                else:
                    # Ready spool parked at the feeder entry.
                    cr.move_to(cx, geo.filament_y + 1.0)
                    cr.line_to(cx, geo.feeder_y + geo.feeder_h * 0.45)
                    cr.set_source_rgba(r, g, b, 0.95)
                    cr.set_line_width(strand_w)
                    cr.stroke()

            # Feeder funnel housing.
            self._rounded_rect(
                cr,
                cx - geo.feeder_w / 2.0,
                geo.feeder_y,
                geo.feeder_w,
                geo.feeder_h,
                2.5,
            )
            cr.set_source_rgba(0.24, 0.27, 0.32, 0.95 if not empty else 0.50)
            cr.fill_preserve()
            cr.set_source_rgba(0.55, 0.60, 0.68, 0.75 if not empty else 0.40)
            cr.set_line_width(1.0)
            cr.stroke()

            # Feeder status LED dot.
            led_r = max(1.6, min(2.8, geo.feeder_h * 0.28))
            cr.arc(cx, geo.feeder_y + geo.feeder_h / 2.0, led_r, 0, full_circle)
            if empty:
                cr.set_source_rgba(0.45, 0.48, 0.54, 0.60)
            elif self._spinning:
                cr.set_source_rgba(0.22, 0.68, 0.98, 0.98)
            elif self._active:
                cr.set_source_rgba(0.18, 0.85, 0.44, 0.98)
            else:
                cr.set_source_rgba(0.88, 0.92, 0.98, 0.90)
            cr.fill()

        # 2. Inner core (visible above/below partial filament or inside empty bay).
        self._rounded_rect(cr, geo.body_x, geo.core_y, geo.body_w, geo.core_h, 3.0)
        if empty:
            cr.set_source_rgba(0.32, 0.35, 0.40, 0.22)
            cr.fill_preserve()
            cr.set_dash([3.0, 2.5], 0)
            cr.set_source_rgba(0.55, 0.60, 0.66, 0.45)
            cr.set_line_width(1.0)
            cr.stroke()
            cr.set_dash([], 0)
        else:
            cr.set_source_rgba(0.30, 0.33, 0.38, 0.92)
            cr.fill_preserve()
            cr.set_source_rgba(0.50, 0.54, 0.60, 0.55)
            cr.set_line_width(1.0)
            cr.stroke()

        # 3. 3D cylindrical filament roll between flanges.
        if geo.has_filament:
            fil_r = max(2.5, min(6.0, geo.body_w * 0.14))
            self._rounded_rect(
                cr,
                geo.body_x + 0.6,
                geo.filament_y,
                max(2.0, geo.body_w - 1.2),
                geo.filament_h,
                fil_r,
            )
            if cairo is not None:
                top_c, hi_c, bot_c = self._grad_stops
                pat = cairo.LinearGradient(0.0, geo.filament_y, 0.0, geo.filament_y + geo.filament_h)
                pat.add_color_stop_rgba(0.0, *top_c, 1.0)
                pat.add_color_stop_rgba(0.28, *hi_c, 1.0)
                pat.add_color_stop_rgba(0.60, *base_rgb, 1.0)
                pat.add_color_stop_rgba(1.0, *bot_c, 1.0)
                cr.set_source(pat)
            else:
                cr.set_source_rgba(r, g, b, 1.0)
            cr.fill_preserve()

            cr.set_source_rgba(*self._outline_rgba)
            cr.set_line_width(1.0)
            cr.stroke()

            # Curved horizontal winding lines (scroll vertically when busy).
            if geo.winding_ys:
                cr.set_source_rgba(*self._winding_rgba)
                cr.set_line_width(0.85)
                x1 = geo.body_x + 2.0
                x2 = geo.body_x + geo.body_w - 2.0
                for wy in geo.winding_ys:
                    cr.move_to(x1, wy)
                    cr.line_to(x2, wy)
                    cr.stroke()

            # Side shadows right inside left/right spool flanges for depth.
            shadow_w = min(3.0, geo.body_w * 0.12)
            cr.rectangle(geo.body_x + 0.6, geo.filament_y + 2.0, shadow_w, max(0.0, geo.filament_h - 4.0))
            cr.rectangle(
                geo.body_x + geo.body_w - 0.6 - shadow_w,
                geo.filament_y + 2.0,
                shadow_w,
                max(0.0, geo.filament_h - 4.0),
            )
            cr.set_source_rgba(0.0, 0.0, 0.0, 0.22)
            cr.fill()

        # 4. Left & right Bambu spool flanges (dashed when empty).
        right_flange_x = geo.spool_x + geo.spool_w - geo.flange_w
        flange_rad = min(4.0, geo.flange_w * 0.55)
        for fx in (geo.spool_x, right_flange_x):
            self._rounded_rect(cr, fx, geo.spool_y, geo.flange_w, geo.spool_h, flange_rad)
            cr.set_source_rgba(0.24, 0.27, 0.32, 0.28 if empty else 0.94)
            cr.fill_preserve()
            if empty:
                cr.set_dash([3.0, 2.5], 0)
            cr.set_source_rgba(0.60, 0.64, 0.72, 0.50 if empty else 0.85)
            cr.set_line_width(1.1)
            cr.stroke()
            if empty:
                cr.set_dash([], 0)

        return False


class _AccentBar(Gtk.DrawingArea):
    """Left-edge rounded filament color strip for instant lane recognition."""

    def __init__(self, width: int = 6) -> None:
        super().__init__()
        self._hex_color = afc_data.DEFAULT_SPOOL_COLOR
        self._dimmed = False
        self.set_size_request(width, -1)
        self.set_vexpand(True)
        self.connect("draw", self._on_draw)

    def set_color(self, hex_color: str, dimmed: bool = False) -> None:
        if self._hex_color == hex_color and self._dimmed == dimmed:
            return
        self._hex_color = hex_color
        self._dimmed = dimmed
        self.queue_draw()

    def _on_draw(self, widget: Gtk.Widget, cr) -> bool:
        alloc = widget.get_allocation()
        w = max(2.0, float(alloc.width))
        h = max(4.0, float(alloc.height))
        rad = min(w / 2.0, 3.0)
        r, g, b = hex_to_rgb_float(self._hex_color)
        alpha = 0.32 if self._dimmed else 0.95

        cr.new_sub_path()
        cr.arc(w - rad, rad, rad, -math.pi / 2.0, 0)
        cr.arc(w - rad, h - rad, rad, 0, math.pi / 2.0)
        cr.arc(rad, h - rad, rad, math.pi / 2.0, math.pi)
        cr.arc(rad, rad, rad, math.pi, 3.0 * math.pi / 2.0)
        cr.close_path()
        cr.set_source_rgba(r, g, b, alpha)
        cr.fill()
        return False


class _StatusDot(Gtk.DrawingArea):
    """Small circular color dot used in the top status strip."""

    def __init__(self, size: int = 12) -> None:
        super().__init__()
        self._hex_color = afc_data.DEFAULT_SPOOL_COLOR
        self.set_size_request(size, size)
        self.set_valign(Gtk.Align.CENTER)
        self.connect("draw", self._on_draw)

    def set_color(self, hex_color: str) -> None:
        if self._hex_color != hex_color:
            self._hex_color = hex_color
            self.queue_draw()

    def _on_draw(self, widget: Gtk.Widget, cr) -> bool:
        alloc = widget.get_allocation()
        cx, cy = alloc.width / 2.0, alloc.height / 2.0
        radius = max(3.0, (min(alloc.width, alloc.height) / 2.0) - 1.0)
        r, g, b = hex_to_rgb_float(self._hex_color)
        cr.arc(cx, cy, radius, 0, 2.0 * math.pi)
        cr.set_source_rgb(r, g, b)
        cr.fill_preserve()
        cr.set_source_rgba(1.0, 1.0, 1.0, 0.4)
        cr.set_line_width(1.0)
        cr.stroke()
        return False


class _ActionIcon(Gtk.DrawingArea):
    """Vector icons for the overview and touch action tiles."""

    _DEFAULT_HEX = {
        "edit": "#181818",
        "load": "#4CAF50",
        "unload": "#FB8C00",
        "eject": "#2196F3",
        "reset": "#EF5350",
        "prep": "#4CAF50",
    }

    def __init__(self, kind: str = "load", size: int = 44, *, symbolic: bool = False) -> None:
        super().__init__()
        self.kind = kind
        self._symbolic = symbolic
        self._hex = self._DEFAULT_HEX.get(kind, "#2196F3")
        self._size = size
        self.set_size_request(size, size)
        self.set_valign(Gtk.Align.CENTER)
        self.set_halign(Gtk.Align.CENTER)
        self.connect("draw", self._on_draw)

    def set_kind(self, kind: str, accent_hex: Optional[str] = None) -> None:
        new_hex = accent_hex or self._DEFAULT_HEX.get(kind, "#2196F3")
        if self.kind != kind or self._hex != new_hex:
            self.kind = kind
            self._hex = new_hex
            self.queue_draw()

    def set_icon_size(self, size: int) -> None:
        if size != self._size:
            self._size = size
            self.set_size_request(size, size)
            self.queue_draw()

    def _on_draw(self, widget: Gtk.Widget, cr) -> bool:
        alloc = widget.get_allocation()
        s = max(16.0, float(min(alloc.width, alloc.height)))
        ox = (alloc.width - s) / 2.0
        oy = (alloc.height - s) / 2.0

        cr.save()
        cr.translate(ox, oy)
        cr.scale(s / 24.0, s / 24.0)
        if cairo is not None and hasattr(cairo, "LINE_CAP_ROUND"):
            cr.set_line_cap(cairo.LINE_CAP_ROUND)
            cr.set_line_join(cairo.LINE_JOIN_ROUND)

        if self._symbolic or self.kind == "bypass":
            fg = widget.get_style_context().get_color(Gtk.StateFlags.NORMAL)
            r, g, b = fg.red, fg.green, fg.blue
        else:
            r, g, b = hex_to_rgb_float(self._hex)
        # Small toolbar symbols use the theme foreground for the whole toolhead.
        nr, ng, nb = (r, g, b) if self._symbolic else (0.58, 0.64, 0.72)

        if self.kind == "bypass":
            # The straight path recedes behind the diverging arrow.
            cr.set_line_width(2.3)
            cr.set_source_rgba(r, g, b, 0.55)
            cr.move_to(7, 3)
            cr.line_to(7, 15)
            cr.stroke()
            cr.set_source_rgba(r, g, b, 1.0)
            cr.move_to(7, 21)
            cr.line_to(7, 17)
            cr.curve_to(7, 15, 8, 13, 10, 11)
            cr.line_to(19, 3)
            cr.move_to(12, 3)
            cr.line_to(19, 3)
            cr.line_to(19, 10)
            cr.stroke()
        elif self.kind == "edit":
            cr.set_source_rgba(r, g, b, 1.0)
            cr.set_line_width(2)
            cr.move_to(3, 21)
            cr.line_to(4, 16)
            cr.line_to(17, 3)
            cr.line_to(21, 7)
            cr.line_to(8, 20)
            cr.close_path()
            cr.move_to(14, 6)
            cr.line_to(18, 10)
            cr.stroke()
        elif self.kind in ("load", "unload"):
            # Generic 3D printer toolhead block + fan grille + brass/steel nozzle below
            # Carriage body (x=5.5..18.5, y=10.5..17.5)
            cr.new_sub_path()
            cr.arc(17.0, 12.0, 1.5, -math.pi / 2.0, 0)
            cr.arc(17.0, 16.0, 1.5, 0, math.pi / 2.0)
            cr.arc(7.0, 16.0, 1.5, math.pi / 2.0, math.pi)
            cr.arc(7.0, 12.0, 1.5, math.pi, 3.0 * math.pi / 2.0)
            cr.close_path()
            cr.set_source_rgba(nr, ng, nb, 0.24)
            cr.fill_preserve()
            cr.set_source_rgba(nr, ng, nb, 0.94)
            cr.set_line_width(1.5)
            cr.stroke()

            # Center cooling fan ring
            cr.arc(12.0, 14.0, 2.0, 0.0, 2.0 * math.pi)
            cr.set_source_rgba(nr, ng, nb, 0.78)
            cr.set_line_width(1.2)
            cr.stroke()

            # Tapered nozzle tip below carriage (y=17.5..21.8)
            cr.move_to(9.8, 17.5)
            cr.line_to(14.2, 17.5)
            cr.line_to(12.8, 21.8)
            cr.line_to(11.2, 21.8)
            cr.close_path()
            cr.set_source_rgba(nr, ng, nb, 0.40)
            cr.fill_preserve()
            cr.set_source_rgba(nr, ng, nb, 0.94)
            cr.set_line_width(1.4)
            cr.stroke()

            # Filament feed/retract arrow at top of toolhead
            cr.set_source_rgba(r, g, b, 1.0)
            if self.kind == "load":
                cr.set_line_width(2.4)
                cr.move_to(12.0, 1.8)
                cr.line_to(12.0, 7.6)
                cr.stroke()
                cr.move_to(8.0, 5.4)
                cr.line_to(12.0, 9.6)
                cr.line_to(16.0, 5.4)
                cr.close_path()
                cr.fill()
            else:
                cr.set_line_width(2.4)
                cr.move_to(12.0, 9.4)
                cr.line_to(12.0, 3.8)
                cr.stroke()
                cr.move_to(8.0, 5.8)
                cr.line_to(12.0, 1.6)
                cr.line_to(16.0, 5.8)
                cr.close_path()
                cr.fill()
        elif self.kind == "eject":
            # Filament spool silhouette with upward eject arrow emerging above
            # Left & right spool flanges
            for fx in (4.5, 16.9):
                cr.new_sub_path()
                cr.arc(fx + 1.7, 12.2, 0.9, -math.pi / 2.0, 0)
                cr.arc(fx + 1.7, 20.6, 0.9, 0, math.pi / 2.0)
                cr.arc(fx + 0.9, 20.6, 0.9, math.pi / 2.0, math.pi)
                cr.arc(fx + 0.9, 12.2, 0.9, math.pi, 3.0 * math.pi / 2.0)
                cr.close_path()
                cr.set_source_rgba(nr, ng, nb, 0.34)
                cr.fill_preserve()
                cr.set_source_rgba(nr, ng, nb, 0.94)
                cr.set_line_width(1.3)
                cr.stroke()

            # Spool filament roll between flanges
            cr.rectangle(7.2, 13.0, 9.6, 7.0)
            cr.set_source_rgba(r, g, b, 0.28)
            cr.fill_preserve()
            cr.set_source_rgba(r, g, b, 0.92)
            cr.set_line_width(1.3)
            cr.stroke()
            cr.set_line_width(1.0)
            cr.move_to(7.5, 15.3)
            cr.line_to(16.5, 15.3)
            cr.move_to(7.5, 17.7)
            cr.line_to(16.5, 17.7)
            cr.stroke()

            # Upward eject arrow rising out of spool
            cr.set_source_rgba(r, g, b, 1.0)
            cr.set_line_width(2.4)
            cr.move_to(12.0, 12.4)
            cr.line_to(12.0, 4.2)
            cr.stroke()
            cr.move_to(8.0, 6.2)
            cr.line_to(12.0, 1.8)
            cr.line_to(16.0, 6.2)
            cr.close_path()
            cr.fill()
        elif self.kind == "reset":
            cr.set_source_rgba(r, g, b, 1.0)
            cr.set_line_width(2.4)
            cr.arc(12.0, 12.5, 6.8, -math.pi * 0.2, math.pi * 1.45)
            cr.stroke()
            cr.move_to(18.8, 4.5)
            cr.line_to(19.5, 10.2)
            cr.line_to(13.8, 9.5)
            cr.close_path()
            cr.fill()
        else:
            # "prep": circular feed wheel + checkmark
            cr.set_source_rgba(r, g, b, 1.0)
            cr.set_line_width(2.0)
            cr.arc(12.0, 12.0, 8.2, 0.0, 2.0 * math.pi)
            cr.stroke()
            cr.set_line_width(2.4)
            cr.move_to(7.8, 12.2)
            cr.line_to(10.8, 15.2)
            cr.line_to(16.4, 9.0)
            cr.stroke()

        cr.restore()
        return False


class _LaneCard(Gtk.Button):
    """Touch-friendly lane overview card with in-place state updates."""

    _STATUS_CLASSES = (
        "afc-card-loaded",
        "afc-card-next",
        "afc-card-ready",
        "afc-card-empty",
        "afc-card-error",
        "afc-card-busy",
    )
    _BADGE_CLASSES = (
        "afc-badge-loaded",
        "afc-badge-next",
        "afc-badge-ready",
        "afc-badge-empty",
        "afc-badge-error",
        "afc-badge-busy",
    )

    def __init__(self, lane_name: str, layout: LayoutSpec, on_select) -> None:
        super().__init__()
        self.lane_name = lane_name
        self._on_select = on_select

        self.set_hexpand(True)
        self.set_vexpand(True)
        self.set_can_focus(False)
        self.get_style_context().add_class("afc-lane-card")
        self._stack_meta = bool(layout.vertical_cards and layout.rows == 1)
        if layout.vertical_cards:
            self.get_style_context().add_class("afc-card-vertical")
        if self._stack_meta:
            self.get_style_context().add_class("afc-card-lanes")
        if layout.tight_card:
            self.get_style_context().add_class("afc-tight-card")
        self.connect("clicked", self._handle_click)

        narrow_card = layout.tier in ("ultra_compact", "compact", "portrait")
        outer_spacing = (3 if narrow_card else 6) if layout.vertical_cards else 8
        outer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=outer_spacing)
        outer.set_hexpand(True)
        outer.set_vexpand(True)

        bar_width = (3 if narrow_card else 5) if layout.vertical_cards else (4 if layout.compact_header else 6)
        self.accent_bar = _AccentBar(width=bar_width)
        outer.pack_start(self.accent_bar, False, False, 0)

        body_spacing = (
            2
            if (layout.tier == "ultra_compact" or (layout.rows >= 2 and layout.tier in ("compact", "standard")))
            else (4 if (narrow_card or not layout.vertical_cards) else 6)
        )
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=body_spacing)
        body.set_hexpand(True)
        body.set_vexpand(True)
        body.set_valign(Gtk.Align.FILL if layout.vertical_cards else Gtk.Align.CENTER)

        self.swatch = _SpoolSwatch(size=layout.swatch_size, show_feed=True)

        self.name_label = Gtk.Label()
        self.name_label.set_xalign(0.5 if layout.vertical_cards else 0.0)
        self.name_label.set_ellipsize(Pango.EllipsizeMode.END)
        self.name_label.get_style_context().add_class("afc-lane-title")

        self.tool_badge = Gtk.Label()
        self.tool_badge.set_no_show_all(True)
        self.tool_badge.hide()

        title_line = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=5)
        title_line.pack_start(self.name_label, True, True, 0)

        self.meta_line = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL if self._stack_meta else Gtk.Orientation.HORIZONTAL,
            spacing=0 if self._stack_meta else 5,
        )
        if layout.vertical_cards:
            self.meta_line.set_halign(Gtk.Align.CENTER)
        self.material_label = Gtk.Label()
        self.material_label.set_xalign(0.5 if layout.vertical_cards else 0.0)
        self.material_label.set_ellipsize(Pango.EllipsizeMode.END)
        self.material_label.get_style_context().add_class("afc-lane-material")
        self.meta_line.pack_start(self.material_label, False, False, 0)

        self.weight_label = Gtk.Label()
        self.weight_label.set_xalign(0.5 if self._stack_meta else 0.0)
        self.weight_label.get_style_context().add_class("afc-lane-weight")
        self.meta_line.pack_start(self.weight_label, False, False, 0)

        stack_unit = layout.unit_position == "stacked"
        bottom_row = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL if stack_unit else Gtk.Orientation.HORIZONTAL,
            spacing=2 if stack_unit else 6,
        )
        self.status_badge = Gtk.Label()
        self.status_badge.set_xalign(0.5)
        self.status_badge.set_ellipsize(Pango.EllipsizeMode.END)
        if hasattr(self.status_badge, "set_single_line_mode"):
            self.status_badge.set_single_line_mode(True)
        self.status_badge.get_style_context().add_class("afc-status-badge")

        self.unit_label = Gtk.Label()
        self.unit_label.set_xalign(0.5 if stack_unit else 1.0)
        self.unit_label.set_ellipsize(Pango.EllipsizeMode.END)
        self.unit_label.get_style_context().add_class("afc-lane-unit")

        if layout.vertical_cards:
            # Vertical Bambu AMS bay: spool hero on top, slot + material + badge below.
            self.swatch.set_vexpand(True)
            if self._stack_meta:
                self.swatch.set_valign(Gtk.Align.START)
                body.pack_start(self.swatch, True, True, 4)
            else:
                body.pack_start(self.swatch, True, True, 0)
            body.pack_start(title_line, False, False, 0)
            body.pack_start(self.meta_line, False, False, 0)
            self.status_badge.set_hexpand(True)
            if layout.unit_position == "title":
                title_line.pack_end(self.unit_label, False, False, 0)
            elif stack_unit:
                bottom_row.pack_start(self.unit_label, False, False, 0)
            bottom_row.pack_start(self.status_badge, True, True, 0)
            if layout.unit_position == "badge":
                bottom_row.pack_end(self.unit_label, False, False, 0)
            body.pack_start(bottom_row, False, False, 0)
        else:
            top_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            top_row.pack_start(self.swatch, False, False, 0)

            name_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
            name_col.set_hexpand(True)
            name_col.set_valign(Gtk.Align.CENTER)
            name_col.pack_start(title_line, False, False, 0)
            name_col.pack_start(self.meta_line, False, False, 0)
            top_row.pack_start(name_col, True, True, 0)
            body.pack_start(top_row, False, False, 0)

            bottom_row.pack_start(self.status_badge, False, False, 0)
            bottom_row.pack_end(self.unit_label, True, True, 0)
            body.pack_start(bottom_row, False, False, 0)

        outer.pack_start(body, True, True, 0)
        self.add(outer)
        self._last_render_key: Optional[tuple] = None

    def _handle_click(self, _widget: Gtk.Widget) -> None:
        self._on_select(self.lane_name)

    def update_lane(self, lane: LaneInfo, layout: LayoutSpec, show_unit: bool) -> None:
        self.lane_name = lane.name
        dimmed = lane.status == STATUS_EMPTY
        show_w = bool(layout.show_weight and lane.weight_display and not dimmed)
        show_u = bool(show_unit and layout.show_unit_label and (lane.unit or lane.extruder_name))
        unit_text = (lane.unit or lane.extruder_name).replace("_", " ") if show_u else ""
        render_key = (
            lane.name,
            lane.display_name,
            lane.color_hex,
            lane.status,
            lane.is_active,
            lane.on_shuttle,
            lane.is_docked_loaded,
            lane.is_standalone,
            lane.is_next,
            lane.weight_g,
            lane.material_display,
            lane.badge_text,
            unit_text,
            layout.swatch_size,
            show_w,
            show_u,
            _SpoolSwatch.animations_enabled,
            _SpoolSwatch.icon_style,
        )
        if render_key == self._last_render_key:
            return
        self._last_render_key = render_key

        self.accent_bar.set_color(lane.color_hex, dimmed=dimmed)
        self.swatch.set_diameter(layout.swatch_size)
        self.swatch.set_swatch(
            lane.color_hex,
            dimmed=dimmed,
            active=(lane.on_shuttle if (lane.on_shuttle or lane.is_docked_loaded) else lane.is_active),
            fill=fill_fraction(lane.weight_g),
            spinning=(lane.status == STATUS_BUSY),
            is_standalone=lane.is_standalone,
        )

        self.name_label.set_text(lane.display_name)
        self.tool_badge.set_no_show_all(True)
        self.tool_badge.hide()

        self.material_label.set_text(lane.material_display)

        if layout.show_weight and lane.weight_display and not dimmed:
            self.weight_label.set_text(
                lane.weight_display if self._stack_meta else f"· {lane.weight_display}"
            )
            self.weight_label.set_no_show_all(False)
            self.weight_label.show()
        else:
            self.weight_label.set_no_show_all(True)
            self.weight_label.hide()

        self.status_badge.set_text(lane.badge_text)

        if show_u:
            self.unit_label.set_text(unit_text)
            self.unit_label.set_no_show_all(False)
            self.unit_label.show()
        else:
            self.unit_label.set_no_show_all(True)
            self.unit_label.hide()

        visual = lane.visual_state
        card_ctx = self.get_style_context()
        if show_u and layout.unit_position == "title":
            card_ctx.add_class("afc-title-unit")
        else:
            card_ctx.remove_class("afc-title-unit")
        for cls in self._STATUS_CLASSES + ("active",):
            card_ctx.remove_class(cls)
        card_ctx.add_class(f"afc-card-{visual}")
        if lane.is_active:
            card_ctx.add_class("active")

        badge_ctx = self.status_badge.get_style_context()
        for cls in self._BADGE_CLASSES:
            badge_ctx.remove_class(cls)
        badge_ctx.add_class(f"afc-badge-{visual}")


@dataclass(frozen=True)
class _SpoolSubmission:
    session: object
    printer: Any
    socket: Any
    form: object
    lane: LaneInfo
    brand: str
    material: str
    color_name: str
    color_hex: str
    weight: int
    extruder_temp: int
    bed_temp: int


@dataclass
class _UnloadRequest:
    socket: Any
    lane: str
    target: int
    deadline: float
    completed: bool = False
    heater: str = "extruder"


@dataclass
class _AFCCommand:
    socket: Any
    printer: Any
    deadline: float
    acknowledged: bool = False


class Panel(ScreenPanel):
    """Simplified, accessible KlipperScreen panel for AFC."""

    def __init__(self, screen, title, **kwargs) -> None:
        super().__init__(screen, title)
        _ensure_static_css_loaded()

        self._settings: UiSettings = ensure_settings_file()
        ensure_config_csvs(extra_brands=self._settings.custom_brands)
        self._csv_brands: Tuple[str, ...] = ()
        self._csv_materials: Tuple[str, ...] = ()
        self._csv_temps: Dict[str, Tuple[int, int]] = {}
        self._csv_colors: Tuple[Tuple[str, str], ...] = ()
        self._reload_csv_presets()
        self._state: AFCState = AFCState(available=False)
        self._layout: LayoutSpec = compute_layout(
            getattr(self._screen, "width", 800),
            getattr(self._screen, "height", 480),
            4,
            self._settings.font_size,
            self._settings.layout_mode,
        )
        self._current_page: int = self._settings.last_page
        self._selected_lane: Optional[str] = None
        self._hybrid_filter: str = "all"

        self._confirmation: Optional[tuple] = None
        self._confirm_until = 0.0
        self._confirm_timer: Optional[int] = None
        self._pending_insert: Optional[str] = None
        self._session = object()
        self._afc_command: Optional[_AFCCommand] = None
        self._poll_serial = 0
        self._accepted_serial = 0
        self._last_poll: Optional[float] = None
        self._bypass_target: Optional[bool] = None
        self._bypass_deadline = 0.0
        self._bypass_dismissed = False
        self._bypass_seen = False
        self._bypass_ws = None
        self._notified_printing = False
        self._notified_paused = False
        self._poll_ws = None
        self._smart_seen = False
        self._smart_target: Optional[bool] = None
        self._smart_deadline = 0.0
        self._smart_notice = ""
        self._unload_request: Optional[_UnloadRequest] = None
        self._observed_lane: Optional[str] = None
        self._load_target: Optional[int] = None
        self._feedback_timer_id: Optional[int] = None
        self._refresh_timer_id: Optional[int] = None
        self._refresh_follow_timer_id: Optional[int] = None
        self._poll_timer_id: Optional[int] = None
        self._afc_objects: List[str] = []
        self._afc_live_data: Dict[str, Any] = {}
        self._force_sync_once: bool = False
        self._fallback_spools: Dict[str, int] = {}
        self._fallback_poll: Optional[int] = None
        self._manual_refresh = False
        self._panel_active: bool = False
        self._applied_metrics_key: Optional[tuple] = None
        self._refresh_banner: str = ""

        self._grid_signature: Optional[tuple] = None
        self._cards: Dict[str, _LaneCard] = {}

        # Dynamic runtime CSS provider (font scale + touch targets)
        self._dynamic_css_provider: Optional[Gtk.CssProvider] = None
        self._dynamic_css_key: Optional[Tuple[str, int]] = None

        # Spoolman picker & New Spool state
        self._spools: Tuple[SpoolInfo, ...] = ()
        self._spools_loaded: bool = False
        self._spools_loading: bool = False
        self._spools_fetched_at: float = 0.0
        self._spools_error: str = ""
        self._prev_lane_prep: Dict[str, bool] = {}
        self._new_brand: str = "Generic"
        self._edit_brand: str = "Generic"
        self._brands_return_page: str = "new_spool"
        self._last_motion_gcode_ts: float = 0.0
        self._last_spool_resync_ts: Dict[str, float] = {}
        self._new_material: str = "PLA"
        self._new_color_name: str = "White"
        self._new_color_hex: str = "#FFFFFF"
        self._new_weight: int = 1000
        self._new_extruder_temp: int = 210
        self._new_bed_temp: int = 60
        self._edit_extruder_temp: int = 210
        self._edit_bed_temp: int = 60
        self._edit_pending: Dict[str, Tuple[object, float]] = {}
        self._latest_edit = None
        self._spool_changes: Dict[str, Tuple[Optional[int], int]] = {}
        self._submission: Optional[_SpoolSubmission] = None
        self._form_token = object()
        self._created_id: Optional[int] = None
        self._creation_timer: Optional[int] = None
        self._materials_return_page: str = "new_spool"

        self._alloc_width: int = 0
        self._alloc_height: int = 0
        self._relayout_pending: bool = False
        self._root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self._root.set_hexpand(True)
        self._root.set_vexpand(True)
        self._root.get_style_context().add_class("afc-lite-root")
        self._root.connect("size-allocate", self._on_root_size_allocate)

        self._stack = Gtk.Stack()
        self._stack.set_hexpand(True)
        self._stack.set_vexpand(True)
        self._stack.set_homogeneous(False)
        self._apply_stack_transition()

        self._overview_page = self._build_overview_page()
        self._detail_page = self._build_detail_page()
        self._edit_page = self._build_edit_page()
        self._spoolman_page = self._build_spoolman_page()
        self._new_spool_page = self._build_new_spool_page()
        self._brands_page = self._build_brands_page()
        self._add_brand_page = self._build_add_brand_page()
        self._materials_page = self._build_materials_page()
        self._value_editor = ValueEditor(self, _StatusDot(size=32), self._apply_value)
        self._settings_page = self._build_settings_page()
        self._unavailable_page = self._build_unavailable_page()

        self._stack.add_named(self._overview_page, "overview")
        self._stack.add_named(self._detail_page, "detail")
        self._stack.add_named(self._edit_page, "edit")
        self._stack.add_named(self._spoolman_page, "spoolman")
        self._stack.add_named(self._new_spool_page, "new_spool")
        self._stack.add_named(self._brands_page, "brands")
        self._stack.add_named(self._add_brand_page, "add_brand")
        self._stack.add_named(self._materials_page, "materials")
        self._stack.add_named(self._value_editor.page, "value")
        self._stack.add_named(self._settings_page, "settings")
        self._stack.add_named(self._tools.page, "maintenance")
        self._stack.add_named(self._unavailable_page, "unavailable")

        self._root.pack_start(self._stack, True, True, 0)
        self.content.add(self._root)
        self._root.show_all()

    @staticmethod
    def _constrain_scrolled_window(scroll: Gtk.ScrolledWindow, horizontal: bool = False) -> None:
        """Prevent ScrolledWindows from forcing Gtk.Stack/Window larger than the screen."""
        if hasattr(scroll, "set_propagate_natural_width"):
            scroll.set_propagate_natural_width(False)
        if hasattr(scroll, "set_propagate_natural_height"):
            scroll.set_propagate_natural_height(False)
        if horizontal:
            if hasattr(scroll, "set_min_content_width"):
                scroll.set_min_content_width(60)
        else:
            if hasattr(scroll, "set_min_content_height"):
                scroll.set_min_content_height(60)

    @staticmethod
    def _make_section_header(text: str) -> Gtk.Label:
        """Create a single-line ellipsized section header so long text never expands GTK width."""
        lbl = Gtk.Label(label=text)
        lbl.set_xalign(0.0)
        lbl.set_ellipsize(Pango.EllipsizeMode.END)
        lbl.get_style_context().add_class("afc-section-title")
        return lbl

    @staticmethod
    def _configure_single_line_button(btn: Gtk.Button) -> Gtk.Button:
        """Prevent multi-line wrapping inside action/header buttons at large font sizes."""
        child = btn.get_child() if hasattr(btn, "get_child") else None
        if child is not None:
            if hasattr(child, "set_ellipsize"):
                child.set_ellipsize(Pango.EllipsizeMode.END)
            if hasattr(child, "set_single_line_mode"):
                child.set_single_line_mode(True)
        return btn

    @staticmethod
    def _build_action_button(
        label: str, icon_kind: str, on_clicked
    ) -> Tuple[Gtk.Button, Gtk.Box, _ActionIcon, Gtk.Label]:
        """Create a large touch tile containing a centered vector icon and label."""
        btn = Gtk.Button()
        btn.set_can_focus(False)
        btn.set_hexpand(True)
        btn.set_vexpand(True)
        btn.get_style_context().add_class("afc-action-btn")
        btn.connect("clicked", on_clicked)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.set_halign(Gtk.Align.CENTER)
        box.set_valign(Gtk.Align.CENTER)

        icon = _ActionIcon(kind=icon_kind, size=44)
        lbl = Gtk.Label(label=label)
        lbl.set_xalign(0.5)
        lbl.set_ellipsize(Pango.EllipsizeMode.END)
        if hasattr(lbl, "set_single_line_mode"):
            lbl.set_single_line_mode(True)
        lbl.get_style_context().add_class("afc-action-label")

        box.pack_start(icon, False, False, 0)
        box.pack_start(lbl, False, False, 0)
        btn.add(box)
        return btn, box, icon, lbl

    @staticmethod
    def _set_action_button(
        icon: _ActionIcon, label: Gtk.Label, kind: str, text: str, accent_hex: str
    ) -> None:
        icon.set_kind(kind, accent_hex)
        label.set_text(text)

    # ------------------------------------------------------------------
    # UI Construction
    # ------------------------------------------------------------------

    def _build_overview_page(self) -> Gtk.Box:
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        page.set_hexpand(True)
        page.set_vexpand(True)
        page.get_style_context().add_class("afc-page")

        header = self._overview_header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=5)
        header.get_style_context().add_class("afc-header-bar")
        header.get_style_context().add_class("afc-overview-header")
        info = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=5)
        header.pack_start(info, True, True, 0)

        status_group = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        status_group.set_hexpand(True)
        status_group.set_valign(Gtk.Align.CENTER)

        self._header_dot = _StatusDot(size=12)
        status_group.pack_start(self._header_dot, False, False, 0)

        self._header_label = Gtk.Label(label="No Filament Loaded")
        self._header_label.set_xalign(0.0)
        self._header_label.set_ellipsize(Pango.EllipsizeMode.END)
        self._header_label.get_style_context().add_class("afc-header-text")
        status_group.pack_start(self._header_label, True, True, 0)

        info.pack_start(status_group, True, True, 0)

        self._pager_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        self._pager_box.set_valign(Gtk.Align.CENTER)

        self._prev_btn = Gtk.Button(label="◀")
        self._prev_btn.set_can_focus(False)
        self._prev_btn.get_style_context().add_class("afc-pager-btn")
        self._prev_btn.connect("clicked", self._on_prev_page)
        self._pager_box.pack_start(self._prev_btn, False, False, 0)

        self._page_label = Gtk.Label(label="1/1")
        self._page_label.get_style_context().add_class("afc-pager-label")
        self._pager_box.pack_start(self._page_label, False, False, 0)

        self._next_btn = Gtk.Button(label="▶")
        self._next_btn.set_can_focus(False)
        self._next_btn.get_style_context().add_class("afc-pager-btn")
        self._next_btn.connect("clicked", self._on_next_page)
        self._pager_box.pack_start(self._next_btn, False, False, 0)

        info.pack_start(self._pager_box, False, False, 0)

        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=5)
        header.pack_end(actions, False, False, 0)
        self._bypass_btn = Gtk.Button()
        self._bypass_icon = _ActionIcon("bypass", size=26)
        self._bypass_btn.set_always_show_image(True)
        self._bypass_btn.set_can_focus(False)
        self._bypass_btn.set_valign(Gtk.Align.CENTER)
        self._bypass_btn.get_style_context().add_class("afc-quick-btn")
        self._bypass_btn.get_style_context().add_class("afc-header-icon")
        self._bypass_btn.get_style_context().add_class("afc-bypass-switch")
        self._bypass_btn.connect("clicked", self._on_bypass_clicked)
        actions.pack_start(self._bypass_btn, False, False, 0)

        self._settings_btn = Gtk.Button(label="⚙")
        self._settings_btn.set_can_focus(False)
        self._settings_btn.set_valign(Gtk.Align.CENTER)
        self._settings_btn.get_style_context().add_class("afc-pager-btn")
        self._settings_btn.connect("clicked", self._on_open_settings)
        actions.pack_end(self._settings_btn, False, False, 0)

        self._refresh_btn = Gtk.Button(label="↻")
        self._refresh_btn.set_can_focus(False)
        self._refresh_btn.set_valign(Gtk.Align.CENTER)
        self._refresh_btn.get_style_context().add_class("afc-pager-btn")
        self._refresh_btn.connect("clicked", self._on_refresh_all)
        actions.pack_end(self._refresh_btn, False, False, 0)

        self._quick_action_btn = Gtk.Button()
        self._quick_icon = _ActionIcon("prep", size=26, symbolic=True)
        self._quick_action_btn.set_always_show_image(True)
        self._quick_action_btn.set_can_focus(False)
        self._quick_action_btn.set_valign(Gtk.Align.CENTER)
        self._quick_action_btn.get_style_context().add_class("afc-quick-btn")
        self._quick_action_btn.connect("clicked", self._on_quick_action)
        actions.pack_end(self._quick_action_btn, True, True, 0)

        page.pack_start(header, False, False, 0)

        self._hybrid_filter_scroll = Gtk.ScrolledWindow()
        self._hybrid_filter_scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.NEVER)
        self._hybrid_filter_scroll.set_kinetic_scrolling(True)
        self._hybrid_filter_scroll.set_capture_button_press(True)
        self._constrain_scrolled_window(self._hybrid_filter_scroll, horizontal=True)

        self._hybrid_filter_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self._hybrid_filter_row.set_homogeneous(True)
        self._hybrid_filter_row.get_style_context().add_class("afc-filter-bar")
        self._hybrid_filter_btns: Dict[str, Gtk.Button] = {}
        self._hybrid_filter_key: Tuple[Any, ...] = ()
        self._hybrid_filter_scroll.add(self._hybrid_filter_row)
        self._hybrid_filter_scroll.set_no_show_all(True)
        page.pack_start(self._hybrid_filter_scroll, False, False, 0)

        self._grid_scroll = Gtk.ScrolledWindow()
        self._grid_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self._grid_scroll.set_hexpand(True)
        self._grid_scroll.set_vexpand(True)
        self._grid_scroll.set_kinetic_scrolling(True)
        self._grid_scroll.set_capture_button_press(True)
        self._constrain_scrolled_window(self._grid_scroll, horizontal=False)

        self._grid = Gtk.Grid()
        self._grid.set_column_homogeneous(True)
        self._grid.set_row_homogeneous(True)
        self._grid.set_hexpand(True)
        self._grid.set_vexpand(True)
        self._grid_scroll.add(self._grid)
        overlay = Gtk.Overlay()
        overlay.add(self._grid_scroll)
        self._bypass_banner = self._build_bypass_banner()
        overlay.add_overlay(self._bypass_banner)
        page.pack_start(overlay, True, True, 0)

        return page

    def _build_bypass_banner(self) -> Gtk.Button:
        # One touch target, including the status text and the Edit spools area.
        banner = Gtk.Button()
        banner.set_halign(Gtk.Align.CENTER)
        banner.set_valign(Gtk.Align.CENTER)
        banner.get_style_context().add_class("afc-bypass-banner")
        banner.get_accessible().set_name("BYPASS ACTIVE Edit spools")
        banner.connect("clicked", self._on_dismiss_bypass)
        self._bypass_content = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=16)
        banner.add(self._bypass_content)

        status = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        status.set_halign(Gtk.Align.CENTER)
        status.set_valign(Gtk.Align.CENTER)
        arrow = _ActionIcon("bypass", size=32)
        arrow.get_style_context().add_class("afc-bypass-arrow")
        status.pack_start(arrow, False, False, 0)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        for caption, style in (("BYPASS ACTIVE", "afc-bypass-title"), ("Manual feed", "afc-bypass-caption")):
            label = Gtk.Label(label=caption)
            label.set_xalign(0)
            label.get_style_context().add_class(style)
            text.pack_start(label, False, False, 0)
        status.pack_start(text, False, False, 0)
        self._bypass_content.pack_start(status, False, False, 0)

        edit = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        edit.set_valign(Gtk.Align.CENTER)
        edit.get_style_context().add_class("afc-bypass-edit")
        action = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        action.set_halign(Gtk.Align.CENTER)
        action.pack_start(_ActionIcon("edit", size=18), False, False, 0)
        action.pack_start(Gtk.Label(label="Edit spools"), False, False, 0)
        edit.pack_start(action, True, True, 0)
        self._bypass_content.pack_start(edit, False, False, 0)
        return banner

    def _build_detail_page(self) -> Gtk.Box:
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        page.set_hexpand(True)
        page.set_vexpand(True)
        page.get_style_context().add_class("afc-page")

        top_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        top_bar.get_style_context().add_class("afc-detail-header")

        identity = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        identity.set_hexpand(True)
        identity.set_valign(Gtk.Align.CENTER)

        self._detail_swatch = _SpoolSwatch(size=44, show_feed=True)
        identity.pack_start(self._detail_swatch, False, False, 0)

        id_text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        id_text.set_hexpand(True)
        id_text.set_valign(Gtk.Align.CENTER)

        self._detail_title = Gtk.Label(label="Lane 1")
        self._detail_title.set_xalign(0.0)
        self._detail_title.set_ellipsize(Pango.EllipsizeMode.END)
        self._detail_title.get_style_context().add_class("afc-detail-title")
        id_text.pack_start(self._detail_title, False, False, 0)

        self._detail_subtitle = Gtk.Label(label="PLA")
        self._detail_subtitle.set_xalign(0.0)
        self._detail_subtitle.set_line_wrap(True)
        self._detail_subtitle.get_style_context().add_class("afc-detail-subtitle")
        id_text.pack_start(self._detail_subtitle, False, False, 0)

        identity.pack_start(id_text, True, True, 0)

        self._detail_badge = Gtk.Label(label="● READY")
        self._detail_badge.set_valign(Gtk.Align.CENTER)
        self._detail_badge.set_ellipsize(Pango.EllipsizeMode.END)
        if hasattr(self._detail_badge, "set_single_line_mode"):
            self._detail_badge.set_single_line_mode(True)
        self._detail_badge.get_style_context().add_class("afc-status-badge")
        identity.pack_end(self._detail_badge, False, False, 0)

        top_bar.pack_start(identity, True, True, 0)
        page.pack_start(top_bar, False, False, 0)

        detail_scroll = Gtk.ScrolledWindow()
        detail_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        detail_scroll.set_hexpand(True)
        detail_scroll.set_vexpand(True)
        detail_scroll.set_kinetic_scrolling(True)
        detail_scroll.set_capture_button_press(True)
        self._constrain_scrolled_window(detail_scroll, horizontal=False)

        detail_body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        detail_body.set_hexpand(True)
        detail_body.set_vexpand(True)

        self._detail_notice = Gtk.Label()
        self._detail_notice.set_xalign(0.5)
        self._detail_notice.set_line_wrap(True)
        self._detail_notice.get_style_context().add_class("afc-notice-banner")
        detail_body.pack_start(self._detail_notice, False, False, 0)

        self._preheat_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._preheat_row.set_homogeneous(True)
        self._preheat_row.set_hexpand(True)

        self._preheat_btn = Gtk.Button(label="Heat Nozzle to 200°C")
        self._preheat_btn.set_can_focus(False)
        self._preheat_btn.set_hexpand(True)
        self._preheat_btn.get_style_context().add_class("afc-edit-btn")
        self._preheat_btn.get_style_context().add_class("afc-btn-warn")
        self._preheat_btn.get_style_context().add_class("color2")
        self._configure_single_line_button(self._preheat_btn)
        self._preheat_btn.connect("clicked", self._on_preheat_clicked)
        self._preheat_row.pack_start(self._preheat_btn, True, True, 0)

        self._preheat_bed_btn = Gtk.Button(label="Heat Bed to 60°C")
        self._preheat_bed_btn.set_can_focus(False)
        self._preheat_bed_btn.set_hexpand(True)
        self._preheat_bed_btn.get_style_context().add_class("afc-edit-btn")
        self._preheat_bed_btn.get_style_context().add_class("afc-btn-warn")
        self._preheat_bed_btn.get_style_context().add_class("color2")
        self._configure_single_line_button(self._preheat_bed_btn)
        self._preheat_bed_btn.connect("clicked", self._on_preheat_bed_clicked)
        self._preheat_row.pack_start(self._preheat_bed_btn, True, True, 0)

        detail_body.pack_start(self._preheat_row, False, False, 0)

        self._action_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self._action_box.set_homogeneous(True)
        self._action_box.set_hexpand(True)
        self._action_box.set_vexpand(True)

        (
            self._primary_action_btn,
            self._primary_action_box,
            self._primary_action_icon,
            self._primary_action_label,
        ) = self._build_action_button("Load to Toolhead", "load", self._on_primary_lane_action)
        self._primary_action_btn.get_style_context().add_class("afc-btn-primary")
        self._action_box.pack_start(self._primary_action_btn, True, True, 0)

        (
            self._secondary_action_btn,
            self._secondary_action_box,
            self._secondary_action_icon,
            self._secondary_action_label,
        ) = self._build_action_button("Eject Spool", "eject", self._on_secondary_lane_action)
        self._secondary_action_btn.get_style_context().add_class("afc-btn-secondary")
        self._action_box.pack_start(self._secondary_action_btn, True, True, 0)

        detail_body.pack_start(self._action_box, True, True, 0)
        detail_scroll.add(detail_body)
        page.pack_start(detail_scroll, True, True, 0)

        # Bottom utility row: Manual Color/Material Edit + optional Spoolman picker
        self._detail_footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._detail_footer.set_homogeneous(True)
        self._detail_footer.set_hexpand(True)

        self._edit_trigger_btn = Gtk.Button(label="Edit Color / Material")
        self._edit_trigger_btn.set_tooltip_text("Edit Color / Material")
        self._edit_trigger_btn.set_can_focus(False)
        self._edit_trigger_btn.get_style_context().add_class("afc-edit-btn")
        self._edit_trigger_btn.get_style_context().add_class("color1")
        self._configure_single_line_button(self._edit_trigger_btn)
        self._edit_trigger_btn.connect("clicked", self._on_open_edit)
        self._detail_footer.pack_start(self._edit_trigger_btn, True, True, 0)

        self._spool_trigger_btn = Gtk.Button(label="Assign Spool")
        self._spool_trigger_btn.set_can_focus(False)
        self._spool_trigger_btn.get_style_context().add_class("afc-spool-trigger-btn")
        self._spool_trigger_btn.get_style_context().add_class("color1")
        self._configure_single_line_button(self._spool_trigger_btn)
        self._spool_trigger_btn.connect("clicked", self._on_open_spoolman)
        self._detail_footer.pack_start(self._spool_trigger_btn, True, True, 0)

        page.pack_start(self._detail_footer, False, False, 0)
        return page

    def _build_edit_page(self) -> Gtk.Box:
        """Keyboard-free Color & Material preset editor (works without Spoolman)."""
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        page.set_hexpand(True)
        page.set_vexpand(True)
        page.get_style_context().add_class("afc-page")

        top_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        top_bar.get_style_context().add_class("afc-header-bar")

        self._edit_title = Gtk.Label(label="Edit Filament")
        self._edit_title.set_xalign(0.0)
        self._edit_title.set_ellipsize(Pango.EllipsizeMode.END)
        self._edit_title.get_style_context().add_class("afc-header-text")
        top_bar.pack_start(self._edit_title, True, True, 0)

        page.pack_start(top_bar, False, False, 0)

        self._edit_notice = Gtk.Label()
        self._edit_notice.set_xalign(0.5)
        self._edit_notice.set_line_wrap(True)
        self._edit_notice.set_no_show_all(True)
        self._edit_notice.get_style_context().add_class("afc-notice-banner")
        self._edit_notice.get_style_context().add_class("afc-notice-ok")
        page.pack_start(self._edit_notice, False, False, 0)

        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_hexpand(True)
        scroll.set_vexpand(True)
        scroll.set_kinetic_scrolling(True)
        scroll.set_capture_button_press(True)
        self._constrain_scrolled_window(scroll, horizontal=False)

        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        body.set_hexpand(True)

        mat_hdr = Gtk.Label(label="Material")
        mat_hdr.set_xalign(0.0)
        mat_hdr.get_style_context().add_class("afc-section-title")
        body.pack_start(mat_hdr, False, False, 0)

        self._edit_material_grid = Gtk.Grid()
        self._edit_material_grid.set_column_homogeneous(True)
        self._edit_material_grid.set_column_spacing(6)
        self._edit_material_grid.set_row_spacing(6)
        body.pack_start(self._edit_material_grid, False, False, 0)

        col_hdr = Gtk.Label(label="Color")
        col_hdr.set_xalign(0.0)
        col_hdr.get_style_context().add_class("afc-section-title")
        body.pack_start(col_hdr, False, False, 0)

        self._edit_color_grid = Gtk.Grid()
        self._edit_color_grid.set_column_homogeneous(True)
        self._edit_color_grid.set_column_spacing(6)
        self._edit_color_grid.set_row_spacing(6)
        body.pack_start(self._edit_color_grid, False, False, 0)
        self._custom_buttons(body, "edit")

        runout_hdr = self._make_section_header("Runout Backup (Infinite Spool)")
        body.pack_start(runout_hdr, False, False, 0)

        self._edit_runout_grid = Gtk.Grid()
        self._edit_runout_grid.set_column_homogeneous(True)
        self._edit_runout_grid.set_column_spacing(6)
        self._edit_runout_grid.set_row_spacing(6)
        body.pack_start(self._edit_runout_grid, False, False, 0)

        temp_hdr = Gtk.Label(label="Temperatures")
        temp_hdr.set_xalign(0.0)
        temp_hdr.get_style_context().add_class("afc-section-title")
        body.pack_start(temp_hdr, False, False, 0)

        edit_temp_box, self._edit_ext_temp_lbl, self._edit_bed_temp_lbl = self._build_temp_steppers(
            on_step=self._step_edit_temp,
        )
        apply_temps_btn = self._make_choice_button("Apply Temps", active=False)
        apply_temps_btn.get_style_context().add_class("afc-btn-primary")
        apply_temps_btn.get_style_context().add_class("color3")
        apply_temps_btn.connect("clicked", self._on_apply_edit_temps)
        edit_temp_box.pack_start(apply_temps_btn, False, False, 0)
        body.pack_start(edit_temp_box, False, False, 0)

        brand_hdr = Gtk.Label(label="Brand")
        brand_hdr.set_xalign(0.0)
        brand_hdr.get_style_context().add_class("afc-section-title")
        body.pack_start(brand_hdr, False, False, 0)

        self._edit_brand_grid = Gtk.Grid()
        self._edit_brand_grid.set_column_homogeneous(True)
        self._edit_brand_grid.set_column_spacing(6)
        self._edit_brand_grid.set_row_spacing(6)
        body.pack_start(self._edit_brand_grid, False, False, 0)

        scroll.add(body)
        page.pack_start(scroll, True, True, 0)
        return page

    def _build_spoolman_page(self) -> Gtk.Box:
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        page.set_hexpand(True)
        page.set_vexpand(True)
        page.get_style_context().add_class("afc-page")

        top_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        top_bar.get_style_context().add_class("afc-header-bar")
        top_bar.get_style_context().add_class("afc-spool-header")

        self._spool_picker_title = Gtk.Label(label="Pick Spool")
        self._spool_picker_title.set_xalign(0.0)
        self._spool_picker_title.set_ellipsize(Pango.EllipsizeMode.END)
        self._spool_picker_title.get_style_context().add_class("afc-header-text")
        top_bar.pack_start(self._spool_picker_title, True, True, 0)

        self._spool_clear_btn = Gtk.Button(label="Clear")
        self._spool_clear_btn.set_can_focus(False)
        self._spool_clear_btn.get_style_context().add_class("afc-quick-btn")
        self._spool_clear_btn.get_style_context().add_class("afc-quick-warn")
        self._spool_clear_btn.get_style_context().add_class("color2")
        self._spool_clear_btn.connect("clicked", self._on_clear_spool)
        top_bar.pack_end(self._spool_clear_btn, False, False, 0)

        self._spool_refresh_btn = Gtk.Button(label="↻")
        self._spool_refresh_btn.set_can_focus(False)
        self._spool_refresh_btn.get_style_context().add_class("afc-pager-btn")
        self._spool_refresh_btn.connect("clicked", lambda _w: self._fetch_spoolman_spools(force=True))
        top_bar.pack_end(self._spool_refresh_btn, False, False, 0)

        self._spool_new_btn = Gtk.Button(label="+ New")
        self._spool_new_btn.set_can_focus(False)
        self._spool_new_btn.get_style_context().add_class("afc-quick-btn")
        self._spool_new_btn.get_style_context().add_class("color3")
        self._spool_new_btn.connect("clicked", self._on_open_new_spool_from_picker)
        top_bar.pack_end(self._spool_new_btn, False, False, 0)

        page.pack_start(top_bar, False, False, 0)

        self._clear_hint = Gtk.Label()
        self._clear_hint.set_line_wrap(True)
        self._clear_hint.get_style_context().add_class("afc-notice-warn")
        page.pack_start(self._clear_hint, False, False, 0)

        self._filter_scroll = Gtk.ScrolledWindow()
        self._filter_scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.NEVER)
        self._filter_scroll.set_kinetic_scrolling(True)
        self._filter_scroll.set_capture_button_press(True)
        self._constrain_scrolled_window(self._filter_scroll, horizontal=True)

        self._filter_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self._filter_box.get_style_context().add_class("afc-filter-bar")
        self._filter_scroll.add(self._filter_box)
        page.pack_start(self._filter_scroll, False, False, 0)

        self._spool_scroll = Gtk.ScrolledWindow()
        self._spool_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self._spool_scroll.set_hexpand(True)
        self._spool_scroll.set_vexpand(True)
        self._spool_scroll.set_kinetic_scrolling(True)
        self._spool_scroll.set_capture_button_press(True)
        self._constrain_scrolled_window(self._spool_scroll, horizontal=False)
        # Keep Clear's warning and the filter row visible on short displays.
        if hasattr(self._spool_scroll, "set_min_content_height"):
            self._spool_scroll.set_min_content_height(44)

        self._spool_list_grid = Gtk.Grid()
        self._spool_list_grid.set_column_homogeneous(True)
        self._spool_list_grid.set_hexpand(True)
        self._spool_list_grid.set_column_spacing(8)
        self._spool_list_grid.set_row_spacing(6)
        self._spool_scroll.add(self._spool_list_grid)

        page.pack_start(self._spool_scroll, True, True, 0)
        return page

    def _build_new_spool_page(self) -> Gtk.Box:
        """Keyboard-free new spool creator (Brand, Material, Color, Weight + Spoolman sync)."""
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        page.set_hexpand(True)
        page.set_vexpand(True)
        page.get_style_context().add_class("afc-page")

        top_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        top_bar.get_style_context().add_class("afc-header-bar")

        self._new_spool_title = Gtk.Label(label="New Spool")
        self._new_spool_title.set_xalign(0.0)
        self._new_spool_title.set_ellipsize(Pango.EllipsizeMode.END)
        self._new_spool_title.get_style_context().add_class("afc-header-text")
        top_bar.pack_start(self._new_spool_title, True, True, 0)
        page.pack_start(top_bar, False, False, 0)

        self._new_spool_notice = Gtk.Label()
        self._new_spool_notice.set_xalign(0.5)
        self._new_spool_notice.set_line_wrap(True)
        self._new_spool_notice.set_no_show_all(True)
        self._new_spool_notice.get_style_context().add_class("afc-notice-banner")
        page.pack_start(self._new_spool_notice, False, False, 0)

        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_hexpand(True)
        scroll.set_vexpand(True)
        scroll.set_kinetic_scrolling(True)
        scroll.set_capture_button_press(True)
        self._constrain_scrolled_window(scroll, horizontal=False)

        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        body.set_hexpand(True)

        for attr, title in (
            ("_new_brand_grid", "Brand"),
            ("_new_mat_grid", "Material"),
            ("_new_color_grid", "Color"),
            ("_new_weight_grid", "Weight"),
        ):
            hdr = Gtk.Label(label=title)
            hdr.set_xalign(0.0)
            hdr.get_style_context().add_class("afc-section-title")
            body.pack_start(hdr, False, False, 0)

            grid = Gtk.Grid()
            grid.set_column_homogeneous(True)
            grid.set_column_spacing(6)
            grid.set_row_spacing(6)
            setattr(self, attr, grid)
            body.pack_start(grid, False, False, 0)

        self._custom_buttons(body, "new_spool")
        body.pack_start(self._make_section_header("Temperatures"), False, False, 0)

        new_temp_box, self._new_ext_temp_lbl, self._new_bed_temp_lbl = self._build_temp_steppers(
            on_step=self._step_new_temp,
        )
        body.pack_start(new_temp_box, False, False, 0)

        scroll.add(body)
        page.pack_start(scroll, True, True, 0)

        self._new_spool_footer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._new_spool_footer.set_homogeneous(True)
        self._new_spool_footer.set_hexpand(True)

        self._new_lane_only_btn = Gtk.Button(label="Save to Lane")
        self._new_lane_only_btn.set_can_focus(False)
        self._new_lane_only_btn.get_style_context().add_class("afc-edit-btn")
        self._new_lane_only_btn.get_style_context().add_class("color1")
        self._configure_single_line_button(self._new_lane_only_btn)
        self._new_lane_only_btn.connect("clicked", self._on_save_new_spool_lane_only)
        self._new_spool_footer.pack_start(self._new_lane_only_btn, True, True, 0)

        self._new_sync_spoolman_btn = Gtk.Button(label="Save & Sync Spoolman")
        self._new_sync_spoolman_btn.set_can_focus(False)
        self._new_sync_spoolman_btn.get_style_context().add_class("afc-spool-trigger-btn")
        self._new_sync_spoolman_btn.get_style_context().add_class("afc-btn-primary")
        self._new_sync_spoolman_btn.get_style_context().add_class("color3")
        self._configure_single_line_button(self._new_sync_spoolman_btn)
        self._new_sync_spoolman_btn.connect("clicked", self._on_save_new_spool_sync_spoolman)
        self._new_spool_footer.pack_start(self._new_sync_spoolman_btn, True, True, 0)

        page.pack_start(self._new_spool_footer, False, False, 0)
        return page

    def _build_brands_page(self) -> Gtk.Box:
        """Expanded brand picker with + Add Brand button."""
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        page.set_hexpand(True)
        page.set_vexpand(True)
        page.get_style_context().add_class("afc-page")

        top_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        top_bar.get_style_context().add_class("afc-header-bar")

        title = Gtk.Label(label="Select Brand")
        title.set_xalign(0.0)
        title.set_ellipsize(Pango.EllipsizeMode.END)
        title.get_style_context().add_class("afc-header-text")
        top_bar.pack_start(title, True, True, 0)

        add_btn = Gtk.Button(label="+ Add Brand")
        add_btn.set_can_focus(False)
        add_btn.get_style_context().add_class("afc-quick-btn")
        add_btn.get_style_context().add_class("color3")
        add_btn.connect("clicked", self._on_open_add_brand)
        top_bar.pack_end(add_btn, False, False, 0)

        page.pack_start(top_bar, False, False, 0)

        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_hexpand(True)
        scroll.set_vexpand(True)
        scroll.set_kinetic_scrolling(True)
        scroll.set_capture_button_press(True)
        self._constrain_scrolled_window(scroll, horizontal=False)

        self._all_brands_grid = Gtk.Grid()
        self._all_brands_grid.set_column_homogeneous(True)
        self._all_brands_grid.set_column_spacing(6)
        self._all_brands_grid.set_row_spacing(6)
        scroll.add(self._all_brands_grid)

        page.pack_start(scroll, True, True, 0)
        return page

    def _build_add_brand_page(self) -> Gtk.Box:
        """Keyboard entry page for adding a custom brand."""
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        page.set_hexpand(True)
        page.set_vexpand(True)
        page.get_style_context().add_class("afc-page")

        top_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        top_bar.get_style_context().add_class("afc-header-bar")

        title = Gtk.Label(label="Add Custom Brand")
        title.set_xalign(0.0)
        title.get_style_context().add_class("afc-header-text")
        top_bar.pack_start(title, True, True, 0)

        save_btn = Gtk.Button(label="Save")
        save_btn.set_can_focus(False)
        save_btn.get_style_context().add_class("afc-quick-btn")
        save_btn.get_style_context().add_class("color3")
        save_btn.connect("clicked", self._on_save_custom_brand)
        top_bar.pack_end(save_btn, False, False, 0)

        page.pack_start(top_bar, False, False, 0)

        self._brand_entry = Gtk.Entry()
        self._brand_entry.set_hexpand(True)
        if hasattr(self._brand_entry, "set_placeholder_text"):
            self._brand_entry.set_placeholder_text("Type brand name...")
        self._brand_entry.connect("activate", self._on_save_custom_brand)
        page.pack_start(self._brand_entry, False, False, 0)

        return page

    def _build_materials_page(self) -> Gtk.Box:
        """Expanded material picker for filled and specialty engineering filaments."""
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        page.set_hexpand(True)
        page.set_vexpand(True)
        page.get_style_context().add_class("afc-page")

        top_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        top_bar.get_style_context().add_class("afc-header-bar")

        title = Gtk.Label(label="Select Material")
        title.set_xalign(0.0)
        title.set_ellipsize(Pango.EllipsizeMode.END)
        title.get_style_context().add_class("afc-header-text")
        top_bar.pack_start(title, True, True, 0)
        page.pack_start(top_bar, False, False, 0)

        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_hexpand(True)
        scroll.set_vexpand(True)
        scroll.set_kinetic_scrolling(True)
        scroll.set_capture_button_press(True)
        self._constrain_scrolled_window(scroll, horizontal=False)

        self._all_materials_grid = Gtk.Grid()
        self._all_materials_grid.set_column_homogeneous(True)
        self._all_materials_grid.set_column_spacing(6)
        self._all_materials_grid.set_row_spacing(6)
        scroll.add(self._all_materials_grid)

        page.pack_start(scroll, True, True, 0)
        return page

    def _custom_buttons(self, body, page):
        body.pack_start(self._make_section_header("Custom values"), False, False, 0)
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=5)
        row.set_homogeneous(True)
        for field in ("material", "color", "weight"):
            btn = self._make_choice_button(field.title())
            btn.get_style_context().add_class("afc-setting-choice")
            btn.connect("clicked", lambda _w, f=field: self._open_value(f, page))
            row.pack_start(btn, True, True, 0)
        body.pack_start(row, False, False, 0)

    def _open_value(self, field, page):
        if page == "maintenance":
            if field != "distance" or self._tools.section != "lane":
                return
        elif page not in ("edit", "new_spool") or field not in ("material", "color", "weight"):
            return
        lane = self._state.get_lane(self._selected_lane)
        if self._stack.get_visible_child_name() != page or (page != "maintenance" and not lane):
            return
        self._reset_confirmation()
        self._value_return = page
        self._value_lane = self._selected_lane
        self._value_socket = getattr(self._screen, "_ws", None)
        self._value_session = self._session
        initial = ""
        if field == "color":
            initial = self._new_color_hex if page == "new_spool" else lane.color_hex
        self._stack.set_visible_child_name("value")
        self._value_editor.begin(field, initial)

    def _apply_value(self, *_):
        if self._stack.get_visible_child_name() != "value":
            return
        page, field = self._value_return, self._value_editor.field
        lane = self._state.get_lane(self._value_lane)
        if (not self._panel_active or self._session is not self._value_session
                or self._value_socket is not getattr(self._screen, "_ws", None)
                or (page != "maintenance" and (lane is None or self._selected_lane != lane.name))
                or (page == "edit" and self._actions_locked())):
            self._value_editor.title.set_text("Printer changed or busy")
            return
        value = self._value_editor.read(minimum_weight=0 if page == "edit" else 1)
        if value is None:
            return
        self._remove_keyboard_safe()
        self._stack.set_visible_child_name(page)
        if page == "maintenance":
            self._tools.set_distance(value)
        elif page == "new_spool":
            if field == "material":
                self._on_new_select_material(None, value)
            elif field == "color":
                self._new_color_hex = self._new_color_name = value
            else:
                self._new_weight = value
            self._render_new_spool_view(lane)
            self._new_spool_page.show_all()
        elif field == "material":
            self._on_pick_material(self._value_editor.entry, value)
        elif field == "color":
            def accepted():
                for child in self._edit_color_grid.get_children():
                    self._edit_color_grid.remove(child)
                    child.destroy()
                self._attach_color_swatch_grid(self._edit_color_grid, value, self._on_pick_color)
                self._edit_color_grid.show_all()

            self._send_edit(None, gcode_set_color(lane.name, value), "color", f"Set color to {value}",
                            on_accept=accepted)
        else:
            self._send_edit(None, gcode_set_weight(lane.name, value), "weight", f"Set weight to {value} g")

    def _build_settings_page(self) -> Gtk.Box:
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        page.get_style_context().add_class("afc-page")
        page.get_style_context().add_class("afc-settings-page")
        tabs = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        tabs.set_homogeneous(True)
        page.pack_start(tabs, False, False, 0)
        self._settings_stack = Gtk.Stack()
        self._settings_stack.set_homogeneous(False)
        page.pack_start(self._settings_stack, True, True, 0)
        self._settings_tabs = {}
        self._settings_rows = []
        label_groups = {}

        def section(name, label):
            btn = self._make_choice_button(label)
            btn.get_style_context().add_class("afc-settings-tab")
            btn.get_style_context().add_class("afc-setting-choice")
            btn.connect("clicked", lambda _w: self._show_settings_tab(name))
            self._settings_tabs[name] = btn
            tabs.pack_start(btn, True, True, 0)
            scroll = Gtk.ScrolledWindow()
            scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
            scroll.set_kinetic_scrolling(True)
            scroll.set_capture_button_press(True)
            self._constrain_scrolled_window(scroll)
            body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            label_groups[body] = Gtk.SizeGroup(mode=Gtk.SizeGroupMode.HORIZONTAL)
            scroll.add(body)
            self._settings_stack.add_named(scroll, name)
            return body

        def choices(body, title, options, callback, pairs=False):
            row = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            header = self._make_section_header(title)
            if not pairs:
                label_groups[body].add_widget(header)
            row.pack_start(header, False, False, 0)
            buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            buttons.set_homogeneous(True)
            if pairs:
                self._unload_options = buttons
            group = {}
            for index, (value, label) in enumerate(options):
                if pairs and index % 2 == 0:
                    pair = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
                    pair.set_homogeneous(True)
                    buttons.pack_start(pair, True, True, 0)
                if label is None:
                    readout = Gtk.Label()
                    readout.get_style_context().add_class("afc-section-title")
                    buttons.pack_start(readout, True, True, 0)
                    group[value] = readout
                    continue
                btn = self._make_choice_button(label)
                btn.get_style_context().add_class("afc-setting-choice")
                btn.connect("clicked", lambda _w, v=value: callback(v))
                (pair if pairs else buttons).pack_start(btn, True, True, 0)
                group[value] = btn
            row.pack_start(buttons, True, True, 0)
            body.pack_start(row, False, False, 0)
            self._settings_rows.append((row, header, body))
            return group

        def hint(body):
            label = Gtk.Label()
            label.set_line_wrap(True)
            label.set_xalign(0.0)
            label.get_style_context().add_class("afc-settings-hint")
            body.pack_start(label, False, False, 0)
            return label

        display = section("display", "Display")
        self._settings_refresh = self._make_choice_button("Refresh printer status")
        self._settings_refresh.connect("clicked", self._on_settings_refresh_clicked)
        display.pack_start(self._settings_refresh, False, False, 0)
        self._scale_btns = choices(display, "Text size", [(pt, f"{pt}pt") for pt in VALID_FONT_PTS],
                                   self._on_set_text_scale)
        self._size_hdr = self._settings_rows[-1][1]
        self._layout_btns = choices(display, "Lane layout", [("auto", "Auto"), ("vertical", "Lanes"),
                                                            ("grid", "Grid")], self._on_set_layout_mode)
        self._icon_style_btns = choices(display, "Icon style", [("auto", "Auto"), ("spool", "Spool"), ("toolhead", "Toolhead")],
                                        self._on_set_icon_style)
        self._contrast_btns = choices(display, "Contrast", [(False, "Standard"), (True, "High")],
                                      self._on_set_high_contrast)
        self._anim_btns = choices(display, "Animations", [("off", "Off"), ("auto", "System"), ("on", "On")],
                                  self._on_set_animations)
        credits = Gtk.Label(
            label="Built on KlipperScreen, AFC, Klipper, Moonraker, Kalico, Spoolman, GTK and Cairo."
        )
        credits.set_line_wrap(True)
        credits.set_xalign(0.0)
        credits.get_style_context().add_class("afc-settings-hint")
        display.pack_start(credits, False, False, 0)

        filament = self._filament_settings = section("filament", "Filament")
        on_off = [(False, "Off"), (True, "On")]
        self._smart_btns = choices(filament, "Toolhead Smart Mode", on_off, self._on_set_smart)
        self._smart_row = self._settings_rows[-1][0]
        self._smart_hint = hint(filament)
        self._prompt_btns = choices(filament, "Spool prompt on insert", on_off, self._on_set_auto_prompt)
        self._filter_btns = choices(filament, "Spoolman filter", [("ALL", "All"), ("RECENT", "Recent")],
                                    self._on_settings_filter)
        self._filter_row, self._filter_hdr, _ = self._settings_rows[-1]

        nozzle = section("nozzle", "Nozzle")
        self._unload_btns = choices(nozzle, "After manual unload",
                                    [("keep", "AFC"), ("last", "Last load"), ("standby", "Standby"), ("off", "Off")],
                                    self._on_set_after_unload, pairs=True)
        self._unload_row = self._settings_rows[-1][0]
        self._standby_btns = choices(nozzle, "Standby temperature", [(-5, "−5°"), (0, None), (5, "+5°")],
                                     self._on_adjust_standby)
        self._standby_row, self._standby_hdr, _ = self._settings_rows[-1]
        self._unload_hint = hint(nozzle)
        tools = section("tools", "Tools")
        self._tools = Maintenance(self, tools)
        self._settings_stack.set_visible_child_name("display")
        return page

    def _build_unavailable_page(self) -> Gtk.Box:
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        page.set_valign(Gtk.Align.CENTER)
        page.set_halign(Gtk.Align.CENTER)
        page.set_hexpand(True)
        page.set_vexpand(True)
        page.get_style_context().add_class("afc-page")

        title = Gtk.Label(label="AFC Not Detected")
        title.get_style_context().add_class("afc-empty-title")
        page.pack_start(title, False, False, 0)

        subtitle = Gtk.Label(
            label="Waiting for AFC Klipper plugin status from Moonraker."
        )
        subtitle.set_line_wrap(True)
        subtitle.set_justify(Gtk.Justification.CENTER)
        subtitle.get_style_context().add_class("afc-empty-subtitle")
        page.pack_start(subtitle, False, False, 0)

        retry_btn = Gtk.Button(label="Refresh")
        retry_btn.set_can_focus(False)
        retry_btn.get_style_context().add_class("afc-quick-btn")
        retry_btn.connect("clicked", self._on_refresh_all)
        page.pack_start(retry_btn, False, False, 4)

        return page

    # ------------------------------------------------------------------
    # KlipperScreen Lifecycle Hooks
    # ------------------------------------------------------------------

    def _reload_csv_presets(self) -> None:
        self._csv_brands = load_brands_csv()
        self._csv_materials, self._csv_temps = load_materials_csv()
        self._csv_colors = load_colors_csv()

    def _active_colors(self) -> Tuple[Tuple[str, str], ...]:
        return self._csv_colors or COLOR_PRESETS

    def back(self) -> bool:
        """Step back through AFC Touch sub-pages before leaving the panel."""
        active = self._stack.get_visible_child_name()
        if active == "add_brand":
            self._on_add_brand_cancel()
            return True
        if active == "brands":
            self._on_brands_back(self._root)
            return True
        if active == "materials":
            self._on_materials_back(self._root)
            return True
        if active == "value":
            self._remove_keyboard_safe()
            self._stack.set_visible_child_name(self._value_return)
            self._render()
            return True
        if active in ("edit", "new_spool", "spoolman"):
            self._on_subpage_back_to_detail(self._root)
            return True
        if active == "maintenance":
            self._reset_confirmation()
            self._stack.set_visible_child_name("settings")
            self._show_settings_tab("tools")
            return True
        if active == "settings":
            self._on_settings_back(self._root)
            return True
        if active == "detail":
            self._on_back_clicked(self._root)
            return True
        return False

    def activate(self) -> None:
        self._panel_active = True
        self._tools.clear_session()
        self._session = object()
        cur_ws = getattr(self._screen, "_ws", None)
        if self._afc_command and (self._afc_command.socket is not cur_ws
                                  or self._afc_command.printer is not self._printer):
            self._afc_command = None
        self._afc_live_data.clear()
        self._afc_objects = []
        self._last_poll = None
        self._poll_ws = None
        self._smart_seen = False
        self._smart_target = None
        self._smart_notice = ""
        self._unload_request = None
        self._observed_lane = self._load_target = None
        self._notified_paused = False
        self._bypass_target = None
        self._bypass_ws = None
        self._bypass_dismissed = False
        self._bypass_seen = False
        self._manual_refresh = False
        self._spools_loading = False
        self._notified_printing = False
        self._pending_insert = None
        self._settings = load_settings()
        self._apply_stack_transition()
        self._reload_csv_presets()
        self._reset_confirmation()
        printer_data = self._merged_printer_data()
        initial = parse_afc_state(printer_data)
        self._prev_lane_prep = {lane.name: lane.prep_sensor for lane in initial.lanes}
        self._discover_and_poll_afc()
        self._start_poll_timer()
        self._sync_from_printer()
        self._resync_incomplete_spool_lanes()

    def deactivate(self) -> None:
        self._panel_active = False
        self._edit_pending.clear()
        self._tools.clear_session()
        self._unload_request = None
        self._finish_creation(allow_assignment=False)
        for _, timer in self._spool_changes.values():
            GLib.source_remove(timer)
        self._spool_changes.clear()
        self._stop_poll_timer()
        self._remove_keyboard_safe()
        self._reset_confirmation()
        self._clear_feedback_timer()
        self._clear_refresh_timers()
        self._fallback_spools.clear()
        self._fallback_poll = None
        self._refresh_banner = ""
        self._selected_lane = None
        if self._stack.get_visible_child_name() != "overview":
            self._stack.set_visible_child_name("overview")

    def process_update(self, action: str, data: dict) -> None:
        if action == "notify_spoolman_status_changed" and isinstance(data, dict):
            if data.get("spoolman_connected"):
                self._spools_loaded = False
                if self._panel_active and self._is_spoolman_enabled():
                    self._fetch_spoolman_spools(force=True)
                    self._resync_incomplete_spool_lanes(force=True)
            return
        if not self._panel_active or action != "notify_status_update" or not isinstance(data, dict):
            return
        stats = data.get("print_stats")
        if isinstance(stats, dict) and "state" in stats:
            self._notified_printing = str(stats["state"]).lower() == "printing"
            self._notified_paused = str(stats["state"]).lower() == "paused"
        if self._unload_request and self._unload_request.completed:
            # A new setpoint between completion and the status reply wins.
            if ("target" in (data.get("extruder") or {}) or "extruder" in (data.get("toolhead") or {})
                    or (data.get(TOOLHEAD_SWITCH) or {}).get("filament_detected")):
                self._unload_request = None
        # A sensor delta may invalidate a reading, but cannot confirm a command.
        settings_changed = False
        if "filament_detected" in (data.get(TOOLHEAD_SWITCH) or {}):
            self._tools.require_poll()
            self._accepted_serial = self._poll_serial
            self._force_sync_once = True
            settings_changed = True
        for key in (TOOLHEAD_SWITCH, "pause_resume", "virtual_sdcard"):
            delta = data.get(key)
            if not isinstance(delta, dict) or not delta.keys() & {"smart", "enabled", "is_paused", "is_active"}:
                continue
            self._accepted_serial = self._poll_serial
            self._force_sync_once = True
            settings_changed = True
            if key == TOOLHEAD_SWITCH:
                self._afc_live_data.pop(TOOLHEAD_SWITCH, None)
            else:
                self._afc_live_data.setdefault(key, {}).update(delta)
        for key, val in data.items():
            if (key in ("AFC", VIRTUAL_BYPASS, PHYSICAL_BYPASS) or key.startswith("AFC_")) and isinstance(val, dict):
                if key in (VIRTUAL_BYPASS, PHYSICAL_BYPASS) or (key == "AFC" and "bypass_state" in val):
                    # A notification is a delta, never confirmation of both objects.
                    if key == VIRTUAL_BYPASS and val:
                        self._bypass_seen = True
                    self._bypass_ws = None
                    self._force_sync_once = True
                if key in self._afc_live_data:
                    self._afc_live_data[key].update(val)
                # An outstanding query predates this notification.
                self._accepted_serial = self._poll_serial
        afc_or_print = settings_changed or any(
            key in ("print_stats", "AFC", VIRTUAL_BYPASS, PHYSICAL_BYPASS) or key.startswith("AFC_")
            for key in data.keys()
        )
        if not afc_or_print:
            ext = data.get("extruder")
            bed = data.get("heater_bed")
            ext_crossed = isinstance(ext, dict) and self._extruder_crossed_cold_threshold(ext)
            bed_crossed = isinstance(bed, dict) and self._bed_crossed_target_threshold(bed)
            if not (ext_crossed or bed_crossed):
                return
        self._sync_from_printer()

    def _extruder_crossed_cold_threshold(self, ext: Dict[str, Any]) -> bool:
        temp = ext.get("temperature")
        if not isinstance(temp, (int, float)) or isinstance(temp, bool):
            return False
        if self._state.extruder_temp_c is None:
            return True
        target = ext.get("target")
        target_hot = isinstance(target, (int, float)) and not isinstance(target, bool) and float(target) >= 170.0
        now_cold = (not target_hot) and float(temp) < 170.0
        return now_cold != self._state.is_nozzle_cold

    def _bed_crossed_target_threshold(self, bed: Dict[str, Any]) -> bool:
        if self._selected_lane is None:
            return False
        lane = self._state.get_lane(self._selected_lane)
        if lane is None or lane.bed_temp is None or lane.bed_temp <= 0:
            return False
        temp = bed.get("temperature")
        target = bed.get("target")
        if not isinstance(temp, (int, float)) or isinstance(temp, bool):
            return False
        heat_target = afc_data.bed_target(lane.bed_temp)
        old_need = self._state.needs_bed_heat(heat_target)
        new_target_ok = (
            isinstance(target, (int, float))
            and not isinstance(target, bool)
            and float(target) >= heat_target - 1.0
        )
        new_temp_ok = float(temp) >= heat_target - 2.0
        new_need = not (new_target_ok or new_temp_ok)
        return new_need != old_need

    # ------------------------------------------------------------------
    # State Sync & Rendering
    # ------------------------------------------------------------------

    def _merged_printer_data(self) -> Dict[str, Any]:
        printer_data = getattr(self._printer, "data", None)
        merged = dict(printer_data or {})
        if self._poll_ws is not None:
            # The latest complete query owns the list of lanes, even if the
            # KlipperScreen subscription still contains removed objects.
            merged = {k: v for k, v in merged.items() if not k.startswith(("AFC_stepper ", "AFC_lane "))}
        merged.update(self._afc_live_data)
        # A print reported by either source always wins over an idle snapshot.
        if self._notified_printing or self._host_printing():
            merged["print_stats"] = {"state": "printing"}
        return merged

    def _host_printing(self) -> bool:
        data = getattr(self._printer, "data", None) or {}
        stats = data.get("print_stats") or {}
        return (str(stats.get("state")).lower() == "printing" or afc_data.sd_print_active(data)
                or getattr(self._printer, "state", None) == "printing")

    def _status_current(self) -> bool:
        if not self._panel_active:
            return False
        ws = getattr(self._screen, "_ws", None)
        if (ws is not self._poll_ws or (ws is None and hasattr(self._screen, "_ws"))
                or getattr(ws, "connected", True) is False or getattr(ws, "closing", False)):
            return False
        if hasattr(ws, "send_method"):
            if self._last_poll is None or time.monotonic() - self._last_poll > 6:
                return False
        host = getattr(self._printer, "data", None) or {}
        stats = self._afc_live_data.get("print_stats", host.get("print_stats")) or {}
        return stats.get("state") in ("standby", "complete", "cancelled", "error", "paused", "printing")

    def _afc_command_active(self) -> bool:
        cmd = self._afc_command
        if cmd is None:
            return False
        cur_ws = getattr(self._screen, "_ws", None)
        if cmd.socket is not cur_ws or cmd.printer is not self._printer:
            self._afc_command = None
            return False
        return True

    def _actions_locked(self) -> bool:
        # Check live print/busy flags again at dispatch, even between GTK renders.
        host = getattr(self._printer, "data", None) or {}
        return (not self._status_current() or not self._state.available
                or self._tools.pending is not None or self._afc_command_active()
                or self._state.is_printing or self._notified_printing or self._host_printing()
                or bool(self._state.busy_stage)
                or afc_data.is_busy((host.get("AFC") or {}).get("current_state"))
                or any(lane.status == STATUS_BUSY for lane in self._state.lanes)
                or self._bypass_target is not None
                or (self._bypass_seen and not self._bypass_current()))

    def _bypass_current(self) -> bool:
        return (self._bypass_ws is not None and self._bypass_ws is getattr(self._screen, "_ws", None)
                and self._state.virtual_bypass is not None)

    def _can_toggle_bypass(self) -> bool:
        if (not self._bypass_current() or self._actions_locked()
                or self._manual_refresh or self._last_poll is None):
            return False
        host = getattr(self._printer, "data", None) or {}
        if host.get(PHYSICAL_BYPASS) or PHYSICAL_BYPASS in self._afc_objects:
            return False
        if self._state.virtual_bypass:
            return True
        return (not self._state.error_state and not self._state.current_load
                and not parse_afc_state(host).current_load
                and (not self._last_motion_gcode_ts or self._last_poll - self._last_motion_gcode_ts >= 1.5))

    def _start_poll_timer(self) -> None:
        self._stop_poll_timer()
        self._poll_timer_id = GLib.timeout_add_seconds(2, self._on_poll_timer)

    def _stop_poll_timer(self) -> None:
        if self._poll_timer_id is not None:
            GLib.source_remove(self._poll_timer_id)
            self._poll_timer_id = None

    def _on_poll_timer(self) -> bool:
        if not self._panel_active:
            self._poll_timer_id = None
            return False
        if self._afc_command and time.monotonic() >= self._afc_command.deadline:
            self._afc_command = None
            self._set_header_notice("AFC command timed out")
            self._poll_afc_status()
            if self._state.available:
                self._render_header()
        if self._unload_request and (not self._job_idle() or time.monotonic() >= self._unload_request.deadline):
            self._unload_request = None
        self._tools.tick()
        for field, (token, deadline) in list(self._edit_pending.items()):
            if time.monotonic() >= deadline or self._poll_ws is not getattr(self._screen, "_ws", None):
                del self._edit_pending[field]
                if token is self._latest_edit and self._stack.get_visible_child_name() == "edit":
                    self._show_edit_feedback("Edit unconfirmed.", "error")
        if self._smart_target is not None and time.monotonic() >= self._smart_deadline:
            self._smart_target = None
            self._smart_notice = "Change unconfirmed. Check the sensor."
            self._render()
        if not self._status_current() or (
            self._bypass_target is not None and time.monotonic() >= self._bypass_deadline
        ):
            self._reset_confirmation()
            self._render()
        if self._afc_objects:
            self._poll_afc_status()
        else:
            self._discover_and_poll_afc()
        return True

    def _discover_and_poll_afc(self) -> None:
        printer_data = self._merged_printer_data() or {}
        found = [
            k for k in printer_data.keys()
            if k == "AFC" or k.startswith("AFC_")
        ]
        if found:
            self._afc_objects = sorted(set(found))
            self._poll_afc_status()
            return
        ws = getattr(self._screen, "_ws", None)
        if ws is not None and hasattr(ws, "send_method"):
            try:
                self._request_object_list(ws)
            except Exception as exc:
                logging.debug("AFC Touch objects.list failed: %s", exc)

    def _request_object_list(self, ws) -> None:
        session = self._session

        def receive(response, *_):
            if session is self._session and ws is getattr(self._screen, "_ws", None):
                self._on_objects_list_response(response)

        ws.send_method("printer.objects.list", {}, receive)

    def _on_objects_list_response(self, response: Any, *_args) -> None:
        if not self._panel_active or not isinstance(response, dict):
            return
        objs = response.get("result", {}).get("objects", [])
        if isinstance(objs, list):
            self._afc_objects = sorted(
                k for k in objs
                if isinstance(k, str) and (k == "AFC" or k.startswith("AFC_"))
            )
            if self._afc_objects:
                if PHYSICAL_BYPASS in objs:
                    self._afc_objects.append(PHYSICAL_BYPASS)
                self._poll_afc_status()

    def _poll_afc_status(self) -> None:
        ws = getattr(self._screen, "_ws", None)
        if ws is None or not hasattr(ws, "send_method"):
            return
        if not self._afc_objects:
            printer_data = self._merged_printer_data() or {}
            self._afc_objects = sorted(
                k for k in printer_data.keys()
                if k == "AFC" or k.startswith("AFC_")
            )
            if not self._afc_objects:
                return
        query_objs: Dict[str, Any] = {name: None for name in self._afc_objects}
        query_objs["AFC"] = None
        # These may be absent from KlipperScreen's subscription (including
        # dynamically created switches). Klipper returns {} for absent objects.
        query_objs[VIRTUAL_BYPASS] = None
        query_objs[PHYSICAL_BYPASS] = None
        query_objs[TOOLHEAD_SWITCH] = ["enabled", "smart", "filament_detected"]
        self._tools.add_switch_queries(query_objs)
        query_objs["pause_resume"] = ["is_paused"]
        query_objs["virtual_sdcard"] = ["is_active"]
        query_objs["toolhead"] = ["extruder"]
        query_objs["print_stats"] = ["state"]
        query_objs["extruder"] = ["temperature", "target"]
        for ext in self._state.extruders:
            if ext.extruder_name and ext.extruder_name not in query_objs:
                query_objs[ext.extruder_name] = ["temperature", "target"]
        # Also catch newly seen AFC_extruder objects before self._state parses them.
        live_host = self._merged_printer_data() or {}
        for k, v in live_host.items():
            if k.startswith("AFC_extruder") and isinstance(v, dict):
                th = str(v.get("extruder_name") or "").strip()
                if th and th not in query_objs:
                    query_objs[th] = ["temperature", "target"]
        query_objs["heater_bed"] = ["temperature", "target"]
        self._poll_serial += 1
        serial, session, started = self._poll_serial, self._session, time.monotonic()

        def receive(response, *_):
            if (not self._panel_active or session is not self._session
                    or ws is not getattr(self._screen, "_ws", None)
                    or serial <= self._accepted_serial):
                return
            self._accepted_serial = serial
            self._on_afc_query_response(response, started=started, requested=query_objs)

        try:
            if ws.send_method("printer.objects.query", {"objects": query_objs}, receive) is False:
                receive(None)
        except Exception as exc:
            logging.debug("AFC Touch poll failed: %s", exc)
            receive(None)

    def _on_afc_query_response(self, response: Any, *_args, started=None, requested=None) -> None:
        if not self._panel_active:
            return
        result = response.get("result") if isinstance(response, dict) else None
        status = result.get("status") if isinstance(result, dict) else None
        if not isinstance(status, dict) or not status or (
            started is not None and (
                time.monotonic() - started > 6
                or not afc_data.complete_afc_snapshot(status, requested or self._afc_objects)
            )
        ):
            self._fallback_spools.clear()
            self._last_poll = None
            self._unload_request = None
            self._observed_lane = self._load_target = None
            self._reset_confirmation()
            self._render()
            return
        was_current = self._status_current()
        cooling_down = (self._last_motion_gcode_ts and self._last_poll is not None
                        and self._last_poll - self._last_motion_gcode_ts < 1.5)
        self._last_poll = time.monotonic() if started is None else started
        changed = self._force_sync_once or not was_current or cooling_down
        self._force_sync_once = False
        if started is not None:
            for name in list(self._afc_live_data):
                if name.startswith("AFC_") and name not in status:
                    del self._afc_live_data[name]
                    changed = True
        # Replace optional objects on every snapshot, even when dropped. Never
        # carry a cached switch into a fresh AFC poll.
        if started is not None or "AFC" in status:
            previous_ws = self._bypass_ws
            status = dict(status)
            for name in (VIRTUAL_BYPASS, PHYSICAL_BYPASS, TOOLHEAD_SWITCH,
                         "pause_resume", "virtual_sdcard", "toolhead"):
                if not isinstance(status.get(name), dict):
                    status[name] = {}
            ws = getattr(self._screen, "_ws", None)
            if self._poll_ws is not ws:
                self._reset_confirmation()
                self._tools.clear_session()
                if self._stack.get_visible_child_name() in ("value", "maintenance"):
                    self._remove_keyboard_safe()
                    self._selected_lane = None
                    self._stack.set_visible_child_name("overview")
                self._smart_seen = False
                self._smart_target = None
                self._smart_notice = ""
            if not was_current or self._poll_ws is not ws:
                self._observed_lane = self._load_target = None
                self._unload_request = None
            changed = changed or self._poll_ws is not ws
            self._poll_ws = ws
            if started is not None and self._tools.observe(status):
                changed = True
            smart = status[TOOLHEAD_SWITCH].get("smart")
            if isinstance(smart, bool):
                self._smart_seen = True
                if self._smart_target is smart:
                    self._smart_target = None
                    self._smart_notice = ""
                    changed = True
                elif smart != self._afc_live_data.get(TOOLHEAD_SWITCH, {}).get("smart"):
                    self._smart_notice = ""
            host = getattr(self._printer, "data", None) or {}
            physical = (status[PHYSICAL_BYPASS] or host.get(PHYSICAL_BYPASS)
                        or PHYSICAL_BYPASS in self._afc_objects)
            self._bypass_seen = not physical and bool(self._bypass_seen or status[VIRTUAL_BYPASS])
            afc = status.get("AFC") or {}
            complete = (self._bypass_seen and status[VIRTUAL_BYPASS]
                        and isinstance(afc, dict) and "bypass_state" in afc
                        and ("current_load" in afc or "current_lane" in afc))
            self._bypass_ws = getattr(self._screen, "_ws", None) if complete else None
            changed = changed or previous_ws is not self._bypass_ws
        ext_payload = None
        bed_payload = None
        for key, val in status.items():
            if key.startswith("filament_switch_sensor ") and key not in (VIRTUAL_BYPASS, PHYSICAL_BYPASS, TOOLHEAD_SWITCH):
                continue
            if key == "extruder":
                self._afc_live_data[key] = val
                ext_payload = val
                continue
            if key == "heater_bed":
                self._afc_live_data[key] = val
                bed_payload = val
                continue
            if self._afc_live_data.get(key) != val:
                self._afc_live_data[key] = val
                changed = True
        if not changed and isinstance(ext_payload, dict):
            if self._extruder_crossed_cold_threshold(ext_payload):
                changed = True
        if not changed and isinstance(bed_payload, dict):
            if self._bed_crossed_target_threshold(bed_payload):
                changed = True
        checking_bypass = self._bypass_target is not None
        if checking_bypass and self._status_current():
            self._check_bypass_change(parse_afc_state(status))
            changed = True
        if changed:
            self._sync_from_printer()
        elif self._tools.diagnosing:
            self._tools.render()
        if "AFC" in status:
            self._observe_load_target(status)
        if self._unload_request is not None:
            self._check_unload_cooling(status)
        if self._created_id is not None:
            self._finish_creation()
        self._try_spool_fallback()
        if self._manual_refresh:
            self._manual_refresh = False
            self._refresh_loaded_spools(self._refresh_btn)
        elif not was_current and not checking_bypass and self._status_current():
            self._resync_incomplete_spool_lanes()

    def _sync_from_printer(self) -> None:
        previous = self._state
        was_printing = previous.is_printing
        self._state = parse_afc_state(self._merged_printer_data())
        if self._unload_request is not None and (
            not self._job_idle() or self._state.error_state or self._state.bypass_active
        ):
            self._unload_request = None
        if previous.bypass_active != self._state.bypass_active:
            self._bypass_dismissed = False
            if self._refresh_banner in ("Bypass failed", "Bypass unconfirmed"):
                self._refresh_banner = ""
        self._check_spool_changes()
        if self._submission and not self._can_assign_creation(self._submission):
            self._form_token = object()
        if (self._confirmation_context(previous) != self._confirmation_context(self._state)
                or self._actions_locked() or (self._confirming_bypass() and not self._can_toggle_bypass())):
            self._reset_confirmation()

        if (self._state.is_printing or self._state.bypass_active or self._bypass_target is not None
                or not self._settings.auto_prompt_insert
                or self._stack.get_visible_child_name() not in ("overview", "detail")):
            self._pending_insert = None
        else:
            if self._pending_insert:
                pending = self._state.get_lane(self._pending_insert)
                if pending is None or not pending.prep_sensor:
                    self._pending_insert = None
            for lane in self._state.lanes:
                if self._prev_lane_prep.get(lane.name) is False and lane.prep_sensor:
                    self._pending_insert = self._pending_insert or lane.name
        self._prev_lane_prep = {lane.name: lane.prep_sensor for lane in self._state.lanes}

        if not was_printing and self._state.is_printing:
            self._remove_keyboard_safe()
            self._reset_confirmation()
            self._clear_feedback_timer()
            self._edit_notice.hide()
            self._new_spool_notice.hide()
            self._selected_lane = None
            if self._stack.get_visible_child_name() != "overview":
                self._stack.set_visible_child_name("overview")
        elif self._pending_insert and not self._actions_locked():
            newly_inserted = self._state.get_lane(self._pending_insert)
            self._pending_insert = None
            self._reset_confirmation()
            self._selected_lane = newly_inserted.name
            if self._is_spoolman_enabled():
                self._render()
                self._on_open_spoolman(self._spool_trigger_btn)
                return
            self._render()
            self._open_new_spool(newly_inserted)
            return
        self._render()

    def _apply_dynamic_css(self, layout: LayoutSpec) -> None:
        key = (layout.tier, layout.font_size)
        if key == self._dynamic_css_key:
            return
        screen = Gdk.Screen.get_default()
        if screen is None:
            return

        if self._dynamic_css_provider is None:
            self._dynamic_css_provider = Gtk.CssProvider()
            Gtk.StyleContext.add_provider_for_screen(
                screen,
                self._dynamic_css_provider,
                Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1,
            )

        css_text = build_css(layout.tier, layout.font_size)
        try:
            self._dynamic_css_provider.load_from_data(css_text.encode("utf-8"))
            self._dynamic_css_key = key
        except Exception as exc:
            logging.error("Failed to apply dynamic AFC Lite CSS: %s", exc)

    def _apply_layout_metrics(self, layout: LayoutSpec) -> None:
        _, vh = self._effective_viewport_size()
        short_detail = vh <= 340
        compact_inline = (not short_detail and layout.stack_detail_actions
                          and (layout.narrow_header or (layout.tier == "compact" and vh < 420)))
        icon_px = 22 if short_detail else 26 if compact_inline else (
            36 if layout.tier in ("ultra_compact", "compact") else (52 if layout.tier in ("large", "xlarge") else 44)
        )
        metrics_key = (layout, self._settings.high_contrast, compact_inline, icon_px)
        if metrics_key == self._applied_metrics_key:
            return
        self._applied_metrics_key = metrics_key

        root_ctx = self._root.get_style_context()
        for cls in (
            "afc-tier-xs",
            "afc-tier-sm",
            "afc-tier-md",
            "afc-tier-portrait",
            "afc-tier-lg",
            "afc-tier-xl",
        ):
            root_ctx.remove_class(cls)
        root_ctx.add_class(layout.css_class)

        if self._settings.high_contrast:
            root_ctx.add_class("afc-hc")
        else:
            root_ctx.remove_class("afc-hc")

        self._apply_dynamic_css(layout)
        header_ctx = self._overview_header.get_style_context()
        if layout.narrow_header:
            header_ctx.add_class("afc-narrow")
        else:
            header_ctx.remove_class("afc-narrow")
        self._set_visible(self._header_dot, not layout.narrow_header)
        self._set_visible(self._refresh_btn, not layout.narrow_header)
        self._bypass_content.set_orientation(
            Gtk.Orientation.VERTICAL if layout.narrow_header else Gtk.Orientation.HORIZONTAL
        )
        self._bypass_content.set_spacing(10 if layout.narrow_header else 16)
        self._edit_trigger_btn.set_label("Edit Details" if layout.panel_width < 560 else "Edit Color / Material")
        self._new_sync_spoolman_btn.set_label("Save & Sync" if layout.panel_width < 560 else "Save & Sync Spoolman")
        for cls, enabled in (("afc-narrow", layout.narrow_header), ("afc-short-detail", short_detail)):
            if enabled:
                root_ctx.add_class(cls)
            else:
                root_ctx.remove_class(cls)
        settings_ctx = self._settings_page.get_style_context()
        if layout.panel_width < 560:
            settings_ctx.add_class("afc-small-settings")
        else:
            settings_ctx.remove_class("afc-small-settings")
        logging.info(
            "AFC Touch layout: tier=%s alloc=%dx%d req=%dpt eff=%dpt max=%dpt grid=%dx%d sw=%d mode=%s",
            layout.tier,
            self._alloc_width,
            self._alloc_height,
            self._settings.font_size,
            layout.font_size,
            layout.max_font_pt,
            layout.columns,
            layout.rows,
            layout.swatch_size,
            layout.layout_mode,
        )

        margin = layout.outer_margin
        for page in (
            self._overview_page,
            self._detail_page,
            self._edit_page,
            self._spoolman_page,
            self._new_spool_page,
            self._brands_page,
            self._add_brand_page,
            self._materials_page,
            self._settings_page,
            self._tools.page,
            self._value_editor.page,
        ):
            page.set_margin_top(margin)
            page.set_margin_bottom(margin)
            page.set_margin_start(margin)
            page.set_margin_end(margin)
            page.set_spacing(layout.card_spacing)

        self._grid.set_column_spacing(layout.card_spacing)
        self._grid.set_row_spacing(layout.card_spacing)

        target_orient = (
            Gtk.Orientation.VERTICAL
            if layout.stack_detail_actions
            else Gtk.Orientation.HORIZONTAL
        )
        action_orient = Gtk.Orientation.HORIZONTAL if short_detail else target_orient
        if self._action_box.get_orientation() != action_orient:
            self._action_box.set_orientation(action_orient)
        if self._new_spool_footer.get_orientation() != target_orient:
            self._new_spool_footer.set_orientation(target_orient)

        inner_orient = Gtk.Orientation.HORIZONTAL if compact_inline else Gtk.Orientation.VERTICAL
        for box, icon in (
            (self._primary_action_box, self._primary_action_icon),
            (self._secondary_action_box, self._secondary_action_icon),
        ):
            if box.get_orientation() != inner_orient:
                box.set_orientation(inner_orient)
            box.set_spacing(3 if short_detail else 8 if compact_inline else 6)
            icon.set_icon_size(icon_px)

    def _effective_viewport_size(self) -> Tuple[int, int]:
        if self._alloc_width >= 160 and self._alloc_height >= 160:
            return self._alloc_width, self._alloc_height
        return (
            getattr(self._screen, "width", 800),
            getattr(self._screen, "height", 480),
        )

    def _on_root_size_allocate(self, _widget: Gtk.Widget, alloc: Any) -> None:
        w = int(getattr(alloc, "width", 0) or 0)
        h = int(getattr(alloc, "height", 0) or 0)
        if w < 160 or h < 160:
            return
        if abs(w - self._alloc_width) < 12 and abs(h - self._alloc_height) < 12:
            return
        self._alloc_width = w
        self._alloc_height = h
        new_layout = compute_layout(
            w,
            h,
            len(self._state.lanes),
            self._settings.font_size,
            self._settings.layout_mode,
            is_allocated=True,
        )
        if new_layout != self._layout and not self._relayout_pending:
            self._relayout_pending = True
            GLib.idle_add(self._relayout_after_allocate)

    def _relayout_after_allocate(self) -> bool:
        self._relayout_pending = False
        if not self._panel_active:
            return False
        self._render()
        active = self._stack.get_visible_child_name()
        lane = self._state.get_lane(self._selected_lane) if self._selected_lane else None
        if active == "edit" and lane is not None:
            self._render_edit_view(lane)
            self._edit_page.show_all()
        elif active == "new_spool" and lane is not None:
            self._render_new_spool_view(lane)
            self._new_spool_page.show_all()
        elif active == "brands":
            self._render_brands_view()
            self._brands_page.show_all()
        elif active == "materials":
            self._render_materials_view()
            self._materials_page.show_all()
        elif active == "spoolman" and lane is not None:
            self._render_spoolman_view(lane)
            self._spoolman_page.show_all()
        return False

    def _filter_groups(self) -> List[Tuple[str, str]]:
        """Return (key, label) filter pills for hybrid, X×Y, or multi-unit-per-tool setups."""
        lanes = self._state.lanes
        if not lanes:
            return []
        has_standalone = any(lane.is_standalone for lane in lanes)
        mmu_lanes = [lane for lane in lanes if not lane.is_standalone]
        if not mmu_lanes:
            return []

        mmu_groups: Dict[str, List[LaneInfo]] = {}
        for lane in mmu_lanes:
            ext_k = lane.extruder_name or ""
            unit_k = lane.unit or ""
            if ext_k and unit_k:
                key = f"eu:{ext_k}|{unit_k}"
            elif ext_k:
                key = f"ext:{ext_k}"
            elif unit_k:
                key = f"unit:{unit_k}"
            else:
                key = "units"
            mmu_groups.setdefault(key, []).append(lane)

        if has_standalone and len(mmu_groups) == 1:
            return [("all", "All"), ("units", "Units"), ("toolheads", "Toolheads")]

        if not self._state.is_toolchanger or (len(mmu_groups) <= 1 and not has_standalone):
            return []

        unit_counts: Dict[str, int] = {}
        for glanes in mmu_groups.values():
            u = glanes[0].unit
            if u:
                unit_counts[u] = unit_counts.get(u, 0) + 1

        groups: List[Tuple[str, str]] = [("all", f"All ({len(lanes)})")]
        for key, glanes in mmu_groups.items():
            u = glanes[0].unit
            e = glanes[0].extruder_name
            if u and unit_counts.get(u, 0) == 1:
                base = u.replace("_", " ")
            elif u and e:
                base = f"{u.replace('_', ' ')} · {e}"
            elif e:
                base = e
            else:
                base = "Units"
            groups.append((key, f"{base} ({len(glanes)})"))
        if has_standalone:
            scount = sum(1 for lane in lanes if lane.is_standalone)
            groups.append(("toolheads", f"Toolheads ({scount})"))
        return groups

    def _is_hybrid_setup(self) -> bool:
        return bool(self._filter_groups())

    def _lanes_for_filter(self, mode: str) -> List[LaneInfo]:
        if mode == "all":
            return list(self._state.lanes)
        if mode == "units":
            return [lane for lane in self._state.lanes if not lane.is_standalone]
        if mode == "toolheads":
            return [lane for lane in self._state.lanes if lane.is_standalone]
        if mode.startswith("eu:"):
            ext_k, unit_k = mode[3:].split("|", 1)
            return [
                lane for lane in self._state.lanes
                if not lane.is_standalone and lane.extruder_name == ext_k and lane.unit == unit_k
            ]
        if mode.startswith("ext:"):
            ext_k = mode[4:]
            return [lane for lane in self._state.lanes if not lane.is_standalone and lane.extruder_name == ext_k]
        if mode.startswith("unit:"):
            unit_k = mode[5:]
            return [lane for lane in self._state.lanes if not lane.is_standalone and lane.unit == unit_k]
        return list(self._state.lanes)

    def _filter_pill_status(self, key: str) -> Tuple[str, str]:
        """Return (status_cls, prefix) summarizing error/active/next inside a filter group."""
        if key == "all":
            return ("", "")
        glanes = self._lanes_for_filter(key)
        if any(lane.status == STATUS_ERROR for lane in glanes):
            return ("afc-pill-error", "! ")
        if any(lane.on_shuttle or (lane.is_active and not lane.is_docked_loaded) for lane in glanes):
            return ("afc-pill-active", "● ")
        if any(lane.is_next for lane in glanes):
            return ("afc-pill-next", "→ ")
        return ("", "")

    def _visible_lanes(self) -> List[LaneInfo]:
        if not self._filter_groups():
            return list(self._state.lanes)
        return self._lanes_for_filter(self._hybrid_filter)

    def _on_set_hybrid_filter(self, mode: str) -> None:
        valid_keys = {k for k, _ in self._filter_groups()}
        if mode not in valid_keys or mode == self._hybrid_filter:
            return
        self._reset_confirmation()
        self._hybrid_filter = mode
        self._current_page = 0
        self._grid_signature = None
        self._render()

    def _render(self) -> None:
        width, height = self._effective_viewport_size()
        lane_count = len(self._state.lanes)
        valid_keys = {k for k, _ in self._filter_groups()}
        if self._hybrid_filter != "all" and self._hybrid_filter not in valid_keys:
            self._hybrid_filter = "all"
        visible_count = len(self._visible_lanes())
        is_alloc = self._alloc_width > 0 and self._alloc_height > 0
        self._layout = compute_layout(
            width,
            height,
            visible_count or lane_count,
            self._settings.font_size,
            self._settings.layout_mode,
            is_allocated=is_alloc,
        )
        self._apply_layout_metrics(self._layout)

        active_page = self._stack.get_visible_child_name()
        if active_page == "value":
            return
        if active_page == "maintenance":
            self._tools.render()
            return
        if active_page == "new_spool":
            self._update_save_buttons()
        if active_page == "spoolman" and self._selected_lane:
            lane = self._state.get_lane(self._selected_lane)
            if lane is not None:
                self._update_picker_controls(lane)
        if active_page == "settings":
            self._render_settings_view()
            return

        if not self._state.available or lane_count == 0:
            self._selected_lane = None
            self._stack.set_visible_child_name("unavailable")
            return

        if self._current_page >= self._layout.total_pages:
            self._current_page = max(0, self._layout.total_pages - 1)

        self._render_header()
        self._render_lane_grid()

        if self._selected_lane is not None:
            lane = self._state.get_lane(self._selected_lane)
            if lane is not None:
                self._render_detail(lane)
                # Keep active sub-pages (spoolman/new_spool/edit) intact on background updates
                # so GTK3/Wayland widgets are never destroyed mid-touch.
                if active_page not in ("spoolman", "new_spool", "brands", "add_brand", "materials", "edit"):
                    self._stack.set_visible_child_name("detail")
            else:
                self._selected_lane = None
                self._stack.set_visible_child_name("overview")
        else:
            self._stack.set_visible_child_name("overview")

        self._apply_conditional_visibility()

    def _render_header(self) -> None:
        active = self._state.active_lane
        confirming_bypass = self._confirming_bypass()
        armed = self._confirmation is not None and self._confirmation[0] == "overview" and not confirming_bypass
        show_progress = self._show_print_progress()
        compact = self._layout.compact_pager
        narrow = self._layout.narrow_header
        short_status = self._layout.panel_width < 560
        limited = short_status or (self._layout.panel_width < 840 and self._layout.total_pages > 1)
        separator = "\n" if narrow else " "
        self._header_label.set_tooltip_text(None)
        btn_ctx = self._quick_action_btn.get_style_context()
        for cls in ("afc-quick-danger", "afc-quick-warn", "afc-armed", "afc-header-icon", "color2", "color4"):
            btn_ctx.remove_class(cls)
        quick_label = "Prep"

        next_lane_obj = (
            self._state.get_lane(self._state.next_lane)
            if self._state.next_lane
            else None
        )
        next_suffix = (
            f" · Next: {next_lane_obj.display_name}"
            if (next_lane_obj is not None and not next_lane_obj.is_active)
            else ""
        )

        cmds = getattr(self._printer, "available_commands", None) or {}
        standalone_shuttle = bool(
            self._state.is_toolchanger and active is not None and active.on_shuttle
            and active.is_standalone and "AFC_UNSELECT_TOOL" in cmds
        )
        if self._state.error_state:
            self._header_dot.set_color("#E53935")
            msg = self._state.message or (
                f"AFC Error — Unload {active.display_name} first"
                if active is not None
                else "AFC Error — Tap Reset"
            )
            self._header_label.set_tooltip_text(msg)
            if limited:
                # Identify the reported fault even if its lane is on another page.
                # Never infer a jam or its location from the currently loaded lane.
                match = re.search(r"\blane[ _]*(\d+)\b", self._state.message, re.I)
                failed = [lane for lane in self._state.lanes if lane.status == STATUS_ERROR]
                lane_id = f"L{match[1]}" if match else ""
                if not lane_id and len(failed) == 1:
                    lane_id = failed[0].display_name.replace("Lane ", "L", 1)
                fault = "Jam" if re.search(r"\bjam(?:med)?\b", self._state.message, re.I) else "Error"
                if lane_id:
                    msg = f"{fault}{separator}{lane_id}"
                elif narrow:
                    msg = fault
            self._header_label.set_text(msg)
            if active is not None:
                quick_label = "Tap Again" if armed else "Unload"
                btn_ctx.add_class("afc-quick-warn")
                btn_ctx.add_class("color2")
            else:
                quick_label = "Tap Again" if armed else "Reset"
                btn_ctx.add_class("afc-quick-danger")
                btn_ctx.add_class("color4")
            if armed:
                btn_ctx.add_class("afc-armed")
        elif self._state.busy_stage:
            self._header_dot.set_color("#29B6F6")
            stage = self._state.busy_stage
            self._header_label.set_tooltip_text(stage)
            if limited:
                match = re.match(r"(Loading|Unloading) lane[ _]*(\d+)", stage, re.I)
                if match:
                    verb = "Load" if match[1].lower() == "loading" else "Unload"
                    stage = f"{verb}{separator}L{match[2]}"
            self._header_label.set_text(stage if limited else f"{stage}{next_suffix}")
            quick_label = "Busy"
        elif self._state.bypass_active:
            self._header_dot.set_color("#FF9800")
            self._header_label.set_text("Bypass On" if self._bypass_seen else "Bypass Active")
        elif show_progress:
            self._header_dot.set_color(active.color_hex if active else "#78909C")
            lane_text = " " + active.display_name.replace("Lane ", "L", 1) if active else ""
            # Keep the count readable alongside a pager and optional view switch.
            stacked = narrow or compact
            caption = "Print" if stacked else "Printing"
            counter = self._state.toolchange_progress
            changes = counter if limited else f"Tool changes {counter}"
            self._header_label.set_text(f"{caption}{lane_text}" + ("\n" if stacked else " · ") + changes)
            self._header_label.set_tooltip_text(f"Tool changes {counter}")
        elif active is not None:
            self._header_dot.set_color(active.color_hex)
            mat = f" · {active.material}" if active.material else ""
            if self._state.is_toolchanger and active.on_shuttle:
                prefix = "Printing" if self._state.is_printing else "On Shuttle"
            else:
                prefix = "Printing" if self._state.is_printing else "Loaded"
            lane_id = active.display_name.replace("Lane ", "L", 1)
            full_status = f"{prefix}: {active.display_name}{mat}{next_suffix}"
            self._header_label.set_tooltip_text(full_status)
            if self._state.is_printing and limited:
                label = "Print" if narrow or (compact and self._layout.font_size >= 16) else "Printing"
                status = f"{label}{separator}{lane_id}"
            elif armed:
                target = lane_id if narrow or (short_status and self._layout.font_size >= 14) else active.display_name
                verb = "Dock" if standalone_shuttle else "Unload"
                status = f"{verb}{separator}{target}?"
            elif narrow:
                status = lane_id
            elif compact and self._layout.font_size >= 14:
                status = active.display_name
            elif compact or (short_status and self._layout.font_size >= 14):
                status = f"{prefix}: {active.display_name}"
            else:
                status = full_status
            self._header_label.set_text(status)
            quick_label = "Tap Again" if armed else ("Dock" if standalone_shuttle else "Unload")
            btn_ctx.add_class("afc-quick-warn")
            btn_ctx.add_class("color2")
            if armed:
                btn_ctx.add_class("afc-armed")
        else:
            self._header_dot.set_color("#78909C")
            if self._state.is_printing:
                self._header_label.set_text("Print" if narrow else "Printing")
            else:
                self._header_label.set_text("Idle" if narrow else "Unloaded" if short_status else f"No Filament Loaded{next_suffix}")

        hint = {"Prep": "Run AFC Prep", "Unload": "Unload Toolhead", "Dock": "Dock Toolhead"}.get(quick_label)
        if hint:
            self._quick_icon.set_kind("unload" if quick_label == "Dock" else quick_label.lower())
            btn_ctx.add_class("afc-header-icon")
        self._quick_action_btn.set_label("" if hint else quick_label)
        self._quick_action_btn.set_image(self._quick_icon if hint else None)
        self._quick_action_btn.get_accessible().set_name(quick_label)
        self._quick_action_btn.set_tooltip_text(hint)
        # Give the unload prompt the disabled arrow's space, keeping the second tap in place.
        show_bypass = (self._bypass_seen or self._bypass_target is not None) and not show_progress
        self._set_visible(self._bypass_btn, show_bypass and not (armed and active is not None))
        self._render_bypass_controls(confirming_bypass, short_status)

        hide_pager = compact and (confirming_bypass or armed or self._bypass_target is not None)
        self._set_visible(self._pager_box, self._layout.total_pages > 1 and not hide_pager)
        if self._layout.total_pages > 1:
            page = f"{self._current_page + 1}/{self._layout.total_pages}"
            self._set_visible(self._prev_btn, not compact)
            self._set_visible(self._page_label, not compact)
            self._page_label.set_text(page)
            self._next_btn.set_label(f"{page} ▶" if compact else "▶")
            self._prev_btn.set_sensitive(self._current_page > 0)
            self._next_btn.set_sensitive(compact or self._current_page < self._layout.total_pages - 1)

    def _confirming_bypass(self) -> bool:
        return self._confirmation == ("overview", gcode_virtual_bypass(not self._state.bypass_active), None)

    def _show_print_progress(self) -> bool:
        state = self._state
        return bool(state.is_printing and state.toolchange_progress and not state.error_state
                    and not state.busy_stage and not state.bypass_active and self._status_current()
                    and self._bypass_target is None and (not self._bypass_seen or self._bypass_current()))

    def _render_bypass_controls(self, confirming: bool, short_status: bool) -> None:
        narrow = self._layout.narrow_header
        enabling = confirming and not self._state.bypass_active
        pending = self._bypass_target is not None
        current = self._status_current()
        uncertain = self._bypass_seen and not self._bypass_current()
        self._bypass_btn.set_sensitive(self._can_toggle_bypass())
        ctx = self._bypass_btn.get_style_context()
        ctx.remove_class("afc-bypass-on")
        ctx.remove_class("afc-armed")
        if pending or uncertain or not current:
            name = "Waiting…" if pending else "Bypass unavailable"
            caption = "…" if pending else "?"
            hint = name
        elif enabling:
            ctx.add_class("afc-armed")
            name = caption = "Tap Again"
            hint = "Enable bypass"
        elif self._state.virtual_bypass:
            ctx.add_class("afc-bypass-on")
            name = "Use AFC" if confirming else "Bypass On"
            caption = "Use AFC" if confirming else ""
            hint = "Remove manual filament before returning to AFC"
        else:
            name, caption = "Bypass Off", ""
            hint = "Unload the lane first" if self._state.current_load else "Enable manual feed"
        self._bypass_btn.set_label(caption)
        self._bypass_btn.set_image(None if caption else self._bypass_icon)
        self._bypass_btn.get_accessible().set_name(name)
        self._bypass_btn.set_tooltip_text(f"{name} — {hint}" if name != hint else name)
        show_quick = not (self._state.bypass_active or enabling or pending or uncertain or self._show_print_progress())
        self._set_visible(self._quick_action_btn, show_quick)
        self._quick_action_btn.set_sensitive(show_quick and not self._actions_locked())

        banner = (current and self._state.bypass_active and not self._bypass_dismissed
                  and self._bypass_target is not True and not uncertain)
        self._set_visible(self._bypass_banner, banner)
        self._grid_scroll.set_sensitive(not banner and not pending)
        grid_ctx = self._grid_scroll.get_style_context()
        if banner:
            grid_ctx.add_class("afc-bypass-dim")
        else:
            grid_ctx.remove_class("afc-bypass-dim")

        if pending and time.monotonic() >= self._bypass_deadline:
            self._header_label.set_text("Bypass unconfirmed")
        elif not current:
            self._header_label.set_text("Waiting for printer status...")
        elif pending:
            progress = "Enabling bypass…" if self._bypass_target else "Returning to AFC…"
            self._header_label.set_text("Waiting…" if narrow else progress)
        elif uncertain:
            self._header_label.set_text("Check bypass status")
        elif enabling:
            self._header_label.set_text("Bypass?" if narrow else "Enable bypass?")
        elif confirming:
            prompt = "Remove filament" if short_status and self._layout.font_size >= 16 else "Remove filament first"
            self._header_label.set_text("Path clear?" if narrow else prompt)
        elif self._afc_command_active():
            self._header_label.set_text("Waiting…" if narrow else "Waiting for AFC…")
        elif self._refresh_banner:
            self._header_label.set_text(self._refresh_banner)

    @staticmethod
    def _set_visible(widget, visible: bool) -> None:
        widget.set_no_show_all(not visible)
        if visible:
            widget.show()
        else:
            widget.hide()

    def _render_lane_grid(self) -> None:
        groups = self._filter_groups()
        show_hybrid = bool(groups)
        self._set_visible(self._hybrid_filter_scroll, show_hybrid)
        if show_hybrid:
            use_grid = len(groups) <= 3 or (len(groups) <= 4 and self._layout.panel_width >= 560)
            groups_key = (tuple(groups), use_grid)
            if groups_key != self._hybrid_filter_key:
                for child in self._hybrid_filter_row.get_children():
                    self._hybrid_filter_row.remove(child)
                    child.destroy()
                self._hybrid_filter_btns.clear()
                for key, label in groups:
                    btn = self._make_choice_button(label, active=(key == self._hybrid_filter))
                    btn.connect("clicked", lambda _w, m=key: self._on_set_hybrid_filter(m))
                    self._hybrid_filter_btns[key] = btn
                    self._hybrid_filter_row.pack_start(btn, use_grid, use_grid, 0)
                self._hybrid_filter_row.set_homogeneous(use_grid)
                self._hybrid_filter_key = groups_key
            base_labels = dict(groups)
            for key, btn in self._hybrid_filter_btns.items():
                status_cls, prefix = self._filter_pill_status(key)
                lbl_widget = btn.get_children()[0] if btn.get_children() else None
                new_text = f"{prefix}{base_labels.get(key, '')}"
                if lbl_widget is not None and lbl_widget.get_text() != new_text:
                    lbl_widget.set_text(new_text)
                ctx = btn.get_style_context()
                for cls in ("afc-pill-active", "afc-pill-next", "afc-pill-error"):
                    ctx.remove_class(cls)
                if status_cls:
                    ctx.add_class(status_cls)
                if key == self._hybrid_filter:
                    ctx.add_class("afc-choice-current")
                    ctx.add_class("active")
                else:
                    ctx.remove_class("afc-choice-current")
                    ctx.remove_class("active")
            self._hybrid_filter_scroll.show_all()

        per_page = self._layout.lanes_per_page
        start = self._current_page * per_page
        page_lanes = self._visible_lanes()[start : start + per_page]
        lane_names = tuple(lane.name for lane in page_lanes)
        signature = (
            lane_names,
            self._layout.columns,
            self._layout.rows,
            self._layout.tier,
            self._layout.font_size,
            self._layout.vertical_cards,
            self._layout.tight_card,
            self._layout.unit_position,
        )

        if signature != self._grid_signature:
            for child in self._grid.get_children():
                self._grid.remove(child)
                child.destroy()
            self._cards.clear()

            # Match the tallest visible material/weight and badge rows on this page.
            # A lane without a weight then stays aligned without a dummy reading.
            meta_heights = Gtk.SizeGroup(mode=Gtk.SizeGroupMode.VERTICAL)
            badge_heights = Gtk.SizeGroup(mode=Gtk.SizeGroupMode.VERTICAL)
            cols = self._layout.columns
            total_on_page = len(page_lanes)
            use_half_cols = any(
                min(cols, total_on_page - r * cols) < cols
                for r in range(max(1, math.ceil(total_on_page / max(1, cols))))
            )
            single_card = total_on_page == 1 and self._layout.panel_width > 360
            for idx, lane in enumerate(page_lanes):
                card = _LaneCard(lane.name, self._layout, self._on_lane_selected)
                meta_heights.add_widget(card.meta_line)
                badge_heights.add_widget(card.status_badge)
                if single_card:
                    # Keep a lone card balanced instead of stretching full width.
                    card.set_hexpand(False)
                    card.set_halign(Gtk.Align.CENTER)
                    card.set_size_request(min(340, self._layout.panel_width - 2 * self._layout.outer_margin), -1)
                row = idx // cols
                col = idx % cols
                if use_half_cols:
                    in_row = min(cols, total_on_page - row * cols)
                    offset = cols - in_row if in_row < cols else 0
                    self._grid.attach(card, offset + col * 2, row, 2, 1)
                else:
                    self._grid.attach(card, col, row, 1, 1)
                self._cards[lane.name] = card

            self._grid_signature = signature
            self._grid.show_all()

        show_unit = len(self._state.units) > 1 or (
            self._state.is_toolchanger and len(self._state.extruders) > 1
        )
        for lane in page_lanes:
            card = self._cards.get(lane.name)
            if card is not None:
                card.update_lane(lane, self._layout, show_unit=show_unit)

    def _render_detail(self, lane: LaneInfo) -> None:
        dimmed = lane.status == STATUS_EMPTY
        self._detail_swatch.set_diameter(36 if self._layout.compact_header else 48)
        self._detail_swatch.set_swatch(
            lane.color_hex,
            dimmed=dimmed,
            active=(lane.on_shuttle if (lane.on_shuttle or lane.is_docked_loaded) else lane.is_active),
            fill=fill_fraction(lane.weight_g),
            spinning=(lane.status == STATUS_BUSY),
            is_standalone=lane.is_standalone,
        )

        tool_suffix = f" · {lane.tool_map}" if lane.tool_map else ""
        self._detail_title.set_text(f"{lane.display_name}{tool_suffix}")

        sub_parts: List[str] = [lane.material_display]
        if not dimmed:
            d_ext, d_bed = default_temps_for_material(
                lane.material or "PLA", csv_temps=self._csv_temps
            )
            ext_t = lane.extruder_temp if (lane.extruder_temp and lane.extruder_temp > 0) else d_ext
            bed_t = lane.bed_temp if (lane.bed_temp is not None and lane.bed_temp >= 0) else d_bed
            sub_parts.append(f"{ext_t}/{bed_t}°")
        if lane.weight_display and not dimmed:
            sub_parts.append(lane.weight_display)
        if lane.color_name and not dimmed:
            sub_parts.append(lane.color_name)
        if lane.runout_lane:
            backup = self._state.get_lane(lane.runout_lane)
            sub_parts.append(f"Backup: {backup.display_name if backup else lane.runout_lane}")
        if lane.unit and len(self._state.units) > 1:
            sub_parts.append(lane.unit.replace("_", " "))
        if self._state.is_toolchanger and lane.extruder_name:
            sub_parts.append(lane.extruder_name)
        self._detail_subtitle.set_text(" · ".join(sub_parts))

        self._detail_badge.set_text(lane.badge_text)
        badge_ctx = self._detail_badge.get_style_context()
        for cls in _LaneCard._BADGE_CLASSES:
            badge_ctx.remove_class(cls)
        badge_ctx.add_class(f"afc-badge-{lane.visual_state}")

        p_ctx = self._primary_action_btn.get_style_context()
        s_ctx = self._secondary_action_btn.get_style_context()
        all_btn_classes = (
            "afc-btn-primary",
            "afc-btn-warn",
            "afc-btn-danger",
            "afc-btn-secondary",
            "color1",
            "color2",
            "color3",
            "color4",
        )
        for cls in all_btn_classes:
            p_ctx.remove_class(cls)
            s_ctx.remove_class(cls)

        edits_locked = self._actions_locked()
        locked = edits_locked or self._state.bypass_active
        armed = self._confirmation[1] if self._confirmation and self._confirmation[2] == lane.name else ""
        eject_armed = armed.startswith("LANE_UNLOAD")
        cmds = getattr(self._printer, "available_commands", None) or {}
        can_select_tool = bool(
            self._state.is_toolchanger and lane.is_standalone
            and lane.extruder_name and "AFC_SELECT_TOOL" in cmds
        )
        can_unselect_tool = bool(self._state.is_toolchanger and lane.is_standalone and "AFC_UNSELECT_TOOL" in cmds)

        if self._state.is_toolchanger and lane.on_shuttle and can_unselect_tool:
            self._set_action_button(
                self._primary_action_icon,
                self._primary_action_label,
                "unload",
                "Tap Again to Dock" if armed == gcode_unselect_tool() else "Dock Tool",
                "#FB8C00",
            )
            p_ctx.add_class("afc-btn-warn")
            p_ctx.add_class("color2")
            self._primary_action_btn.set_sensitive(not locked)

            if lane.status == STATUS_ERROR or self._state.error_state:
                self._set_action_button(
                    self._secondary_action_icon,
                    self._secondary_action_label,
                    "reset",
                    "Tap Again to Reset" if armed == gcode_reset() else "Reset AFC",
                    "#FFFFFF",
                )
                s_ctx.add_class("afc-btn-danger")
                s_ctx.add_class("color4")
                self._secondary_action_btn.set_sensitive(not locked)
            elif not lane.is_standalone:
                self._set_action_button(
                    self._secondary_action_icon,
                    self._secondary_action_label,
                    "unload",
                    "Tap Again to Unload" if armed == gcode_unload_tool() else "Unload Toolhead",
                    "#2196F3",
                )
                s_ctx.add_class("afc-btn-secondary")
                s_ctx.add_class("color1")
                self._secondary_action_btn.set_sensitive(not locked)
            else:
                self._set_action_button(
                    self._secondary_action_icon,
                    self._secondary_action_label,
                    "unload",
                    "On Shuttle",
                    "#2196F3",
                )
                s_ctx.add_class("afc-btn-secondary")
                self._secondary_action_btn.set_sensitive(False)
        elif self._state.is_toolchanger and lane.is_docked_loaded and can_select_tool:
            select_script = gcode_select_tool(lane.extruder_name)
            self._set_action_button(
                self._primary_action_icon,
                self._primary_action_label,
                "load",
                "Tap Again to Pick Up" if armed == select_script else "Pick Up Tool",
                "#4CAF50",
            )
            p_ctx.add_class("afc-btn-primary")
            p_ctx.add_class("color3")
            self._primary_action_btn.set_sensitive(not locked and lane.status != STATUS_BUSY)

            if lane.is_standalone:
                self._set_action_button(
                    self._secondary_action_icon,
                    self._secondary_action_label,
                    "load",
                    "Docked",
                    "#2196F3",
                )
                s_ctx.add_class("afc-btn-secondary")
                self._secondary_action_btn.set_sensitive(False)
            else:
                self._set_action_button(
                    self._secondary_action_icon,
                    self._secondary_action_label,
                    "eject",
                    "Tap Again to Eject" if eject_armed else "Eject Spool",
                    "#FFFFFF" if eject_armed else "#2196F3",
                )
                s_ctx.add_class("afc-btn-danger" if eject_armed else "afc-btn-secondary")
                s_ctx.add_class("color4" if eject_armed else "color1")
                self._secondary_action_btn.set_sensitive(not locked and lane.status != STATUS_BUSY)
        elif self._state.is_toolchanger and lane.is_docked_loaded and not lane.is_standalone:
            # Hybrid MMU-fed lane on a docked toolhead: swap via CHANGE_TOOL LANE=...
            # instead of falling through to TOOL_UNLOAD (which unloads the shuttle head).
            self._set_action_button(
                self._primary_action_icon,
                self._primary_action_label,
                "load",
                "Loading..." if lane.status == STATUS_BUSY else "Load to Toolhead",
                "#4CAF50",
            )
            p_ctx.add_class("afc-btn-primary")
            p_ctx.add_class("color3")
            self._primary_action_btn.set_sensitive(not locked and lane.status != STATUS_BUSY)

            self._set_action_button(
                self._secondary_action_icon,
                self._secondary_action_label,
                "eject",
                "Tap Again to Eject" if eject_armed else "Eject Spool",
                "#FFFFFF" if eject_armed else "#2196F3",
            )
            s_ctx.add_class("afc-btn-danger" if eject_armed else "afc-btn-secondary")
            s_ctx.add_class("color4" if eject_armed else "color1")
            self._secondary_action_btn.set_sensitive(not locked and lane.status != STATUS_BUSY)
        elif lane.is_active:
            self._set_action_button(
                self._primary_action_icon,
                self._primary_action_label,
                "unload",
                "Tap Again to Unload" if armed == gcode_unload_tool() else "Unload Toolhead",
                "#FB8C00",
            )
            p_ctx.add_class("afc-btn-warn")
            p_ctx.add_class("color2")
            self._primary_action_btn.set_sensitive(not locked)

            if lane.status == STATUS_ERROR or self._state.error_state:
                self._set_action_button(
                    self._secondary_action_icon,
                    self._secondary_action_label,
                    "reset",
                    "Tap Again to Reset" if armed == gcode_reset() else "Reset AFC",
                    "#FFFFFF",
                )
                s_ctx.add_class("afc-btn-danger")
                s_ctx.add_class("color4")
                self._secondary_action_btn.set_sensitive(not locked)
            elif self._state.is_toolchanger and lane.on_shuttle and "AFC_UNSELECT_TOOL" in cmds:
                dock_armed = armed == gcode_unselect_tool()
                self._set_action_button(
                    self._secondary_action_icon,
                    self._secondary_action_label,
                    "unload",
                    "Tap Again to Dock" if dock_armed else "Dock Tool",
                    "#FB8C00",
                )
                s_ctx.add_class("afc-btn-warn")
                s_ctx.add_class("color2")
                self._secondary_action_btn.set_sensitive(not locked)
            else:
                self._set_action_button(
                    self._secondary_action_icon,
                    self._secondary_action_label,
                    "eject",
                    "Unload First",
                    "#2196F3",
                )
                s_ctx.add_class("afc-btn-secondary")
                self._secondary_action_btn.set_sensitive(False)
        elif lane.status == STATUS_ERROR or self._state.error_state:
            self._set_action_button(
                self._primary_action_icon,
                self._primary_action_label,
                "reset",
                "Tap Again to Reset" if armed == gcode_reset() else "Reset AFC",
                "#FFFFFF",
            )
            p_ctx.add_class("afc-btn-danger")
            p_ctx.add_class("color4")
            self._primary_action_btn.set_sensitive(not locked)

            self._set_action_button(
                self._secondary_action_icon,
                self._secondary_action_label,
                "eject",
                "Tap Again to Eject" if eject_armed else "Eject Spool",
                "#FFFFFF" if eject_armed else "#2196F3",
            )
            s_ctx.add_class("afc-btn-danger" if eject_armed else "afc-btn-secondary")
            s_ctx.add_class("color4" if eject_armed else "color1")
            self._secondary_action_btn.set_sensitive(not locked)
        elif lane.status == STATUS_EMPTY:
            self._set_action_button(
                self._primary_action_icon,
                self._primary_action_label,
                "prep",
                "Run Prep",
                "#4CAF50",
            )
            p_ctx.add_class("afc-btn-primary")
            p_ctx.add_class("color3")
            self._primary_action_btn.set_sensitive(not locked)

            self._set_action_button(
                self._secondary_action_icon,
                self._secondary_action_label,
                "load",
                "Force Load",
                "#2196F3",
            )
            s_ctx.add_class("afc-btn-secondary")
            s_ctx.add_class("color1")
            self._secondary_action_btn.set_sensitive(not locked)
        else:
            self._set_action_button(
                self._primary_action_icon,
                self._primary_action_label,
                "load",
                "Loading..." if lane.status == STATUS_BUSY else "Load to Toolhead",
                "#4CAF50",
            )
            p_ctx.add_class("afc-btn-primary")
            p_ctx.add_class("color3")
            self._primary_action_btn.set_sensitive(not locked and lane.status != STATUS_BUSY)

            self._set_action_button(
                self._secondary_action_icon,
                self._secondary_action_label,
                "eject",
                "Tap Again to Eject" if eject_armed else "Eject Spool",
                "#FFFFFF" if eject_armed else "#2196F3",
            )
            s_ctx.add_class("afc-btn-danger" if eject_armed else "afc-btn-secondary")
            s_ctx.add_class("color4" if eject_armed else "color1")
            self._secondary_action_btn.set_sensitive(not locked and lane.status != STATUS_BUSY)

        self._edit_trigger_btn.set_sensitive(not edits_locked)
        self._spool_trigger_btn.set_label(
            "Change Spool" if lane.spool_id is not None else "Assign Spool"
        )
        self._spool_trigger_btn.set_sensitive(not edits_locked)

        show_preheat = (
            not locked
            and self._state.is_lane_nozzle_cold(lane)
            and (lane.is_active or lane.is_docked_loaded or lane.on_shuttle or lane.status == "ready")
        )
        if show_preheat:
            target_t = afc_data.nozzle_target(lane.extruder_temp)
            suffix = " (limit)" if lane.extruder_temp and lane.extruder_temp > target_t else ""
            heater_lbl = lane.extruder_name if (self._state.is_toolchanger and lane.extruder_name) else "Nozzle"
            self._preheat_btn.set_label(f"Heat {heater_lbl} to {target_t}°C{suffix}")
            self._preheat_btn.set_no_show_all(False)
            self._preheat_btn.show()
        else:
            self._preheat_btn.set_no_show_all(True)
            self._preheat_btn.hide()

        show_preheat_bed = (
            not locked
            and (lane.is_active or lane.is_docked_loaded or lane.on_shuttle or lane.status == "ready")
            and self._state.needs_bed_heat(afc_data.bed_target(lane.bed_temp or 0))
        )
        if show_preheat_bed and lane.bed_temp is not None:
            target_bed = afc_data.bed_target(lane.bed_temp)
            suffix = " (limit)" if target_bed < lane.bed_temp else ""
            self._preheat_bed_btn.set_label(f"Heat Bed to {target_bed}°C{suffix}")
            self._preheat_bed_btn.set_no_show_all(False)
            self._preheat_bed_btn.show()
        else:
            self._preheat_bed_btn.set_no_show_all(True)
            self._preheat_bed_btn.hide()

        if show_preheat or show_preheat_bed:
            self._preheat_row.set_no_show_all(False)
            self._preheat_row.show()
        else:
            self._preheat_row.set_no_show_all(True)
            self._preheat_row.hide()

        if self._feedback_timer_id is None:
            lane_nozzle_temp = self._state.extruder_temp_for_lane(lane)
            if not self._status_current():
                self._set_notice("Waiting for printer status...", "warn")
            elif self._state.is_printing:
                self._set_notice("Print in progress — manual filament actions locked", "warn")
            elif self._state.bypass_active or self._bypass_target is not None:
                self._set_notice("Bypass — lane motion locked", "warn")
            elif lane.status == STATUS_ERROR or self._state.error_state:
                base_msg = self._state.message or "AFC fault detected. Clear jam and tap Reset."
                sensor_line = lane.path_summary(self._state.toolhead_sensor_for_lane(lane))
                self._set_notice(f"{base_msg}\n{sensor_line}", "error")
            elif locked:
                self._set_notice(f"AFC working: {self._state.busy_stage or 'Busy'}", "info")
            elif show_preheat and lane_nozzle_temp is not None:
                heater_lbl = lane.extruder_name if (self._state.is_toolchanger and lane.extruder_name) else "Nozzle"
                self._set_notice(
                    f"{heater_lbl} is cold ({int(round(lane_nozzle_temp))}°C) — heat before swapping.",
                    "warn",
                )
            elif lane.status == STATUS_EMPTY:
                self._set_notice(
                    f"Insert filament into {lane.display_name} to auto-prep.",
                    "info",
                )
            elif eject_armed:
                self._set_notice(
                    f"Tap Eject again to pull filament out of {lane.display_name}.",
                    "warn",
                )
            else:
                self._set_notice("", None)

    def _apply_conditional_visibility(self) -> None:
        if not self._detail_notice.get_text():
            self._detail_notice.hide()
        else:
            self._detail_notice.show()

        if not self._is_spoolman_enabled():
            self._spool_trigger_btn.hide()
        else:
            self._spool_trigger_btn.show()

    def _set_notice(self, text: str, level: Optional[str]) -> None:
        self._detail_notice.set_text(text)
        ctx = self._detail_notice.get_style_context()
        for cls in ("afc-notice-info", "afc-notice-warn", "afc-notice-error", "afc-notice-ok"):
            ctx.remove_class(cls)
        if level:
            ctx.add_class(f"afc-notice-{level}")
        if text:
            self._detail_notice.show()
        else:
            self._detail_notice.hide()

    def _show_temporary_feedback(self, text: str) -> None:
        self._clear_feedback_timer()
        self._set_notice(text, "ok")
        self._feedback_timer_id = GLib.timeout_add_seconds(3, self._on_feedback_expired)

    def _on_feedback_expired(self) -> bool:
        self._feedback_timer_id = None
        if self._selected_lane:
            lane = self._state.get_lane(self._selected_lane)
            if lane is not None:
                self._render_detail(lane)
        return False

    def _clear_feedback_timer(self) -> None:
        if self._feedback_timer_id is not None:
            GLib.source_remove(self._feedback_timer_id)
            self._feedback_timer_id = None

    def _clear_refresh_timers(self) -> None:
        if self._refresh_timer_id is not None:
            GLib.source_remove(self._refresh_timer_id)
            self._refresh_timer_id = None
        if self._refresh_follow_timer_id is not None:
            GLib.source_remove(self._refresh_follow_timer_id)
            self._refresh_follow_timer_id = None

    def _clear_refresh_banner(self) -> bool:
        self._refresh_timer_id = None
        self._refresh_banner = ""
        self._set_choice_button_label(self._settings_refresh, "Refresh printer status")
        if self._state.available:
            self._render_header()
        return False

    @staticmethod
    def _set_choice_button_label(btn: Gtk.Button, text: str) -> None:
        children = btn.get_children()
        if children and hasattr(children[0], "set_text"):
            children[0].set_text(text)
        else:
            btn.set_label(text)

    def _on_settings_refresh_clicked(self, widget: Gtk.Widget) -> None:
        self._set_choice_button_label(self._settings_refresh, "Refreshing…")
        self._on_refresh_all(widget)

    def _on_refresh_follow_poll(self) -> bool:
        self._refresh_follow_timer_id = None
        if not self._panel_active:
            return False
        self._force_sync_once = True
        self._fallback_poll = self._poll_serial + 1
        self._poll_afc_status()
        return False

    def _try_spool_fallback(self) -> None:
        # Both the inventory fetch and a subsequent AFC poll must have finished.
        if (not self._fallback_spools or self._fallback_poll is None
                or self._accepted_serial < self._fallback_poll or self._spools_loading):
            return
        expected = self._fallback_spools
        self._fallback_spools = {}
        self._fallback_poll = None
        if not self._spools_error:
            self._apply_spoolman_fallback_for_incomplete_lanes(expected)

    def _reconnect_ws_if_needed(self) -> None:
        ws = getattr(self._screen, "_ws", None)
        if ws is None:
            return
        is_closed = (getattr(ws, "connected", True) is False) or bool(getattr(ws, "closing", False))
        if not is_closed:
            return
        for target, method in (
            (self._screen, "reconnect_ws"),
            (ws, "retry"),
            (ws, "connect"),
        ):
            fn = getattr(target, method, None)
            if callable(fn):
                try:
                    fn()
                    break
                except Exception as exc:
                    logging.warning("AFC Touch %s failed: %s", method, exc)

    def _refresh_moonraker_connection(self) -> None:
        """Reconnect a dropped Moonraker WebSocket and force fresh AFC object discovery."""
        self._reconnect_ws_if_needed()
        self._afc_objects = []
        self._force_sync_once = True
        ws = getattr(self._screen, "_ws", None)
        if ws is not None and hasattr(ws, "send_method"):
            try:
                self._request_object_list(ws)
                return
            except Exception as exc:
                logging.debug("AFC Touch refresh objects.list failed: %s", exc)
        self._discover_and_poll_afc()

    def _resync_incomplete_spool_lanes(self, force: bool = False) -> None:
        """Heal loaded lanes that have a Spoolman ID but missing metadata (e.g. boot 503 race)."""
        if self._actions_locked() or not self._is_spoolman_enabled():
            return
        now = time.monotonic()
        incomplete = []
        for lane in self._state.lanes:
            if lane.name in self._spool_changes or lane.status == STATUS_EMPTY or lane.spool_id is None or lane.material:
                continue
            last_ts = self._last_spool_resync_ts.get(lane.name, 0.0)
            if not force and last_ts > 0.0 and (now - last_ts) < 30.0:
                continue
            incomplete.append(lane)
        if not incomplete:
            return
        for lane in incomplete:
            self._last_spool_resync_ts[lane.name] = now
            self._send_gcode(self._refresh_btn, gcode_set_spool_id(lane.name, lane.spool_id))
        self._fallback_spools = {lane.name: lane.spool_id for lane in incomplete}
        self._fallback_poll = None
        self._fetch_spoolman_spools(force=True)
        self._clear_refresh_timers()
        self._refresh_follow_timer_id = GLib.timeout_add(700, self._on_refresh_follow_poll)

    def _apply_spoolman_fallback_for_incomplete_lanes(self, expected: Optional[Dict[str, int]] = None) -> None:
        """If AFC's internal Moonraker HTTP failed, apply fetched SpoolInfo fields directly."""
        if self._actions_locked() or not self._spools:
            return
        by_id = {s.spool_id: s for s in self._spools}
        for lane in self._state.lanes:
            if lane.name in self._spool_changes or lane.status == STATUS_EMPTY or lane.spool_id is None or lane.material:
                continue
            if expected is not None and expected.get(lane.name) != lane.spool_id:
                continue
            spool = by_id.get(lane.spool_id)
            if spool is None:
                continue
            if spool.material and not afc_data.valid_material(spool.material):
                logging.warning("AFC Touch: unsupported material %r for %s", spool.material, lane.name)
                self._refresh_banner = f"Check material for {lane.display_name}"
                self._render_header()
                continue
            if spool.material:
                self._send_gcode(self._refresh_btn, gcode_set_material(lane.name, spool.material))
            self._send_gcode(self._refresh_btn, gcode_set_color(lane.name, spool.color_hex))
            weight = spool.remaining_weight_g
            if weight is not None:
                self._send_gcode(self._refresh_btn, gcode_set_weight(lane.name, int(round(weight))))

    def _on_refresh_all(self, widget: Gtk.Widget) -> None:
        """Resync loaded Spoolman spools, reload config presets, and refresh Moonraker."""
        self._reset_confirmation()
        settings = load_settings()
        if (settings.after_unload != self._settings.after_unload
                or settings.standby_temp != self._settings.standby_temp):
            self._unload_request = None
        self._settings = settings
        self._reload_csv_presets()
        self._clear_refresh_timers()
        self._fallback_spools.clear()
        self._accepted_serial = self._poll_serial
        self._manual_refresh = hasattr(getattr(self._screen, "_ws", None), "send_method")
        if self._manual_refresh:
            self._refresh_banner = "Refreshing Moonraker..."
            self._render_header()
            self._refresh_moonraker_connection()
        else:
            self._refresh_loaded_spools(widget)

    def _refresh_loaded_spools(self, widget: Gtk.Widget) -> None:
        # Wait for fresh lane IDs before asking AFC to refresh their metadata.
        synced = {}
        spoolman_enabled = self._is_spoolman_enabled()
        if spoolman_enabled:
            if not self._actions_locked():
                now = time.monotonic()
                for lane in self._state.lanes:
                    if lane.name not in self._spool_changes and lane.status != STATUS_EMPTY and lane.spool_id is not None:
                        self._last_spool_resync_ts[lane.name] = now
                        if self._send_gcode(widget, gcode_set_spool_id(lane.name, lane.spool_id)):
                            synced[lane.name] = lane.spool_id
            self._fallback_spools = synced
            self._fallback_poll = None
            self._fetch_spoolman_spools(force=True)

        self._clear_refresh_timers()
        synced_count = len(synced)
        if synced_count > 0:
            plural = "spool" if synced_count == 1 else "spools"
            self._refresh_banner = f"Refreshing {synced_count} loaded {plural}"
            self._refresh_follow_timer_id = GLib.timeout_add(700, self._on_refresh_follow_poll)
        else:
            self._refresh_banner = "Refreshing Moonraker..."
        self._refresh_timer_id = GLib.timeout_add(2200, self._clear_refresh_banner)
        self._sync_from_printer()

    # ------------------------------------------------------------------
    # User Interaction Handlers
    # ------------------------------------------------------------------

    def _send_tracked_afc(self, script: str, on_complete=None) -> bool:
        # Connection + printer own the pending command lock so reopening the panel
        # on the same socket preserves it. Menu session owns optional follow-ups only.
        ws, session = self._screen._ws, self._session
        request = self._afc_command = _AFCCommand(ws, self._printer, time.monotonic() + 300)
        if self._refresh_banner in ("Command failed", "AFC command timed out"):
            self._refresh_banner = ""

        def ack(response, *_):
            if (self._afc_command is not request or request.acknowledged
                    or getattr(self._screen, "_ws", None) is not ws
                    or self._printer is not request.printer):
                return
            request.acknowledged = True
            self._afc_command = None
            if not self._panel_active:
                return
            self._accepted_serial = self._poll_serial
            if on_complete is not None and self._session is session:
                on_complete(response)
            else:
                if not isinstance(response, dict) or response.get("result") != "ok" or "error" in response:
                    self._set_header_notice("Command failed")
                    self._render_header()
                self._poll_afc_status()

        sent = False
        try:
            sent = ws.send_method("printer.gcode.script", {"script": script}, ack) is not False
            return sent
        finally:
            if not sent and self._afc_command is request:
                self._afc_command = None

    def _send_gcode(self, widget: Gtk.Widget, script: str, on_complete=None, *, track: bool = False) -> bool:
        if self._actions_locked():
            return False
        logging.info("AFC Lite sending G-code: %s", script)
        try:
            ws = getattr(self._screen, "_ws", None)
            if track and ws is not None and hasattr(ws, "send_method"):
                return self._send_tracked_afc(script, on_complete)
            if on_complete is not None:
                if ws is None or not hasattr(ws, "send_method"):
                    logging.warning("AFC Lite cannot send tracked G-code '%s': Moonraker disconnected", script)
                    return False
                printer, session = self._printer, self._session
                called = False

                def guarded_complete(response, *_):
                    nonlocal called
                    if (called or not self._panel_active
                            or getattr(self._screen, "_ws", None) is not ws
                            or self._printer is not printer
                            or self._session is not session):
                        return
                    called = True
                    on_complete(response)

                sent = ws.send_method("printer.gcode.script", {"script": script}, guarded_complete)
            elif hasattr(self._screen, "_send_action"):
                sent = self._screen._send_action(
                    widget,
                    "printer.gcode.script",
                    {"script": script},
                )
            elif hasattr(self._screen, "_ws") and hasattr(self._screen._ws, "klippy"):
                sent = self._screen._ws.klippy.gcode_script(script)
            else:
                logging.error("AFC Lite could not find KlipperScreen command dispatcher")
                return False
            return sent is not False
        except Exception as exc:
            logging.error("AFC Lite failed to send G-code '%s': %s", script, exc)
            return False

    def _on_dismiss_bypass(self, _widget: Gtk.Widget) -> None:
        self._bypass_dismissed = True
        self._reset_confirmation()
        self._render_header()

    def _set_header_notice(self, message: str, duration_ms: int = 4000) -> None:
        if self._refresh_timer_id is not None:
            GLib.source_remove(self._refresh_timer_id)
        self._refresh_banner = message
        self._refresh_timer_id = GLib.timeout_add(duration_ms, self._clear_refresh_banner)

    def _on_bypass_clicked(self, _widget: Gtk.Widget) -> None:
        if self._stack.get_visible_child_name() != "overview" or not self._can_toggle_bypass():
            if self._confirming_bypass():
                self._reset_confirmation()
                self._render_header()
            return
        target = not self._state.virtual_bypass
        script = gcode_virtual_bypass(target)
        if not self._confirmed("overview", script, None):
            return
        self._reset_confirmation()
        # KlipperScreen's automatic busy callback can re-enable a button on
        # command acknowledgement. Only the following object poll can do that.
        if not self._send_gcode(None, script):
            self._set_header_notice("Bypass failed")
            self._render_header()
            return
        self._unload_request = None
        self._accepted_serial = self._poll_serial
        self._bypass_target = target
        self._bypass_deadline = time.monotonic() + 6
        self._refresh_banner = ""
        self._render()
        self._poll_afc_status()

    def _check_bypass_change(self, reported: AFCState) -> None:
        if (self._bypass_ws is not None and reported.virtual_bypass is self._bypass_target
                and not (self._bypass_target and reported.current_load)):
            self._bypass_target = None
        elif time.monotonic() >= self._bypass_deadline:
            self._bypass_target = None
            self._set_header_notice("Bypass unconfirmed")

    def _on_prev_page(self, _widget: Gtk.Widget) -> None:
        self._reset_confirmation()
        if self._current_page > 0:
            self._current_page -= 1
            if self._hybrid_filter == "all":
                self._settings = replace(self._settings, last_page=self._current_page)
                save_settings(self._settings)
            self._render()

    def _on_next_page(self, _widget: Gtk.Widget) -> None:
        self._reset_confirmation()
        if self._layout.compact_pager or self._current_page < self._layout.total_pages - 1:
            self._current_page = (self._current_page + 1) % self._layout.total_pages
            if self._hybrid_filter == "all":
                self._settings = replace(self._settings, last_page=self._current_page)
                save_settings(self._settings)
            self._render()

    def _on_lane_selected(self, lane_name: str) -> None:
        if self._bypass_target is not None or (self._state.bypass_active and not self._bypass_dismissed):
            return
        self._reset_confirmation()
        self._clear_feedback_timer()
        self._selected_lane = lane_name
        lane = self._state.get_lane(lane_name)
        if lane is not None:
            self._render_detail(lane)
            self._stack.set_visible_child_name("detail")
            self._apply_conditional_visibility()

    def _on_back_clicked(self, _widget: Gtk.Widget) -> None:
        self._reset_confirmation()
        self._clear_feedback_timer()
        self._selected_lane = None
        self._render_header()
        self._stack.set_visible_child_name("overview")

    def _on_subpage_back_to_detail(self, _widget: Gtk.Widget) -> None:
        self._form_token = object()
        if self._selected_lane is not None:
            lane = self._state.get_lane(self._selected_lane)
            if lane is not None:
                self._render_detail(lane)
                self._stack.set_visible_child_name("detail")
                self._apply_conditional_visibility()
                return
        self._stack.set_visible_child_name("overview")

    def _confirmation_context(self, state: AFCState) -> tuple:
        if self._confirmation and self._confirmation[0] == "maintenance":
            # A tool swap involves two lanes, either of which may have changed.
            return (state.current_load, state.error_state, state.bypass_active, state.toolhead_sensor,
                    tuple((l.name, l.tool_map, l.status, l.prep_sensor, l.load_sensor) for l in state.lanes))
        lane = state.get_lane(self._selected_lane) if self._selected_lane else state.active_lane
        return (state.current_load, state.error_state, state.bypass_active, state.busy_stage,
                state.is_printing, lane and (lane.name, lane.status, lane.prep_sensor, lane.spool_id))

    def _reset_confirmation(self) -> None:
        self._confirmation = None
        if self._confirm_timer is not None:
            GLib.source_remove(self._confirm_timer)
            self._confirm_timer = None

    def _on_confirmation_timeout(self) -> bool:
        self._confirm_timer = None
        self._confirmation = None
        self._render()
        return False

    def _confirmed(self, page, script, lane_name, now=None) -> bool:
        now = time.monotonic() if now is None else now
        key = (page, script, lane_name)
        if self._confirmation == key and now < self._confirm_until:
            return True
        self._reset_confirmation()
        self._confirmation = key
        self._confirm_until = now + 4
        self._confirm_timer = GLib.timeout_add(4000, self._on_confirmation_timeout)
        self._render()
        return False

    def _observe_load_target(self, status: dict) -> None:
        # Only record a load transition observed in this live session. An
        # already-loaded lane may have been reheated to a different target.
        if not self._job_idle() or self._state.error_state or self._state.bypass_active:
            self._observed_lane = self._load_target = None
            return
        if self._state.busy_stage or any(l.status == STATUS_BUSY for l in self._state.lanes):
            return
        lane = self._state.current_load or ""
        if lane == self._observed_lane:
            return
        target = (status.get("extruder") or {}).get("target")
        self._load_target = None
        if (self._observed_lane is not None and lane and status["toolhead"].get("extruder") == "extruder"
                and type(target) in (int, float) and 1 <= target <= 500):
            self._load_target = int(target)
        self._observed_lane = lane

    def _cooling_available(self, status: dict, heater: str = "extruder") -> bool:
        return (self._job_idle() and not self._state.error_state and not self._state.bypass_active
                and status.get("toolhead", {}).get("extruder") == heater
                and status.get("pause_resume", {}).get("is_paused") is False
                and status.get("virtual_sdcard", {}).get("is_active") is False)

    def _start_unload(self, widget, lane: LaneInfo) -> bool:
        self._unload_request = None
        mode = self._settings.after_unload
        heater = lane.extruder_name if (self._state.is_toolchanger and lane.extruder_name) else "extruder"
        target = {"last": self._load_target, "standby": self._settings.standby_temp, "off": 0}.get(mode)
        if (target is None or not self._cooling_available(self._afc_live_data, heater=heater)
                or (mode == "last" and self._observed_lane != lane.name)):
            return self._send_gcode(widget, gcode_unload_tool())
        request = _UnloadRequest(self._poll_ws, lane.name, target, time.monotonic() + 180, heater=heater)
        self._unload_request = request

        def completed(response, *_):
            if request is not self._unload_request or request.completed:
                return
            if (not isinstance(response, dict) or "error" in response or response.get("result") != "ok"
                    or request.socket is not self._poll_ws or not self._job_idle()
                    or time.monotonic() >= request.deadline):
                self._unload_request = None
                return
            # Ignore every query sent before Moonraker finished TOOL_UNLOAD.
            request.completed = True
            request.deadline = time.monotonic() + 6
            self._accepted_serial = self._poll_serial
            self._poll_afc_status()

        if self._send_gcode(widget, gcode_unload_tool(), completed):
            return True
        self._unload_request = None
        return False

    def _check_unload_cooling(self, status: dict) -> None:
        request = self._unload_request
        if not request.completed:
            if self._state.current_load not in (None, request.lane):
                self._unload_request = None
            return
        # A single fresh, complete snapshot gets one chance. Never retry on
        # a later unload, another tool, a resumed print or a stale connection.
        self._unload_request = None
        afc = status.get("AFC") or {}
        sensor = status.get(TOOLHEAD_SWITCH, {})
        lane = self._state.get_lane(request.lane)
        # Some AFC releases clear the lane's text status after unloading.
        unloaded = any((status.get(f"{kind} {request.lane}") or {}).get("tool_loaded") is False
                       for kind in ("AFC_lane", "AFC_stepper"))
        if (request.socket is not self._poll_ws or time.monotonic() >= request.deadline
                or not self._cooling_available(status, heater=request.heater) or self._actions_locked()
                or "current_load" not in afc or self._state.current_load
                or self._state.current_state.lower() not in ("idle", "ready")
                or afc.get("error_state") is not False
                or self._state.toolhead_sensor_for_lane(lane)
                or (request.heater == "extruder" and sensor.get("enabled") and sensor.get("filament_detected"))
                or lane is None or not (unloaded or lane.raw_status)
                or any(l.status == STATUS_ERROR for l in self._state.lanes)):
            return
        ext = status.get(request.heater) or {}
        target, temp = ext.get("target"), ext.get("temperature")
        if (type(target) not in (int, float) or not request.target < target <= 500
                or type(temp) not in (int, float) or not request.target < temp <= 500):
            return
        host_target = ((getattr(self._printer, "data", None) or {}).get(request.heater) or {}).get("target")
        if host_target is not None and (type(host_target) not in (int, float) or not host_target > request.target):
            return
        if not self._send_gcode(None, f"SET_HEATER_TEMPERATURE HEATER={request.heater} TARGET={request.target}"):
            logging.warning("AFC Touch: nozzle cooling command could not be sent")

    def _run_motion(self, widget, script, lane=None, feedback="", confirm=False) -> None:
        if self._actions_locked() or self._state.bypass_active:
            self._reset_confirmation()
            return
        now = time.monotonic()
        if confirm and not self._confirmed(self._stack.get_visible_child_name(), script, lane and lane.name, now):
            return
        if self._last_motion_gcode_ts > 0 and now - self._last_motion_gcode_ts < 1.5:
            return
        self._reset_confirmation()
        if script == gcode_unload_tool() and lane:
            sent = self._start_unload(widget, lane)
        else:
            sent = self._send_gcode(widget, script)
            if sent:
                self._unload_request = None
        if sent:
            self._last_motion_gcode_ts = now
            if feedback:
                self._show_temporary_feedback(feedback)
        self._render()

    def _on_quick_action(self, widget: Gtk.Widget) -> None:
        if self._confirming_bypass():
            return
        active = self._state.active_lane
        if active:
            cmds = getattr(self._printer, "available_commands", None) or {}
            if (self._state.is_toolchanger and active.on_shuttle
                    and active.is_standalone and "AFC_UNSELECT_TOOL" in cmds):
                self._run_motion(widget, gcode_unselect_tool(), active, f"Docking {active.display_name}...", True)
            else:
                self._run_motion(widget, gcode_unload_tool(), active, confirm=True)
        elif self._state.error_state:
            self._run_motion(widget, gcode_reset(), confirm=True)
        else:
            self._run_motion(widget, gcode_prep())

    def _on_primary_lane_action(self, widget: Gtk.Widget) -> None:
        lane = self._state.get_lane(self._selected_lane)
        if lane is None:
            return
        cmds = getattr(self._printer, "available_commands", None) or {}
        if self._state.is_toolchanger and lane.is_standalone and lane.on_shuttle and "AFC_UNSELECT_TOOL" in cmds:
            self._run_motion(widget, gcode_unselect_tool(), lane, f"Docking {lane.display_name}...", True)
        elif (self._state.is_toolchanger and lane.is_standalone and lane.is_docked_loaded
              and lane.extruder_name and "AFC_SELECT_TOOL" in cmds):
            self._run_motion(
                widget,
                gcode_select_tool(lane.extruder_name),
                lane,
                f"Picking up {lane.extruder_name}...",
                True,
            )
        elif self._state.is_toolchanger and lane.is_docked_loaded and not lane.is_standalone:
            self._run_motion(widget, gcode_load_lane(lane.name), lane, f"Loading {lane.display_name}...")
        elif lane.is_active:
            self._run_motion(widget, gcode_unload_tool(), lane, f"Unloading {lane.display_name}...", True)
        elif lane.status == STATUS_ERROR or self._state.error_state:
            self._run_motion(widget, gcode_reset(), lane, "Reset requested", True)
        elif lane.status == STATUS_EMPTY:
            self._run_motion(widget, gcode_prep(), lane, "Running PREP...")
        else:
            self._run_motion(widget, gcode_load_lane(lane.name), lane, f"Loading {lane.display_name}...")

    def _on_secondary_lane_action(self, widget: Gtk.Widget) -> None:
        lane = self._state.get_lane(self._selected_lane)
        if lane is None:
            return
        cmds = getattr(self._printer, "available_commands", None) or {}
        if self._state.is_toolchanger and lane.is_standalone and lane.on_shuttle and "AFC_UNSELECT_TOOL" in cmds:
            if lane.status == STATUS_ERROR or self._state.error_state:
                self._run_motion(widget, gcode_reset(), lane, "Reset requested", True)
            return
        if lane.is_standalone and (lane.is_docked_loaded or lane.on_shuttle):
            return
        if self._state.is_toolchanger and lane.is_docked_loaded and not lane.is_standalone:
            self._run_motion(widget, gcode_eject_lane(lane.name), lane, f"Ejecting {lane.display_name}...", True)
            return
        if lane.is_active:
            if lane.status == STATUS_ERROR or self._state.error_state:
                self._run_motion(widget, gcode_reset(), lane, "Reset requested", True)
            elif self._state.is_toolchanger and lane.on_shuttle and "AFC_UNSELECT_TOOL" in cmds:
                self._run_motion(widget, gcode_unselect_tool(), lane, f"Docking {lane.display_name}...", True)
            return
        if lane.status == STATUS_EMPTY and not self._state.error_state:
            self._run_motion(widget, gcode_load_lane(lane.name), lane, f"Loading {lane.display_name}...")
            return
        self._run_motion(widget, gcode_eject_lane(lane.name), lane, f"Ejecting {lane.display_name}...", True)

    # ------------------------------------------------------------------
    # Settings
    # ------------------------------------------------------------------

    def _on_open_settings(self, _widget: Gtk.Widget) -> None:
        self._show_settings_tab("display")
        self._stack.set_visible_child_name("settings")

    def _show_settings_tab(self, name: str) -> None:
        self._reset_confirmation()
        self._settings_stack.set_visible_child_name(name)
        self._render_settings_view()

    def _on_settings_back(self, _widget: Gtk.Widget) -> None:
        self._reset_confirmation()
        self._stack.set_visible_child_name("overview")
        self._render()

    def _on_set_text_scale(self, font_pt: int) -> None:
        if font_pt not in VALID_FONT_PTS:
            return
        max_pt = getattr(self._layout, "max_font_pt", 18)
        if font_pt > max_pt:
            return
        self._settings = replace(self._settings, font_size=font_pt)
        save_settings(self._settings)
        self._render()

    def _resolve_animations_enabled(self) -> bool:
        if self._settings.animations == "on":
            return True
        if self._settings.animations == "off":
            return False
        try:
            gtk_settings = Gtk.Settings.get_default()
            if gtk_settings is not None:
                return bool(gtk_settings.get_property("gtk-enable-animations"))
        except Exception:
            pass
        return False

    def _apply_stack_transition(self) -> None:
        animations_on = self._resolve_animations_enabled()
        # The spool reel only spins when the user allows animations.
        _SpoolSwatch.animations_enabled = animations_on
        _SpoolSwatch.icon_style = (
            self._settings.icon_style if self._settings.icon_style in VALID_ICON_STYLES else "spool"
        )
        if animations_on:
            self._stack.set_transition_type(Gtk.StackTransitionType.SLIDE_LEFT_RIGHT)
            self._stack.set_transition_duration(160)
        else:
            self._stack.set_transition_type(Gtk.StackTransitionType.NONE)
            self._stack.set_transition_duration(0)

    def _on_set_layout_mode(self, mode: str) -> None:
        if mode not in VALID_LAYOUTS:
            return
        self._settings = replace(self._settings, layout_mode=mode)
        save_settings(self._settings)
        self._render()

    def _on_set_icon_style(self, style: str) -> None:
        if style not in VALID_ICON_STYLES:
            return
        self._settings = replace(self._settings, icon_style=style)
        _SpoolSwatch.icon_style = style
        save_settings(self._settings)
        self._detail_swatch.queue_draw()
        self._render()

    def _on_set_high_contrast(self, enabled: bool) -> None:
        self._settings = replace(self._settings, high_contrast=enabled)
        save_settings(self._settings)
        self._render()

    def _on_set_animations(self, mode: str) -> None:
        if mode not in VALID_ANIMATIONS:
            return
        self._settings = replace(self._settings, animations=mode)
        save_settings(self._settings)
        self._apply_stack_transition()
        self._render()

    @staticmethod
    def _mark_choice(buttons, selected) -> None:
        for value, btn in buttons.items():
            ctx = btn.get_style_context()
            for style in ("afc-choice-current", "active"):
                if value == selected:
                    ctx.add_class(style)
                else:
                    ctx.remove_class(style)

    def _render_settings_view(self) -> None:
        tab = self._settings_stack.get_visible_child_name()
        self._mark_choice(self._settings_tabs, tab)
        width = self._layout.panel_width
        self._settings_tabs["filament"].get_children()[0].set_text("Spools" if width < 360 else "Filament")
        self._settings_tabs["display"].get_children()[0].set_text("View" if width < 360 else "Display")
        compact = self._effective_viewport_size()[1] <= 340 and width >= 390
        self._unload_options.set_orientation(Gtk.Orientation.VERTICAL if width < 390 else Gtk.Orientation.HORIZONTAL)
        self._standby_hdr.set_text("Standby" if compact else "Standby temperature")
        for row, header, body in self._settings_rows:
            inline = compact and row is not self._unload_row
            row.set_orientation(Gtk.Orientation.HORIZONTAL if inline else Gtk.Orientation.VERTICAL)
            header.set_size_request(int(width * (0.44 if body is self._filament_settings else 0.29))
                                    if inline else -1, -1)
        if tab == "display":
            self._set_visible(self._settings_refresh, self._layout.narrow_header)
            if not self._refresh_banner:
                self._set_choice_button_label(self._settings_refresh, "Refresh printer status")
            max_pt = self._layout.max_font_pt
            self._size_hdr.set_text("Text size" if compact or max_pt == 18 else f"Text size (max {max_pt}pt)")
            for pt, btn in self._scale_btns.items():
                btn.set_sensitive(pt <= max_pt)
            self._mark_choice(self._scale_btns, self._layout.font_size)
            self._mark_choice(self._layout_btns, self._settings.layout_mode)
            self._mark_choice(self._icon_style_btns, self._settings.icon_style)
            self._mark_choice(self._contrast_btns, self._settings.high_contrast)
            self._mark_choice(self._anim_btns, self._settings.animations)
        elif tab == "filament":
            self._mark_choice(self._prompt_btns, self._settings.auto_prompt_insert)
            self._set_visible(self._filter_row, self._is_spoolman_enabled())
            current = self._settings.spool_filter
            self._filter_hdr.set_text("Spoolman filter" if current in self._filter_btns else f"Filter · {current}")
            self._filter_btns["RECENT"].set_sensitive(bool(self._settings.recent_spools))
            self._mark_choice(self._filter_btns, current)
            self._render_smart_mode()
        elif tab == "nozzle":
            mode, temp = self._settings.after_unload, self._settings.standby_temp
            self._mark_choice(self._unload_btns, mode)
            self._set_visible(self._standby_row, mode == "standby")
            self._standby_btns[0].set_text(f"{temp} °C")
            self._standby_btns[-5].set_sensitive(temp > STANDBY_MIN)
            self._standby_btns[5].set_sensitive(temp < STANDBY_MAX)
            self._unload_hint.set_text({
                "keep": "AFC controls the nozzle temperature.",
                "last": "Cool to the last load target if known. Never reheat.",
                "standby": "Cool to standby. Keep any lower target.",
                "off": "Set only the nozzle target to 0 °C.",
            }[mode] + " Skipped during prints and pauses.")

    def _on_settings_filter(self, value: str) -> None:
        if not self._is_spoolman_enabled() or (value == "RECENT" and not self._settings.recent_spools):
            return
        self._reset_confirmation()
        self._on_select_material_filter(value)
        self._render_settings_view()

    def _on_set_after_unload(self, mode: str) -> None:
        if mode in UNLOAD_MODES and mode != self._settings.after_unload:
            self._unload_request = None
            self._settings = replace(self._settings, after_unload=mode)
            save_settings(self._settings)
            self._render_settings_view()

    def _on_adjust_standby(self, delta: int) -> None:
        if self._settings.after_unload != "standby" or delta not in (-5, 5):
            return
        temp = max(STANDBY_MIN, min(STANDBY_MAX, self._settings.standby_temp + delta))
        self._unload_request = None
        self._settings = replace(self._settings, standby_temp=temp)
        save_settings(self._settings)
        self._render_settings_view()

    def _job_idle(self) -> bool:
        if (self._poll_ws is None or self._poll_ws is not getattr(self._screen, "_ws", None)
                or not self._status_current() or self._host_printing() or self._notified_printing
                or self._notified_paused or getattr(self._printer, "state", None) == "paused"):
            return False
        for data in (self._afc_live_data, getattr(self._printer, "data", None) or {}):
            if ("print_stats" in data and (data["print_stats"] or {}).get("state") not in
                    ("standby", "complete", "cancelled")):
                return False
            if ((data.get("pause_resume") or {}).get("is_paused")
                    or (data.get("virtual_sdcard") or {}).get("is_active")):
                return False
        return "print_stats" in self._afc_live_data

    def _smart_mode(self) -> Optional[bool]:
        smart = self._afc_live_data.get(TOOLHEAD_SWITCH, {}).get("smart")
        if (isinstance(smart, bool) and self._poll_ws is not None
                and self._poll_ws is getattr(self._screen, "_ws", None) and self._status_current()):
            return smart
        return None

    def _smart_lock_reason(self) -> str:
        if self._smart_target is not None:
            return "Waiting for Kalico…"
        if self._smart_mode() is None:
            return "Waiting for toolhead sensor status…"
        if self._afc_live_data[TOOLHEAD_SWITCH].get("enabled") is not True:
            return "Toolhead sensor disabled."
        if (not self._job_idle() or self._actions_locked() or self._state.error_state
                or self._manual_refresh or self._unload_request is not None):
            return "Available when the printer is idle."
        return ""

    def _render_smart_mode(self) -> None:
        self._set_visible(self._smart_row, self._smart_seen)
        self._set_visible(self._smart_hint, self._smart_seen)
        current = self._smart_mode()
        reason = self._smart_lock_reason()
        self._mark_choice(self._smart_btns, current)
        if self._confirmation and (reason or self._confirmation[1] == gcode_toolhead_smart(current)):
            self._reset_confirmation()
        for target, btn in self._smart_btns.items():
            armed = self._confirmation == ("settings", gcode_toolhead_smart(target), None)
            btn.get_children()[0].set_text("Tap Again" if armed else ("On" if target else "Off"))
            btn.set_sensitive(not reason)
        self._smart_hint.set_text(reason or self._smart_notice or
                                  "Until Kalico restarts. Leave off for USB streaming.")

    def _on_set_smart(self, target: bool) -> None:
        if (self._stack.get_visible_child_name() != "settings"
                or self._settings_stack.get_visible_child_name() != "filament"):
            return
        if self._smart_lock_reason() or target is self._smart_mode():
            self._reset_confirmation()
            self._render_smart_mode()
            return
        self._smart_notice = ""
        script = gcode_toolhead_smart(target)
        if not self._confirmed("settings", script, None):
            return
        self._reset_confirmation()
        if self._send_gcode(None, script):
            self._accepted_serial = self._poll_serial
            self._smart_target = target
            self._smart_deadline = time.monotonic() + 6
            self._poll_afc_status()
        else:
            self._smart_notice = "Could not change Smart Mode."
        self._render_smart_mode()

    def _on_set_auto_prompt(self, enabled: bool) -> None:
        self._reset_confirmation()
        self._settings = replace(self._settings, auto_prompt_insert=enabled)
        save_settings(self._settings)
        self._render()

    # ------------------------------------------------------------------
    # Manual Color & Material Editor (No Spoolman Required)
    # ------------------------------------------------------------------

    def _on_open_edit(self, _widget: Gtk.Widget) -> None:
        if self._actions_locked() or self._selected_lane is None:
            return
        lane = self._state.get_lane(self._selected_lane)
        if lane is None:
            return
        self._reset_confirmation()
        self._edit_pending.clear()
        self._edit_notice.set_text("")
        self._edit_notice.set_no_show_all(True)
        self._edit_notice.hide()
        self._render_edit_view(lane)
        self._stack.set_visible_child_name("edit")
        self._edit_page.show_all()

    def _attach_color_swatch_grid(
        self,
        grid: Gtk.Grid,
        active_hex: Optional[str],
        on_pick: Any,
    ) -> None:
        """Populate a color-swatch choice grid cleanly without duplicating button code."""
        col_cols = self._layout.color_columns
        target_hex = active_hex.upper() if active_hex else None
        colors = list(self._active_colors())
        if target_hex and all(chex.upper() != target_hex for _, chex in colors):
            colors.insert(0, (target_hex, target_hex))
        for idx, (cname, chex) in enumerate(colors):
            btn = Gtk.Button()
            btn.set_can_focus(False)
            btn.set_hexpand(True)
            btn.get_style_context().add_class("afc-choice-btn")
            if target_hex is not None and chex.upper() == target_hex:
                btn.get_style_context().add_class("afc-choice-current")
                btn.get_style_context().add_class("active")

            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            swatch = _SpoolSwatch(size=self._layout.color_swatch_size)
            swatch.set_swatch(chex, dimmed=False, active=False)
            row.pack_start(swatch, False, False, 0)

            lbl = Gtk.Label(label=cname)
            lbl.set_xalign(0.0)
            lbl.set_ellipsize(Pango.EllipsizeMode.END)
            lbl.get_style_context().add_class("afc-swatch-name")
            row.pack_start(lbl, True, True, 0)

            btn.add(row)
            btn.connect("clicked", lambda w, c=chex, n=cname, cb=on_pick: cb(w, c, n))
            grid.attach(btn, idx % col_cols, idx // col_cols, 1, 1)

    def _render_edit_materials(self, current: str) -> None:
        for child in self._edit_material_grid.get_children():
            self._edit_material_grid.remove(child)
            child.destroy()
        cols = self._layout.material_columns
        choices = top_material_choices(
            self._settings.recent_materials, slots=cols * 2, csv_materials=self._csv_materials
        )
        for idx, mat in enumerate(choices):
            btn = self._make_choice_button(mat, active=(current == mat))
            btn.connect("clicked", lambda w, m=mat: self._on_pick_material(w, m))
            self._edit_material_grid.attach(btn, idx % cols, idx // cols, 1, 1)
        more = self._make_choice_button("More...")
        more.connect("clicked", lambda _w: self._on_open_more_materials("edit"))
        self._edit_material_grid.attach(more, len(choices) % cols, len(choices) // cols, 1, 1)
        self._edit_material_grid.show_all()

    def _render_edit_view(self, lane: LaneInfo) -> None:
        self._reload_csv_presets()
        self._edit_title.set_text(f"Edit · {lane.display_name}")

        default_ext, default_bed = default_temps_for_material(
            lane.material or "PLA", csv_temps=self._csv_temps
        )
        self._edit_extruder_temp = (
            lane.extruder_temp if (lane.extruder_temp and lane.extruder_temp > 0) else default_ext
        )
        self._edit_bed_temp = (
            lane.bed_temp if (lane.bed_temp is not None and lane.bed_temp >= 0) else default_bed
        )
        self._refresh_edit_temp_labels()

        for grid in (
            self._edit_color_grid,
            self._edit_runout_grid,
            self._edit_brand_grid,
        ):
            for child in grid.get_children():
                grid.remove(child)
                child.destroy()

        self._render_edit_materials(lane.material)

        self._attach_color_swatch_grid(
            self._edit_color_grid,
            lane.color_hex if lane.has_custom_color else None,
            self._on_pick_color,
        )

        runout_choices: List[Tuple[str, Optional[str]]] = [("None", None)]
        for other in self._state.lanes:
            if other.name != lane.name:
                runout_choices.append((other.display_name, other.name))
        runout_cols = self._layout.brand_columns
        for idx, (label, target) in enumerate(runout_choices):
            is_cur = (target is None and lane.runout_lane is None) or (target == lane.runout_lane)
            btn = self._make_choice_button(label, active=is_cur)
            btn.connect("clicked", lambda w, t=target, lbl=label: self._on_pick_runout(w, t, lbl))
            self._edit_runout_grid.attach(btn, idx % runout_cols, idx // runout_cols, 1, 1)

        matched_vendor = ""
        if lane.spool_id:
            for sp in self._spools:
                if sp.spool_id == lane.spool_id and sp.vendor:
                    matched_vendor = sp.vendor
                    break
        if matched_vendor:
            self._edit_brand = matched_vendor
        elif not self._edit_brand:
            self._edit_brand = (
                self._settings.recent_brands[0] if self._settings.recent_brands else "Generic"
            )
        brand_cols = self._layout.brand_columns
        brand_choices = top_brand_choices(
            self._settings.recent_brands,
            self._settings.custom_brands,
            slots=brand_cols * 2,
            csv_brands=self._csv_brands,
        )
        for idx, brand in enumerate(brand_choices):
            btn = self._make_choice_button(brand, active=(brand.lower() == self._edit_brand.lower()))
            btn.connect("clicked", lambda w, b=brand: self._on_pick_edit_brand(w, b))
            self._edit_brand_grid.attach(btn, idx % brand_cols, idx // brand_cols, 1, 1)

        more_brand_btn = self._make_choice_button("More...", active=False)
        more_brand_btn.connect("clicked", lambda _w: self._on_open_more_brands(_w, return_page="edit"))
        self._edit_brand_grid.attach(
            more_brand_btn, len(brand_choices) % brand_cols, len(brand_choices) // brand_cols, 1, 1
        )

    def _on_preheat_clicked(self, widget: Gtk.Widget) -> None:
        if self._actions_locked() or self._state.bypass_active or self._selected_lane is None:
            return
        lane = self._state.get_lane(self._selected_lane)
        if lane is None:
            return
        temp = afc_data.nozzle_target(lane.extruder_temp)
        heater = lane.extruder_name if (self._state.is_toolchanger and lane.extruder_name) else "extruder"
        if self._send_gcode(widget, gcode_preheat(temp, heater=heater)):
            if heater == "extruder":
                self._unload_request = None
            label = heater if heater != "extruder" else "nozzle"
            self._show_temporary_feedback(f"Heating {label} to {temp}°C...")

    def _on_preheat_bed_clicked(self, widget: Gtk.Widget) -> None:
        if self._actions_locked() or self._state.bypass_active or self._selected_lane is None:
            return
        lane = self._state.get_lane(self._selected_lane)
        if lane is None or lane.bed_temp is None or lane.bed_temp <= 0:
            return
        temp = afc_data.bed_target(lane.bed_temp)
        if self._send_gcode(widget, gcode_preheat_bed(temp)):
            self._show_temporary_feedback(f"Heating bed to {temp}°C...")

    def _highlight_edit_choice(self, grid: Gtk.Grid, selected_btn: Gtk.Widget) -> None:
        for child in grid.get_children():
            ctx = child.get_style_context()
            if child is selected_btn:
                ctx.add_class("afc-choice-current")
                ctx.add_class("active")
            else:
                ctx.remove_class("afc-choice-current")
                ctx.remove_class("active")

    def _show_edit_feedback(self, text: str, level="ok") -> None:
        ctx = self._edit_notice.get_style_context()
        for kind in ("ok", "info", "error"):
            ctx.remove_class(f"afc-notice-{kind}")
        ctx.add_class(f"afc-notice-{level}")
        self._edit_notice.set_text(text)
        self._edit_notice.set_no_show_all(False)
        self._edit_notice.show()

    def _send_edit(self, widget, script, field, message, grid=None, on_accept=None) -> None:
        """Only apply an edit to the form that submitted it, after dispatch succeeds."""
        session, lane = self._session, self._selected_lane
        ws = getattr(self._screen, "_ws", None)
        token = self._latest_edit = object()
        pending = self._edit_pending[field] = (token, time.monotonic() + 6)
        can_confirm = hasattr(ws, "send_method")

        def finish(success):
            if self._edit_pending.get(field) is not pending:
                return
            if (not self._panel_active or session is not self._session or lane != self._selected_lane
                    or ws is not getattr(self._screen, "_ws", None) or self._stack.get_visible_child_name() != "edit"):
                return
            self._edit_pending.pop(field)
            if not success:
                if token is self._latest_edit:
                    self._show_edit_feedback(f"Could not set {field}.", "error")
                return
            if grid is not None and widget in grid.get_children():
                self._highlight_edit_choice(grid, widget)
            if on_accept:
                on_accept()
            if token is self._latest_edit:
                if can_confirm:
                    self._show_edit_feedback(message)
                else:
                    self._show_edit_feedback(f"Sent {field} request.", "info")

        def completed(response, *_):
            finish(isinstance(response, dict) and "error" not in response and response.get("result") == "ok")

        self._show_edit_feedback("Request pending…", "info")
        sent = self._send_gcode(widget, script, completed if can_confirm else None)
        if not sent or not can_confirm:
            finish(sent)

    def _on_pick_runout(self, widget: Gtk.Widget, target: Optional[str], label: str) -> None:
        if self._actions_locked() or self._selected_lane is None:
            return
        lane = self._state.get_lane(self._selected_lane)
        if lane is None:
            return
        msg = "Backup cleared" if target is None else f"Set backup to {label}"
        self._send_edit(widget, gcode_set_runout(lane.name, target), "backup", msg, self._edit_runout_grid)

    def _on_pick_material(self, widget: Gtk.Widget, material: str) -> None:
        if self._actions_locked() or self._selected_lane is None:
            return
        lane = self._state.get_lane(self._selected_lane)
        if lane is None:
            return
        if not afc_data.valid_material(material):
            self._show_edit_feedback("Unsupported material name. Check materials.csv.", "error")
            return
        temps = self._edit_extruder_temp, self._edit_bed_temp

        def accepted():
            self._settings = push_recent_material(self._settings, material)
            save_settings(self._settings)
            if widget not in self._edit_material_grid.get_children():
                self._render_edit_materials(material)
            if temps == (self._edit_extruder_temp, self._edit_bed_temp):
                self._edit_extruder_temp, self._edit_bed_temp = default_temps_for_material(
                    material, csv_temps=self._csv_temps
                )
                self._refresh_edit_temp_labels()

        self._send_edit(widget, gcode_set_material(lane.name, material), "material",
                        f"Set material to {material}", self._edit_material_grid, accepted)

    def _on_pick_color(self, widget: Gtk.Widget, color_hex: str, color_label: str) -> None:
        if self._actions_locked() or self._selected_lane is None:
            return
        lane = self._state.get_lane(self._selected_lane)
        if lane is None:
            return
        self._send_edit(widget, gcode_set_color(lane.name, color_hex), "color",
                        f"Set color to {color_label}", self._edit_color_grid)

    def _on_pick_edit_brand(self, widget: Gtk.Widget, brand: str) -> None:
        if self._selected_lane is None:
            return
        lane = self._state.get_lane(self._selected_lane)
        if lane is None:
            return
        self._edit_brand = brand
        self._new_brand = brand
        self._settings = push_recent_brand(self._settings, brand)
        save_settings(self._settings)
        self._highlight_edit_choice(self._edit_brand_grid, widget)
        self._show_edit_feedback(f"Selected brand {brand} for {lane.display_name}")

    # ------------------------------------------------------------------
    # New Spool Creator & Spoolman Sync
    # ------------------------------------------------------------------

    def _on_open_new_spool_from_picker(self, _widget: Gtk.Widget) -> None:
        if self._actions_locked() or self._selected_lane is None:
            return
        lane = self._state.get_lane(self._selected_lane)
        if lane is not None:
            self._open_new_spool(lane)

    def _open_new_spool(self, lane: LaneInfo) -> None:
        self._form_token = object()
        self._brands_return_page = "new_spool"
        self._new_material = lane.material or "PLA"
        if not afc_data.valid_material(self._new_material):
            self._new_material = ""
        self._new_color_name, self._new_color_hex = "White", "#FFFFFF"
        if lane.has_custom_color:
            match = next(((n, h) for n, h in self._active_colors() if h.upper() == lane.color_hex), None)
            if match:
                self._new_color_name, self._new_color_hex = match
            else:
                self._new_color_name, self._new_color_hex = (lane.color_name or "Custom"), lane.color_hex
        self._new_weight = 1000 if lane.weight_g is None else lane.weight_g
        default_ext, default_bed = default_temps_for_material(
            self._new_material, csv_temps=self._csv_temps
        )
        self._new_extruder_temp = (
            lane.extruder_temp if (lane.extruder_temp and lane.extruder_temp > 0) else default_ext
        )
        self._new_bed_temp = (
            lane.bed_temp if (lane.bed_temp is not None and lane.bed_temp >= 0) else default_bed
        )
        self._refresh_new_temp_labels()
        self._set_new_spool_notice("", None)
        self._render_new_spool_view(lane)
        self._stack.set_visible_child_name("new_spool")
        self._new_spool_page.show_all()

    def _set_new_spool_notice(self, text: str, level: Optional[str]) -> None:
        self._new_spool_notice.set_text(text)
        ctx = self._new_spool_notice.get_style_context()
        for cls in ("afc-notice-info", "afc-notice-warn", "afc-notice-error", "afc-notice-ok"):
            ctx.remove_class(cls)
        if level:
            ctx.add_class(f"afc-notice-{level}")
        if text:
            self._new_spool_notice.set_no_show_all(False)
            self._new_spool_notice.show()
        else:
            self._new_spool_notice.set_no_show_all(True)
            self._new_spool_notice.hide()

    @staticmethod
    def _make_choice_button(label: str, active: bool = False) -> Gtk.Button:
        """Create a touch-friendly choice button whose label ellipsizes cleanly."""
        btn = Gtk.Button()
        btn.set_can_focus(False)
        btn.set_hexpand(True)
        btn.get_style_context().add_class("afc-choice-btn")
        if active:
            btn.get_style_context().add_class("afc-choice-current")
            btn.get_style_context().add_class("active")
        lbl = Gtk.Label(label=label)
        lbl.set_xalign(0.5)
        lbl.set_ellipsize(Pango.EllipsizeMode.END)
        lbl.set_hexpand(True)
        btn.add(lbl)
        return btn

    def _render_new_spool_view(self, lane: LaneInfo) -> None:
        self._reload_csv_presets()
        self._new_spool_title.set_text(f"New Spool · {lane.display_name}")

        for grid in (self._new_brand_grid, self._new_mat_grid, self._new_color_grid, self._new_weight_grid):
            for child in grid.get_children():
                grid.remove(child)
                child.destroy()

        cols = self._layout.brand_columns
        brand_choices = top_brand_choices(
            self._settings.recent_brands,
            self._settings.custom_brands,
            slots=cols * 2,
            csv_brands=self._csv_brands,
        )
        for idx, brand in enumerate(brand_choices):
            btn = self._make_choice_button(brand, active=(brand == self._new_brand))
            btn.connect("clicked", lambda w, b=brand: self._on_new_select_brand(w, b))
            self._new_brand_grid.attach(btn, idx % cols, idx // cols, 1, 1)

        more_idx = len(brand_choices)
        more_btn = self._make_choice_button("More...", active=False)
        more_btn.connect("clicked", lambda w: self._on_open_more_brands(w, return_page="new_spool"))
        self._new_brand_grid.attach(more_btn, more_idx % cols, more_idx // cols, 1, 1)

        mat_cols = self._layout.material_columns
        mat_choices = top_material_choices(
            self._settings.recent_materials,
            slots=mat_cols * 2,
            csv_materials=self._csv_materials,
        )
        if self._new_material and self._new_material not in mat_choices:
            mat_choices = (self._new_material,) + mat_choices[:-1]
        for idx, mat in enumerate(mat_choices):
            btn = self._make_choice_button(mat, active=(mat == self._new_material))
            btn.connect("clicked", lambda w, m=mat: self._on_new_select_material(w, m))
            self._new_mat_grid.attach(btn, idx % mat_cols, idx // mat_cols, 1, 1)

        more_mat_btn = self._make_choice_button("More...", active=False)
        more_mat_btn.connect("clicked", lambda _w: self._on_open_more_materials("new_spool"))
        self._new_mat_grid.attach(more_mat_btn, len(mat_choices) % mat_cols, len(mat_choices) // mat_cols, 1, 1)

        self._attach_color_swatch_grid(
            self._new_color_grid,
            self._new_color_hex,
            self._on_new_select_color,
        )

        w_cols = max(2, min(self._layout.weight_columns, len(WEIGHT_PRESETS)))
        weights = WEIGHT_PRESETS
        if 0 < self._new_weight <= 10000 and self._new_weight not in weights:
            weights = (self._new_weight,) + weights
        for idx, wg in enumerate(weights):
            lbl = "1 kg" if wg == 1000 else f"{wg} g"
            btn = Gtk.Button(label=lbl)
            btn.set_can_focus(False)
            btn.set_hexpand(True)
            btn.get_style_context().add_class("afc-choice-btn")
            if wg == self._new_weight:
                btn.get_style_context().add_class("afc-choice-current")
                btn.get_style_context().add_class("active")
            btn.connect("clicked", lambda w, val=wg: self._on_new_select_weight(w, val))
            self._new_weight_grid.attach(btn, idx % w_cols, idx // w_cols, 1, 1)

        spoolman_ok = self._is_spoolman_enabled()
        self._update_save_buttons()
        if spoolman_ok:
            self._new_sync_spoolman_btn.set_no_show_all(False)
            self._new_sync_spoolman_btn.show()
        else:
            self._new_sync_spoolman_btn.set_no_show_all(True)
            self._new_sync_spoolman_btn.hide()

    def _valid_new_spool(self) -> bool:
        return afc_data.valid_material(self._new_material) and 0 < self._new_weight <= 10000

    def _update_save_buttons(self) -> None:
        valid = self._valid_new_spool()
        enabled = valid and not self._actions_locked() and self._submission is None
        self._new_lane_only_btn.set_sensitive(enabled)
        self._new_sync_spoolman_btn.set_sensitive(enabled)
        if not valid:
            self._set_new_spool_notice("Choose a valid material and weight before saving.", "error")

    def _on_new_select_brand(self, widget: Gtk.Widget, brand: str) -> None:
        self._new_brand = brand
        self._settings = push_recent_brand(self._settings, brand)
        save_settings(self._settings)
        self._highlight_edit_choice(self._new_brand_grid, widget)

    def _on_open_more_brands(self, _widget: Gtk.Widget, return_page: str = "new_spool") -> None:
        self._brands_return_page = return_page
        self._render_brands_view()
        self._stack.set_visible_child_name("brands")
        self._brands_page.show_all()

    def _render_brands_view(self) -> None:
        self._reload_csv_presets()
        for child in self._all_brands_grid.get_children():
            self._all_brands_grid.remove(child)
            child.destroy()

        cols = self._layout.brand_columns
        active_brand = self._edit_brand if self._brands_return_page == "edit" else self._new_brand
        brands = ordered_brands(
            self._settings.recent_brands,
            self._settings.custom_brands,
            csv_brands=self._csv_brands,
        )
        for idx, brand in enumerate(brands):
            btn = self._make_choice_button(brand, active=(brand.lower() == active_brand.lower()))
            btn.connect("clicked", lambda _w, b=brand: self._on_pick_brand_from_more(b))
            self._all_brands_grid.attach(btn, idx % cols, idx // cols, 1, 1)

    def _on_pick_brand_from_more(self, brand: str) -> None:
        self._new_brand = brand
        self._edit_brand = brand
        self._settings = push_recent_brand(self._settings, brand)
        save_settings(self._settings)
        self._return_from_brands(selected_brand=brand)

    def _on_brands_back(self, _widget: Gtk.Widget) -> None:
        self._return_from_brands()

    def _return_from_brands(self, selected_brand: Optional[str] = None) -> None:
        if self._selected_lane is not None:
            lane = self._state.get_lane(self._selected_lane)
            if lane is not None:
                if self._brands_return_page == "edit":
                    self._render_edit_view(lane)
                    if selected_brand:
                        self._show_edit_feedback(f"Selected brand {selected_brand} for {lane.display_name}")
                    self._stack.set_visible_child_name("edit")
                    self._edit_page.show_all()
                    return
                self._render_new_spool_view(lane)
                self._stack.set_visible_child_name("new_spool")
                self._new_spool_page.show_all()
                return
        self._stack.set_visible_child_name("overview")

    def _return_to_new_spool(self) -> None:
        self._return_from_brands()

    def _remove_keyboard_safe(self) -> None:
        if hasattr(self._screen, "remove_keyboard"):
            try:
                self._screen.remove_keyboard()
            except Exception:
                pass

    def _on_open_add_brand(self, _widget: Gtk.Widget) -> None:
        self._brand_entry.set_text("")
        self._stack.set_visible_child_name("add_brand")
        if hasattr(self._screen, "show_keyboard"):
            try:
                self._screen.show_keyboard(
                    entry=self._brand_entry,
                    close_cb=self._on_add_brand_cancel,
                )
            except Exception as exc:
                logging.debug("AFC Touch show_keyboard failed: %s", exc)

    def _on_add_brand_cancel(self, *_args) -> None:
        self._remove_keyboard_safe()
        self._render_brands_view()
        self._stack.set_visible_child_name("brands")
        self._brands_page.show_all()

    def _on_save_custom_brand(self, *_args) -> None:
        text = self._brand_entry.get_text().strip()[:32]
        self._remove_keyboard_safe()
        if text:
            self._new_brand = text
            self._edit_brand = text
            self._settings = add_custom_brand(self._settings, text)
            save_settings(self._settings)
            append_brand_csv(text)
            self._reload_csv_presets()
            self._return_from_brands(selected_brand=text)
        else:
            self._render_brands_view()
            self._stack.set_visible_child_name("brands")
            self._brands_page.show_all()

    def _build_temp_steppers(self, on_step: Any) -> Tuple[Gtk.Box, Gtk.Label, Gtk.Label]:
        """Build touch-friendly -5°C / +5°C stepper rows for extruder and bed."""
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)

        def _make_row(kind: str, initial_text: str) -> Tuple[Gtk.Box, Gtk.Label]:
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            minus_btn = self._make_choice_button("− 5°", active=False)
            minus_btn.set_hexpand(False)
            minus_btn.connect("clicked", lambda _w, k=kind: on_step(k, -5))
            row.pack_start(minus_btn, False, False, 0)

            lbl = Gtk.Label(label=initial_text)
            lbl.set_xalign(0.5)
            lbl.set_ellipsize(Pango.EllipsizeMode.END)
            lbl.get_style_context().add_class("afc-detail-sub")
            row.pack_start(lbl, True, True, 0)

            plus_btn = self._make_choice_button("+ 5°", active=False)
            plus_btn.set_hexpand(False)
            plus_btn.connect("clicked", lambda _w, k=kind: on_step(k, 5))
            row.pack_start(plus_btn, False, False, 0)
            return row, lbl

        ext_row, ext_lbl = _make_row("extruder", "Extruder: 210°C")
        bed_row, bed_lbl = _make_row("bed", "Bed: 60°C")
        box.pack_start(ext_row, False, False, 0)
        box.pack_start(bed_row, False, False, 0)
        return box, ext_lbl, bed_lbl

    def _refresh_edit_temp_labels(self) -> None:
        self._edit_ext_temp_lbl.set_text(f"Extruder: {self._edit_extruder_temp}°C")
        self._edit_bed_temp_lbl.set_text(f"Bed: {self._edit_bed_temp}°C")

    def _refresh_new_temp_labels(self) -> None:
        self._new_ext_temp_lbl.set_text(f"Extruder: {self._new_extruder_temp}°C")
        self._new_bed_temp_lbl.set_text(f"Bed: {self._new_bed_temp}°C")

    def _step_edit_temp(self, kind: str, delta: int) -> None:
        if kind == "extruder":
            self._edit_extruder_temp = max(150, min(450, self._edit_extruder_temp + delta))
        else:
            self._edit_bed_temp = max(0, min(160, self._edit_bed_temp + delta))
        self._refresh_edit_temp_labels()

    def _step_new_temp(self, kind: str, delta: int) -> None:
        if kind == "extruder":
            self._new_extruder_temp = max(150, min(450, self._new_extruder_temp + delta))
        else:
            self._new_bed_temp = max(0, min(160, self._new_bed_temp + delta))
        self._refresh_new_temp_labels()

    def _on_apply_edit_temps(self, widget: Gtk.Widget) -> None:
        if self._actions_locked() or self._selected_lane is None:
            return
        lane = self._state.get_lane(self._selected_lane)
        if lane is None:
            return
        self._send_edit(
            widget, gcode_set_spool_temp(lane.name, self._edit_extruder_temp, self._edit_bed_temp), "temperatures",
            f"Set {self._edit_extruder_temp}°C / {self._edit_bed_temp}°C"
        )

    def _on_new_select_material(self, widget: Gtk.Widget, material: str) -> None:
        self._new_material = material
        self._new_extruder_temp, self._new_bed_temp = default_temps_for_material(
            material, csv_temps=self._csv_temps
        )
        self._refresh_new_temp_labels()
        self._settings = push_recent_material(self._settings, material)
        save_settings(self._settings)
        self._highlight_edit_choice(self._new_mat_grid, widget)
        self._set_new_spool_notice("", None)
        self._update_save_buttons()

    def _on_open_more_materials(self, return_page: str) -> None:
        self._materials_return_page = return_page
        self._render_materials_view()
        self._stack.set_visible_child_name("materials")
        self._materials_page.show_all()

    def _render_materials_view(self) -> None:
        self._reload_csv_presets()
        for child in self._all_materials_grid.get_children():
            self._all_materials_grid.remove(child)
            child.destroy()

        cols = self._layout.material_columns
        current_mat = self._new_material
        if self._materials_return_page == "edit" and self._selected_lane is not None:
            lane = self._state.get_lane(self._selected_lane)
            if lane is not None:
                current_mat = lane.material

        for idx, mat in enumerate(
            ordered_materials(self._settings.recent_materials, csv_materials=self._csv_materials)
        ):
            btn = self._make_choice_button(mat, active=(mat == current_mat))
            btn.connect("clicked", lambda w, m=mat: self._on_pick_material_from_more(w, m))
            self._all_materials_grid.attach(btn, idx % cols, idx // cols, 1, 1)

    def _on_pick_material_from_more(self, widget: Gtk.Widget, material: str) -> None:
        if self._materials_return_page == "edit":
            self._stack.set_visible_child_name("edit")
            self._edit_page.show_all()
            if self._actions_locked():
                self._show_edit_feedback("Cannot change material while printing or busy", "error")
            else:
                self._on_pick_material(widget, material)
            return
        self._settings = push_recent_material(self._settings, material)
        save_settings(self._settings)
        self._new_material = material
        self._new_extruder_temp, self._new_bed_temp = default_temps_for_material(
            material, csv_temps=self._csv_temps
        )
        self._refresh_new_temp_labels()
        self._return_to_new_spool()

    def _on_materials_back(self, _widget: Gtk.Widget) -> None:
        if self._materials_return_page == "edit" and self._selected_lane is not None:
            lane = self._state.get_lane(self._selected_lane)
            if lane is not None:
                self._render_edit_view(lane)
                self._stack.set_visible_child_name("edit")
                self._edit_page.show_all()
                return
        self._return_to_new_spool()

    def _on_new_select_color(self, widget: Gtk.Widget, color_hex: str, color_name_val: str) -> None:
        self._new_color_hex = color_hex
        self._new_color_name = color_name_val
        self._highlight_edit_choice(self._new_color_grid, widget)

    def _on_new_select_weight(self, widget: Gtk.Widget, weight_g: int) -> None:
        self._new_weight = weight_g
        self._highlight_edit_choice(self._new_weight_grid, widget)
        self._set_new_spool_notice("", None)
        self._update_save_buttons()

    def _apply_new_spool_to_lane_gcodes(self, widget: Gtk.Widget, lane_name: str) -> bool:
        scripts = (
            gcode_set_material(lane_name, self._new_material),
            gcode_set_color(lane_name, self._new_color_hex),
            gcode_set_weight(lane_name, self._new_weight),
            gcode_set_spool_temp(lane_name, self._new_extruder_temp, self._new_bed_temp),
        )
        return all(self._send_gcode(widget, script) for script in scripts)

    def _on_save_new_spool_lane_only(self, widget: Gtk.Widget) -> None:
        if (self._actions_locked() or self._selected_lane is None
                or self._submission is not None or not self._valid_new_spool()):
            return
        lane = self._state.get_lane(self._selected_lane)
        if lane is None:
            return
        if not self._apply_new_spool_to_lane_gcodes(widget, lane.name):
            self._set_new_spool_notice("Save interrupted. Check the lane before retrying.", "error")
            return
        self._stack.set_visible_child_name("detail")
        self._show_temporary_feedback(
            f"Updating {lane.display_name} with {self._new_material} ({self._new_color_name})..."
        )

    def _on_save_new_spool_sync_spoolman(self, widget: Gtk.Widget) -> None:
        if (self._actions_locked() or self._selected_lane is None
                or self._submission is not None or not self._valid_new_spool()):
            return
        lane = self._state.get_lane(self._selected_lane)
        if lane is None:
            return

        request = _SpoolSubmission(
            self._session, self._printer, getattr(self._screen, "_ws", None), self._form_token,
            lane, self._new_brand, self._new_material, self._new_color_name, self._new_color_hex,
            self._new_weight, self._new_extruder_temp, self._new_bed_temp,
        )
        self._submission = request
        self._set_new_spool_notice("Creating spool in Spoolman...", "info")
        self._update_save_buttons()
        threading.Thread(target=self._spoolman_create_worker, args=(request,), daemon=True).start()

    def _spoolman_proxy_once(
        self,
        method: str,
        path: str,
        body: Optional[Dict[str, Any]] = None,
        query: Optional[str] = None,
    ) -> Any:
        ws = getattr(self._screen, "_ws", None)
        if ws is not None and hasattr(ws, "send_method"):
            if getattr(ws, "connected", True) is False:
                GLib.idle_add(self._reconnect_ws_if_needed_idle)
            params: Dict[str, Any] = {
                "use_v2_response": True,
                "request_method": method,
                "path": path,
            }
            if body is not None:
                params["body"] = body
            if query:
                params["query"] = query

            done = threading.Event()
            box: Dict[str, Any] = {}

            def _on_reply(response: Any, *_args) -> None:
                box["response"] = response
                done.set()

            sent = ws.send_method("server.spoolman.proxy", params, _on_reply)
            if sent is False:
                raise RuntimeError("Moonraker socket not connected")
            if not done.wait(timeout=10.0):
                raise RuntimeError(f"Spoolman {method} {path} timed out")

            resp = box.get("response")
            if not isinstance(resp, dict):
                raise RuntimeError(f"Spoolman {method} {path} returned invalid response")
            if resp.get("error"):
                err = resp["error"]
                if isinstance(err, dict):
                    err = err.get("message") or str(err)
                raise RuntimeError(str(err))
            result = resp.get("result")
            if isinstance(result, dict) and ("response" in result or "error" in result):
                if result.get("error"):
                    err = result["error"]
                    if isinstance(err, dict):
                        err = err.get("message") or str(err)
                    raise RuntimeError(str(err))
                return result.get("response")
            return result

        apiclient = getattr(self._screen, "apiclient", None)
        if apiclient is None:
            raise RuntimeError("Moonraker apiclient unavailable")
        full_path = f"{path}?{query}" if query else path
        payload_body: Dict[str, Any] = {"request_method": method, "path": full_path}
        if body is not None:
            payload_body["body"] = body
        if hasattr(apiclient, "post_request"):
            res = apiclient.post_request("server/spoolman/proxy", json=payload_body)
        elif hasattr(apiclient, "send_request"):
            res = apiclient.send_request("server/spoolman/proxy", payload=payload_body)
        else:
            raise RuntimeError("Moonraker apiclient unavailable")
        if res is False or res is None:
            raise RuntimeError(f"Spoolman {method} {path} returned no data")
        return res

    def _spoolman_proxy_call(
        self,
        method: str,
        path: str,
        body: Optional[Dict[str, Any]] = None,
        query: Optional[str] = None,
    ) -> Any:
        try:
            return self._spoolman_proxy_once(method, path, body=body, query=query)
        except Exception as exc:
            msg = str(exc).lower()
            transient = any(tok in msg for tok in ("503", "not connected", "timed out", "not available"))
            # A lost POST reply may already have committed a new record.
            if method != "GET" or not transient:
                raise
            time.sleep(0.35)
            GLib.idle_add(self._reconnect_ws_if_needed_idle)
            return self._spoolman_proxy_once(method, path, body=body, query=query)

    def _reconnect_ws_if_needed_idle(self) -> bool:
        self._reconnect_ws_if_needed()
        return False

    def _spoolman_create_worker(self, request: _SpoolSubmission) -> None:
        brand, material = request.brand, request.material
        cname, chex, weight_g = request.color_name, request.color_hex, request.weight
        ext_temp, bed_temp = request.extruder_temp, request.bed_temp

        def create(path, payload):
            if (request.session is not self._session or request.printer is not self._printer
                    or request.socket is not getattr(self._screen, "_ws", None)
                    or self._actions_locked()):
                raise RuntimeError("Printer changed or busy")
            return self._spoolman_proxy_call("POST", path, payload)

        try:
            vendors = self._spoolman_proxy_call("GET", "/v1/vendor")
            vendor_id = find_matching_vendor_id(vendors, brand)
            if vendor_id is None:
                created_v = create("/v1/vendor", build_vendor_payload(brand))
                vendor_id = extract_created_id(created_v)

            filaments = self._spoolman_proxy_call("GET", "/v1/filament")
            filament_id = find_matching_filament_id(filaments, vendor_id, material, chex, ext_temp, bed_temp)
            if filament_id is None:
                density = MATERIAL_DENSITIES.get(material, 1.24)
                f_payload = build_filament_payload(
                    brand,
                    vendor_id,
                    material,
                    cname,
                    chex,
                    weight_g,
                    density,
                    extruder_temp=ext_temp,
                    bed_temp=bed_temp,
                )
                created_f = create("/v1/filament", f_payload)
                filament_id = extract_created_id(created_f)
            if filament_id is None:
                raise RuntimeError("Failed to resolve Spoolman filament ID")

            created_s = create("/v1/spool", build_spool_payload(filament_id, weight_g))
            spool_id = extract_created_id(created_s)
            if spool_id is None:
                raise RuntimeError("Failed to create Spoolman spool")

            GLib.idle_add(self._on_spoolman_create_done, request, spool_id, "")
        except Exception as exc:
            logging.warning("AFC Touch Spoolman create failed: %s", exc)
            GLib.idle_add(self._on_spoolman_create_done, request, None, str(exc)[:64])

    def _can_assign_creation(self, request: _SpoolSubmission) -> bool:
        lane = self._state.get_lane(request.lane.name)
        return bool(
            request.session is self._session and request.printer is self._printer
            and request.socket is getattr(self._screen, "_ws", None)
            and request.form is self._form_token and request.lane.spool_id_known and lane and lane.spool_id_known
            and lane.name == self._selected_lane and lane.name not in self._spool_changes
            and lane.spool_id == request.lane.spool_id and lane.prep_sensor == request.lane.prep_sensor
            and self._stack.get_visible_child_name() == "new_spool" and not self._actions_locked()
        )

    def _on_spoolman_create_done(self, request: _SpoolSubmission, spool_id: Optional[int], error: str) -> bool:
        if self._submission is not request:
            return False
        self._spools_loaded = False
        if error or spool_id is None:
            self._submission = None
            if self._panel_active:
                self._update_save_buttons()
            if self._panel_active and request.session is self._session and request.form is self._form_token:
                self._set_new_spool_notice(f"Check inventory before retrying. {error}", "error")
                self._fetch_spoolman_spools(force=True)
            return False

        self._created_id = spool_id
        if self._can_assign_creation(request) and hasattr(request.socket, "send_method"):
            # Discard polls started before creation. Wait for a fresh lane snapshot.
            self._accepted_serial = self._poll_serial
            self._creation_timer = GLib.timeout_add(6000, self._creation_timeout)
            self._force_sync_once = True
            self._poll_afc_status()
        else:
            self._finish_creation()
        return False

    def _creation_timeout(self) -> bool:
        self._creation_timer = None
        self._finish_creation(allow_assignment=False)
        return False

    def _finish_creation(self, allow_assignment=True) -> None:
        request, spool_id = self._submission, self._created_id
        if request is None or spool_id is None:
            return
        if self._creation_timer is not None:
            GLib.source_remove(self._creation_timer)
            self._creation_timer = None
        self._submission = None
        self._created_id = None
        if not self._panel_active:
            return
        self._update_save_buttons()
        if not allow_assignment or not self._can_assign_creation(request):
            message = f"Created #{spool_id} in Spoolman. Assign it manually."
            if request.session is self._session:
                if hasattr(self._screen, "show_popup_message"):
                    self._screen.show_popup_message(message)
                else:
                    self._set_new_spool_notice(message, "info")
            return
        self._settings = push_recent_brand(self._settings, request.brand)
        self._settings = push_recent_material(self._settings, request.material)
        save_settings(self._settings)
        self._request_spool_change(self._new_sync_spoolman_btn, request.lane, spool_id)

    # ------------------------------------------------------------------
    # Spoolman Integration
    # ------------------------------------------------------------------

    def _is_spoolman_enabled(self) -> bool:
        if any(lane.spool_id is not None for lane in self._state.lanes):
            return True
        spoolman_flag = getattr(self._printer, "spoolman", None)
        if isinstance(spoolman_flag, bool):
            return spoolman_flag
        return True

    def _on_open_spoolman(self, _widget: Gtk.Widget) -> None:
        if self._actions_locked() or self._selected_lane is None:
            return
        lane = self._state.get_lane(self._selected_lane)
        if lane is None:
            return
        self._reset_confirmation()
        self._render_spoolman_view(lane)
        self._stack.set_visible_child_name("spoolman")
        self._spoolman_page.show_all()
        self._apply_conditional_visibility()
        stale = (time.monotonic() - self._spools_fetched_at) > 30.0
        if not self._spools_loading and (not self._spools_loaded or stale):
            self._fetch_spoolman_spools(force=True)

    def _update_picker_controls(self, lane: LaneInfo) -> None:
        self._spool_picker_title.set_text(
            lane.display_name if self._layout.panel_width < 560 else f"Spools · {lane.display_name}"
        )
        enabled = not self._actions_locked() and lane.name not in self._spool_changes
        linked = lane.spool_id is not None
        self._spool_clear_btn.set_sensitive(enabled and linked and not lane.remember_spool)
        self._spool_new_btn.set_sensitive(enabled)
        self._clear_hint.set_text(
            "Clear unavailable while remember_spool is enabled." if lane.remember_spool
            else "Clear removes the spool ID, material, color, weight and temperatures."
        )
        self._clear_hint.set_no_show_all(not linked)
        if linked:
            self._clear_hint.show()
        else:
            self._clear_hint.hide()

    def _on_clear_spool(self, widget: Gtk.Widget) -> None:
        lane = self._state.get_lane(self._selected_lane)
        if lane and lane.spool_id is not None and not lane.remember_spool:
            self._request_spool_change(widget, lane, None)

    def _on_pick_spool(self, widget: Gtk.Widget, spool: SpoolInfo) -> None:
        lane = self._state.get_lane(self._selected_lane)
        if lane and spool.spool_id not in map_spools_to_lanes(self._state.lanes):
            self._request_spool_change(widget, lane, spool.spool_id)

    def _request_spool_change(self, widget, lane: LaneInfo, target: Optional[int]) -> None:
        if self._actions_locked() or lane.name in self._spool_changes:
            return
        script = (gcode_clear_spool_id(lane.name) if target is None
                  else gcode_set_spool_id(lane.name, target))
        if not self._send_gcode(widget, script):
            return
        self._accepted_serial = self._poll_serial
        timer = GLib.timeout_add(10000, lambda: self._spool_change_timeout(lane.name))
        self._spool_changes[lane.name] = (target, timer)
        self._stack.set_visible_child_name("detail")
        self._show_temporary_feedback(f"Waiting for AFC to update {lane.display_name}...")
        self._poll_afc_status()

    def _spool_change_timeout(self, name: str) -> bool:
        if self._spool_changes.pop(name, None) is not None and self._selected_lane == name:
            self._clear_feedback_timer()
            self._set_notice("Spool change not confirmed. Check the lane and refresh.", "warn")
        return False

    def _check_spool_changes(self) -> None:
        for name, (target, timer) in list(self._spool_changes.items()):
            lane = self._state.get_lane(name)
            if not lane or not lane.spool_id_known or lane.spool_id != target:
                continue
            GLib.source_remove(timer)
            del self._spool_changes[name]
            if target is not None:
                self._settings = push_recent_spool(self._settings, target)
                save_settings(self._settings)
            if self._selected_lane == name:
                msg = ("Cleared spool from" if target is None else f"Assigned #{target} to")
                self._show_temporary_feedback(f"{msg} {lane.display_name}")

    def _on_select_material_filter(self, material: str) -> None:
        self._settings = replace(self._settings, spool_filter=material)
        save_settings(self._settings)
        if self._selected_lane is not None:
            lane = self._state.get_lane(self._selected_lane)
            if lane is not None:
                self._render_spoolman_view(lane)
                self._spoolman_page.show_all()

    def _fetch_spoolman_spools(self, force: bool = False) -> None:
        if self._spools_loading:
            return
        if self._spools_loaded and not force:
            return

        self._spools_loading = True
        self._spools_error = ""
        if self._selected_lane is not None:
            lane = self._state.get_lane(self._selected_lane)
            if lane is not None:
                self._render_spoolman_view(lane)
                self._spoolman_page.show_all()

        thread = threading.Thread(target=self._spoolman_fetch_worker, args=(self._session,), daemon=True)
        thread.start()

    def _spoolman_fetch_worker(self, session: object) -> None:
        try:
            response = self._spoolman_proxy_call("GET", "/v1/spool", query="allow_archived=false")
            spools = parse_spoolman_spools(response)
            GLib.idle_add(self._on_spoolman_fetch_done, session, spools, "")
        except Exception as exc:
            logging.warning("AFC Lite Spoolman fetch failed: %s", exc)
            detail = str(exc).strip()[:64]
            GLib.idle_add(
                self._on_spoolman_fetch_done,
                session,
                (),
                f"Spoolman unavailable ({detail})." if detail else "Could not reach Spoolman via Moonraker.",
            )

    def _on_spoolman_fetch_done(self, session: object, spools: Tuple[SpoolInfo, ...], error: str) -> bool:
        if session is not self._session:
            return False
        self._spools_loading = False
        if error:
            self._spools_error = error
        else:
            self._spools = spools
            self._spools_loaded = True
            self._spools_fetched_at = time.monotonic()
            self._spools_error = ""

        if not self._panel_active:
            return False
        self._try_spool_fallback()
        if self._selected_lane is not None and self._stack.get_visible_child_name() == "spoolman":
            lane = self._state.get_lane(self._selected_lane)
            if lane is not None:
                self._render_spoolman_view(lane)
                self._spoolman_page.show_all()
        return False

    def _render_spoolman_view(self, lane: LaneInfo) -> None:
        self._update_picker_controls(lane)
        self._spool_refresh_btn.set_sensitive(not self._spools_loading)

        for child in self._filter_box.get_children():
            self._filter_box.remove(child)
            child.destroy()

        chips: List[str] = ["ALL"]
        if self._settings.recent_spools:
            chips.append("RECENT")
        chips.extend(extract_materials(self._spools))

        active_filter = self._settings.spool_filter
        if active_filter not in chips:
            active_filter = "ALL"

        if len(chips) > 1:
            for mat in chips:
                label = "All" if mat == "ALL" else ("Recent" if mat == "RECENT" else mat)
                chip = Gtk.Button(label=label)
                chip.set_can_focus(False)
                chip.get_style_context().add_class("afc-filter-chip")
                if mat == active_filter:
                    chip.get_style_context().add_class("afc-filter-active")
                    chip.get_style_context().add_class("active")
                chip.connect("clicked", lambda _w, m=mat: self._on_select_material_filter(m))
                self._filter_box.pack_start(chip, False, False, 0)
            self._filter_scroll.show()
        else:
            self._filter_scroll.hide()

        for child in self._spool_list_grid.get_children():
            self._spool_list_grid.remove(child)
            child.destroy()

        if self._spools_loading:
            lbl = Gtk.Label(label="Loading Spoolman inventory...")
            lbl.set_hexpand(True)
            lbl.get_style_context().add_class("afc-spool-status-label")
            self._spool_list_grid.attach(lbl, 0, 0, 1, 1)
            return

        if self._spools_error:
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            box.set_hexpand(True)
            box.set_halign(Gtk.Align.CENTER)
            box.set_valign(Gtk.Align.CENTER)
            lbl = Gtk.Label(label=self._spools_error)
            lbl.set_line_wrap(True)
            lbl.set_justify(Gtk.Justification.CENTER)
            lbl.get_style_context().add_class("afc-spool-status-label")
            box.pack_start(lbl, False, False, 0)

            retry = Gtk.Button(label="Retry")
            retry.set_can_focus(False)
            retry.get_style_context().add_class("afc-quick-btn")
            retry.connect("clicked", lambda _w: self._fetch_spoolman_spools(force=True))
            box.pack_start(retry, False, False, 0)
            self._spool_list_grid.attach(box, 0, 0, 1, 1)
            return

        filtered = select_spools(
            self._spools,
            selection=active_filter,
            recent_ids=self._settings.recent_spools,
            lane_material=lane.material,
        )
        if not filtered:
            lbl = Gtk.Label(label="No spools found.")
            lbl.set_hexpand(True)
            lbl.get_style_context().add_class("afc-spool-status-label")
            self._spool_list_grid.attach(lbl, 0, 0, 1, 1)
            return

        assigned_map = map_spools_to_lanes(self._state.lanes)
        cols = self._layout.spool_columns
        swatch_sz = 28 if self._layout.compact_header else 36

        for idx, spool in enumerate(filtered):
            assigned_lane = assigned_map.get(spool.spool_id)
            is_current = assigned_lane is not None and assigned_lane.name == lane.name

            btn = Gtk.Button()
            btn.set_can_focus(False)
            btn.set_hexpand(True)
            btn.get_style_context().add_class("afc-spool-item")
            if is_current:
                btn.get_style_context().add_class("afc-spool-current")
                btn.get_style_context().add_class("active")
            btn.set_sensitive(assigned_lane is None)
            btn.connect("clicked", lambda w, sp=spool: self._on_pick_spool(w, sp))

            row_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            swatch = _SpoolSwatch(size=swatch_sz)
            swatch.set_swatch(
                spool.color_hex,
                dimmed=False,
                active=is_current,
                fill=fill_fraction(spool.remaining_weight_g, spool.initial_weight_g),
            )
            row_box.pack_start(swatch, False, False, 0)

            text_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
            text_col.set_hexpand(True)
            text_col.set_valign(Gtk.Align.CENTER)

            name_lbl = Gtk.Label(label=spool.display_title)
            name_lbl.set_xalign(0.0)
            if self._layout.narrow_header:
                name_lbl.set_line_wrap(True)
            else:
                name_lbl.set_ellipsize(Pango.EllipsizeMode.END)
            name_lbl.get_style_context().add_class("afc-spool-name")
            text_col.pack_start(name_lbl, False, False, 0)

            meta_lbl = Gtk.Label(label=spool.subtitle)
            meta_lbl.set_xalign(0.0)
            meta_lbl.set_ellipsize(Pango.EllipsizeMode.END)
            meta_lbl.get_style_context().add_class("afc-spool-meta")
            text_col.pack_start(meta_lbl, False, False, 0)

            row_box.pack_start(text_col, True, True, 0)

            if assigned_lane is not None:
                tag_text = "CURRENT" if is_current else assigned_lane.display_name.upper()
                tag = Gtk.Label(label=tag_text)
                tag.set_valign(Gtk.Align.CENTER)
                tag.get_style_context().add_class("afc-spool-tag")
                tag.get_style_context().add_class(
                    "afc-spool-tag-current" if is_current else "afc-spool-tag-other"
                )
                row_box.pack_end(tag, False, False, 0)

            btn.add(row_box)
            self._spool_list_grid.attach(btn, idx % cols, idx // cols, 1, 1)
