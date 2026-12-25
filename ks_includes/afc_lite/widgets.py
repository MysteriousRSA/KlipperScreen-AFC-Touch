"""Reusable GTK3/Cairo widgets for AFC Lite (spool/toolhead swatch, icons, lane card)."""

from __future__ import annotations

from collections import OrderedDict
import math
import time
from typing import Any, Iterable, Optional, Sequence, Tuple

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk, Pango  # noqa: E402

try:
    import cairo  # type: ignore
except ImportError:  # pragma: no cover - headless stub tests
    cairo = None

from . import afc_data
from .afc_data import (
    STATUS_BUSY,
    STATUS_EMPTY,
    LaneInfo,
    hex_to_rgb_float,
    is_dark_color,
    is_very_light_color,
)
from .layout_math import LayoutSpec
from .spool_art import (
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


def sync_css_classes(ctx: Any, managed: Sequence[str], active: Iterable[str] = ()) -> None:
    """Add/remove only CSS classes whose membership actually changed (avoids GTK3 churn)."""
    want = set(active)
    has_fn = getattr(ctx, "has_class", None)
    for cls in managed:
        should_have = cls in want
        if callable(has_fn):
            currently_has = bool(has_fn(cls))
            if should_have and not currently_has:
                ctx.add_class(cls)
            elif not should_have and currently_has:
                ctx.remove_class(cls)
        else:
            if should_have:
                ctx.add_class(cls)
            else:
                ctx.remove_class(cls)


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
    # Bounded LRU cache of rendered static cairo.ImageSurface icons.
    _SURFACE_CACHE: "OrderedDict[Tuple[Any, ...], Any]" = OrderedDict()
    _SURFACE_CACHE_MAX: int = 96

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
        spinning = self._spinning and not empty
        phase = self._rotation if spinning else 0.0
        show_feed = getattr(self, "_show_feed", False)
        use_toolhead = (
            _SpoolSwatch.icon_style == "toolhead"
            or (_SpoolSwatch.icon_style == "auto" and getattr(self, "_is_standalone", False))
        )
        iw, ih = int(round(w)), int(round(h))
        if (
            not spinning
            and cairo is not None
            and hasattr(cairo, "ImageSurface")
            and hasattr(cairo, "Context")
            and hasattr(cr, "set_source_surface")
            and iw > 0
            and ih > 0
        ):
            get_scale = getattr(widget, "get_scale_factor", None)
            scale_factor = max(1, int(get_scale())) if callable(get_scale) else 1
            surf_key = (
                iw,
                ih,
                scale_factor,
                self._hex_color,
                empty,
                self._active,
                round(self._fill, 2),
                show_feed,
                use_toolhead,
            )
            cache = _SpoolSwatch._SURFACE_CACHE
            surf = cache.get(surf_key)
            if surf is not None:
                cache.move_to_end(surf_key)
            else:
                surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, iw * scale_factor, ih * scale_factor)
                if hasattr(surf, "set_device_scale"):
                    surf.set_device_scale(scale_factor, scale_factor)
                off = cairo.Context(surf)
                if show_feed and use_toolhead:
                    self._draw_toolhead(off, w, h)
                else:
                    self._draw_spool(off, w, h, empty, show_feed, 0.0)
                cache[surf_key] = surf
                while len(cache) > _SpoolSwatch._SURFACE_CACHE_MAX:
                    cache.popitem(last=False)
            cr.set_source_surface(surf, 0.0, 0.0)
            cr.paint()
            return False

        if show_feed and use_toolhead:
            self._draw_toolhead(cr, w, h)
            return False
        self._draw_spool(cr, w, h, empty, show_feed, phase)
        return False

    def _draw_spool(self, cr, w: float, h: float, empty: bool, show_feed: bool, phase: float) -> None:
        full_circle = 2.0 * math.pi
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
        elif self.kind == "refresh":
            cr.set_source_rgba(r, g, b, 1.0)
            cr.set_line_width(2.3)
            cr.arc(12.0, 12.0, 7.6, -math.pi * 0.15, math.pi * 1.48)
            cr.stroke()
            cr.move_to(17.5, 4.2)
            cr.line_to(18.8, 9.0)
            cr.line_to(14.0, 8.2)
            cr.stroke()
        elif self.kind == "settings":
            cr.set_source_rgba(r, g, b, 1.0)
            cr.set_line_width(2.1)
            cr.arc(12.0, 12.0, 3.2, 0.0, 2.0 * math.pi)
            cr.stroke()
            cr.arc(12.0, 12.0, 6.2, 0.0, 2.0 * math.pi)
            cr.stroke()
            cr.set_line_width(2.4)
            for i in range(8):
                ang = i * (math.pi / 4.0)
                cr.move_to(12.0 + 6.4 * math.cos(ang), 12.0 + 6.4 * math.sin(ang))
                cr.line_to(12.0 + 9.2 * math.cos(ang), 12.0 + 9.2 * math.sin(ang))
                cr.stroke()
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
        card_active = [f"afc-card-{visual}"]
        if show_u and layout.unit_position == "title":
            card_active.append("afc-title-unit")
        if lane.is_active:
            card_active.append("active")
        sync_css_classes(card_ctx, self._STATUS_CLASSES + ("active", "afc-title-unit"), card_active)

        badge_ctx = self.status_badge.get_style_context()
        sync_css_classes(badge_ctx, self._BADGE_CLASSES, (f"afc-badge-{visual}",))
