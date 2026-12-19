"""User-visible regressions from the AFC Touch repository review."""

from types import SimpleNamespace
from unittest.mock import patch

from test_accessibility_and_panel import PanelFixture


class TestGuards(PanelFixture):
    def test_host_printing_beats_standby_poll_and_reactivation(self):
        p = self.panel
        poll = {"result": {"status": {"print_stats": {"state": "standby"}}}}
        p._on_afc_query_response(poll)
        p._on_lane_selected("lane1")
        p._printer.data["print_stats"]["state"] = "printing"
        p.process_update("notify_status_update", {"print_stats": {"state": "printing"}})
        p._on_afc_query_response(poll)
        self.assertTrue(p._state.is_printing)
        self.assertEqual(p._stack.get_visible_child_name(), "overview")
        p.deactivate()
        p.activate()
        p._on_lane_selected("lane1")
        self.assertFalse(p._primary_action_btn._sensitive)
        p._primary_action_btn.click()
        self.assertEqual(self.sent_gcodes, [])

    def test_recheck_before_dispatch_and_missing_status(self):
        p = self.panel
        p._on_lane_selected("lane1")
        for state in ("printing", None):
            p._printer.data["print_stats"]["state"] = state
            p._primary_action_btn.click()
        self.assertEqual(self.sent_gcodes, [])

    def test_poll_order_failure_staleness_and_old_session(self):
        p = self.panel
        replies = []
        p._screen._ws = SimpleNamespace(connected=True, send_method=lambda m, params, cb: replies.append(cb))
        p.deactivate()
        p.activate()
        p._poll_afc_status()
        idle = {"result": {"status": dict(p._printer.data)}}
        printing = {"result": {"status": dict(p._printer.data, print_stats={"state": "printing"})}}
        replies[1](printing)
        replies[0](idle)
        self.assertTrue(p._state.is_printing)
        p.deactivate()
        p.activate()
        replies[1](printing)
        self.assertFalse(p._state.is_printing)
        p._on_lane_selected("lane1")
        p._primary_action_btn.click()
        self.assertEqual(self.sent_gcodes, [])
        replies[-1](idle)
        self.assertTrue(p._primary_action_btn._sensitive)
        with patch("panels.afc_lite.time.monotonic", return_value=10**12):
            p._primary_action_btn.click()
        p._poll_afc_status()
        replies[-1]({"error": {"message": "service unavailable"}})
        p._primary_action_btn.click()
        self.assertEqual(self.sent_gcodes, [])

    def test_active_lane_unload_and_reset_require_matching_confirmation(self):
        p = self.panel
        p._on_lane_selected("lane2")
        self.assertFalse(p._secondary_action_btn._sensitive)
        p._secondary_action_btn.click()
        p._secondary_action_btn.click()
        p._primary_action_btn.click()
        self.assertEqual(self.sent_gcodes, [])
        self.assertIn("Tap Again", p._primary_action_label.get_text())
        p._primary_action_btn.click()
        self.assertEqual(self.sent_gcodes, ["TOOL_UNLOAD"])
        p._last_motion_gcode_ts = 0
        p._printer.data["AFC"]["error_state"] = True
        p._sync_from_printer()
        p._secondary_action_btn.click()
        self.assertEqual(self.sent_gcodes, ["TOOL_UNLOAD"])
        p._secondary_action_btn.click()
        self.assertEqual(self.sent_gcodes, ["TOOL_UNLOAD", "RESET_FAILURE"])

    def test_inactive_reset_and_eject_timeout_and_navigation(self):
        p = self.panel
        p._printer.data["AFC"]["error_state"] = True
        p._sync_from_printer()
        p._on_lane_selected("lane1")
        p._primary_action_btn.click()
        self.assertEqual(self.sent_gcodes, [])
        p._primary_action_btn.click()
        self.assertEqual(self.sent_gcodes, ["RESET_FAILURE"])
        p._last_motion_gcode_ts = 0
        p._printer.data["AFC"]["error_state"] = False
        p._sync_from_printer()
        p._secondary_action_btn.click()
        p.back()
        p._on_lane_selected("lane1")
        with patch("panels.afc_lite.time.monotonic", side_effect=[10, 15, 16]):
            p._secondary_action_btn.click()
            p._secondary_action_btn.click()
            self.assertEqual(self.sent_gcodes, ["RESET_FAILURE"])
            p._secondary_action_btn.click()
        self.assertEqual(self.sent_gcodes[-1], "LANE_UNLOAD LANE=lane1")

    def test_header_cannot_authorize_different_action(self):
        p = self.panel
        p._quick_action_btn.click()
        p._printer.data["AFC"].update(current_load=None, error_state=True)
        p._printer.data["AFC_stepper lane2"].update(tool_loaded=False, status="Ready")
        p._sync_from_printer()
        self.assertEqual(p._quick_action_btn.get_text(), "Reset")
        p._quick_action_btn.click()
        self.assertEqual(self.sent_gcodes, [])
        p._quick_action_btn.click()
        self.assertEqual(self.sent_gcodes, ["RESET_FAILURE"])

    def test_prompt_waits_for_idle_and_is_cancelled_on_removal(self):
        p = self.panel
        p._spools_loaded = True
        p._spools_fetched_at = float("inf")
        lane = p._printer.data["AFC_stepper lane1"]
        for removed in (True, False):
            lane.update(prep=False)
            p._sync_from_printer()
            p._printer.data["AFC"]["current_state"] = "Loading"
            lane.update(prep=True)
            p._sync_from_printer()
            self.assertEqual(p._stack.get_visible_child_name(), "overview")
            if removed:
                lane.update(prep=False)
                p._sync_from_printer()
            p._printer.data["AFC"]["current_state"] = "Idle"
            p._sync_from_printer()
            self.assertEqual(p._stack.get_visible_child_name(), "overview" if removed else "spoolman")


class TestSpoolData(PanelFixture):
    def test_zero_is_not_missing_and_fallback_skips_unknown_weight(self):
        from ks_includes.afc_lite.spoolman_data import parse_spoolman_spools
        p = self.panel
        data = p._printer.data
        data["AFC_stepper lane1"].update(weight=0, bed_temp=0, spool_id=7, material="")
        p._sync_from_printer()
        p._on_lane_selected("lane1")
        p._edit_trigger_btn.click()
        self.assertEqual(p._edit_bed_temp, 0)
        self.assertEqual(p._state.get_lane("lane1").weight_g, 0)
        for remaining in (0, None, 550, 1000):
            self.sent_gcodes.clear()
            p._spools = parse_spoolman_spools([{"id": 7, "initial_weight": 1000,
                                               "remaining_weight": remaining}])
            self.assertEqual(p._spools[0].remaining_weight_g, remaining)
            p._apply_spoolman_fallback_for_incomplete_lanes()
            expected = [] if remaining is None else [f"SET_WEIGHT LANE=lane1 WEIGHT={remaining}"]
            self.assertEqual([s for s in self.sent_gcodes if s.startswith("SET_WEIGHT")], expected)

    def test_invalid_csv_and_spool_material_dont_break_other_lanes(self):
        from pathlib import Path
        from ks_includes.afc_lite.config_csv import materials_csv_path, load_materials_csv
        from ks_includes.afc_lite.spoolman_data import SpoolInfo
        Path(materials_csv_path()).write_text("material\nPLA Silk\nCUSTOM-CF\n" + "Z"*17 + "\n")
        with self.assertLogs(level="WARNING"):
            self.assertEqual(load_materials_csv()[0], ("CUSTOM-CF",))
        p = self.panel
        p._printer.data["AFC_stepper lane1"].update(spool_id=1, material="")
        p._printer.data["AFC_stepper lane2"].update(spool_id=2, material="")
        p._sync_from_printer()
        p._spools = (SpoolInfo(1, "Test", material="PLA SILK"), SpoolInfo(2, "Good", material="ABS"))
        with self.assertLogs(level="WARNING"):
            p._apply_spoolman_fallback_for_incomplete_lanes()
        self.assertIn("SET_MATERIAL LANE=lane2 MATERIAL=ABS", self.sent_gcodes)
        self.assertFalse(any("lane1" in code for code in self.sent_gcodes))

    def test_heat_labels_and_feedback_match_command(self):
        p = self.panel
        p._printer.data["extruder"] = {"temperature": 24, "target": 0}
        for target, expected in ((240, 240), (320, 320), (390, 320)):
            p._printer.data["AFC_stepper lane1"].update(extruder_temp=target, bed_temp=190)
            p._sync_from_printer()
            p._on_lane_selected("lane1")
            self.assertIn(f"{expected}°C", p._preheat_btn.get_text())
            p._preheat_btn.click()
            self.assertEqual(self.sent_gcodes[-1], f"M104 S{expected}")
            self.assertIn(f"{expected}°C", p._detail_notice.get_text())
            self.assertIn("160°C", p._preheat_bed_btn.get_text())
            p._preheat_bed_btn.click()
            self.assertEqual(self.sent_gcodes[-1], "M140 S160")
            self.assertIn("160°C", p._detail_notice.get_text())

    def test_new_spool_preserves_extended_material_and_nonstandard_weight(self):
        p = self.panel
        for material in ("PEEK", "MY-CF"):
            p._printer.data["AFC_stepper lane1"].update(material=material, weight=850,
                                                        extruder_temp=390, bed_temp=130)
            p._sync_from_printer()
            p._on_lane_selected("lane1")
            p._on_open_new_spool_from_picker(p._root)
            self.assertEqual((p._new_material, p._new_weight), (material, 850))
            self.assertTrue(any(b.get_text() == "850 g" for b in p._new_weight_grid.get_children()))
            p._new_lane_only_btn.click()
            self.assertIn(f"SET_MATERIAL LANE=lane1 MATERIAL={material}", self.sent_gcodes)
            self.assertIn("SET_WEIGHT LANE=lane1 WEIGHT=850", self.sent_gcodes)
            self.assertIn("AFC_SET_SPOOL_TEMP LANE=lane1 BED_TEMP=130 EXTRUDER_TEMP=390", self.sent_gcodes)

    def test_unsupported_material_and_empty_spool_need_explicit_choice(self):
        p = self.panel
        p._printer.data["AFC_stepper lane1"].update(material="PLA Silk", weight=0)
        p._sync_from_printer()
        p._on_lane_selected("lane1")
        p._on_open_new_spool_from_picker(p._root)
        self.assertFalse(p._new_lane_only_btn._sensitive)
        p._new_lane_only_btn.click()
        self.assertEqual(self.sent_gcodes, [])
        p._on_new_select_weight(p._new_weight_grid, 750)
        p._on_new_select_material(p._new_mat_grid, "ABS")
        self.assertTrue(p._new_lane_only_btn._sensitive)
        p._new_lane_only_btn.click()
        self.assertIn("SET_MATERIAL LANE=lane1 MATERIAL=ABS", self.sent_gcodes)
        self.assertIn("SET_WEIGHT LANE=lane1 WEIGHT=750", self.sent_gcodes)


class TestSpoolTransactions(PanelFixture):
    def setUp(self):
        super().setUp()
        p = self.panel
        p._printer.data["AFC_stepper lane1"].update(spool_id=7)
        p._sync_from_printer()
        p._on_lane_selected("lane1")
        p._spools_loaded = True
        p._spools_fetched_at = float("inf")

    def test_clear_waits_for_explicit_null_and_reports_timeout(self):
        p = self.panel
        p._spool_trigger_btn.click()
        p._spool_clear_btn.click()
        self.assertEqual(self.sent_gcodes, ["SET_SPOOL_ID LANE=lane1"])
        self.assertNotIn("Cleared", p._detail_notice.get_text())
        data = p._printer.data["AFC_stepper lane1"]
        del data["spool_id"]
        p._sync_from_printer()
        self.assertNotIn("Cleared", p._detail_notice.get_text())
        data["spool_id"] = 7
        p._sync_from_printer()
        p._spool_change_timeout("lane1")
        self.assertIn("not confirmed", p._detail_notice.get_text())
        p._spool_trigger_btn.click()
        p._spool_clear_btn.click()
        data["spool_id"] = None
        p._sync_from_printer()
        self.assertIn("Cleared", p._detail_notice.get_text())

    def test_remember_spool_blocks_clear(self):
        p = self.panel
        p._printer.data["AFC_stepper lane1"]["remember_spool"] = True
        p._sync_from_printer()
        p._spool_trigger_btn.click()
        self.assertFalse(p._spool_clear_btn._sensitive)
        p._spool_clear_btn.click()
        self.assertEqual(self.sent_gcodes, [])

    def test_post_timeout_is_never_replayed(self):
        for path in ("/v1/vendor", "/v1/filament", "/v1/spool"):
            committed = []

            def lose_reply(method, url, **kwargs):
                committed.append(url)
                raise RuntimeError("reply timed out")

            with patch.object(self.panel, "_spoolman_proxy_once", side_effect=lose_reply):
                with self.assertRaises(RuntimeError):
                    self.panel._spoolman_proxy_call("POST", path, body={"name": "Test"})
            self.assertEqual(committed, [path])

    def test_busy_while_editing_blocks_both_saves_and_fallback(self):
        from ks_includes.afc_lite.spoolman_data import SpoolInfo
        p = self.panel
        p._on_open_new_spool_from_picker(p._root)
        p._printer.data["AFC"].update(current_state="Loading")
        p._printer.data["AFC_stepper lane1"].update(material="")
        p._sync_from_printer()
        self.assertFalse(p._new_lane_only_btn._sensitive)
        with patch("panels.afc_lite.threading.Thread") as thread:
            p._new_lane_only_btn.click()
            p._new_sync_spoolman_btn.click()
            thread.assert_not_called()
        p._spools = (SpoolInfo(7, "Test", material="ABS"),)
        p._apply_spoolman_fallback_for_incomplete_lanes()
        self.assertEqual(self.sent_gcodes, [])

    def start_create(self):
        p = self.panel
        p._on_open_new_spool_from_picker(p._root)
        with patch("panels.afc_lite.threading.Thread") as thread:
            p._new_sync_spoolman_btn.click()
            thread.assert_called_once()
            return thread.call_args.kwargs["args"][0]

    def test_navigation_and_reopening_do_not_reassign_or_start_second_worker(self):
        p = self.panel
        request = self.start_create()
        p.back()
        p.back()
        p._on_lane_selected("lane2")
        p._on_open_new_spool_from_picker(p._root)
        self.assertFalse(p._new_sync_spoolman_btn._sensitive)
        p._on_spoolman_create_done(request, 99, "")
        self.assertEqual(self.sent_gcodes, [])
        self.assertEqual(p._selected_lane, "lane2")
        self.assertEqual(p._stack.get_visible_child_name(), "new_spool")
        self.assertTrue(p._new_sync_spoolman_btn._sensitive)

    def test_reassigned_lane_and_stale_completion(self):
        p = self.panel
        request = self.start_create()
        p._printer.data["AFC_stepper lane1"]["spool_id"] = 18
        p._sync_from_printer()
        p._on_spoolman_create_done(request, 99, "")
        self.assertEqual(self.sent_gcodes, [])
        other = self.start_create()
        p._on_spoolman_create_done(request, 99, "")
        self.assertFalse(p._new_sync_spoolman_btn._sensitive)
        p._on_spoolman_create_done(other, 100, "")
        self.assertEqual(self.sent_gcodes, ["SET_SPOOL_ID LANE=lane1 SPOOL_ID=100"])
        self.assertNotIn("Assigned", p._detail_notice.get_text())
        p._printer.data["AFC_stepper lane1"]["spool_id"] = 100
        p._sync_from_printer()
        self.assertIn("Assigned", p._detail_notice.get_text())

    def test_create_during_print_or_after_deactivation_never_assigns(self):
        p = self.panel
        request = self.start_create()
        p.deactivate()
        p._on_spoolman_create_done(request, 90, "")
        p.activate()
        p._on_lane_selected("lane1")
        request = self.start_create()
        p._printer.data["print_stats"]["state"] = "printing"
        p._sync_from_printer()
        p._on_spoolman_create_done(request, 91, "")
        self.assertEqual(self.sent_gcodes, [])

    def test_creation_rechecks_lane_with_fresh_poll_before_assigning(self):
        p = self.panel
        replies = []
        p._screen._ws = SimpleNamespace(connected=True, send_method=lambda m, params, cb: replies.append(cb))
        p._poll_afc_status()
        replies.pop()({"result": {"status": dict(p._printer.data)}})
        request = self.start_create()
        p._on_spoolman_create_done(request, 99, "")
        self.assertEqual(self.sent_gcodes, [])
        status = dict(p._printer.data)
        status["AFC_stepper lane1"] = dict(status["AFC_stepper lane1"], spool_id=12)
        replies.pop()({"result": {"status": status}})
        self.assertEqual(self.sent_gcodes, [])


    def test_real_creation_worker_uses_snapshot_and_sends_one_spool_post(self):
        p = self.panel
        p._printer.data["AFC_stepper lane1"].update(material="PEEK", weight=850,
                                                    extruder_temp=390, bed_temp=130)
        p._sync_from_printer()
        request = self.start_create()
        p._new_material = "PLA"
        p._new_weight = 500
        writes = []

        def proxy(method, path, body=None):
            if method == "GET":
                return []
            writes.append((path, body))
            return {"id": len(writes)}

        with patch.object(p, "_spoolman_proxy_call", side_effect=proxy):
            p._spoolman_create_worker(request)
        self.assertEqual([path for path, _ in writes], ["/v1/vendor", "/v1/filament", "/v1/spool"])
        self.assertEqual(writes[1][1]["material"], "PEEK")
        self.assertEqual(writes[1][1]["settings_extruder_temp"], 390)
        self.assertEqual(writes[1][1]["settings_bed_temp"], 130)
        self.assertEqual(writes[2][1]["remaining_weight"], 850)
        self.assertEqual(self.sent_gcodes, ["SET_SPOOL_ID LANE=lane1 SPOOL_ID=3"])

    def test_refresh_and_fallback_wait_for_new_lane_snapshot(self):
        from ks_includes.afc_lite.spoolman_data import SpoolInfo
        p = self.panel
        replies = []

        def send(method, params, callback):
            replies.append(callback)
            return True

        p._screen._ws = SimpleNamespace(connected=True, send_method=send)
        p._refresh_btn.click()
        self.assertEqual(self.sent_gcodes, [])
        replies.pop()({"result": {"objects": ["AFC", "AFC_stepper lane1"]}})
        data = dict(p._printer.data)
        data["AFC_stepper lane1"] = dict(data["AFC_stepper lane1"], spool_id=20, material="")
        with patch.object(p, "_fetch_spoolman_spools"):
            replies.pop()({"result": {"status": data}})
        self.assertEqual(self.sent_gcodes, ["SET_SPOOL_ID LANE=lane1 SPOOL_ID=20"])
        p._spools = (SpoolInfo(20, "Test", material="PLA"), SpoolInfo(21, "Different", material="ABS"))
        p._on_refresh_follow_poll()
        self.assertEqual(len(self.sent_gcodes), 1)
        data["AFC_stepper lane1"] = dict(data["AFC_stepper lane1"], spool_id=21)
        replies.pop()({"result": {"status": data}})
        self.assertEqual(len(self.sent_gcodes), 1)

    def test_old_inventory_reply_is_ignored_after_reactivation(self):
        from ks_includes.afc_lite.spoolman_data import SpoolInfo
        p = self.panel
        previous = p._session
        p.deactivate()
        p.activate()
        p._spools_loading = True
        p._on_spoolman_fetch_done(previous, (SpoolInfo(7, "Old"),), "")
        self.assertTrue(p._spools_loading)
        self.assertEqual(p._spools, ())

    def test_partial_poll_cannot_authorize_assignment(self):
        p = self.panel
        replies = []
        p._screen._ws = SimpleNamespace(connected=True, send_method=lambda m, params, cb: replies.append(cb))
        p._poll_afc_status()
        replies.pop()({"result": {"status": dict(p._printer.data)}})
        request = self.start_create()
        p._on_spoolman_create_done(request, 99, "")
        incomplete = dict(p._printer.data)
        del incomplete["AFC_stepper lane1"]
        replies.pop()({"result": {"status": incomplete}})
        self.assertEqual(self.sent_gcodes, [])
        p._creation_timeout()
        self.assertEqual(self.sent_gcodes, [])
