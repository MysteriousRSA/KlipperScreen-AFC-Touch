"""Unit tests for weak-host performance optimizations."""

from __future__ import annotations

import os
import sys
import types
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from tests.test_accessibility_and_panel import PanelFixture


class _TrackingStyleCtx:
    def __init__(self, initial=()):
        self.classes = set(initial)
        self.adds = []
        self.removes = []

    def has_class(self, c):
        return c in self.classes

    def add_class(self, c):
        self.adds.append(c)
        self.classes.add(c)

    def remove_class(self, c):
        self.removes.append(c)
        self.classes.discard(c)


class _FakeCairoSurface:
    def __init__(self, fmt, w, h):
        self.fmt = fmt
        self.w = w
        self.h = h
        self.scale = (1, 1)

    def set_device_scale(self, sx, sy):
        self.scale = (sx, sy)


class _FakeCairoCtx:
    def __init__(self, target=None):
        self.target = target
        self.blitted = []

    def set_source_surface(self, surf, x, y):
        self._src = (surf, x, y)

    def paint(self):
        self.blitted.append(self._src)

    def set_source_rgba(self, *_a): pass
    def set_source(self, *_a): pass
    def set_line_width(self, *_a): pass
    def set_line_cap(self, *_a): pass
    def set_line_join(self, *_a): pass
    def set_dash(self, *_a): pass
    def new_sub_path(self): pass
    def close_path(self): pass
    def arc(self, *_a): pass
    def move_to(self, *_a): pass
    def line_to(self, *_a): pass
    def curve_to(self, *_a): pass
    def rectangle(self, *_a): pass
    def fill(self): pass
    def fill_preserve(self): pass
    def stroke(self): pass


class TestPerformanceOptimizations(PanelFixture):
    def test_print_stats_duration_ticks_do_not_trigger_sync(self) -> None:
        p = self.panel
        p.process_update("notify_status_update", {"print_stats": {"state": "printing", "print_duration": 1.0}})
        with patch.object(p, "_sync_from_printer") as sync:
            p.process_update("notify_status_update", {"print_stats": {"print_duration": 2.0, "filament_used": 12.3}})
            p.process_update("notify_status_update", {"print_stats": {"state": "printing", "print_duration": 3.0}})
            sync.assert_not_called()
            p.process_update("notify_status_update", {"print_stats": {"state": "standby"}})
            self.assertEqual(sync.call_count, 1)

    def test_sync_css_classes_only_mutates_diffs(self) -> None:
        from ks_includes.afc_lite.widgets import sync_css_classes

        ctx = _TrackingStyleCtx(initial=("afc-card-ready", "afc-title-unit"))
        sync_css_classes(
            ctx,
            ("afc-card-ready", "afc-card-loaded", "afc-title-unit"),
            ("afc-card-ready", "afc-title-unit"),
        )
        self.assertEqual(ctx.adds, [])
        self.assertEqual(ctx.removes, [])

        sync_css_classes(
            ctx,
            ("afc-card-ready", "afc-card-loaded", "afc-title-unit"),
            ("afc-card-loaded",),
        )
        self.assertEqual(ctx.adds, ["afc-card-loaded"])
        self.assertCountEqual(ctx.removes, ["afc-card-ready", "afc-title-unit"])

    def test_spool_swatch_surface_cache_reuses_and_evicts_lru(self) -> None:
        from ks_includes.afc_lite import widgets

        swatch_cls = widgets._SpoolSwatch
        fake_cairo = types.SimpleNamespace(
            FORMAT_ARGB32=0,
            ImageSurface=_FakeCairoSurface,
            Context=_FakeCairoCtx,
            LinearGradient=lambda *_a: types.SimpleNamespace(add_color_stop_rgba=lambda *_s: None),
        )
        prev_cache = swatch_cls._SURFACE_CACHE.copy()
        prev_max = swatch_cls._SURFACE_CACHE_MAX
        swatch_cls._SURFACE_CACHE.clear()
        swatch_cls._SURFACE_CACHE_MAX = 2
        try:
            with patch.object(widgets, "cairo", fake_cairo):
                sw = swatch_cls(size=40, show_feed=True)
                sw.get_allocation = lambda: types.SimpleNamespace(width=40, height=48)
                sw.get_scale_factor = lambda: 1
                sw.set_swatch("#FB8C00", dimmed=False, active=False, fill=0.5, spinning=False)
                cr1, cr2 = _FakeCairoCtx(), _FakeCairoCtx()
                with patch.object(sw, "_draw_spool", wraps=sw._draw_spool) as draw_spy:
                    sw._on_draw(sw, cr1)
                    sw._on_draw(sw, cr2)
                    self.assertEqual(draw_spy.call_count, 1)
                    self.assertIs(cr1.blitted[0][0], cr2.blitted[0][0])

                    # Spinning draws directly without caching.
                    sw.set_swatch("#FB8C00", dimmed=False, active=False, fill=0.5, spinning=True)
                    sw._on_draw(sw, _FakeCairoCtx())
                    self.assertEqual(draw_spy.call_count, 2)

                    # Exceed max=2 to verify bounded LRU eviction.
                    sw.set_swatch("#00ACC1", spinning=False)
                    sw._on_draw(sw, _FakeCairoCtx())
                    sw.set_swatch("#E53935", spinning=False)
                    sw._on_draw(sw, _FakeCairoCtx())
                    self.assertEqual(len(swatch_cls._SURFACE_CACHE), 2)
        finally:
            swatch_cls._SURFACE_CACHE.clear()
            swatch_cls._SURFACE_CACHE.update(prev_cache)
            swatch_cls._SURFACE_CACHE_MAX = prev_max

    def test_render_skips_hidden_overview_and_back_refreshes_it(self) -> None:
        p = self.panel
        p._on_lane_selected("lane1")
        self.assertEqual(p._stack.get_visible_child_name(), "detail")

        with patch.object(p, "_render_header") as hdr, patch.object(p, "_render_lane_grid") as grid:
            p._render()
            hdr.assert_not_called()
            grid.assert_not_called()

            # Subpage (spoolman) skips header, grid, and detail.
            p._stack.set_visible_child_name("spoolman")
            with patch.object(p, "_render_detail") as detail:
                p._render()
                hdr.assert_not_called()
                grid.assert_not_called()
                detail.assert_not_called()

            # Returning to overview refreshes both header and grid.
            p._on_back_clicked(p._root)
            self.assertEqual(p._stack.get_visible_child_name(), "overview")
            self.assertEqual(hdr.call_count, 1)
            self.assertEqual(grid.call_count, 1)

    def test_chunked_spoolman_attaches_all_and_cancels_stale_token(self) -> None:
        from ks_includes.afc_lite.spoolman_data import SpoolInfo

        p = self.panel
        spools = tuple(
            SpoolInfo(
                spool_id=i,
                name=f"Spool {i}",
                vendor="Test",
                material="PLA",
                color_hex="#FB8C00",
                remaining_weight_g=800.0,
                initial_weight_g=1000.0,
            )
            for i in range(1, 46)
        )
        queued = []
        p._spools = spools
        p._spools_loaded = True
        p._spools_loading = False
        p._selected_lane = "lane1"
        p._stack.set_visible_child_name("spoolman")
        lane = p._state.get_lane("lane1")

        with patch("panels.afc_lite.GLib.idle_add", side_effect=lambda cb, *a: queued.append((cb, a))):
            p._render_spoolman_view(lane)
            self.assertEqual(len(p._spool_list_grid.get_children()), p.SPOOL_INITIAL_CHUNK)
            self.assertEqual(len(queued), 1)
            # Drain chunks until all 45 rows are populated.
            while queued:
                cb, args = queued.pop(0)
                cb(*args)
            self.assertEqual(len(p._spool_list_grid.get_children()), 45)

            # A stale chunk token must abort without appending rows.
            p._render_spoolman_view(lane)
            stale_cb, stale_args = queued.pop(0)
            p._on_subpage_back_to_detail(p._root)
            p._stack.set_visible_child_name("spoolman")
            before = len(p._spool_list_grid.get_children())
            self.assertFalse(stale_cb(*stale_args))
            self.assertEqual(len(p._spool_list_grid.get_children()), before)

    def test_poll_timer_backs_off_when_steady_idle(self) -> None:
        p = self.panel
        p._afc_objects = ["AFC", "AFC_stepper lane1", "AFC_stepper lane2"]
        p._poll_ws = types.SimpleNamespace(connected=True, send_method=lambda *_a: True)
        p._screen._ws = p._poll_ws
        now = 100.0
        p._last_poll = now - 2.0  # fresh (< 3.5s) and steady idle
        with patch("panels.afc_lite.time.monotonic", return_value=now), \
             patch.object(p, "_poll_afc_status") as poll:
            p._on_poll_timer()
            poll.assert_not_called()

            # Once >= 3.5s elapsed, poll runs even when idle.
            p._last_poll = now - 3.6
            p._on_poll_timer()
            self.assertEqual(poll.call_count, 1)

            # Active command bypasses idle backoff immediately.
            p._last_poll = now - 0.5
            p._afc_command = types.SimpleNamespace(socket=p._poll_ws, printer=p._printer, deadline=now + 10.0)
            p._on_poll_timer()
            self.assertEqual(poll.call_count, 2)


if __name__ == "__main__":
    unittest.main()
