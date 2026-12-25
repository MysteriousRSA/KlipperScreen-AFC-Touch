"""Unit and panel integration tests for AFC toolchanger support."""

from __future__ import annotations

import os
import sys
import types
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from ks_includes.afc_lite.afc_data import (
    STATUS_LOADED,
    STATUS_READY,
    gcode_preheat,
    gcode_select_tool,
    gcode_set_toolhead_led,
    gcode_unselect_tool,
    gcode_virtual_tool_start,
    parse_afc_state,
)


def _toolchanger_payload(shuttle_name: str = "extruder1") -> dict:
    return {
        "print_stats": {"state": "standby"},
        "pause_resume": {"is_paused": False},
        "virtual_sdcard": {"is_active": False},
        "toolhead": {"extruder": shuttle_name},
        "extruder": {"temperature": 25.0, "target": 0.0},
        "extruder1": {"temperature": 210.0, "target": 210.0},
        "extruder2": {"temperature": 30.0, "target": 0.0},
        "heater_bed": {"temperature": 25.0, "target": 0.0},
        "AFC": {
            "current_load": "lane2",
            "current_state": "Idle",
            "error_state": False,
            "bypass_state": False,
            "lanes": ["lane1", "lane2", "lane3"],
            "extruders": ["e0", "e1", "e2"],
        },
        "AFC_extruder e0": {
            "extruder_name": "extruder",
            "lane_loaded": "lane1",
            "on_shuttle": shuttle_name == "extruder",
            "is_standalone": True,
            "next_pickup": False,
            "lanes": ["lane1"],
            "tool_start_status": True,
            "tool_end_status": False,
        },
        "AFC_extruder e1": {
            "extruder_name": "extruder1",
            "lane_loaded": "lane2",
            "on_shuttle": shuttle_name == "extruder1",
            "is_standalone": True,
            "next_pickup": False,
            "lanes": ["lane2"],
            "tool_start_status": True,
            "tool_end_status": True,
        },
        "AFC_extruder e2": {
            "extruder_name": "extruder2",
            "lane_loaded": "lane3",
            "on_shuttle": shuttle_name == "extruder2",
            "is_standalone": True,
            "next_pickup": True,
            "lanes": ["lane3"],
            "tool_start_status": True,
            "tool_end_status": False,
        },
        "AFC_stepper lane1": {"prep": True, "load": True, "tool_loaded": True, "material": "PLA", "color": "1A1A1A", "extruder_temp": 210},
        "AFC_stepper lane2": {"prep": True, "load": True, "tool_loaded": True, "material": "PETG", "color": "FB8C00", "extruder_temp": 245},
        "AFC_stepper lane3": {"prep": True, "load": True, "tool_loaded": True, "material": "ABS", "color": "FFFFFF", "extruder_temp": 260},
    }


class TestToolchangerData(unittest.TestCase):
    def test_single_extruder_is_not_toolchanger(self) -> None:
        state = parse_afc_state(
            {
                "AFC": {"current_load": "lane1", "current_state": "Idle", "lanes": ["lane1"]},
                "AFC_extruder extruder": {
                    "extruder_name": "extruder",
                    "lane_loaded": "lane1",
                    "tool_start_status": True,
                    "lanes": ["lane1"],
                },
                "AFC_stepper lane1": {"prep": True, "load": True, "tool_loaded": True, "material": "PLA"},
            }
        )
        self.assertFalse(state.is_toolchanger)
        self.assertEqual(state.lanes[0].status, STATUS_LOADED)
        self.assertEqual(state.lanes[0].badge_text, "✓ LOADED")
        self.assertFalse(state.lanes[0].on_shuttle)
        self.assertFalse(state.lanes[0].is_docked_loaded)

    def test_multi_extruder_toolchanger_status_and_temps(self) -> None:
        state = parse_afc_state(_toolchanger_payload("extruder1"))
        self.assertTrue(state.is_toolchanger)
        self.assertEqual(state.shuttle_extruder, "extruder1")
        self.assertEqual(len(state.extruders), 3)

        l1, l2, l3 = state.lanes
        # Active lane must be the tool on shuttle (lane2), not the first loaded lane (lane1).
        self.assertEqual(state.active_lane.name, "lane2")
        self.assertTrue(l2.on_shuttle)
        self.assertFalse(l2.is_docked_loaded)
        self.assertEqual(l2.badge_text, "✓ ACTIVE")
        self.assertEqual(l2.visual_state, "loaded")
        self.assertFalse(state.is_lane_nozzle_cold(l2))  # extruder1 is at 210C

        # lane1 is loaded on a docked head.
        self.assertTrue(l1.is_docked_loaded)
        self.assertFalse(l1.on_shuttle)
        self.assertEqual(l1.badge_text, "● DOCKED")
        self.assertEqual(l1.visual_state, STATUS_READY)
        self.assertTrue(state.is_lane_nozzle_cold(l1))  # extruder is at 25C

        # lane3 is docked and marked next_pickup.
        self.assertTrue(l3.is_docked_loaded)
        self.assertTrue(l3.is_next)
        self.assertEqual(l3.badge_text, "→ UP NEXT")
        self.assertTrue(state.is_lane_nozzle_cold(l3))  # extruder2 is at 30C

    def test_gcode_helpers_for_toolchanger(self) -> None:
        self.assertEqual(gcode_preheat(215), "M104 S215")
        self.assertEqual(gcode_preheat(215, heater="extruder"), "M104 S215")
        self.assertEqual(gcode_preheat(245, heater="extruder1"), "SET_HEATER_TEMPERATURE HEATER=extruder1 TARGET=245")
        self.assertEqual(gcode_select_tool("extruder2"), "AFC_SELECT_TOOL TOOL=extruder2")
        self.assertEqual(gcode_unselect_tool(), "AFC_UNSELECT_TOOL")
        with self.assertRaises(ValueError):
            gcode_preheat(200, heater="extruder1; M112")
        with self.assertRaises(ValueError):
            gcode_select_tool("bad tool!")
        self.assertEqual(gcode_set_toolhead_led("t1", True), "AFC_SET_TOOLHEAD_LED MAP=T1 TURN_ON=1")
        self.assertEqual(gcode_set_toolhead_led("T2", False), "AFC_SET_TOOLHEAD_LED MAP=T2 TURN_ON=0")
        with self.assertRaises(ValueError):
            gcode_set_toolhead_led("bad", True)

    def test_per_lane_toolhead_sensor_and_multiple_tool_mapping(self) -> None:
        payload = _toolchanger_payload("extruder1")
        payload["AFC"]["multiple_tool_mapping"] = True
        payload["AFC_extruder e0"]["tool_start_status"] = False
        payload["AFC_extruder e1"]["tool_start_status"] = True
        state = parse_afc_state(payload)
        self.assertTrue(state.multiple_tool_mapping)
        self.assertIs(state.toolhead_sensor_for_lane(state.get_lane("lane1")), False)
        self.assertIs(state.toolhead_sensor_for_lane(state.get_lane("lane2")), True)


from tests.test_accessibility_and_panel import PanelFixture


class TestToolchangerPanel(PanelFixture):
    def setUp(self) -> None:
        super().setUp()
        self.sent = self.sent_gcodes
        self.queries = []
        p = self.panel

        def fake_send(method, params, cb=None):
            if method == "printer.gcode.script":
                self.sent.append(params["script"])
                if cb:
                    cb({"result": "ok"})
                return True
            if method == "printer.objects.query":
                self.queries.append((params["objects"], cb))
                return True
            return True

        p._screen._ws = types.SimpleNamespace(connected=True, closing=False, send_method=fake_send)
        p._poll_ws = p._screen._ws
        p._printer.available_commands = {
            "AFC_SELECT_TOOL": {},
            "AFC_UNSELECT_TOOL": {},
            "CHANGE_TOOL": {},
            "TOOL_UNLOAD": {},
        }
        payload = _toolchanger_payload("extruder1")
        p._printer.data.clear()
        p._printer.data.update(payload)
        p._afc_objects = sorted(k for k in payload if k == "AFC" or k.startswith("AFC_"))
        p._poll_afc_status()
        while self.queries:
            _objs, cb = self.queries.pop(0)
            cb({"result": {"status": payload}})

    def test_path_signals_show_shuttle_and_docked(self) -> None:
        from ks_includes.afc_lite.maintenance import path_signals
        data = _toolchanger_payload("extruder1")
        state = parse_afc_state(data)
        text = path_signals(data, state.lanes, {}, {})
        self.assertIn("e0   Docked   lane1", text)
        self.assertIn("e1   On shuttle   lane2", text)
        self.assertIn("e2   Docked   lane3", text)

    def test_pickup_dock_standalone_and_per_lane_preheat(self) -> None:
        p = self.panel
        self.assertTrue(p._state.is_toolchanger)
        self.assertIn("On Shuttle", p._header_label.get_text())

        # On-shuttle lane (lane2): primary is Dock Tool with 2-tap confirmation; secondary disabled (standalone).
        p._on_lane_selected("lane2")
        self.assertEqual(p._primary_action_label.get_text(), "Dock Tool")
        self.assertFalse(p._secondary_action_btn._sensitive)
        self.assertFalse(p._preheat_btn._visible)  # extruder1 is hot (210C)
        p._primary_action_btn.click()
        self.assertEqual(self.sent, [])
        self.assertEqual(p._primary_action_label.get_text(), "Tap Again to Dock")
        p._primary_action_btn.click()
        self.assertEqual(self.sent, ["AFC_UNSELECT_TOOL"])

        # Docked cold lane (lane3 / extruder2): primary is Pick Up Tool, preheat targets extruder2.
        self.sent.clear()
        p._last_motion_gcode_ts = 0.0
        p._on_lane_selected("lane3")
        self.assertEqual(p._primary_action_label.get_text(), "Pick Up Tool")
        self.assertFalse(p._secondary_action_btn._sensitive)  # standalone -> no Eject Spool
        self.assertTrue(p._preheat_btn._visible)
        self.assertIn("extruder2", p._preheat_btn.get_text())
        p._preheat_btn.click()
        self.assertEqual(self.sent, ["SET_HEATER_TEMPERATURE HEATER=extruder2 TARGET=260"])

        self.sent.clear()
        p._primary_action_btn.click()
        self.assertEqual(self.sent, [])
        self.assertEqual(p._primary_action_label.get_text(), "Tap Again to Pick Up")
        p._primary_action_btn.click()
        self.assertEqual(self.sent, ["AFC_SELECT_TOOL TOOL=extruder2"])

    def test_poll_includes_discovered_extruders(self) -> None:
        self.queries.clear()
        self.panel._poll_afc_status()
        self.assertTrue(self.queries)
        queried = self.queries[-1][0]
        self.assertIn("extruder", queried)
        self.assertIn("extruder1", queried)
        self.assertIn("extruder2", queried)

    def test_header_quick_action_docks_standalone_shuttle_head(self) -> None:
        p = self.panel
        self.assertEqual(p._quick_action_btn._tooltip, "Dock Toolhead")
        p._quick_action_btn.click()
        self.assertEqual(self.sent, [])
        self.assertIn("Dock", p._header_label.get_text())
        p._quick_action_btn.click()
        self.assertEqual(self.sent, ["AFC_UNSELECT_TOOL"])

    def test_hybrid_mmu_fed_lane_uses_change_tool_not_select_tool(self) -> None:
        p = self.panel
        payload = _toolchanger_payload("extruder1")
        payload["AFC_extruder e0"]["is_standalone"] = False
        payload["AFC_extruder e0"]["on_shuttle"] = False
        p._afc_live_data.clear()
        p._afc_objects = [k for k in payload if k == "AFC" or k.startswith("AFC_")]
        p._printer.data.update(payload)
        p._poll_afc_status()
        while self.queries:
            _objs, cb = self.queries.pop(0)
            cb({"result": {"status": payload}})
        self.assertFalse(p._state.get_lane("lane1").is_standalone)
        self.assertTrue(p._state.get_lane("lane2").is_standalone)
        p._on_lane_selected("lane1")
        # MMU-fed docked lane uses standard Load/Eject, NOT standalone AFC_SELECT_TOOL.
        self.assertEqual(p._primary_action_label.get_text(), "Load to Toolhead")
        self.assertTrue(p._secondary_action_btn._sensitive)

    def test_auto_icon_style_and_secondary_extruder_cooling(self) -> None:
        from ks_includes.afc_lite.settings import load_settings
        p = self.panel
        p._on_open_settings(p._settings_btn)
        p._on_set_icon_style("auto")
        self.assertEqual(load_settings().icon_style, "auto")
        # Cooling supports secondary extruder heaters matching toolhead.extruder.
        live = _toolchanger_payload("extruder1")
        self.assertTrue(p._cooling_available(live, heater="extruder1"))
        self.assertFalse(p._cooling_available(live, heater="extruder2"))

    def test_virtual_tool_start_command_and_parsing(self) -> None:
        self.assertEqual(
            gcode_virtual_tool_start("e1", True),
            "SET_FILAMENT_SENSOR SENSOR=e1_tool_start ENABLE=1",
        )
        self.assertEqual(
            gcode_virtual_tool_start("e1", False),
            "SET_FILAMENT_SENSOR SENSOR=e1_tool_start ENABLE=0",
        )
        with self.assertRaises(ValueError):
            gcode_virtual_tool_start("bad name!", True)

        payload = _toolchanger_payload("extruder1")
        payload["AFC_extruder e1"]["tool_start"] = "virtual"
        payload["AFC_extruder e1"]["tool_start_status"] = False
        state = parse_afc_state(payload)
        self.assertEqual(state.extruder_for_lane("lane2").tool_start_type, "virtual")
        self.assertEqual(state.extruder_for_lane("lane1").tool_start_type, "")

    def test_virtual_tool_start_recovery_button_and_observe(self) -> None:
        p = self.panel
        payload = _toolchanger_payload("extruder1")
        payload["AFC_extruder e1"]["tool_start"] = "virtual"
        payload["AFC_extruder e1"]["tool_start_status"] = False
        p._printer.available_commands["SET_FILAMENT_SENSOR"] = ""
        p._afc_live_data.clear()
        p._afc_objects = [k for k in payload if k == "AFC" or k.startswith("AFC_")]
        p._printer.data.update(payload)
        p._poll_afc_status()
        while self.queries:
            _objs, cb = self.queries.pop(0)
            cb({"result": {"status": payload}})

        tools = p._tools
        tools.section = "recovery"
        tools.lane_name = "lane2"
        # Present is actionable when tool_start_status is False; Absent is already current.
        self.assertEqual(
            tools._script("vstart_on"),
            "SET_FILAMENT_SENSOR SENSOR=e1_tool_start ENABLE=1",
        )
        self.assertEqual(tools._script("vstart_off"), "")

        # Verify observe() checks AFC_extruder <name>.tool_start_status.
        import time
        from ks_includes.afc_lite.maintenance import Request

        tools.pending = Request(
            socket=p._poll_ws,
            script="SET_FILAMENT_SENSOR SENSOR=e1_tool_start ENABLE=1",
            deadline=time.monotonic() + 30.0,
            acknowledged=True,
        )
        updated = _toolchanger_payload("extruder1")
        updated["AFC_extruder e1"]["tool_start"] = "virtual"
        updated["AFC_extruder e1"]["tool_start_status"] = True
        tools.observe(updated)
        self.assertIsNone(tools.pending)

    def test_hybrid_filter_visibility_and_filtering(self) -> None:
        p = self.panel
        # Pure standalone toolchanger hides the hybrid filter row.
        self.assertFalse(p._is_hybrid_setup())
        self.assertFalse(p._hybrid_filter_scroll._visible)

        # Flip lane1 to MMU-fed -> hybrid setup shows All / Units / Toolheads.
        payload = _toolchanger_payload("extruder1")
        payload["AFC_extruder e0"]["is_standalone"] = False
        payload["AFC_extruder e0"]["on_shuttle"] = False
        p._afc_live_data.clear()
        p._afc_objects = [k for k in payload if k == "AFC" or k.startswith("AFC_")]
        p._printer.data.update(payload)
        p._poll_afc_status()
        while self.queries:
            _objs, cb = self.queries.pop(0)
            cb({"result": {"status": payload}})

        self.assertTrue(p._is_hybrid_setup())
        self.assertTrue(p._hybrid_filter_scroll._visible)
        self.assertEqual(set(p._cards.keys()), {"lane1", "lane2", "lane3"})

        p._on_set_hybrid_filter("units")
        self.assertEqual(set(p._cards.keys()), {"lane1"})

        p._on_set_hybrid_filter("toolheads")
        self.assertEqual(set(p._cards.keys()), {"lane2", "lane3"})

        p._on_set_hybrid_filter("all")
        self.assertEqual(set(p._cards.keys()), {"lane1", "lane2", "lane3"})

    def test_hybrid_toolhead_occupied_ignores_docked_standalone_head(self) -> None:
        p = self.panel
        payload = _toolchanger_payload("extruder1")
        # lane1 is an empty MMU-fed lane on e0 (tool_start_status False),
        # while docked standalone e2 holds filament (tool_start_status True).
        payload["AFC"]["current_load"] = None
        payload["AFC_extruder e0"]["is_standalone"] = False
        payload["AFC_extruder e0"]["on_shuttle"] = False
        payload["AFC_extruder e0"]["lane_loaded"] = None
        payload["AFC_extruder e0"]["tool_start_status"] = False
        payload["AFC_extruder e0"]["tool_end_status"] = False
        payload["AFC_stepper lane1"]["tool_loaded"] = False
        payload["AFC_extruder e1"]["on_shuttle"] = False
        payload["AFC_extruder e1"]["tool_start_status"] = True
        payload["AFC_extruder e2"]["on_shuttle"] = False
        payload["AFC_extruder e2"]["tool_start_status"] = True
        p._printer.available_commands["LANE_MOVE"] = ""
        p._printer.available_commands["AFC_CALIBRATION"] = ""
        p._afc_live_data.clear()
        p._afc_objects = [k for k in payload if k == "AFC" or k.startswith("AFC_")]
        p._printer.data.update(payload)
        p._poll_afc_status()
        while self.queries:
            _objs, cb = self.queries.pop(0)
            cb({"result": {"status": payload}})

        tools = p._tools
        self.assertIsNone(p._state.current_load)
        tools.section = "lane"
        tools.lane_name = "lane1"
        self.assertFalse(tools._toolhead_occupied(lane_only=True))
        self.assertEqual(tools._script("feed"), "LANE_MOVE LANE=lane1 DISTANCE=5")

        tools.section = "utilities"
        self.assertFalse(tools._toolhead_occupied(lane_only=False))
        self.assertEqual(tools._script("calibrate"), "AFC_CALIBRATION")

    def test_recovery_layout_key_tracks_virtual_tool_start_lane(self) -> None:
        p = self.panel
        payload = _toolchanger_payload("extruder1")
        payload["AFC_extruder e0"]["is_standalone"] = False
        payload["AFC_extruder e0"]["on_shuttle"] = False
        payload["AFC_extruder e1"]["tool_start"] = "virtual"
        payload["AFC_extruder e1"]["tool_start_status"] = False
        p._afc_live_data.clear()
        p._afc_objects = [k for k in payload if k == "AFC" or k.startswith("AFC_")]
        p._printer.data.update(payload)
        p._poll_afc_status()
        while self.queries:
            _objs, cb = self.queries.pop(0)
            cb({"result": {"status": payload}})

        tools = p._tools
        p._stack.set_visible_child_name("maintenance")
        tools.section = "recovery"
        tools.lane_name = "lane1"
        tools.render()
        self.assertNotIn("vstart_on", tools.buttons)

        # Switching to standalone virtual tool_start lane must rebuild Recovery buttons.
        tools.lane_name = "lane2"
        tools.render()
        self.assertIn("vstart_on", tools.buttons)
        self.assertIn("vstart_off", tools.buttons)

    def test_diagnostics_tags_virtual_tool_start(self) -> None:
        from ks_includes.afc_lite.maintenance import path_signals

        payload = _toolchanger_payload("extruder1")
        payload["AFC_extruder e1"]["tool_start"] = "virtual"
        state = parse_afc_state(payload)
        out = path_signals(payload, state.lanes, {}, {})
        self.assertIn("e1   On shuttle   lane2   Start (virtual) Yes", out)

    def test_hybrid_filter_paging_does_not_overwrite_last_page(self) -> None:
        from ks_includes.afc_lite.settings import load_settings, save_settings

        p = self.panel
        payload = _toolchanger_payload("extruder1")
        payload["AFC_extruder e0"]["is_standalone"] = False
        payload["AFC_extruder e0"]["on_shuttle"] = False
        p._afc_live_data.clear()
        p._afc_objects = [k for k in payload if k == "AFC" or k.startswith("AFC_")]
        p._printer.data.update(payload)
        p._poll_afc_status()
        while self.queries:
            _objs, cb = self.queries.pop(0)
            cb({"result": {"status": payload}})

        p._settings = p._settings.__class__(**{**p._settings.__dict__, "last_page": 0})
        save_settings(p._settings)
        p._on_set_hybrid_filter("toolheads")
        p._current_page = 0
        p._layout = p._layout.__class__(**{**p._layout.__dict__, "total_pages": 2})
        p._on_next_page(p._next_btn)
        self.assertEqual(load_settings().last_page, 0)

    def test_detail_uses_lane_extruder_temp_sensor_and_bed_preheat(self) -> None:
        p = self.panel
        payload = _toolchanger_payload("extruder1")
        # Default extruder is hot (210C); docked lane3/extruder2 is cold (30C) with bed_temp=90.
        payload["extruder"] = {"temperature": 210.0, "target": 210.0}
        payload["extruder2"] = {"temperature": 30.0, "target": 0.0}
        payload["heater_bed"] = {"temperature": 25.0, "target": 0.0}
        payload["AFC_extruder e0"]["tool_start_status"] = True
        payload["AFC_extruder e2"]["tool_start_status"] = False
        payload["AFC_stepper lane3"]["bed_temp"] = 90
        p._afc_live_data.clear()
        p._afc_objects = [k for k in payload if k == "AFC" or k.startswith("AFC_")]
        p._printer.data.update(payload)
        p._poll_afc_status()
        while self.queries:
            _objs, cb = self.queries.pop(0)
            cb({"result": {"status": payload}})

        p._on_lane_selected("lane3")
        # Cold-nozzle notice must report extruder2's 30C (not default extruder's 210C).
        self.assertIn("extruder2 is cold (30°C)", p._detail_notice.get_text())
        # Bed preheat must show on docked toolchanger lane when bed is cold.
        self.assertTrue(p._preheat_bed_btn._visible)
        self.assertIn("90°C", p._preheat_bed_btn.get_text())

        # Error sensor summary must report lane3's extruder2 tool_start (✗), not global e0 (✓).
        payload["AFC"]["error_state"] = True
        payload["AFC"]["message"] = "Jam on lane3"
        p._afc_live_data.clear()
        p._afc_objects = [k for k in payload if k == "AFC" or k.startswith("AFC_")]
        p._printer.data.update(payload)
        p._poll_afc_status()
        while self.queries:
            _objs, cb = self.queries.pop(0)
            cb({"result": {"status": payload}})
        p._render_detail(p._state.get_lane("lane3"))
        self.assertIn("Toolhead ✗", p._detail_notice.get_text())

    def test_multi_unit_arbitrary_lanes_per_tool_grouping(self) -> None:
        p = self.panel
        # extruder <- Turtle_1 (4 lanes) + NightOwl (2 lanes)
        # extruder1 <- Turtle_2 (3 lanes)
        # extruder2 <- standalone (1 lane)
        # extruder3 <- empty (0 lanes, must not emit a pill)
        payload = {
            "print_stats": {"state": "standby"},
            "pause_resume": {"is_paused": False},
            "virtual_sdcard": {"is_active": False},
            "toolhead": {"extruder": "extruder1"},
            "extruder": {"temperature": 25.0, "target": 0.0},
            "extruder1": {"temperature": 215.0, "target": 215.0},
            "extruder2": {"temperature": 25.0, "target": 0.0},
            "heater_bed": {"temperature": 25.0, "target": 0.0},
            "AFC": {
                "current_load": "lane7",
                "current_state": "Idle",
                "error_state": False,
                "bypass_state": False,
                "lanes": [f"lane{i}" for i in range(1, 11)],
                "extruders": ["e0", "e1", "e2", "e3"],
            },
            "AFC_extruder e0": {"extruder_name": "extruder", "is_standalone": False, "on_shuttle": False, "lanes": ["lane1", "lane2", "lane3", "lane4", "lane5", "lane6"]},
            "AFC_extruder e1": {"extruder_name": "extruder1", "is_standalone": False, "on_shuttle": True, "lane_loaded": "lane7", "lanes": ["lane7", "lane8", "lane9"]},
            "AFC_extruder e2": {"extruder_name": "extruder2", "is_standalone": True, "on_shuttle": False, "lane_loaded": "lane10", "lanes": ["lane10"]},
            "AFC_extruder e3": {"extruder_name": "extruder3", "is_standalone": False, "on_shuttle": False, "lanes": []},
        }
        for i in range(1, 5):
            payload[f"AFC_stepper lane{i}"] = {"prep": True, "load": True, "unit": "Turtle_1", "material": "PLA"}
        for i in range(5, 7):
            payload[f"AFC_stepper lane{i}"] = {"prep": True, "load": True, "unit": "NightOwl", "material": "PETG"}
        for i in range(7, 10):
            payload[f"AFC_stepper lane{i}"] = {"prep": True, "load": True, "tool_loaded": (i == 7), "unit": "Turtle_2", "material": "ABS"}
        payload["AFC_stepper lane10"] = {"prep": True, "load": True, "tool_loaded": True, "material": "ASA"}

        p._printer.available_commands["AFC_UNSELECT_TOOL"] = ""
        p._afc_live_data.clear()
        p._afc_objects = [k for k in payload if k == "AFC" or k.startswith("AFC_")]
        p._printer.data.update(payload)
        p._poll_afc_status()
        while self.queries:
            _objs, cb = self.queries.pop(0)
            cb({"result": {"status": payload}})

        groups = p._filter_groups()
        labels = [lbl for _, lbl in groups]
        self.assertEqual(
            labels,
            ["All (10)", "Turtle 1 (4)", "NightOwl (2)", "Turtle 2 (3)", "Toolheads (1)"],
        )

        # Filtering partitions all 10 lanes cleanly with zero overlap/drops.
        seen = []
        for key, _lbl in groups[1:]:
            p._on_set_hybrid_filter(key)
            seen.extend(l.name for l in p._visible_lanes())
        self.assertEqual(sorted(seen), sorted(f"lane{i}" for i in range(1, 11)))

        # Switching to a stale filter key auto-resets to All.
        p._hybrid_filter = "eu:gone|unit"
        p._render()
        self.assertEqual(p._hybrid_filter, "all")

        # MMU-fed shuttle head (lane7 on extruder1): primary Unload Toolhead, secondary Dock Tool.
        p._on_lane_selected("lane7")
        self.assertEqual(p._primary_action_label.get_text(), "Unload Toolhead")
        self.assertEqual(p._secondary_action_label.get_text(), "Dock Tool")
        self.assertTrue(p._secondary_action_btn._sensitive)
        self.sent.clear()
        p._secondary_action_btn.click()
        self.assertEqual(self.sent, [])
        self.assertEqual(p._secondary_action_label.get_text(), "Tap Again to Dock")
        p._secondary_action_btn.click()
        self.assertEqual(self.sent, ["AFC_UNSELECT_TOOL"])

    def test_duplicate_unit_names_disambiguated_by_extruder(self) -> None:
        p = self.panel
        payload = {
            "print_stats": {"state": "standby"},
            "pause_resume": {"is_paused": False},
            "virtual_sdcard": {"is_active": False},
            "toolhead": {"extruder": "extruder"},
            "extruder": {"temperature": 210.0, "target": 210.0},
            "extruder1": {"temperature": 25.0, "target": 0.0},
            "heater_bed": {"temperature": 25.0, "target": 0.0},
            "AFC": {
                "current_load": None,
                "current_state": "Idle",
                "error_state": False,
                "bypass_state": False,
                "lanes": ["lane1", "lane2", "lane3"],
                "extruders": ["e0", "e1"],
            },
            "AFC_extruder e0": {"extruder_name": "extruder", "is_standalone": False, "on_shuttle": True, "lanes": ["lane1", "lane2"]},
            "AFC_extruder e1": {"extruder_name": "extruder1", "is_standalone": False, "on_shuttle": False, "lanes": ["lane3"]},
            "AFC_stepper lane1": {"prep": True, "load": True, "unit": "BoxTurtle", "material": "PLA"},
            "AFC_stepper lane2": {"prep": True, "load": True, "unit": "BoxTurtle", "material": "PLA"},
            "AFC_stepper lane3": {"prep": True, "load": True, "unit": "BoxTurtle", "material": "PETG"},
        }
        p._afc_live_data.clear()
        p._afc_objects = [k for k in payload if k == "AFC" or k.startswith("AFC_")]
        p._printer.data.update(payload)
        p._poll_afc_status()
        while self.queries:
            _objs, cb = self.queries.pop(0)
            cb({"result": {"status": payload}})

        labels = [lbl for _, lbl in p._filter_groups()]
        self.assertEqual(labels, ["All (3)", "BoxTurtle · extruder (2)", "BoxTurtle · extruder1 (1)"])

    def test_18_lane_six_group_pill_status_indicators_and_inplace_update(self) -> None:
        p = self.panel
        units = [("BT-554", "extruder"), ("AMS", "extruder1"), ("ViViD", "extruder2"), ("ACE", "extruder3")]
        payload = {
            "print_stats": {"state": "standby"},
            "pause_resume": {"is_paused": False},
            "virtual_sdcard": {"is_active": False},
            "toolhead": {"extruder": "extruder2"},
            "heater_bed": {"temperature": 25.0, "target": 0.0},
            "AFC": {
                "current_load": "lane9",
                "next_lane": "lane2",
                "current_state": "Idle",
                "error_state": False,
                "bypass_state": False,
                "lanes": [f"lane{i}" for i in range(1, 19)],
                "extruders": [f"e{i}" for i in range(6)],
            },
        }
        n = 1
        for idx, (unit, ext) in enumerate(units):
            payload[ext] = {"temperature": 210.0 if idx == 2 else 25.0, "target": 210.0 if idx == 2 else 0.0}
            lane_names = [f"lane{n + i}" for i in range(4)]
            payload[f"AFC_extruder e{idx}"] = {
                "extruder_name": ext,
                "is_standalone": False,
                "on_shuttle": idx == 2,
                "lane_loaded": "lane9" if idx == 2 else ("lane13" if idx == 3 else None),
                "lanes": lane_names,
            }
            for i in range(4):
                payload[f"AFC_stepper lane{n}"] = {
                    "prep": True,
                    "load": True,
                    "tool_loaded": (n == 9),
                    "unit": unit,
                    "material": "PLA",
                }
                n += 1
        for i in range(2):
            ext = f"extruder{4 + i}"
            payload[ext] = {"temperature": 25.0, "target": 0.0}
            payload[f"AFC_extruder e{4 + i}"] = {
                "extruder_name": ext,
                "is_standalone": True,
                "on_shuttle": False,
                "lane_loaded": f"lane{n}",
                "lanes": [f"lane{n}"],
            }
            payload[f"AFC_stepper lane{n}"] = {"prep": True, "load": True, "tool_loaded": True, "material": "ASA"}
            n += 1

        p._afc_live_data.clear()
        p._afc_objects = [k for k in payload if k == "AFC" or k.startswith("AFC_")]
        p._printer.data.update(payload)
        p._poll_afc_status()
        while self.queries:
            _objs, cb = self.queries.pop(0)
            cb({"result": {"status": payload}})

        groups = p._filter_groups()
        self.assertEqual(
            [lbl for _, lbl in groups],
            ["All (18)", "BT-554 (4)", "AMS (4)", "ViViD (4)", "ACE (4)", "Toolheads (2)"],
        )
        # Non-homogeneous horizontal scroll row with 6 groups.
        self.assertEqual(p._filter_pill_status("all"), ("", ""))
        self.assertEqual(p._filter_pill_status("eu:extruder2|ViViD"), ("afc-pill-active", "● "))
        self.assertEqual(p._filter_pill_status("eu:extruder|BT-554"), ("afc-pill-next", "→ "))
        self.assertEqual(p._filter_pill_status("eu:extruder1|AMS"), ("", ""))

        # Record widget identity so status flips must update in place without rebuilding pills.
        vivid_btn = p._hybrid_filter_btns["eu:extruder2|ViViD"]
        bt_btn = p._hybrid_filter_btns["eu:extruder|BT-554"]
        self.assertEqual(bt_btn.get_children()[0].get_text(), "→ BT-554 (4)")
        self.assertEqual(vivid_btn.get_children()[0].get_text(), "● ViViD (4)")
        self.assertIn("afc-pill-active", vivid_btn.get_style_context().classes)
        self.assertIn("afc-pill-next", bt_btn.get_style_context().classes)

        # Error on lane10 inside ViViD overrides Active with Error (! ) in place.
        payload["AFC_stepper lane10"]["status"] = "Error"
        p._afc_live_data.clear()
        p._afc_objects = [k for k in payload if k == "AFC" or k.startswith("AFC_")]
        p._printer.data.update(payload)
        p._poll_afc_status()
        while self.queries:
            _objs, cb = self.queries.pop(0)
            cb({"result": {"status": payload}})
        self.assertIs(p._hybrid_filter_btns["eu:extruder2|ViViD"], vivid_btn)
        self.assertEqual(vivid_btn.get_children()[0].get_text(), "! ViViD (4)")
        self.assertIn("afc-pill-error", vivid_btn.get_style_context().classes)

    def test_next_pickup_only_marks_staged_lane_on_mmu_extruder(self) -> None:
        payload = {
            "AFC": {
                "current_load": "lane5",
                "current_state": "Idle",
                "lanes": ["lane1", "lane2", "lane3", "lane4", "lane5"],
                "extruders": ["e0", "e1"],
            },
            "AFC_extruder e0": {
                "extruder_name": "extruder",
                "is_standalone": False,
                "on_shuttle": False,
                "next_pickup": True,
                "lane_loaded": "lane1",
                "lanes": ["lane1", "lane2", "lane3", "lane4"],
            },
            "AFC_extruder e1": {
                "extruder_name": "extruder1",
                "is_standalone": False,
                "on_shuttle": True,
                "lane_loaded": "lane5",
                "lanes": ["lane5"],
            },
        }
        for i in range(1, 6):
            payload[f"AFC_stepper lane{i}"] = {
                "prep": True,
                "load": True,
                "tool_loaded": i in (1, 5),
                "unit": "BT1" if i <= 4 else "BT2",
            }
        state = parse_afc_state(payload)
        self.assertTrue(state.get_lane("lane1").is_next)
        for ln in ("lane2", "lane3", "lane4", "lane5"):
            self.assertFalse(state.get_lane(ln).is_next, f"{ln} should not be UP NEXT")

    def test_preheat_secondary_extruder_clears_matching_unload_request(self) -> None:
        import time
        from panels.afc_lite import _UnloadRequest

        p = self.panel
        p._on_lane_selected("lane3")  # extruder2 (cold)
        p._unload_request = _UnloadRequest(
            socket=p._poll_ws,
            lane="lane3",
            target=150,
            deadline=time.monotonic() + 30.0,
            heater="extruder2",
        )
        p._on_preheat_clicked(p._preheat_btn)
        self.assertIsNone(p._unload_request)
        self.assertEqual(self.sent, ["SET_HEATER_TEMPERATURE HEATER=extruder2 TARGET=260"])

        # Preheating a different extruder leaves an unrelated unload cooldown intact.
        self.sent.clear()
        p._unload_request = _UnloadRequest(
            socket=p._poll_ws,
            lane="lane2",
            target=150,
            deadline=time.monotonic() + 30.0,
            heater="extruder1",
        )
        p._on_preheat_clicked(p._preheat_btn)
        self.assertIsNotNone(p._unload_request)


if __name__ == "__main__":
    unittest.main()
