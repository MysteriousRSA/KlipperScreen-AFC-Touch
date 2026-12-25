"""Unit and GTK panel tests for pre-print spool/material matching."""

from __future__ import annotations

import os
import sys
import types
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from ks_includes.afc_lite.afc_data import (
    STATUS_EMPTY,
    STATUS_READY,
    LaneInfo,
)
from ks_includes.afc_lite.print_match import (
    FileToolReq,
    GcodeFileEntry,
    matching_lanes_for_req,
    materials_match,
    parse_file_tool_reqs,
    parse_gcode_files,
    plan_map_commands,
    suggest_tool_mapping,
)
from tests.test_accessibility_and_panel import PanelFixture


def _lane(name, material="PLA", color="#FFFFFF", tool_map="T0", status=STATUS_READY, multi=False):
    return LaneInfo(
        name=name,
        display_name=name.replace("lane", "Lane "),
        color_hex=color,
        has_custom_color=bool(color),
        material=material,
        tool_map=f"{tool_map},T9" if multi else tool_map,
        status=status,
    )


class TestPrintMatchLogic(unittest.TestCase):
    def test_parse_gcode_files_filters_and_sorts_newest_first(self) -> None:
        payload = {
            "result": [
                {"path": "notes.txt", "modified": 999, "size": 10},
                {"path": "older.gcode", "modified": 100.0, "size": 500},
                {"path": "sub/newest.gcode", "modified": 250.0, "size": 900},
                {"path": "mid.gco", "modified": 150.0, "size": 400},
            ]
        }
        files = parse_gcode_files(payload, limit=2)
        self.assertEqual([f.filename for f in files], ["sub/newest.gcode", "mid.gco"])
        self.assertEqual(files[0].display_name, "newest")

    def test_parse_file_tool_reqs_supports_semicolon_lists_and_referenced_tools(self) -> None:
        meta = {
            "result": {
                "filament_type": "PLA;PETG;ABS",
                "filament_colors": "#FFFFFF;#FB8C00;#00ACC1",
                "filament_name": "White;Orange;Cyan",
                "referenced_tools": [0, "T2"],
            }
        }
        reqs = parse_file_tool_reqs(meta)
        self.assertEqual(len(reqs), 2)
        self.assertEqual(reqs[0], FileToolReq("T0", "PLA", "#FFFFFF", "White"))
        self.assertEqual(reqs[1], FileToolReq("T2", "ABS", "#00ACC1", "Cyan"))

        # Single-material fallback without referenced_tools
        single = parse_file_tool_reqs({"filament_type": "PETG", "filament_colors": "#112233"})
        self.assertEqual(single, (FileToolReq("T0", "PETG", "#112233", ""),))

    def test_materials_match_and_ranking(self) -> None:
        self.assertEqual(materials_match("PLA", "pla"), "exact")
        self.assertEqual(materials_match("PLA", "PLA+"), "base")
        self.assertEqual(materials_match("PLA", "PLA-CF"), "base")
        self.assertEqual(materials_match("PLA", "PETG"), "none")

        lanes = [
            _lane("lane1", "PETG", "#FFFFFF", "T0"),
            _lane("lane2", "PLA+", "#FEFEFE", "T1"),
            _lane("lane3", "PLA", "#000000", "T2"),
            _lane("lane4", "PLA", "#FFFFFF", "T3"),
            _lane("lane5", "PLA", "#FFFFFF", "T4", status=STATUS_EMPTY),
            _lane("lane6", "PLA", "#FFFFFF", "T5", multi=True),
        ]
        ranked = matching_lanes_for_req(FileToolReq("T0", "PLA", "#FFFFFF"), lanes)
        self.assertEqual([l.name for l in ranked], ["lane4", "lane3", "lane2", "lane1"])

    def test_suggest_and_plan_map_commands(self) -> None:
        lanes = [
            _lane("lane1", "PLA", "#FFFFFF", "T0"),
            _lane("lane2", "PETG", "#FB8C00", "T1"),
            _lane("lane3", "ABS", "#00ACC1", "T2"),
            _lane("lane4", "PLA", "#000000", "T3", multi=True),
        ]
        reqs = (
            FileToolReq("T0", "PETG", "#FB8C00"),
            FileToolReq("T1", "PLA", "#FFFFFF"),
        )
        mapping = suggest_tool_mapping(reqs, lanes)
        self.assertEqual(mapping, {"T0": "lane2", "T1": "lane1"})
        cmds = plan_map_commands(mapping, lanes)
        self.assertEqual(cmds, ("SET_MAP LANE=lane2 MAP=T0", "SET_MAP LANE=lane1 MAP=T1"))

        # Multi-mapped lanes must never be emitted.
        self.assertEqual(plan_map_commands({"T0": "lane4"}, lanes), ())


class TestPrintMatchPanel(PanelFixture):
    def test_open_select_cycle_and_two_tap_start(self) -> None:
        p = self.panel
        rpc_calls = []

        def send_method(method, params, cb=None):
            rpc_calls.append((method, params))
            if method == "server.files.list" and cb:
                cb({"result": [{"path": "dual_color.gcode", "modified": 500.0, "size": 1234}]})
            elif method == "server.files.metadata" and cb:
                cb({"result": {"filament_type": "PETG;PLA", "filament_colors": "#FB8C00;#FFFFFF"}})
            elif cb:
                cb({"result": "ok"})
            return True

        p._poll_ws = types.SimpleNamespace(connected=True, send_method=send_method)
        p._screen._ws = p._poll_ws
        p._last_poll = 100.0
        with patch("panels.afc_lite.time.monotonic", return_value=100.5), \
             patch("ks_includes.afc_lite.print_match_ui.time.monotonic", return_value=100.5):
            pm = p._print_match
            pm.open()
            self.assertEqual(p._stack.get_visible_child_name(), "print_match")
            self.assertEqual(pm.mode, "files")
            self.assertEqual(len(pm.files), 1)

            pm.select_file(pm.files[0])
            self.assertEqual(pm.mode, "match")
            self.assertEqual(pm.desired, {"T0": "lane2", "T1": "lane1"})

            # Cycle T0 -> swaps with lane1 (unique assignment).
            pm.cycle_tool_lane("T0")
            self.assertEqual(pm.desired["T0"], "lane1")
            self.assertEqual(pm.desired["T1"], "lane2")

            # Back returns from match -> files -> False (caller goes to settings/tools).
            self.assertTrue(pm.back())
            self.assertEqual(pm.mode, "files")
            self.assertFalse(pm.back())

            # Re-select, arm with 1st tap (no start), confirm with 2nd tap.
            pm.select_file(GcodeFileEntry("dual_color.gcode", 500.0, 1234))
            pm.start_btn.click()
            self.assertTrue(pm.armed)
            self.assertEqual(self.sent_gcodes, [])
            pm.start_btn.click()
            self.assertEqual(self.sent_gcodes, ["SET_MAP LANE=lane2 MAP=T0", "SET_MAP LANE=lane1 MAP=T1"])
            self.assertIn(("printer.print.start", {"filename": "dual_color.gcode"}), rpc_calls)
            self.assertEqual(p._stack.get_visible_child_name(), "overview")

    def test_blocked_while_printing_or_bypass(self) -> None:
        p = self.panel
        p._printer.data["print_stats"] = {"state": "printing"}
        p._sync_from_printer()
        p._print_match.open()
        self.assertNotEqual(p._stack.get_visible_child_name(), "print_match")


if __name__ == "__main__":
    unittest.main()
