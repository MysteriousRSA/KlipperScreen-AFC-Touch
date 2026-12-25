"""Unit and panel integration tests for mid-print G-code toolchange lookahead."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from ks_includes.afc_lite.afc_data import parse_afc_state
from ks_includes.afc_lite.gcode_lookahead import (
    predict_next_lane,
    scan_gcode_toolchanges,
    with_predicted_next_lane,
)
from tests.test_accessibility_and_panel import PanelFixture


class _InlineThread:
    """Deterministic stand-in for threading.Thread in panel integration tests."""

    def __init__(self, target=None, daemon=None, name=None):
        self._target = target

    def start(self):
        if self._target is not None:
            self._target()


class TestGcodeLookaheadScanner(unittest.TestCase):
    def _write_temp(self, content: str) -> str:
        fd, path = tempfile.mkstemp(suffix=".gcode")
        self.addCleanup(lambda p=path: os.path.exists(p) and os.remove(p))
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)
        return path

    def test_scans_tool_and_change_tool_lines_ignoring_comments_and_params(self) -> None:
        gcode = "\n".join([
            "; T9 comment should be ignored",
            "  ; CHANGE_TOOL LANE=lane9",
            "M104 T0 S240",
            "M109 T1 S245",
            "G1 X10 Y20 E1.2 ; T3",
            "T1",
            "T1 LEN=0 RETRACT=0 PRERETRACT=0",
            "N42 T2 ; swap to T2",
            "  \tchange_tool lane=lane4 ; macro swap",
            "t00 LEN=7.5",
            "G1 X0 Y0",
        ]) + "\n"
        path = self._write_temp(gcode)
        events = scan_gcode_toolchanges(path)
        self.assertEqual(
            [(target, is_lane) for _off, target, is_lane in events],
            [
                ("T1", False),
                ("T1", False),
                ("T2", False),
                ("lane4", True),
                ("T0", False),
            ],
        )
        # Verify byte offsets point directly at the start of each line.
        raw = gcode.encode("utf-8")
        for offset, target, is_lane in events:
            line = raw[offset : raw.index(b"\n", offset)].decode("utf-8")
            if is_lane:
                self.assertIn(target, line)
            else:
                self.assertIn("T", line.upper())

    def test_empty_and_missing_files_return_empty_tuple(self) -> None:
        empty_path = self._write_temp("")
        self.assertEqual(scan_gcode_toolchanges(empty_path), ())
        self.assertEqual(scan_gcode_toolchanges(empty_path + ".missing"), ())
        self.assertEqual(scan_gcode_toolchanges(""), ())

    def test_cancel_check_stops_early(self) -> None:
        lines = ["G1 X1 Y1"] * 5000 + ["T1"]
        path = self._write_temp("\n".join(lines) + "\n")
        events = scan_gcode_toolchanges(path, cancel_check=lambda: True)
        self.assertEqual(events, ())


class TestGcodeLookaheadResolver(unittest.TestCase):
    def _make_state(self, *, current_load="lane3", next_lane=None, maps=None):
        maps = maps or {"lane1": "T2", "lane2": "T3", "lane3": "T0", "lane4": "T1"}
        data = {
            "AFC": {
                "current_load": current_load,
                "next_lane": next_lane,
                "current_state": "Idle",
                "error_state": False,
                "bypass_state": False,
                "lanes": list(maps.keys()),
            },
            "print_stats": {"state": "printing"},
            "virtual_sdcard": {"is_active": True},
        }
        for name, tool_map in maps.items():
            data[f"AFC_lane {name}"] = {
                "status": "Tooled" if name == current_load else "None",
                "filament_status": "In Tool" if name == current_load else "Ready",
                "prep": True,
                "load": True,
                "tool_loaded": name == current_load,
                "map": [m.strip() for m in tool_map.split(",")],
            }
        return parse_afc_state(data)

    def test_advances_through_johnny_sequence_and_skips_redundant_active(self) -> None:
        events = (
            (100, "T1", False),
            (200, "T0", False),
            (300, "T0", False),  # redundant while T0 (lane3) is active
            (400, "T1", False),
            (500, "T0", False),
        )
        offsets = tuple(e[0] for e in events)
        state = self._make_state(current_load="lane3")

        self.assertEqual(predict_next_lane(events, offsets, 50, state.lanes, "lane3"), "lane4")
        self.assertEqual(predict_next_lane(events, offsets, 200, state.lanes, "lane3"), "lane4")
        self.assertEqual(predict_next_lane(events, offsets, 399, state.lanes, "lane3"), "lane4")
        self.assertEqual(predict_next_lane(events, offsets, 400, state.lanes, "lane4"), "lane3")
        self.assertIsNone(predict_next_lane(events, offsets, 500, state.lanes, "lane3"))

    def test_multi_tool_mapping_and_native_priority(self) -> None:
        state = self._make_state(
            current_load="lane3",
            maps={"lane1": "T2, T5", "lane3": "T0", "lane4": "T1"},
        )
        events = ((100, "T5", False),)
        offsets = (100,)
        self.assertEqual(predict_next_lane(events, offsets, 0, state.lanes, "lane3"), "lane1")

        # Native AFC.next_lane wins over prediction.
        native_state = self._make_state(current_load="lane3", next_lane="lane4")
        merged = with_predicted_next_lane(native_state, "lane1")
        self.assertEqual(merged.next_lane, "lane4")
        self.assertTrue(merged.get_lane("lane4").is_next)
        self.assertFalse(merged.get_lane("lane1").is_next)

        # Toolchanger next_pickup wins over prediction, and active lane is never marked next.
        tc_data = {
            "AFC": {"current_load": "lane1", "next_lane": None, "current_state": "Idle", "lanes": ["lane1", "lane2"]},
            "AFC_extruder extruder": {"extruder_name": "extruder", "lanes": ["lane1"], "lane_loaded": "lane1", "on_shuttle": True, "is_standalone": True},
            "AFC_extruder extruder1": {"extruder_name": "extruder1", "lanes": ["lane2"], "lane_loaded": "lane2", "on_shuttle": False, "is_standalone": True, "next_pickup": True},
            "AFC_lane lane1": {"status": "Tooled", "prep": True, "load": True, "tool_loaded": True, "map": ["T0"]},
            "AFC_lane lane2": {"status": "Loaded", "prep": True, "load": True, "tool_loaded": True, "map": ["T1"]},
            "print_stats": {"state": "printing"},
        }
        tc_state = parse_afc_state(tc_data)
        self.assertEqual(with_predicted_next_lane(tc_state, "lane1"), tc_state)
        self.assertEqual(with_predicted_next_lane(tc_state, "lane2"), tc_state)


class TestGcodeLookaheadPanel(PanelFixture):
    def _create_sample_gcode(self) -> tuple[str, list[int]]:
        content = (
            "G28\n"
            "T1 LEN=0\n"
            "G1 X10 Y10\n"
            "T0 LEN=7.5\n"
            "G1 X20 Y20\n"
            "T1 LEN=18.8\n"
            "G1 X30 Y30\n"
            "T0 LEN=7.5\n"
            "G1 X40 Y40\n"
        )
        fd, path = tempfile.mkstemp(suffix=".gcode")
        self.addCleanup(lambda p=path: os.path.exists(p) and os.remove(p))
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)
        events = scan_gcode_toolchanges(path)
        return path, [off for off, _t, _l in events]

    def _configure_printing_printer(self, gcode_path: str, file_pos: int, file_size: int) -> None:
        p = self.panel
        p._printer.data = {
            "AFC": {
                "current_load": "lane3",
                "next_lane": None,
                "current_state": "Idle",
                "current_toolchange": 1,
                "number_of_toolchanges": 3,
                "error_state": False,
                "bypass_state": False,
                "lanes": ["lane1", "lane2", "lane3", "lane4"],
            },
            "AFC_lane lane1": {"status": "None", "filament_status": "Ready", "prep": True, "load": True, "tool_loaded": False, "map": ["T2"]},
            "AFC_lane lane2": {"status": "None", "filament_status": "Ready", "prep": True, "load": True, "tool_loaded": False, "map": ["T3"]},
            "AFC_lane lane3": {"status": "Tooled", "filament_status": "In Tool", "prep": True, "load": True, "tool_loaded": True, "map": ["T0"]},
            "AFC_lane lane4": {"status": "None", "filament_status": "Ready", "prep": True, "load": True, "tool_loaded": False, "map": ["T1"]},
            "print_stats": {"state": "printing"},
            "virtual_sdcard": {
                "is_active": True,
                "file_path": gcode_path,
                "file_position": file_pos,
                "file_size": file_size,
            },
            "pause_resume": {"is_paused": False},
            "toolhead": {"extruder": "extruder"},
            "extruder": {"temperature": 240.0, "target": 240.0},
            "heater_bed": {"temperature": 70.0, "target": 70.0},
        }
        p._afc_live_data.clear()
        p._lookahead_key = None
        p._lookahead_events = ()
        p._lookahead_offsets = ()
        p._lookahead_scanning_key = None
        p._lookahead_predicted = None

    def test_mid_print_highlights_next_lane_skips_redundant_renders_and_clears_on_complete(self) -> None:
        path, offsets = self._create_sample_gcode()
        size = os.path.getsize(path)
        self._configure_printing_printer(path, offsets[1] + 5, size)
        p = self.panel
        p._on_root_size_allocate(p._root, SimpleNamespace(width=800, height=480))

        with patch("panels.afc_lite.threading.Thread", _InlineThread):
            p._sync_from_printer()

        self.assertEqual(p._state.next_lane, "lane4")
        self.assertTrue(p._state.get_lane("lane4").is_next)
        self.assertEqual(p._state.get_lane("lane4").badge_text, "→ UP NEXT")
        self.assertIn("afc-card-next", p._cards["lane4"].get_style_context().classes)
        self.assertIn("Next: L4", p._header_label.get_text())

        # Advancing file_position without crossing a toolchange skips _render().
        with patch.object(p, "_render") as render_mock:
            p.process_update("notify_status_update", {"virtual_sdcard": {"file_position": offsets[1] + 8}})
            render_mock.assert_not_called()

        # Crossing T1 swaps active lane to lane4 and advances lookahead to lane3.
        update_delta = {
            "AFC": {"current_load": "lane4", "next_lane": None, "current_toolchange": 2},
            "AFC_lane lane3": {"status": "None", "filament_status": "Ready", "tool_loaded": False},
            "AFC_lane lane4": {"status": "Tooled", "filament_status": "In Tool", "tool_loaded": True},
            "virtual_sdcard": {"file_position": offsets[2] + 5},
        }
        for key, val in update_delta.items():
            p._printer.data[key].update(val)
        p.process_update("notify_status_update", update_delta)
        self.assertEqual(p._state.next_lane, "lane3")
        self.assertTrue(p._state.get_lane("lane3").is_next)
        self.assertFalse(p._state.get_lane("lane4").is_next)
        self.assertIn("Next: L3", p._header_label.get_text())

        # Ending the print clears the predicted next lane.
        p._printer.data["print_stats"]["state"] = "complete"
        p._printer.data["virtual_sdcard"]["is_active"] = False
        p._afc_live_data.clear()
        p._sync_from_printer()
        self.assertIsNone(p._state.next_lane)
        self.assertFalse(any(lane.is_next for lane in p._state.lanes))

    def test_remote_missing_file_path_falls_back_gracefully(self) -> None:
        self._configure_printing_printer("/nonexistent/remote/print.gcode", 100, 5000)
        p = self.panel
        p._sync_from_printer()
        self.assertEqual(p._lookahead_key, ("/nonexistent/remote/print.gcode", 5000))
        self.assertEqual(p._lookahead_events, ())
        self.assertIsNone(p._state.next_lane)
        self.assertFalse(any(lane.is_next for lane in p._state.lanes))


if __name__ == "__main__":
    unittest.main()
