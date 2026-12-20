"""Unit tests for AFC Lite data normalization, G-code builders, and layout math."""

from __future__ import annotations

import unittest

from ks_includes.afc_lite.afc_data import (
    DEFAULT_SPOOL_COLOR,
    STATUS_BUSY,
    STATUS_EMPTY,
    STATUS_ERROR,
    STATUS_LOADED,
    STATUS_READY,
    format_lane_display_name,
    gcode_eject_lane,
    gcode_load_lane,
    gcode_prep,
    gcode_reset,
    gcode_unload_tool,
    is_dark_color,
    is_very_light_color,
    normalize_hex_color,
    parse_afc_state,
)
from ks_includes.afc_lite.layout_math import compute_layout
from ks_includes.afc_lite.spoolman_data import (
    extract_materials,
    filter_spools,
    gcode_clear_spool_id,
    gcode_set_spool_id,
    map_spools_to_lanes,
    parse_spoolman_spools,
)


class TestAfcData(unittest.TestCase):
    def test_virtual_bypass_needs_matching_switch_and_afc_status(self):
        sensor = "filament_switch_sensor virtual_bypass"
        data = {"AFC": {"bypass_state": False}}
        self.assertIsNone(parse_afc_state(data).virtual_bypass)
        for value in ({}, {"filament_detected": True}, {"enabled": None}, {"enabled": "false"}):
            data[sensor] = value
            self.assertIsNone(parse_afc_state(data).virtual_bypass)
        data[sensor] = {"enabled": False, "filament_detected": True}
        self.assertIs(parse_afc_state(data).virtual_bypass, False)
        data[sensor] = {"enabled": True, "filament_detected": False}
        self.assertIsNone(parse_afc_state(data).virtual_bypass)
        data["AFC"]["bypass_state"] = True
        self.assertIs(parse_afc_state(data).virtual_bypass, True)
        data["filament_switch_sensor bypass"] = {"enabled": True, "filament_detected": True}
        self.assertIsNone(parse_afc_state(data).virtual_bypass)
        self.assertTrue(parse_afc_state(data).bypass_active)
        del data[sensor]
        data["AFC"]["bypass_state"] = False
        data["filament_switch_sensor bypass"]["filament_detected"] = False
        self.assertFalse(parse_afc_state(data).bypass_active)

    def test_hex_color_normalization(self) -> None:
        self.assertEqual(normalize_hex_color("ff5500"), ("#FF5500", True))
        self.assertEqual(normalize_hex_color("#00aaff"), ("#00AAFF", True))
        self.assertEqual(normalize_hex_color("#00aaffcc"), ("#00AAFF", True))
        self.assertEqual(normalize_hex_color(None), (DEFAULT_SPOOL_COLOR, False))
        self.assertEqual(normalize_hex_color("None"), (DEFAULT_SPOOL_COLOR, False))
        self.assertEqual(normalize_hex_color("invalid"), (DEFAULT_SPOOL_COLOR, False))

    def test_color_luminance_helpers(self) -> None:
        self.assertTrue(is_dark_color("#000000"))
        self.assertTrue(is_dark_color("#111827"))
        self.assertFalse(is_dark_color("#FFFFFF"))
        self.assertTrue(is_very_light_color("#FFFFFF"))
        self.assertTrue(is_very_light_color("#F8FAFC"))
        self.assertFalse(is_very_light_color("#111827"))

    def test_display_name_formatting(self) -> None:
        self.assertEqual(format_lane_display_name("lane1"), "Lane 1")
        self.assertEqual(format_lane_display_name("lane10"), "Lane 10")
        self.assertEqual(format_lane_display_name("leg_2"), "Leg 2")

    def test_parse_afc_stepper_objects_and_natural_order(self) -> None:
        printer_data = {
            "AFC": {
                "current_load": "lane2",
                "error_state": False,
                "bypass_state": False,
                "lanes": ["lane10", "lane1", "lane2"],
            },
            "AFC_stepper lane1": {
                "prep": True,
                "load": True,
                "color": "111827",
                "material": "pla",
                "weight": 820.4,
                "map": "T0",
                "unit": "Turtle_1",
                "status": "Loaded",
            },
            "AFC_stepper lane2": {
                "prep": True,
                "load": True,
                "tool_loaded": True,
                "color": "#F97316",
                "material": "PETG",
                "weight": 610,
                "map": "T1",
                "unit": "Turtle_1",
                "status": "Tooled",
            },
            "AFC_stepper lane10": {
                "prep": False,
                "load": False,
                "color": None,
                "material": "",
                "weight": 0,
                "map": "T9",
                "unit": "Turtle_2",
                "status": "None",
            },
            "print_stats": {"state": "printing"},
        }

        state = parse_afc_state(printer_data)
        self.assertTrue(state.available)
        self.assertTrue(state.is_printing)
        self.assertEqual(state.current_load, "lane2")
        self.assertEqual([l.name for l in state.lanes], ["lane1", "lane2", "lane10"])
        self.assertEqual(state.units, ("Turtle_1", "Turtle_2"))

        l1, l2, l10 = state.lanes
        self.assertEqual(l1.status, STATUS_READY)
        self.assertFalse(l1.is_active)
        self.assertEqual(l1.material, "PLA")
        self.assertEqual(l1.weight_g, 820)

        self.assertEqual(l2.status, STATUS_LOADED)
        self.assertTrue(l2.is_active)
        self.assertEqual(l2.color_hex, "#F97316")

        self.assertEqual(l10.status, STATUS_EMPTY)
        self.assertEqual(l10.weight_g, 0)
        self.assertEqual(l10.material_display, "No Filament")

    def test_parse_nested_unit_schema_and_error_state(self) -> None:
        printer_data = {
            "AFC": {
                "current_load": "lane1",
                "error_state": True,
                "message": {"type": "error", "message": "Hub jam on lane1"},
                "Turtle_1": {
                    "lane1": {
                        "prep": True,
                        "load": True,
                        "color": "#22C55E",
                        "material": "ABS",
                        "status": "Error",
                    },
                    "lane2": {
                        "prep": True,
                        "load": False,
                        "status": "Loading",
                    },
                },
            }
        }
        state = parse_afc_state(printer_data)
        self.assertTrue(state.available)
        self.assertTrue(state.error_state)
        self.assertEqual(state.message, "Hub jam on lane1")
        self.assertEqual(state.lanes[0].status, STATUS_ERROR)
        self.assertEqual(state.lanes[1].status, STATUS_BUSY)

        # Explicit error_state=False with a stale warning message (e.g. Moonraker boot fetch)
        # must not lock AFC into error_state while idle.
        stale = parse_afc_state(
            {
                "AFC": {
                    "current_load": None,
                    "current_state": "Idle",
                    "error_state": False,
                    "bypass_state": False,
                    "message": {
                        "type": "error",
                        "message": "Error getting data from moonraker, check AFC.log for more information",
                    },
                    "lanes": ["lane1"],
                },
                "AFC_lane lane1": {"prep": True, "load": True, "status": "Ready"},
            }
        )
        self.assertFalse(stale.error_state)
        self.assertIn("moonraker", stale.message.lower())
        self.assertEqual(stale.lanes[0].status, STATUS_READY)

        # Legacy payload omitting error_state (or empty string) still infers error_state from message.type == 'error'.
        for missing_val in (None, ""):
            payload_afc = {
                "current_state": "Idle",
                "message": {"type": "error", "message": "Fault without explicit flag"},
                "lanes": ["lane1"],
            }
            if missing_val == "":
                payload_afc["error_state"] = ""
            inferred = parse_afc_state({"AFC": payload_afc, "AFC_lane lane1": {"prep": True}})
            self.assertTrue(inferred.error_state)

    def test_parse_unavailable(self) -> None:
        state = parse_afc_state({"toolhead": {"homed_axes": "xyz"}})
        self.assertFalse(state.available)
        self.assertEqual(state.lanes, ())

    def test_gcode_builders_and_validation(self) -> None:
        self.assertEqual(gcode_load_lane("lane1"), "CHANGE_TOOL LANE=lane1")
        self.assertEqual(gcode_unload_tool(), "TOOL_UNLOAD")
        self.assertEqual(gcode_eject_lane("lane3"), "LANE_UNLOAD LANE=lane3")
        self.assertEqual(gcode_prep(), "PREP")
        self.assertEqual(gcode_reset(), "RESET_FAILURE")

        with self.assertRaises(ValueError):
            gcode_load_lane("lane1\nM112")


class TestLayoutMath(unittest.TestCase):
    def test_four_narrow_lanes_fit_the_widest_status_in_high_contrast(self):
        for width, height in ((420, 364), (428, 368), (420, 224), (430, 224)):
            for mode in ("auto", "vertical"):
                for pt in (12, 14, 16, 18):
                    spec = compute_layout(width, height, 8, pt, mode, is_allocated=True)
                    if mode == "vertical":
                        self.assertEqual(spec.columns, 4)
                    if spec.columns == 4:
                        self.assertTrue(spec.tight_card)
                        usable = width - 2 * spec.outer_margin - 3 * spec.card_spacing
                        # High-contrast borders, side padding, accent and gap.
                        body = usable // 4 - (4 + 2 + 3 + 3)
                        self.assertGreaterEqual(body, 88)  # Pango width of → UP NEXT including padding

    def test_small_allocations_keep_lane_rows_on_screen(self):
        for mode in ("auto", "grid", "vertical"):
            for count in (4, 8):
                for pt in (12, 14, 16, 18):
                    portrait = compute_layout(312, 412, count, pt, mode, is_allocated=True)
                    self.assertEqual((portrait.columns, portrait.rows), (2, 2))
                    short = compute_layout(288, 195, count, pt, mode, is_allocated=True)
                    self.assertEqual((short.columns, short.rows), (2, 1))
                    self.assertEqual(short.total_pages, count // 2)

    def test_unit_and_badge_space_tracks_card_width(self):
        for pt in (12, 14, 16, 18):
            narrow = compute_layout(480, 800, 8, pt, "vertical")
            self.assertTrue(narrow.tight_card)
            self.assertEqual(narrow.unit_position, "stacked")
            portrait = compute_layout(320, 480, 8, pt)
            self.assertEqual(portrait.unit_position, "title")
            self.assertEqual(portrait.font_size, compute_layout(320, 480, 4, pt).font_size)
            self.assertEqual(compute_layout(800, 480, 8, pt).unit_position, "stacked")
            self.assertEqual(compute_layout(480, 800, 8, pt, "grid").unit_position, "badge")
            self.assertEqual(compute_layout(1280, 800, 8, pt).unit_position, "badge")
            self.assertTrue(compute_layout(428, 368, 8, pt, "vertical", is_allocated=True).tight_card)

    def test_ultra_compact_480x272(self) -> None:
        spec4 = compute_layout(480, 272, 4)
        self.assertEqual(spec4.tier, "ultra_compact")
        self.assertEqual((spec4.columns, spec4.rows), (4, 1))
        self.assertTrue(spec4.vertical_cards)
        self.assertEqual(spec4.total_pages, 1)
        self.assertFalse(spec4.show_weight)

        spec8 = compute_layout(480, 272, 8)
        self.assertEqual(spec8.total_pages, 2)
        self.assertEqual(spec8.lanes_per_page, 4)

    def test_compact_480x400(self) -> None:
        spec = compute_layout(480, 400, 4)
        self.assertEqual(spec.tier, "compact")
        self.assertEqual((spec.columns, spec.rows), (4, 1))
        self.assertTrue(spec.vertical_cards)
        self.assertFalse(spec.show_weight)

    def test_diy_printer_display_matrix(self) -> None:
        # Raw full-screen dimensions and matching post-KlipperScreen-chrome allocations
        # should stay in the same tier and avoid jarring font jumps on first draw.
        paired = (
            ("k1_480x272", (480, 272), (432, 236), "ultra_compact"),
            ("tft35_480x320", (480, 320), (432, 284), "ultra_compact"),
            ("square_480x480", (480, 480), (432, 444), "compact"),
            ("hdmi5_800x480", (800, 480), (716, 444), "standard"),
            ("hdmi7_1024x600", (1024, 600), (922, 564), "large"),
        )
        for name, (rw, rh), (aw, ah), expected_tier in paired:
            for mode in ("auto", "vertical", "grid"):
                for pt in (12, 14, 16, 18):
                    raw = compute_layout(rw, rh, 4, pt, mode, is_allocated=False)
                    alloc = compute_layout(aw, ah, 4, pt, mode, is_allocated=True)
                    self.assertEqual(raw.tier, expected_tier, f"{name} raw {mode} {pt}")
                    self.assertEqual(alloc.tier, expected_tier, f"{name} alloc {mode} {pt}")
                    self.assertEqual(raw.font_size, alloc.font_size, f"{name} font jump {mode} {pt}")
                    self.assertEqual((raw.columns, raw.rows), (alloc.columns, alloc.rows), f"{name} grid {mode} {pt}")
                    self.assertEqual(raw.material_columns, alloc.material_columns, f"{name} mat cols {mode} {pt}")

        # Square 480x480 defaults to 2x2 in auto mode (keeping explicit Lanes/Grid intact).
        sq_auto = compute_layout(480, 480, 4, 12, "auto")
        self.assertEqual((sq_auto.columns, sq_auto.rows), (2, 2))
        self.assertTrue(sq_auto.show_weight)
        sq_lanes = compute_layout(480, 480, 4, 12, "vertical")
        self.assertEqual((sq_lanes.columns, sq_lanes.rows), (4, 1))

        # Wide bar 1280x400 stays in compact 1-row bar layout with full 18pt support (not xlarge).
        bar = compute_layout(1280, 400, 4, 18, "auto")
        self.assertEqual(bar.tier, "compact")
        self.assertEqual((bar.columns, bar.rows), (4, 1))
        self.assertEqual(bar.font_size, 18)
        self.assertTrue(bar.show_weight)
        self.assertGreaterEqual(bar.swatch_size, 60)

        # 480x272 and 480x320 show weight when auto falls back to wide 2x1 cards at 16-18pt.
        for w, h in ((480, 272), (480, 320)):
            auto_18 = compute_layout(w, h, 4, 18, "auto")
            self.assertEqual((auto_18.columns, auto_18.rows), (2, 1))
            self.assertTrue(auto_18.show_weight)
            self.assertGreaterEqual(auto_18.swatch_size, 30)

        # 1024x600 Grid uses larger swatches than 800x480 even when allocated.
        g_800 = compute_layout(716, 444, 4, 18, "grid", is_allocated=True)
        g_1024 = compute_layout(922, 564, 4, 18, "grid", is_allocated=True)
        self.assertGreater(g_1024.swatch_size, g_800.swatch_size + 20)

    def test_smart_odd_lane_packing(self) -> None:
        # Wide displays (e.g. 800x480 / 1024x600) pack 5, 6, and 7 lanes cleanly onto 1 page.
        for w, h, alloc in ((800, 480, False), (716, 444, True), (1024, 600, False), (922, 564, True)):
            l5 = compute_layout(w, h, 5, 12, "auto", is_allocated=alloc)
            self.assertEqual((l5.columns, l5.rows, l5.total_pages), (5, 1, 1))
            l5g = compute_layout(w, h, 5, 12, "grid", is_allocated=alloc)
            self.assertEqual((l5g.columns, l5g.rows, l5g.total_pages), (3, 2, 1))
            for mode in ("auto", "vertical", "grid"):
                l6 = compute_layout(w, h, 6, 12, mode, is_allocated=alloc)
                self.assertEqual((l6.columns, l6.rows, l6.total_pages), (3, 2, 1))
                l7 = compute_layout(w, h, 7, 12, mode, is_allocated=alloc)
                self.assertEqual((l7.columns, l7.rows, l7.total_pages), (4, 2, 1))
            # 4 and 8 keep their classic 4x1 / 2x2 paging.
            self.assertEqual(compute_layout(w, h, 4, 12, "auto", is_allocated=alloc).columns, 4)
            l8 = compute_layout(w, h, 8, 12, "auto", is_allocated=alloc)
            self.assertEqual((l8.columns, l8.rows, l8.total_pages), (4, 1, 2))
        # Compact 480x272 keeps paging so touch targets stay large.
        small5 = compute_layout(480, 272, 5, 12, "auto")
        self.assertEqual((small5.columns, small5.rows, small5.total_pages), (4, 1, 2))

    def test_standard_800x480(self) -> None:
        spec4 = compute_layout(800, 480, 4)
        self.assertEqual(spec4.tier, "standard")
        self.assertEqual((spec4.columns, spec4.rows), (4, 1))
        self.assertTrue(spec4.vertical_cards)
        self.assertTrue(spec4.show_weight)

        # Font size should not overwrite explicit or landscape 4-lane layout.
        for pt in (12, 14, 16, 18):
            spec4_scaled = compute_layout(800, 480, 4, font_size=pt)
            self.assertEqual((spec4_scaled.columns, spec4_scaled.rows), (4, 1))
            self.assertTrue(spec4_scaled.vertical_cards)

            spec_lanes = compute_layout(800, 480, 4, font_size=pt, layout_mode="vertical")
            self.assertEqual((spec_lanes.columns, spec_lanes.rows), (4, 1))

            spec_grid = compute_layout(800, 480, 4, font_size=pt, layout_mode="grid")
            self.assertEqual((spec_grid.columns, spec_grid.rows), (2, 2))

        spec8 = compute_layout(800, 480, 8)
        self.assertEqual((spec8.columns, spec8.rows), (4, 1))
        self.assertTrue(spec8.vertical_cards)
        self.assertEqual(spec8.total_pages, 2)

    def test_portrait_480x800(self) -> None:
        # Auto mode uses 2x2 grid on portrait screens
        spec = compute_layout(480, 800, 4)
        self.assertEqual(spec.tier, "portrait")
        self.assertTrue(spec.stack_detail_actions)
        self.assertTrue(spec.vertical_cards)
        self.assertEqual((spec.columns, spec.rows), (2, 2))
        self.assertTrue(spec.show_weight)

        # Explicit layout_mode="vertical" switches portrait to 4 vertical columns
        spec_vert = compute_layout(480, 800, 4, layout_mode="vertical")
        self.assertEqual((spec_vert.columns, spec_vert.rows), (4, 1))
        self.assertFalse(spec_vert.show_weight)

        # Explicit layout_mode="grid" switches landscape 800x480 to 2x2 grid
        spec_grid = compute_layout(800, 480, 4, layout_mode="grid")
        self.assertEqual((spec_grid.columns, spec_grid.rows), (2, 2))
        self.assertTrue(spec_grid.vertical_cards)

    def test_adaptive_wide_square_small_portrait_and_xlarge(self) -> None:
        # Small 3.5" portrait uses 2-column grid cleanly
        small_p = compute_layout(320, 480, 4)
        self.assertEqual(small_p.tier, "portrait")
        self.assertEqual((small_p.columns, small_p.rows), (2, 2))
        self.assertTrue(small_p.vertical_cards)

        # Wide bar 800x320 keeps 1 row of 4 vertical cards
        bar = compute_layout(800, 320, 4)
        self.assertEqual(bar.rows, 1)
        self.assertEqual(bar.columns, 4)
        self.assertTrue(bar.compact_header)
        self.assertTrue(bar.vertical_cards)

        # Square 480x480 stays compact with 1 spool column and defaults to a roomy 2x2 grid.
        sq = compute_layout(480, 480, 4)
        self.assertEqual(sq.tier, "compact")
        self.assertEqual((sq.columns, sq.rows), (2, 2))
        self.assertTrue(sq.show_weight)
        self.assertEqual(sq.spool_columns, 1)

        # Large 1280x800 / 1920x1080 defaults to 4 vertical lanes per page
        xl = compute_layout(1280, 800, 12)
        self.assertEqual(xl.tier, "xlarge")
        self.assertEqual((xl.columns, xl.rows), (4, 1))
        self.assertEqual(xl.lanes_per_page, 4)
        self.assertEqual(xl.total_pages, 3)
        self.assertEqual(xl.spool_columns, 3)
        self.assertGreaterEqual(xl.brand_columns, 4)


class TestSpoolmanData(unittest.TestCase):
    def test_parse_spoolman_proxy_envelope_and_multi_color(self) -> None:
        payload = {
            "result": [
                {
                    "id": 12,
                    "archived": False,
                    "remaining_weight": 745.6,
                    "initial_weight": 1000,
                    "filament": {
                        "name": "Matte Charcoal",
                        "material": "pla",
                        "color_hex": "141414",
                        "vendor": {"name": "Bambu"},
                    },
                },
                {
                    "id": 5,
                    "archived": False,
                    "remaining_weight": 510,
                    "filament": {
                        "name": "Silk Dual",
                        "material": "PETG",
                        "color_hex": None,
                        "multi_color_hexes": "FF5500,00AAFF",
                        "vendor": {"name": "Polymaker"},
                    },
                },
                {
                    "id": 99,
                    "archived": True,
                    "remaining_weight": 10,
                    "filament": {"name": "Old Empty", "material": "ABS"},
                },
            ]
        }

        spools = parse_spoolman_spools(payload)
        self.assertEqual([s.spool_id for s in spools], [5, 12])
        self.assertEqual(spools[0].color_hex, "#FF5500")
        self.assertEqual(spools[0].material, "PETG")
        self.assertEqual(spools[1].display_title, "Matte Charcoal")
        self.assertEqual(spools[1].remaining_weight_g, 746)
        self.assertEqual(spools[1].subtitle, "#12 · PLA · Bambu · 746g")

        self.assertEqual(extract_materials(spools), ("PETG", "PLA"))
        self.assertEqual([s.spool_id for s in filter_spools(spools, "PLA")], [12])
        self.assertEqual([s.spool_id for s in filter_spools(spools, "ALL")], [5, 12])

    def test_map_spools_to_lanes_and_gcode(self) -> None:
        state = parse_afc_state(
            {
                "AFC": {"lanes": ["lane1", "lane2"]},
                "AFC_stepper lane1": {"prep": True, "spool_id": 12, "material": "PLA"},
                "AFC_stepper lane2": {"prep": False, "spool_id": None},
            }
        )
        mapping = map_spools_to_lanes(state.lanes)
        self.assertIn(12, mapping)
        self.assertEqual(mapping[12].name, "lane1")

        self.assertEqual(gcode_set_spool_id("lane2", 12), "SET_SPOOL_ID LANE=lane2 SPOOL_ID=12")
        self.assertEqual(gcode_clear_spool_id("lane2"), "SET_SPOOL_ID LANE=lane2")
        with self.assertRaises(ValueError):
            gcode_set_spool_id("lane2", 0)


if __name__ == "__main__":
    unittest.main()
