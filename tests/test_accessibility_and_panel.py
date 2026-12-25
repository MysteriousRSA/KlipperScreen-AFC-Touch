"""Tests for accessibility, settings, contrast audit, manual edit, and GTK panel stub."""

from __future__ import annotations

import os
import sys
import tempfile
import types
import unittest

from ks_includes.afc_lite.afc_data import (
    color_name,
    gcode_preheat,
    gcode_set_color,
    gcode_set_material,
    gcode_set_runout,
    gcode_set_spool_temp,
    gcode_set_weight,
    parse_afc_state,
)
from ks_includes.afc_lite.css_builder import (
    MIN_FONT_PX,
    MIN_TEXT_OPACITY,
    TEXT_OPACITY,
    TIER_ORDER,
    build_css,
    font_sizes_for,
    touch_min_for,
)
from ks_includes.afc_lite.layout_math import compute_layout
from ks_includes.afc_lite.palettes import (
    AA_NORMAL_TEXT,
    THEME_PALETTES,
    audit_high_contrast,
    audit_palette,
)
from ks_includes.afc_lite.presets import (
    default_temps_for_material,
    ordered_brands,
    ordered_materials,
    top_brand_choices,
    top_material_choices,
)
from ks_includes.afc_lite.settings import (
    UiSettings,
    add_custom_brand,
    load_settings,
    push_recent_brand,
    push_recent_material,
    push_recent_spool,
    save_settings,
)
from ks_includes.afc_lite.spoolman_data import (
    SpoolInfo,
    build_filament_payload,
    build_spool_payload,
    build_vendor_payload,
    extract_created_id,
    find_matching_filament_id,
    find_matching_vendor_id,
    select_spools,
)


class TestAccessibilityAndData(unittest.TestCase):
    def test_minimum_font_and_opacity_across_all_tiers(self) -> None:
        for tier in TIER_ORDER:
            for pt in (12, 14, 16, 18):
                fonts = font_sizes_for(tier, pt)
                for role, px in fonts.items():
                    self.assertGreaterEqual(px, MIN_FONT_PX, f"{tier}/{pt}pt/{role}={px}")
                touch = touch_min_for(tier, pt)
                for role, h in touch.items():
                    self.assertGreaterEqual(h, 40, f"{tier}/{pt}pt/{role}={h}")
                css = build_css(tier, pt)
                self.assertIn(".afc-lite-root", css)

        for sel, op in TEXT_OPACITY.items():
            self.assertGreaterEqual(op, MIN_TEXT_OPACITY, sel)

    def test_small_cards_preserve_badge_and_reel_space(self) -> None:
        for width, height in ((420, 364), (430, 224)):
            spec = compute_layout(width, height, 8, 18, "vertical", is_allocated=True)
            css = build_css(spec.tier, spec.font_size)
            self.assertIn("button.afc-tight-card { padding-left: 1px; padding-right: 1px; }", css)
        # Leave room for the padding above and below a single row of reels.
        pair = compute_layout(288, 195, 2, 18, is_allocated=True)
        self.assertEqual(pair.max_font_pt, 16)
        self.assertGreaterEqual(round(pair.swatch_size * 1.18), 32)

    def test_wcag_contrast_passes_all_themes_and_high_contrast(self) -> None:
        for theme in THEME_PALETTES:
            for label, ratio in audit_palette(theme):
                self.assertGreaterEqual(ratio, AA_NORMAL_TEXT, f"{theme}: {label} = {ratio:.2f}")
        for label, ratio in audit_high_contrast():
            self.assertGreaterEqual(ratio, AA_NORMAL_TEXT, f"HC: {label} = {ratio:.2f}")

    def test_settings_roundtrip_and_corrupt_recovery(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "settings.json")
            self.assertEqual(load_settings(path), UiSettings())

            s = UiSettings(font_size=14, high_contrast=True, last_page=1, spool_filter="PETG", recent_spools=(3, 1))
            self.assertTrue(save_settings(s, path))
            self.assertEqual(load_settings(path), s)

            s2 = push_recent_spool(s, 7)
            self.assertEqual(s2.recent_spools, (7, 3, 1))

            with open(path, "w", encoding="utf-8") as fh:
                fh.write("{not valid json")
            self.assertEqual(load_settings(path), UiSettings())

    def test_color_names_next_lane_busy_stage_and_manual_gcodes(self) -> None:
        self.assertEqual(color_name("#FFFFFF"), "White")
        self.assertEqual(color_name("#1A1A1A"), "Black")
        self.assertEqual(color_name("#E53935"), "Red")

        state = parse_afc_state(
            {
                "AFC": {
                    "current_load": "lane2",
                    "next_lane": "lane1",
                    "current_state": "Loading Lane 1",
                    "lanes": ["lane1", "lane2"],
                },
                "AFC_stepper lane1": {"prep": True, "color": "FFFFFF", "material": "PLA", "status": "Ready"},
                "AFC_stepper lane2": {"prep": True, "tool_loaded": True, "color": "E53935", "material": "PETG", "status": "Tooled"},
            }
        )
        self.assertEqual(state.busy_stage, "Loading Lane 1")
        l1, l2 = state.lanes
        self.assertTrue(l1.is_next)
        self.assertEqual(l1.visual_state, "next")
        self.assertEqual(l1.badge_text, "→ UP NEXT")
        self.assertEqual(l1.color_name, "White")
        self.assertEqual(l2.visual_state, "loaded")
        self.assertEqual(l2.badge_text, "✓ LOADED")

        self.assertEqual(gcode_set_color("lane1", "#ff5500"), "SET_COLOR LANE=lane1 COLOR=FF5500")
        self.assertEqual(gcode_set_material("lane1", "petg"), "SET_MATERIAL LANE=lane1 MATERIAL=PETG")
        with self.assertRaises(ValueError):
            gcode_set_color("lane1", "bad")
        with self.assertRaises(ValueError):
            gcode_set_material("lane1", "PLA\nM112")

    def test_preheat_path_summary_and_runout(self) -> None:
        state = parse_afc_state(
            {
                "AFC": {"current_load": "lane1", "error_state": True, "lanes": ["lane1", "lane2"]},
                "AFC_extruder extruder": {"tool_start_status": False},
                "extruder": {"temperature": 26.5, "target": 0},
                "AFC_stepper lane1": {
                    "prep": True,
                    "load": True,
                    "loaded_to_hub": True,
                    "extruder_temp": 260,
                    "runout_lane": "lane2",
                    "status": "Error",
                },
                "AFC_stepper lane2": {"prep": True, "status": "Ready"},
            }
        )
        self.assertTrue(state.is_nozzle_cold)
        self.assertTrue(state.needs_bed_heat(60))
        self.assertFalse(state.needs_bed_heat(0))
        self.assertFalse(state.needs_bed_heat(None))
        bed_hot = parse_afc_state(
            {"AFC": {"lanes": ["lane1"]}, "AFC_stepper lane1": {"prep": True, "bed_temp": 60}, "heater_bed": {"temperature": 25.0, "target": 60.0}}
        )
        self.assertFalse(bed_hot.needs_bed_heat(60))
        l1 = state.lanes[0]
        self.assertEqual(l1.extruder_temp, 260)
        self.assertEqual(l1.runout_lane, "lane2")
        self.assertEqual(l1.path_summary(state.toolhead_sensor), "Sensors: Lane ✓ · Hub ✓ · Toolhead ✗")
        self.assertEqual(gcode_preheat(260), "M104 S260")
        from ks_includes.afc_lite.afc_data import gcode_preheat_bed
        self.assertEqual(gcode_preheat_bed(60), "M140 S60")
        self.assertEqual(gcode_preheat_bed(200), "M140 S160")
        self.assertEqual(gcode_set_runout("lane1", "lane2"), "SET_RUNOUT LANE=lane1 RUNOUT=lane2")
        self.assertEqual(gcode_set_runout("lane1", None), "SET_RUNOUT LANE=lane1 RUNOUT=NONE")
        self.assertEqual(gcode_set_weight("lane1", 850), "SET_WEIGHT LANE=lane1 WEIGHT=850")
        with self.assertRaises(ValueError):
            gcode_set_runout("lane1", "lane1")

    def test_cfs_spool_removal_marks_lane_empty_even_if_load_latched(self) -> None:
        state = parse_afc_state(
            {
                "AFC": {"lanes": ["lane3"]},
                "AFC_lane lane3": {
                    "prep": False,
                    "load": True,
                    "tool_loaded": False,
                    "status": "None",
                    "filament_status": "Not Ready",
                    "material": "PLA",
                    "color": "#FFFFFF",
                },
            }
        )
        self.assertEqual(state.lanes[0].status, "empty")
        self.assertEqual(state.lanes[0].material_display, "No Filament")

    def test_spoolman_creation_payloads_and_matchers(self) -> None:
        vendors = {"result": [{"id": 4, "name": "Polymaker"}]}
        self.assertEqual(find_matching_vendor_id(vendors, "polymaker"), 4)
        self.assertIsNone(find_matching_vendor_id(vendors, "Bambu"))
        self.assertEqual(build_vendor_payload("Bambu"), {"name": "Bambu"})

        filaments = {"result": [{"id": 9, "vendor": {"id": 4}, "material": "ASA", "color_hex": "1A1A1A"}]}
        self.assertEqual(find_matching_filament_id(filaments, 4, "ASA", "#1A1A1A"), 9)
        self.assertIsNone(find_matching_filament_id(filaments, 4, "PLA", "#1A1A1A"))
        profiles = filaments["result"]
        for i, (nozzle, bed) in enumerate(((270, 100), (260, 0), ("270", "0")), start=10):
            profiles.append(dict(profiles[0], id=i, settings_extruder_temp=nozzle, settings_bed_temp=bed))
        self.assertEqual(find_matching_filament_id(profiles, 4, "ASA", "#1A1A1A", 270, 0), 12)
        self.assertIsNone(find_matching_filament_id(profiles, 4, "ASA", "#1A1A1A", 270, 90))

        fp = build_filament_payload("Polymaker", 4, "PETG", "Orange", "#FB8C00", 1000, 1.27)
        self.assertEqual(fp["name"], "Polymaker PETG Orange")
        self.assertEqual(fp["color_hex"], "FB8C00")
        self.assertEqual(build_spool_payload(9, 750), {"filament_id": 9, "initial_weight": 750, "remaining_weight": 750})
        self.assertEqual(extract_created_id({"result": {"id": 42}}), 42)

    def test_brand_ordering_and_custom_brand_persistence(self) -> None:
        s = UiSettings()
        s = add_custom_brand(s, "MyLocalBrand")
        s = push_recent_brand(s, "Proto-pasta")
        self.assertEqual(s.recent_brands, ("Proto-pasta", "MyLocalBrand"))
        self.assertEqual(s.custom_brands, ("MyLocalBrand",))

        top = top_brand_choices(s.recent_brands, s.custom_brands, slots=8)
        self.assertEqual(len(top), 7)
        self.assertEqual(top[0], "Proto-pasta")
        self.assertEqual(top[1], "MyLocalBrand")
        all_b = ordered_brands(s.recent_brands, s.custom_brands)
        self.assertIn("Proto-pasta", all_b)
        self.assertIn("MyLocalBrand", all_b)

        s = push_recent_material(s, "ASA-CF")
        s = push_recent_material(s, "PETG-GF")
        top_m = top_material_choices(s.recent_materials, slots=8)
        self.assertEqual(len(top_m), 7)
        self.assertEqual(top_m[:2], ("PETG-GF", "ASA-CF"))
        self.assertIn("PAHT-CF", ordered_materials(s.recent_materials))

    def test_layout_scaling_reduces_density(self) -> None:
        base = compute_layout(800, 480, 8, font_size=12)
        scaled = compute_layout(800, 480, 8, font_size=16)
        self.assertEqual((base.columns, base.total_pages), (4, 2))
        self.assertEqual((scaled.columns, scaled.total_pages), (4, 2))
        self.assertGreaterEqual(base.color_swatch_size, 34)

        for w, h in ((480, 272), (480, 400), (800, 480), (480, 800), (1024, 600)):
            def_spec = compute_layout(w, h, 4, font_size=12)
            expected_dims = (2, 2) if h > w + 20 else (4, 1)
            self.assertEqual((def_spec.columns, def_spec.rows), expected_dims, f"{w}x{h} default")
            self.assertTrue(def_spec.vertical_cards, f"{w}x{h} default vertical")
            for pt in (12, 14, 16, 18):
                for n in (1, 2, 3, 4):
                    spec = compute_layout(w, h, n, font_size=pt)
                    expected_pages = 2 if (w == 480 and h == 272 and pt >= 16 and n > 2) else 1
                    self.assertEqual(spec.total_pages, expected_pages, f"{w}x{h} font={pt}pt n={n}")

                spec_lanes = compute_layout(w, h, 4, font_size=pt, layout_mode="vertical")
                self.assertEqual((spec_lanes.columns, spec_lanes.rows), (4, 1), f"{w}x{h} lanes font={pt}pt")
                spec_grid = compute_layout(w, h, 4, font_size=pt, layout_mode="grid")
                self.assertEqual((spec_grid.columns, spec_grid.rows), (2, 2), f"{w}x{h} grid font={pt}pt")

        # Narrow screens at large text sizes drop to 1 brand/color column and stack actions.
        narrow_large = compute_layout(320, 240, 4, font_size=18)
        self.assertEqual(narrow_large.brand_columns, 1)
        self.assertEqual(narrow_large.color_columns, 1)
        self.assertTrue(narrow_large.stack_detail_actions)

        # Minor roles (badges, pills, units, pager) scale gently so headings keep space.
        fonts_12 = font_sizes_for("standard", 12)
        fonts_18 = font_sizes_for("standard", 18)
        self.assertEqual(round(fonts_18["header"] / fonts_12["header"], 1), 1.3)
        self.assertLess(fonts_18["badge"], fonts_18["title"])

    def test_font_size_capped_by_resolution_and_layout(self) -> None:
        # 800x480 Grid fits 18pt cleanly with a compact spool under calibrated scaling.
        grid_800 = compute_layout(800, 480, 4, font_size=18, layout_mode="grid")
        self.assertEqual((grid_800.columns, grid_800.rows), (2, 2))
        self.assertEqual(grid_800.max_font_pt, 18)
        self.assertEqual(grid_800.font_size, 18)
        self.assertLessEqual(grid_800.swatch_size, 45)

        # 800x480 Lanes (1 row) supports full 18pt with a large hero spool.
        lanes_800 = compute_layout(800, 480, 4, font_size=18, layout_mode="vertical")
        self.assertEqual((lanes_800.columns, lanes_800.rows), (4, 1))
        self.assertEqual(lanes_800.max_font_pt, 18)
        self.assertEqual(lanes_800.font_size, 18)
        self.assertGreaterEqual(lanes_800.swatch_size, 80)

        # Small 480x400 / 480x272 Grid caps at 12pt; large 1024x600 Grid allows full 18pt.
        grid_480 = compute_layout(480, 400, 4, font_size=18, layout_mode="grid")
        self.assertEqual(grid_480.max_font_pt, 12)
        self.assertEqual(grid_480.font_size, 12)
        grid_1024 = compute_layout(1024, 600, 4, font_size=18, layout_mode="grid")
        self.assertEqual(grid_1024.max_font_pt, 18)
        self.assertEqual(grid_1024.font_size, 18)

        # Allocated height respects the real widget bounds without double-subtracting chrome.
        alloc_grid = compute_layout(720, 444, 4, font_size=18, layout_mode="grid", is_allocated=True)
        self.assertLessEqual(alloc_grid.font_size, alloc_grid.max_font_pt)
        self.assertEqual((alloc_grid.columns, alloc_grid.rows), (2, 2))

    def test_spool_selection_recent_and_material_sort(self) -> None:
        spools = (
            SpoolInfo(1, "A", material="ABS"),
            SpoolInfo(2, "B", material="PLA"),
            SpoolInfo(3, "C", material="PETG"),
        )
        ordered = select_spools(spools, selection="ALL", lane_material="PETG")
        self.assertEqual([s.spool_id for s in ordered], [3, 1, 2])
        recent = select_spools(spools, selection="RECENT", recent_ids=(2, 1))
        self.assertEqual([s.spool_id for s in recent], [2, 1])


def _install_gtk_stubs():
    """Install minimal in-memory GTK3/KlipperScreen stubs to exercise Panel."""
    class _StyleCtx:
        def __init__(self) -> None:
            self.classes = set()
        def add_class(self, c: str) -> None: self.classes.add(c)
        def remove_class(self, c: str) -> None: self.classes.discard(c)
        def has_class(self, c: str) -> bool: return c in self.classes
        def get_background_color(self, _f): return types.SimpleNamespace(red=0.1, green=0.1, blue=0.1, alpha=1.0)
        @staticmethod
        def add_provider_for_screen(*_a): pass

    class _Widget:
        def __init__(self, **kw) -> None:
            self._children = []
            self._signals = {}
            self._ctx = _StyleCtx()
            self._visible = True
            self._sensitive = True
            self._text = kw.get("label", "")
            self._orientation = kw.get("orientation", 0)
        def get_style_context(self): return self._ctx
        def set_hexpand(self, _v): pass
        def set_vexpand(self, _v): pass
        def set_valign(self, _v): pass
        def set_halign(self, _v): pass
        def set_xalign(self, _v): pass
        def set_ellipsize(self, _v): pass
        def set_line_wrap(self, _v): pass
        def set_justify(self, _v): pass
        def set_can_focus(self, _v): pass
        def set_size_request(self, _w, _h): pass
        def set_margin_top(self, _v): pass
        def set_margin_bottom(self, _v): pass
        def set_margin_start(self, _v): pass
        def set_margin_end(self, _v): pass
        def set_spacing(self, _v): pass
        def set_column_spacing(self, _v): pass
        def set_row_spacing(self, _v): pass
        def set_column_homogeneous(self, _v): pass
        def set_row_homogeneous(self, _v): pass
        def set_homogeneous(self, _v): pass
        def set_policy(self, *_a): pass
        def set_kinetic_scrolling(self, _v): pass
        def set_capture_button_press(self, _v): pass
        def set_no_show_all(self, v): self._no_show_all = v
        def set_placeholder_text(self, _t): pass
        def set_propagate_natural_width(self, _v): pass
        def set_propagate_natural_height(self, _v): pass
        def set_min_content_width(self, _v): pass
        def set_min_content_height(self, _v): pass
        def set_orientation(self, o): self._orientation = o
        def get_orientation(self): return self._orientation
        def show(self): self._visible = True
        def hide(self): self._visible = False
        def show_all(self):
            if not getattr(self, "_no_show_all", False):
                self._visible = True
                for c in self._children:
                    c.show_all()
        def set_sensitive(self, v): self._sensitive = v
        def set_text(self, t): self._text = t
        def get_text(self): return self._text
        def set_label(self, t): self._text = t
        def set_image(self, image): self._image = image
        def set_always_show_image(self, _v): pass
        def get_accessible(self): return self
        def set_name(self, name): self._accessible_name = name
        def set_tooltip_text(self, text): self._tooltip = text
        def queue_draw(self): pass
        def add(self, child): self._children.append(child)
        def add_overlay(self, child): self._children.append(child)
        def pack_start(self, child, *_a): self._children.append(child)
        def pack_end(self, child, *_a): self._children.append(child)
        def attach(self, child, *_a): self._children.append(child)
        def get_children(self): return list(self._children)
        def remove(self, child):
            if child in self._children:
                self._children.remove(child)
        def destroy(self): pass
        def connect(self, sig, cb): self._signals[sig] = cb
        def click(self):
            if "clicked" in self._signals:
                self._signals["clicked"](self)

    class _SizeGroup:
        def __init__(self, mode): self.mode = mode
        def add_widget(self, widget): widget._size_group = self

    class _Stack(_Widget):
        def __init__(self):
            super().__init__()
            self._pages = {}
            self._current = "overview"
        def add_named(self, w, name): self._pages[name] = w
        def set_visible_child_name(self, name): self._current = name
        def get_visible_child_name(self): return self._current
        def set_transition_type(self, t): self._transition_type = t
        def set_transition_duration(self, d): self._transition_duration = d
        def set_homogeneous(self, h): self._homogeneous = h

    class _CssProvider:
        def load_from_path(self, _p): pass
        def load_from_data(self, _d): pass

    gtk = types.SimpleNamespace(
        Box=_Widget, Button=_Widget, Label=_Widget, Grid=_Widget, Entry=_Widget,
        DrawingArea=_Widget, ScrolledWindow=_Widget, Stack=_Stack, Overlay=_Widget,
        SizeGroup=_SizeGroup, SizeGroupMode=types.SimpleNamespace(VERTICAL=1, HORIZONTAL=0),
        CssProvider=_CssProvider, StyleContext=_StyleCtx,
        Orientation=types.SimpleNamespace(HORIZONTAL=0, VERTICAL=1),
        Align=types.SimpleNamespace(CENTER=0, FILL=1, START=2),
        Justification=types.SimpleNamespace(CENTER=0),
        PolicyType=types.SimpleNamespace(AUTOMATIC=0, NEVER=1),
        StackTransitionType=types.SimpleNamespace(NONE=0, SLIDE_LEFT_RIGHT=1),
        Settings=types.SimpleNamespace(get_default=lambda: types.SimpleNamespace(get_property=lambda _p: False)),
        StateFlags=types.SimpleNamespace(NORMAL=0),
        STYLE_PROVIDER_PRIORITY_APPLICATION=600,
    )
    gdk = types.SimpleNamespace(Screen=types.SimpleNamespace(get_default=lambda: object()))
    glib = types.SimpleNamespace(
        timeout_add_seconds=lambda _s, _cb: 1,
        timeout_add=lambda _ms, _cb: 7,
        source_remove=lambda _i: None,
        idle_add=lambda cb, *a: cb(*a),
    )
    pango = types.SimpleNamespace(EllipsizeMode=types.SimpleNamespace(END=0))
    gi_mod = types.ModuleType("gi")
    gi_mod.require_version = lambda *_a: None
    repo_mod = types.ModuleType("gi.repository")
    repo_mod.Gtk = gtk
    repo_mod.Gdk = gdk
    repo_mod.GLib = glib
    repo_mod.Pango = pango

    class _BaseScreenPanel:
        def __init__(self, screen, title):
            self._screen = screen
            self._printer = screen.printer
            self.content = _Widget()

    sp_mod = types.ModuleType("ks_includes.screen_panel")
    sp_mod.ScreenPanel = _BaseScreenPanel

    sys.modules["gi"] = gi_mod
    sys.modules["gi.repository"] = repo_mod
    sys.modules["ks_includes.screen_panel"] = sp_mod


class PanelFixture(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self._prev_env = os.environ.get("AFC_LITE_SETTINGS")
        self._prev_csv_env = os.environ.get("AFC_TOUCH_CONFIG_DIR")
        os.environ["AFC_LITE_SETTINGS"] = os.path.join(self._tmp.name, "settings.json")
        os.environ["AFC_TOUCH_CONFIG_DIR"] = os.path.join(self._tmp.name, "AFC_Touch")
        _install_gtk_stubs()
        sys.modules.pop("ks_includes.afc_lite.spoolman_view", None)
        sys.modules.pop("ks_includes.afc_lite.print_match_ui", None)
        sys.modules.pop("panels.afc_lite", None)
        from panels.afc_lite import Panel
        self.sent_gcodes = []
        printer = types.SimpleNamespace(
            spoolman=True,
            data={
                "print_stats": {"state": "standby"},
                "AFC": {"current_load": "lane2", "next_lane": "lane1", "lanes": ["lane1", "lane2"]},
                "AFC_stepper lane1": {"prep": True, "color": "FFFFFF", "material": "PLA", "map": "T0", "status": "Ready"},
                "AFC_stepper lane2": {"prep": True, "tool_loaded": True, "color": "FB8C00", "material": "PETG", "map": "T1", "status": "Tooled"},
            },
        )
        screen = types.SimpleNamespace(
            width=480,
            height=272,
            printer=printer,
            _send_action=lambda _w, _m, params: self.sent_gcodes.append(params["script"]),
        )
        self.panel = Panel(screen, "AFC")
        self.panel.activate()

    def tearDown(self) -> None:
        if self._prev_env is None:
            os.environ.pop("AFC_LITE_SETTINGS", None)
        else:
            os.environ["AFC_LITE_SETTINGS"] = self._prev_env
        if self._prev_csv_env is None:
            os.environ.pop("AFC_TOUCH_CONFIG_DIR", None)
        else:
            os.environ["AFC_TOUCH_CONFIG_DIR"] = self._prev_csv_env
        self._tmp.cleanup()


class TestPanelWithGtkStub(PanelFixture):
    def test_two_tap_header_unload_and_manual_edit_and_settings(self) -> None:
        # KlipperScreen calls content.show_all() after activate(); pager must stay hidden for <=4 lanes
        self.panel.content.show_all()
        self.assertFalse(self.panel._pager_box._no_show_all is False and self.panel._pager_box._visible)
        self.assertTrue(getattr(self.panel._pager_box, "_no_show_all", False))

        # First tap arms header unload, does not send G-code yet
        self.panel._quick_action_btn.click()
        self.assertEqual(self.sent_gcodes, [])
        self.assertEqual(self.panel._quick_action_btn.get_text(), "Tap Again")

        # Second tap sends TOOL_UNLOAD
        self.panel._quick_action_btn.click()
        self.assertEqual(self.sent_gcodes, ["TOOL_UNLOAD"])

        # lane1 is AFC's next_lane -> dedicated 'next' card and badge classes
        card1 = self.panel._cards["lane1"]
        self.assertIn("afc-card-next", card1.get_style_context().classes)
        self.assertIn("afc-badge-next", card1.status_badge.get_style_context().classes)
        self.assertEqual(card1.status_badge.get_text(), "→ UP NEXT")

        # Open lane1 -> Edit -> pick PETG and Red
        self.panel._on_lane_selected("lane1")
        self.assertEqual(self.panel._stack.get_visible_child_name(), "detail")
        self.assertIn("afc-badge-next", self.panel._detail_badge.get_style_context().classes)
        self.assertEqual(self.panel._detail_badge.get_text(), "→ UP NEXT")
        self.panel._edit_trigger_btn.click()
        self.assertEqual(self.panel._stack.get_visible_child_name(), "edit")
        self.panel._on_pick_material(self.panel._edit_trigger_btn, "PETG")
        self.assertEqual(self.panel._stack.get_visible_child_name(), "edit")
        self.panel._on_pick_color(self.panel._edit_trigger_btn, "#E53935", "Red")
        self.assertEqual(self.panel._stack.get_visible_child_name(), "edit")
        self.panel._on_pick_runout(self.panel._edit_trigger_btn, "lane2", "Lane 2")
        self.assertEqual(self.panel._stack.get_visible_child_name(), "edit")
        self.assertIn("SET_MATERIAL LANE=lane1 MATERIAL=PETG", self.sent_gcodes)
        self.assertIn("SET_COLOR LANE=lane1 COLOR=E53935", self.sent_gcodes)
        self.assertIn("SET_RUNOUT LANE=lane1 RUNOUT=lane2", self.sent_gcodes)

        # Pick brand directly on Edit page, then open More... and add a custom brand returning to Edit.
        self.assertGreaterEqual(len(self.panel._edit_brand_grid.get_children()), 2)
        self.panel._on_pick_edit_brand(self.panel._edit_trigger_btn, "Polymaker")
        self.assertEqual(self.panel._stack.get_visible_child_name(), "edit")
        self.assertEqual(self.panel._edit_brand, "Polymaker")
        self.assertEqual(self.panel._new_brand, "Polymaker")
        self.assertEqual(load_settings().recent_brands[0], "Polymaker")
        self.panel._on_open_more_brands(self.panel._edit_trigger_btn, return_page="edit")
        self.assertEqual(self.panel._stack.get_visible_child_name(), "brands")
        self.panel._brand_entry.set_text("CustomCo")
        self.panel._on_save_custom_brand()
        self.assertEqual(self.panel._stack.get_visible_child_name(), "edit")
        self.assertEqual(self.panel._edit_brand, "CustomCo")
        self.assertIn("CustomCo", self.panel._csv_brands)

        # Toggle accessibility settings and verify persistence
        self.panel._on_set_text_scale(18)
        self.panel._on_set_high_contrast(True)
        self.assertIn("afc-hc", self.panel._root.get_style_context().classes)
        self.assertEqual(load_settings().font_size, 18)

        # Animations default to off (0ms) and respect on/auto/off
        self.assertEqual(self.panel._stack._transition_duration, 0)
        self.panel._on_set_animations("on")
        self.assertEqual(self.panel._stack._transition_duration, 160)
        self.panel._on_set_animations("auto")
        self.assertEqual(self.panel._stack._transition_duration, 0)

        # Starting a print or deactivating returns to overview automatically
        self.panel._on_lane_selected("lane1")
        self.assertEqual(self.panel._stack.get_visible_child_name(), "detail")
        self.panel._printer.data["print_stats"] = {"state": "printing"}
        self.panel.process_update("notify_status_update", {"print_stats": {"state": "printing"}})
        self.assertEqual(self.panel._stack.get_visible_child_name(), "overview")

        self.panel._on_open_settings(self.panel._settings_btn)
        self.assertEqual(self.panel._stack.get_visible_child_name(), "settings")
        self.assertGreaterEqual(len(self.panel._settings_page.get_children()), 2)
        self.panel.deactivate()
        self.assertEqual(self.panel._stack.get_visible_child_name(), "overview")

    def test_auto_prompt_on_insert_and_new_spool_lane_save(self) -> None:
        # Start with lane2 unloaded (prep=False) and reset print_stats
        self.panel._printer.data["print_stats"] = {"state": "standby"}
        self.panel._printer.data["AFC_stepper lane2"]["prep"] = False
        self.panel._printer.data["AFC_stepper lane2"]["tool_loaded"] = False
        self.panel.process_update("notify_status_update", {"AFC_stepper lane2": {"prep": False}})
        self.assertEqual(self.panel._stack.get_visible_child_name(), "overview")

        # Insert filament into lane2 -> auto-opens Spoolman picker
        self.panel._printer.data["AFC_stepper lane2"]["prep"] = True
        self.panel.process_update("notify_status_update", {"AFC_stepper lane2": {"prep": True}})
        self.assertEqual(self.panel._selected_lane, "lane2")
        self.assertEqual(self.panel._stack.get_visible_child_name(), "spoolman")

        # Open New Spool creator and save to lane
        self.panel._on_open_new_spool_from_picker(self.panel._spool_new_btn)
        self.assertEqual(self.panel._stack.get_visible_child_name(), "new_spool")
        self.panel._new_material = "PETG-CF"
        self.panel._new_color_hex = "#1A1A1A"
        self.panel._new_color_name = "Black"
        self.panel._new_weight = 750
        self.panel._on_save_new_spool_lane_only(self.panel._new_lane_only_btn)
        self.assertIn("SET_MATERIAL LANE=lane2 MATERIAL=PETG-CF", self.sent_gcodes)
        self.assertIn("SET_COLOR LANE=lane2 COLOR=1A1A1A", self.sent_gcodes)
        self.assertIn("SET_WEIGHT LANE=lane2 WEIGHT=750", self.sent_gcodes)
        self.assertEqual(self.panel._stack.get_visible_child_name(), "detail")

        # Open More Brands -> Add Custom Brand -> returns to New Spool with brand first
        self.panel._on_open_new_spool_from_picker(self.panel._spool_new_btn)
        self.panel._on_open_more_brands(self.panel._new_brand_grid)
        self.assertEqual(self.panel._stack.get_visible_child_name(), "brands")
        self.panel._on_open_add_brand(self.panel._brands_page)
        self.assertEqual(self.panel._stack.get_visible_child_name(), "add_brand")
        self.panel._brand_entry.set_text("VoxelPLA")
        self.panel._on_save_custom_brand()
        self.assertEqual(self.panel._stack.get_visible_child_name(), "new_spool")
        self.assertEqual(self.panel._new_brand, "VoxelPLA")
        self.assertIn("VoxelPLA", load_settings().custom_brands)
        self.assertEqual(load_settings().recent_brands[0], "VoxelPLA")

        # Open More Materials -> pick ASA-CF -> returns to New Spool with ASA-CF first
        self.panel._on_open_more_materials("new_spool")
        self.assertEqual(self.panel._stack.get_visible_child_name(), "materials")
        self.panel._on_pick_material_from_more(self.panel._all_materials_grid, "ASA-CF")
        self.assertEqual(self.panel._stack.get_visible_child_name(), "new_spool")
        self.assertEqual(self.panel._new_material, "ASA-CF")
        self.assertEqual(load_settings().recent_materials[0], "ASA-CF")

    def test_error_state_with_active_lane_keeps_unload_available(self) -> None:
        self.sent_gcodes.clear()
        self.panel._printer.data["AFC"]["error_state"] = True
        self.panel._printer.data["AFC"]["current_load"] = "lane2"
        self.panel._printer.data["AFC_stepper lane2"]["tool_loaded"] = True
        self.panel._printer.data["AFC_stepper lane2"]["status"] = "Error"
        self.panel.process_update("notify_status_update", {"AFC": {"error_state": True}})

        # Header quick button must offer Unload (not Reset) while toolhead is loaded
        self.assertEqual(self.panel._quick_action_btn._image.kind, "unload")
        self.assertEqual(self.panel._quick_action_btn._accessible_name, "Unload")
        self.panel._quick_action_btn.click()
        self.panel._quick_action_btn.click()
        self.assertEqual(self.sent_gcodes[-1], "TOOL_UNLOAD")

        # Detail view must keep Unload Toolhead primary and Reset AFC secondary with icons
        self.panel._on_lane_selected("lane2")
        self.assertEqual(self.panel._primary_action_label.get_text(), "Unload Toolhead")
        self.assertEqual(self.panel._primary_action_icon.kind, "unload")
        self.assertEqual(self.panel._secondary_action_label.get_text(), "Reset AFC")
        self.assertEqual(self.panel._secondary_action_icon.kind, "reset")

        # Verify Ready lane shows Load to Toolhead (load) and Eject Spool (eject) icons
        self.panel._printer.data["AFC"]["error_state"] = False
        self.panel._printer.data["AFC"]["message"] = ""
        self.panel._sync_from_printer()
        self.panel._on_lane_selected("lane1")
        self.assertEqual(self.panel._primary_action_label.get_text(), "Load to Toolhead")
        self.assertEqual(self.panel._primary_action_icon.kind, "load")
        self.assertEqual(self.panel._secondary_action_label.get_text(), "Eject Spool")
        self.assertEqual(self.panel._secondary_action_icon.kind, "eject")

    def test_live_poll_updates_spool_removal_immediately(self) -> None:
        # Simulate Moonraker printer.objects.query response removing lane1 spool
        self.panel._on_afc_query_response(
            {
                "result": {
                    "status": {
                        "AFC_stepper lane1": {
                            "prep": False,
                            "load": True,
                            "tool_loaded": False,
                            "status": "None",
                            "filament_status": "Not Ready",
                        }
                    }
                }
            }
        )
        lane1 = self.panel._state.get_lane("lane1")
        self.assertIsNotNone(lane1)
        self.assertEqual(lane1.status, "empty")
        self.assertEqual(lane1.material_display, "No Filament")

    def test_spoolman_proxy_over_ws_send_method(self) -> None:
        def _fake_send(method, params, callback=None):
            if method == "server.spoolman.proxy" and callback is not None:
                callback(
                    {
                        "result": {
                            "error": None,
                            "response": [
                                {
                                    "id": 7,
                                    "archived": False,
                                    "remaining_weight": 500,
                                    "filament": {
                                        "name": "Test PLA",
                                        "material": "PLA",
                                        "color_hex": "FF0000",
                                        "vendor": {"name": "Bambu"},
                                    },
                                }
                            ],
                        }
                    }
                )
            return True

        self.panel._screen._ws = types.SimpleNamespace(send_method=_fake_send)
        res = self.panel._spoolman_proxy_call("GET", "/v1/spool", query="allow_archived=false")
        self.assertIsInstance(res, list)
        self.assertEqual(res[0]["id"], 7)

    def test_default_temps_and_spool_temp_gcode_and_steppers(self) -> None:
        from ks_includes.afc_lite.spoolman_data import build_filament_payload

        self.assertEqual(default_temps_for_material("PLA"), (210, 60))
        self.assertEqual(default_temps_for_material("PETG"), (240, 80))
        self.assertEqual(default_temps_for_material("ASA-CF"), (260, 100))
        self.assertEqual(default_temps_for_material("UNKNOWN-MAT"), (210, 60))

        self.assertEqual(
            gcode_set_spool_temp("lane1", 245, 85),
            "AFC_SET_SPOOL_TEMP LANE=lane1 BED_TEMP=85 EXTRUDER_TEMP=245",
        )

        payload = build_filament_payload(
            "Polymaker", 3, "ASA-CF", "Black", "#1A1A1A", 1000,
            extruder_temp=270, bed_temp=100,
        )
        self.assertEqual(payload["settings_extruder_temp"], 270)
        self.assertEqual(payload["settings_bed_temp"], 100)

        parsed = parse_afc_state({
            "AFC": {"current_load": None},
            "AFC_stepper lane1": {"prep": True, "load": True, "material": "PETG", "extruder_temp": 240, "bed_temp": 80},
        })
        self.assertEqual(parsed.get_lane("lane1").extruder_temp, 240)
        self.assertEqual(parsed.get_lane("lane1").bed_temp, 80)

        # New Spool auto-populates temps on material pick and steps by 5°C
        self.panel._on_lane_selected("lane1")
        self.panel._on_open_new_spool_from_picker(self.panel._spool_new_btn)
        self.panel._on_new_select_material(self.panel._new_mat_grid, "ASA-CF")
        self.assertEqual((self.panel._new_extruder_temp, self.panel._new_bed_temp), (260, 100))
        self.panel._step_new_temp("extruder", 5)
        self.panel._step_new_temp("bed", -5)
        self.assertEqual((self.panel._new_extruder_temp, self.panel._new_bed_temp), (265, 95))
        self.sent_gcodes.clear()
        self.panel._on_save_new_spool_lane_only(self.panel._new_lane_only_btn)
        self.assertIn("AFC_SET_SPOOL_TEMP LANE=lane1 BED_TEMP=95 EXTRUDER_TEMP=265", self.sent_gcodes)

        # Edit page material pick updates temp defaults and Apply Temps sends G-code
        self.panel._edit_trigger_btn.click()
        self.panel._on_pick_material(self.panel._edit_trigger_btn, "TPU")
        self.assertEqual((self.panel._edit_extruder_temp, self.panel._edit_bed_temp), (225, 50))
        self.panel._step_edit_temp("extruder", 5)
        self.panel._on_apply_edit_temps(self.panel._edit_trigger_btn)
        self.assertIn("AFC_SET_SPOOL_TEMP LANE=lane1 BED_TEMP=50 EXTRUDER_TEMP=230", self.sent_gcodes)

    def test_spool_reel_spins_only_when_busy_and_animations_allowed(self) -> None:
        self.panel._printer.data["AFC_stepper lane1"]["weight"] = 500
        self.panel._printer.data["AFC_stepper lane1"]["status"] = "Loading"
        self.panel._printer.data["AFC_stepper lane1"]["load"] = False
        self.panel.process_update(
            "notify_status_update",
            {"AFC_stepper lane1": {"status": "Loading", "load": False, "weight": 500}},
        )
        swatch = self.panel._cards["lane1"].swatch
        self.assertTrue(swatch._spinning)
        self.assertAlmostEqual(swatch._fill, 0.5)

        # Animations default to off: busy lane is shown without a running timer.
        self.assertIsNone(swatch._timer_id)

        # Turning animations on starts the spin; turning them off stops it again.
        self.panel._on_set_animations("on")
        self.assertIsNotNone(self.panel._cards["lane1"].swatch._timer_id)
        self.panel._on_set_animations("off")
        self.assertIsNone(self.panel._cards["lane1"].swatch._timer_id)

        # A lane that is not busy never spins even with animations enabled.
        self.panel._on_set_animations("on")
        self.assertFalse(self.panel._cards["lane2"].swatch._spinning)
        self.assertIsNone(self.panel._cards["lane2"].swatch._timer_id)

    def test_spool_reel_draw_handles_full_partial_empty_and_small_states(self) -> None:
        from panels.afc_lite import _SpoolSwatch

        class _Cr:
            def __init__(self) -> None:
                self.calls = []

            def __getattr__(self, name):
                def _record(*args, **kwargs):
                    self.calls.append((name, args))
                return _record

        class _Ctx:
            def get_background_color(self, _flags):
                return types.SimpleNamespace(alpha=0.0, red=0.0, green=0.0, blue=0.0)

        class _Host:
            def __init__(self, w, h):
                self._w = w
                self._h = h

            def get_allocation(self):
                return types.SimpleNamespace(width=self._w, height=self._h)

            def get_parent(self):
                return None

            def get_style_context(self):
                return _Ctx()

        def _draw(size, dimmed, active, fill, show_feed=True):
            swatch = _SpoolSwatch(size=size, show_feed=show_feed)
            swatch.set_swatch("#E53935", dimmed=dimmed, active=active, fill=fill)
            cr = _Cr()
            w = int(round(size * 0.96)) if (show_feed and size >= 34) else size
            h = int(round(size * 1.18)) if (show_feed and size >= 34) else size
            self.assertFalse(swatch._on_draw(_Host(w, h), cr))
            return cr.calls

        full = _draw(64, False, False, 1.0)
        active = _draw(64, False, True, 0.3)
        empty = _draw(64, True, False, 1.0)
        small = _draw(20, False, False, 0.5, show_feed=False)

        # Empty slot draws dashed flanges/core with fewer filled filament draws.
        self.assertIn(("set_dash", ([3.0, 2.5], 0)), empty)
        self.assertNotIn("set_dash", [c[0] for c in full if c[1] and c[1][0]])
        self.assertLess(len(empty), len(full))
        # Active spool gets the extra green bay halo.
        self.assertGreater(len(active), len(_draw(64, False, False, 0.3)))
        # Small (colour picker) swatches drop feed tubes and winding lines.
        self.assertLess(len(small), len(full))

    def test_config_csv_brands_and_materials(self) -> None:
        from ks_includes.afc_lite.config_csv import (
            brands_csv_path,
            colors_csv_path,
            load_brands_csv,
            load_colors_csv,
            load_materials_csv,
            materials_csv_path,
        )

        b_path = brands_csv_path()
        m_path = materials_csv_path()
        c_path = colors_csv_path()
        self.assertTrue(os.path.isfile(b_path))
        self.assertTrue(os.path.isfile(m_path))
        self.assertTrue(os.path.isfile(c_path))
        self.assertIn("Bambu", load_brands_csv())
        mats, temps = load_materials_csv()
        self.assertIn("PLA", mats)
        self.assertEqual(temps["PLA"], (210, 60))
        self.assertIn(("White", "#FFFFFF"), load_colors_csv())

        # + Add Brand appends to brands.csv
        self.panel._on_open_new_spool_from_picker(self.panel._spool_new_btn)
        self.panel._on_open_add_brand(self.panel._brands_page)
        self.panel._brand_entry.set_text("MyCustomBrand")
        self.panel._on_save_custom_brand()
        self.assertIn("MyCustomBrand", load_brands_csv())

        # User edits brands.csv, materials.csv, and colors.csv (e.g., via Mainsail/Fluidd)
        with open(b_path, "w", encoding="utf-8") as handle:
            handle.write("brand\nCustomA\nCustomB\n")
        with open(m_path, "w", encoding="utf-8") as handle:
            handle.write("material,extruder_temp,bed_temp\nMY-CF,295,105\nPLA,205,55\n")
        with open(c_path, "w", encoding="utf-8") as handle:
            handle.write("name,hex\nMatte Charcoal,#2E2E2E\nSignal Red,D32F2F\n")

        self.panel.activate()
        self.assertEqual(
            ordered_brands(self.panel._settings.recent_brands, self.panel._settings.custom_brands, csv_brands=self.panel._csv_brands),
            ("CustomA", "CustomB"),
        )
        self.assertEqual(
            ordered_materials(self.panel._settings.recent_materials, csv_materials=self.panel._csv_materials),
            ("MY-CF", "PLA"),
        )
        self.assertEqual(default_temps_for_material("MY-CF", csv_temps=self.panel._csv_temps), (295, 105))
        self.assertEqual(default_temps_for_material("PLA", csv_temps=self.panel._csv_temps), (205, 55))
        self.assertEqual(
            self.panel._active_colors(),
            (("Matte Charcoal", "#2E2E2E"), ("Signal Red", "#D32F2F")),
        )

        # Detail view displays extruder / bed temps
        self.panel._on_lane_selected("lane1")
        self.assertIn("205/55°", self.panel._detail_subtitle.get_text())

    def test_live_size_allocate_adapts_layout(self) -> None:
        # Initial screen stub is 480x272 (ultra_compact) -> 2 stub lanes get 2 vertical columns, no tool badge
        self.assertEqual(self.panel._layout.tier, "ultra_compact")
        self.assertTrue(self.panel._layout.vertical_cards)
        self.assertEqual((self.panel._layout.columns, self.panel._layout.rows), (2, 1))
        self.assertFalse(self.panel._cards["lane1"].tool_badge._visible)

        # Resize/rotate to 480x800 portrait via GTK size-allocate
        self.panel._on_root_size_allocate(self.panel._root, types.SimpleNamespace(width=480, height=800))
        self.assertEqual(self.panel._layout.tier, "portrait")
        self.assertIn("afc-tier-portrait", self.panel._root.get_style_context().classes)

        # Resize to 1280x800 xlarge display
        self.panel._on_root_size_allocate(self.panel._root, types.SimpleNamespace(width=1280, height=800))
        self.assertEqual(self.panel._layout.tier, "xlarge")
        self.assertIn("afc-tier-xl", self.panel._root.get_style_context().classes)

    def test_settings_cfg_roundtrip_and_reload(self) -> None:
        from ks_includes.afc_lite.settings import default_settings_path, ensure_settings_file

        prev = os.environ.pop("AFC_LITE_SETTINGS", None)
        try:
            cfg_path = default_settings_path()
            self.assertTrue(cfg_path.endswith("settings.cfg"))
            ensure_settings_file()
            self.assertTrue(os.path.isfile(cfg_path))

            custom = UiSettings(
                font_size=18,
                high_contrast=True,
                animations="on",
                layout_mode="grid",
                auto_prompt_insert=False,
                last_page=2,
                spool_filter="ASA",
                recent_spools=(9, 4),
                recent_brands=("Polymaker", "Bambu"),
                custom_brands=("VoxelPLA",),
                recent_materials=("ASA-CF", "PLA"),
            )
            self.assertTrue(save_settings(custom))
            self.assertEqual(load_settings(), custom)

            # Corrupt cfg falls back cleanly to defaults
            with open(cfg_path, "w", encoding="utf-8") as handle:
                handle.write("not a valid ini section")
            self.assertEqual(load_settings(), UiSettings())

            # Legacy text_scale in settings.cfg migrates to nearest pt size
            with open(cfg_path, "w", encoding="utf-8") as handle:
                handle.write("[afc_touch]\ntext_scale = 125\n")
            self.assertEqual(load_settings().font_size, 14)

            # Panel activate() reloads manual edits from settings.cfg
            self.assertTrue(save_settings(custom))
            self.panel.activate()
            self.assertEqual(self.panel._settings.font_size, 18)
            self.assertTrue(self.panel._settings.high_contrast)
            self.assertEqual(self.panel._stack._transition_duration, 160)
        finally:
            if prev is not None:
                os.environ["AFC_LITE_SETTINGS"] = prev

    def test_settings_layout_mode_switch_updates_layout_and_persists(self) -> None:
        # Use 4 lanes on 800x480 so Lanes (4x1) vs Grid (2x2) visibly changes grid signature.
        self.panel._screen.width = 800
        self.panel._screen.height = 480
        self.panel._printer.data["AFC"]["lanes"] = ["lane1", "lane2", "lane3", "lane4"]
        for name in ("lane3", "lane4"):
            self.panel._printer.data[f"AFC_stepper {name}"] = {
                "prep": True, "color": "43A047", "material": "PLA", "status": "Ready",
            }
        self.panel._sync_from_printer()

        # Open Settings -> switch to Grid -> Back must rebuild overview grid immediately.
        self.panel._on_open_settings(self.panel._settings_btn)
        self.assertEqual(self.panel._stack.get_visible_child_name(), "settings")
        self.panel._on_set_layout_mode("grid")
        self.assertEqual(load_settings().layout_mode, "grid")
        self.panel._on_settings_back(self.panel._settings_btn)
        self.assertEqual(self.panel._stack.get_visible_child_name(), "overview")
        self.assertEqual((self.panel._layout.columns, self.panel._layout.rows), (2, 2))
        self.assertEqual(self.panel._grid_signature[1:3], (2, 2))

        # Open Settings -> switch to Lanes -> Back must rebuild overview grid to 4x1 immediately.
        self.panel._on_open_settings(self.panel._settings_btn)
        self.panel._on_set_layout_mode("vertical")
        self.assertEqual(load_settings().layout_mode, "vertical")
        self.panel._on_settings_back(self.panel._settings_btn)
        self.assertEqual((self.panel._layout.columns, self.panel._layout.rows), (4, 1))
        self.assertEqual(self.panel._grid_signature[1:3], (4, 1))

        self.panel._on_root_size_allocate(self.panel._root, types.SimpleNamespace(width=480, height=800))
        self.assertEqual(self.panel._layout.layout_mode, "vertical")
        self.panel._on_set_layout_mode("auto")
        self.assertEqual(load_settings().layout_mode, "auto")

    def test_settings_icon_style_switch_persists_and_updates_swatch(self) -> None:
        from panels.afc_lite import _SpoolSwatch
        self.assertEqual(load_settings().icon_style, "spool")
        self.panel._on_open_settings(self.panel._settings_btn)
        self.panel._on_set_icon_style("toolhead")
        self.assertEqual(load_settings().icon_style, "toolhead")
        self.assertEqual(_SpoolSwatch.icon_style, "toolhead")
        # Invalid style is ignored safely.
        self.panel._on_set_icon_style("invalid")
        self.assertEqual(load_settings().icon_style, "toolhead")
        self.panel._on_set_icon_style("spool")
        self.assertEqual(load_settings().icon_style, "spool")
        self.assertEqual(_SpoolSwatch.icon_style, "spool")

    def test_refresh_button_resyncs_spools_and_moonraker_ws(self) -> None:
        ws_calls = []
        connect_calls = []

        def _fake_send(method, params, cb=None):
            ws_calls.append((method, params))
            if method == "server.spoolman.proxy":
                cb({"result": {"response": [], "error": None}})
            if method == "printer.objects.list" and cb is not None:
                cb({"result": {"objects": ["AFC", "AFC_stepper lane1", "AFC_stepper lane2"]}})
            elif method == "printer.objects.query" and cb is not None:
                cb({"result": {"status": self.panel._printer.data}})
            return True

        ws = types.SimpleNamespace(
            connected=False,
            closing=False,
            connect=lambda: (connect_calls.append("connect"), setattr(ws, "connected", True)),
            send_method=_fake_send,
        )
        self.panel._screen._ws = ws
        # Simulate boot-503 lane state (lane1 ready with missing metadata; lane2 truly empty)
        self.panel._printer.data["AFC"] = {"current_load": None, "lanes": ["lane1", "lane2"]}
        self.panel._printer.data["AFC_stepper lane1"] = {
            "prep": True, "spool_id": 1, "material": "", "map": "T0", "status": "Ready"
        }
        self.panel._printer.data["AFC_stepper lane2"] = {
            "prep": False, "load": False, "spool_id": 2, "material": "", "map": "T1", "status": "None"
        }
        self.panel._sync_from_printer()
        self.sent_gcodes.clear()

        self.panel._refresh_btn.click()

        self.assertEqual(connect_calls, ["connect"])
        methods = [m for m, _p in ws_calls]
        self.assertIn("printer.objects.list", methods)
        self.assertIn("printer.objects.query", methods)
        # Only non-empty lane1 gets SET_SPOOL_ID resync
        self.assertIn("SET_SPOOL_ID LANE=lane1 SPOOL_ID=1", self.sent_gcodes)
        self.assertNotIn("SET_SPOOL_ID LANE=lane2 SPOOL_ID=2", self.sent_gcodes)
        self.assertIn("Refreshing 1 loaded spool", self.panel._header_label.get_text())

        #notify_spoolman_status_changed auto-heals incomplete spool lanes
        self.sent_gcodes.clear()
        self.panel.process_update("notify_spoolman_status_changed", {"spoolman_connected": True})
        self.assertIn("SET_SPOOL_ID LANE=lane1 SPOOL_ID=1", self.sent_gcodes)

    def test_spoolman_proxy_retries_transient_503(self) -> None:
        attempts = []

        def _flaky_send(method, params, cb=None):
            attempts.append(method)
            if cb is not None:
                if len(attempts) == 1:
                    cb({"result": {"error": "HTTP Error 503: Spoolman server not available", "response": None}})
                else:
                    cb({"result": {"error": None, "response": []}})
            return True

        self.panel._screen._ws = types.SimpleNamespace(connected=True, closing=False, send_method=_flaky_send)
        res = self.panel._spoolman_proxy_call("GET", "/v1/spool", query="allow_archived=false")
        self.assertEqual(len(attempts), 2)
        self.assertEqual(res, [])

    def test_inactive_panel_and_non_threshold_extruder_updates_skip_rerender(self) -> None:
        sync_calls = []
        orig_sync = self.panel._sync_from_printer
        self.panel._sync_from_printer = lambda: (sync_calls.append(1), orig_sync())

        # Active panel ignores minor extruder ticks that don't cross 170C
        self.panel._printer.data["extruder"] = {"temperature": 210.0, "target": 210.0}
        self.panel.process_update("notify_status_update", {"extruder": {"temperature": 210.0, "target": 210.0}})
        self.assertEqual(len(sync_calls), 1)
        self.panel.process_update("notify_status_update", {"extruder": {"temperature": 211.5, "target": 210.0}})
        self.assertEqual(len(sync_calls), 1)

        # Inactive panel ignores background print/extruder updates cleanly
        self.panel.deactivate()
        self.panel.process_update("notify_status_update", {"AFC": {"current_load": "lane1"}})
        self.panel.process_update("notify_status_update", {"extruder": {"temperature": 35.0, "target": 0.0}})
        self.assertEqual(len(sync_calls), 1)

        # Reactivating syncs latest state cleanly
        self.panel.activate()
        self.assertEqual(len(sync_calls), 2)

        # Same-state _on_afc_query_response with sub-threshold extruder tick skips sync
        self.panel._on_afc_query_response({"result": {"status": {"extruder": {"temperature": 212.0, "target": 210.0}}}})
        self.assertEqual(len(sync_calls), 2)

    def test_safety_checks_cooldown_busy_bom_back_and_high_temp(self) -> None:
        from ks_includes.afc_lite.config_csv import brands_csv_path, load_brands_csv

        # 1. UTF-8 BOM in brands.csv still strips the 'brand' header row cleanly.
        b_path = brands_csv_path()
        with open(b_path, "w", encoding="utf-8-sig") as fh:
            fh.write("brand\nAcme\n")
        self.assertEqual(load_brands_csv(), ("Acme",))

        # 2. High-temp steppers allow up to 450C extruder / 160C bed (PEEK 380C stays intact).
        self.panel._edit_extruder_temp = 380
        self.panel._step_edit_temp("extruder", 5)
        self.assertEqual(self.panel._edit_extruder_temp, 385)
        self.panel._edit_extruder_temp = 448
        self.panel._step_edit_temp("extruder", 5)
        self.assertEqual(self.panel._edit_extruder_temp, 450)
        self.panel._edit_bed_temp = 158
        self.panel._step_edit_temp("bed", 5)
        self.assertEqual(self.panel._edit_bed_temp, 160)

        # 3. Motion cooldown blocks rapid double-tap CHANGE_TOOL; busy_stage blocks too.
        self.sent_gcodes.clear()
        self.panel._on_lane_selected("lane1")
        self.panel._on_primary_lane_action(self.panel._primary_action_btn)
        self.panel._on_primary_lane_action(self.panel._primary_action_btn)
        self.assertEqual(self.sent_gcodes, ["CHANGE_TOOL LANE=lane1"])
        self.panel._last_motion_gcode_ts = 0.0
        self.panel._printer.data["AFC"]["current_state"] = "Loading Lane 1"
        self.panel._sync_from_printer()
        self.panel._on_primary_lane_action(self.panel._primary_action_btn)
        self.assertEqual(self.sent_gcodes, ["CHANGE_TOOL LANE=lane1"])

        # Clear busy state and test back() stepping through sub-pages cleanly.
        self.panel._printer.data["AFC"]["current_state"] = "Idle"
        self.panel._sync_from_printer()
        self.panel._on_open_edit(self.panel._edit_trigger_btn)
        self.panel._on_open_more_brands(self.panel._edit_trigger_btn, return_page="edit")
        self.panel._on_open_add_brand(self.panel._edit_trigger_btn)
        self.assertTrue(self.panel.back())
        self.assertEqual(self.panel._stack.get_visible_child_name(), "brands")
        self.assertTrue(self.panel.back())
        self.assertEqual(self.panel._stack.get_visible_child_name(), "edit")
        self.assertTrue(self.panel.back())
        self.assertEqual(self.panel._stack.get_visible_child_name(), "detail")
        self.assertTrue(self.panel.back())
        self.assertEqual(self.panel._stack.get_visible_child_name(), "overview")
        self.assertFalse(self.panel.back())

        # 4. Automatic _resync_incomplete_spool_lanes throttles repeated SET_SPOOL_ID.
        self.sent_gcodes.clear()
        self.panel._printer.data["AFC_stepper lane1"] = {
            "prep": True, "spool_id": 7, "material": "", "map": "T0", "status": "Ready",
        }
        self.panel._sync_from_printer()
        self.panel._resync_incomplete_spool_lanes()
        self.assertEqual(self.sent_gcodes, ["SET_SPOOL_ID LANE=lane1 SPOOL_ID=7"])
        self.panel._resync_incomplete_spool_lanes()
        self.assertEqual(self.sent_gcodes, ["SET_SPOOL_ID LANE=lane1 SPOOL_ID=7"])
        self.panel._resync_incomplete_spool_lanes(force=True)
        self.assertEqual(len(self.sent_gcodes), 2)

        # Inactive/printing completion is covered with a real submission in
        # TestSpoolTransactions.test_create_during_print_or_after_deactivation_never_assigns.


if __name__ == "__main__":
    unittest.main()
