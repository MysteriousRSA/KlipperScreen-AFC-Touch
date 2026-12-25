"""Maintenance actions use simulated Klipper status and a recording socket."""
from dataclasses import replace
from types import SimpleNamespace

from test_settings_panel import SettingsFixture
from ks_includes.afc_lite.afc_data import PHYSICAL_BYPASS, TOOLHEAD_SWITCH
from ks_includes.afc_lite.settings import load_settings, save_settings


class TestTools(SettingsFixture):
    def setUp(self):
        super().setUp()
        self.p = p = self.panel
        p._printer.data["AFC"].update(current_load=None)
        p._printer.data["AFC_stepper lane2"].update(status="Ready", tool_loaded=False)
        p._printer.available_commands = dict.fromkeys((
            "LANE_MOVE", "TEST", "SET_MAP", "UNSET_LANE_LOADED", "SET_LANE_LOADED", "RESET_FAILURE",
            "AFC_CALIBRATION", "TURN_ON_AFC_LED", "TURN_OFF_AFC_LED", "AFC_CUT", "AFC_POOP",
        ))
        self.data = {
            "AFC": {"current_load": None, "current_state": "Idle", "bypass_state": False,
                    "error_state": False, "led_state": False, "maps": ["T0", "T1"]},
            "AFC_stepper lane1": {"prep": True, "load": True, "tool_loaded": False, "map": "T0"},
            "AFC_stepper lane2": {"prep": True, "load": True, "tool_loaded": False, "map": "T1"},
            "AFC_hub hub": {"state": False},
            "AFC_buffer neck": {"state": "Trailing", "enabled": True},
            "AFC_extruder extruder": {"tool_start_status": False},
        }
        self.update()
        self.open_tab("tools")
        self.tools = p._tools

    def update(self, **changes):
        self.report(False, **{**self.data, **changes})

    def choose(self, section):
        self.tools.menu[section].click()

    def tap(self, name):
        self.tools.buttons[name].click()

    def test_diagnostics_and_print_progress_do_not_send_commands(self):
        self.choose("diagnostics")
        info = self.tools.readout.get_text()
        for text in ("hub", "Trailing", "extruder"):
            self.assertIn(text, info)
        self.assertEqual(self.tools.signals["lane1", "prep"].get_text(), "Yes")
        self.update(**{"AFC_stepper lane1": {"prep": False}})
        self.assertEqual(self.tools.signals["lane1", "prep"].get_text(), "No")
        self.assertEqual(self.tools.signals["lane1", "load"].get_text(), "—")
        self.p.back()
        self.assertEqual(self.p._settings_stack.get_visible_child_name(), "tools")
        self.update(print_stats={"state": "printing"}, AFC=dict(self.data["AFC"],
                    current_toolchange=7, number_of_toolchanges=26))
        self.assertIn("7/26", self.p._header_label.get_text())
        self.update(print_stats={"state": "printing"})
        self.assertNotIn("/26", self.p._header_label.get_text())
        self.assertEqual(self.sent_gcodes, [])

    def test_move_rechecks_lane_and_distance_and_waits_for_new_poll(self):
        self.choose("lane")
        self.tap("feed")
        self.tools.next_lane.click()
        self.tap("feed")
        self.tap("25")
        self.tap("retract")
        self.assertEqual(self.sent_gcodes, [])
        self.tap("retract")
        self.tap("retract")
        self.assertEqual(self.sent_gcodes, ["LANE_MOVE LANE=lane2 DISTANCE=-25"])
        self.assertTrue(self.p._actions_locked())
        self.completions.pop()({"result": "ok"})
        self.assertTrue(self.p._actions_locked())
        self.update()
        self.assertFalse(self.p._actions_locked())
        self.assertIn("accepted", self.tools.notice.get_text().lower())

    def test_sensor_discovery_and_freshness(self):
        requests = []
        sensor = "filament_switch_sensor runout_switch"

        def send(method, params, callback):
            if method == "printer.objects.list":
                requests.append(callback)
                return True
            return self.send(method, params, callback)

        self.p._screen._ws.send_method = send
        self.choose("diagnostics")
        requests.pop()({"result": {"objects": ["AFC", sensor, TOOLHEAD_SWITCH, "heater_bed"]}})
        self.assertIn(sensor, self.polls[-1][0])
        self.assertIn("smart", self.polls[-1][0][TOOLHEAD_SWITCH])
        self.update(**{sensor: {"enabled": False, "filament_detected": True}})
        self.assertIn("runout switch · Yes (disabled)", self.tools.readout.get_text())
        self.update()
        self.assertIn("runout switch · —", self.tools.readout.get_text())
        self.p.back()
        self.p._poll_afc_status()
        self.assertNotIn(sensor, self.polls[-1][0])
        self.assertFalse(self.sent_gcodes)

    def test_only_the_latest_diagnostics_visit_can_add_switches(self):
        requests = []

        def send(method, params, callback):
            if method == "printer.objects.list":
                requests.append(callback)
                return True
            return self.send(method, params, callback)

        self.p._screen._ws.send_method = send
        self.choose("diagnostics")
        self.p.back()
        self.choose("diagnostics")
        old = "filament_switch_sensor old"
        current = "filament_switch_sensor current"
        requests[1]({"result": {"objects": [current]}})
        count = len(self.polls)
        requests[0]({"result": {"objects": [old]}})
        self.assertEqual(len(self.polls), count)
        self.p._poll_afc_status()
        self.assertIn(current, self.polls[-1][0])
        self.assertNotIn(old, self.polls[-1][0])

    def test_progress_respects_refresh_and_disappears_on_missing_or_invalid_totals(self):
        p = self.p
        p.back()
        printing = {"state": "printing"}
        afc = dict(self.data["AFC"], current_toolchange=3, number_of_toolchanges=10)
        self.update(print_stats=printing, AFC=afc)
        self.assertIn("3/10", p._header_label.get_text())
        self.assertFalse(p._quick_action_btn._visible)
        p._refresh_banner = "Refreshing..."
        p._render()
        self.assertEqual(p._header_label.get_text(), p._refresh_banner)
        p._refresh_banner = ""
        for total in (0, 2, True, None, "10"):
            self.update(print_stats=printing, AFC=dict(afc, number_of_toolchanges=total))
            self.assertNotIn("3/", p._header_label.get_text())
            self.assertFalse(p._quick_action_btn._visible)
            self.assertFalse(p._quick_action_btn._sensitive)

    def test_paged_small_header_reserves_a_line_for_the_counter(self):
        p = self.p
        p.back()
        p._on_root_size_allocate(p._root, SimpleNamespace(width=430, height=224))
        lanes = {f"AFC_stepper lane{i}": {"prep": True, "load": True} for i in range(3, 9)}
        self.update(print_stats={"state": "printing"},
                    AFC=dict(self.data["AFC"], current_load="lane2", current_toolchange=12,
                             number_of_toolchanges=127), **lanes)
        self.assertTrue(p._layout.compact_pager)
        self.assertEqual(p._header_label.get_text(), "Print L2\n12/127")
        self.assertTrue(p._pager_box._visible)

    def test_maintenance_uses_regular_dispatch_and_accepts_immediate_reply(self):
        dispatched = []
        dispatch = self.p._send_gcode

        def shared_dispatch(widget, script, on_complete=None):
            dispatched.append(script)
            return dispatch(widget, script, on_complete)

        def send(method, params, callback):
            if method == "printer.gcode.script":
                callback({"result": "ok"})
                return True
            return self.send(method, params, callback)

        self.p._send_gcode = shared_dispatch
        self.p._screen._ws.send_method = send
        self.choose("utilities")
        self.tap("led")
        self.tap("led")
        self.assertEqual(dispatched, ["TURN_ON_AFC_LED"])
        self.assertTrue(self.p._actions_locked())
        self.assertFalse(self.p._send_gcode(None, "PREP"))
        self.update(AFC=dict(self.data["AFC"], led_state=True))
        self.assertIsNone(self.tools.pending)
        self.assertIn("confirmed", self.tools.notice.get_text())

    def test_late_reply_and_stale_menu_cannot_affect_new_session(self):
        p = self.p
        self.choose("lane")
        self.tap("feed")
        self.tap("feed")
        callback = self.completions.pop()
        p.deactivate()
        p.activate()
        self.update()
        poll_count = len(self.polls)
        callback({"result": "ok"})
        self.assertEqual(len(self.polls), poll_count)
        self.assertIsNone(self.tools.pending)
        self.assertIsNone(p._confirmation)
        self.choose("utilities")
        self.assertEqual(p._stack.get_visible_child_name(), "overview")
        self.assertEqual(self.sent_gcodes, ["LANE_MOVE LANE=lane1 DISTANCE=5"])

    def test_conflicting_lane_or_filament_report_blocks_motion(self):
        self.choose("lane")
        self.tap("feed")
        self.p._printer.data["AFC"]["current_load"] = "lane2"
        self.tap("feed")
        self.p._printer.data["AFC"]["current_load"] = None
        self.update(**{TOOLHEAD_SWITCH: {"filament_detected": False}})
        self.tap("feed")
        self.p.process_update("notify_status_update", {TOOLHEAD_SWITCH: {"filament_detected": True}})
        self.tap("feed")
        self.update(**{TOOLHEAD_SWITCH: {"filament_detected": True}})
        for key in ("feed", "retract", "test"):
            self.assertFalse(self.tools.buttons[key]._sensitive)
        self.update(**{"AFC_extruder extruder": {"tool_end_status": True, "tool_start_status": False}})
        self.assertFalse(self.tools.buttons["test"]._sensitive)
        self.assertEqual(self.sent_gcodes, [])

    def test_mapping_changes_cancel_pending_swap(self):
        self.choose("lane")
        self.tap("T1")
        self.update(**{"AFC_stepper lane2": dict(self.data["AFC_stepper lane2"], load=False)})
        self.tap("T1")
        self.assertFalse(self.sent_gcodes)
        self.update(AFC=dict(self.data["AFC"], multiple_tool_mapping=True))
        self.assertNotIn("T1", self.tools.buttons)
        self.update(AFC=dict(self.data["AFC"], maps=["T0", "T1\nG28", "T9"]))
        self.assertNotIn("T1\nG28", self.tools.buttons)
        self.assertNotIn("T9", self.tools.buttons)

    def test_test_motor_calibration_and_reset_require_confirmation(self):
        for section, key, command in (("lane", "test", "TEST LANE=lane1"),
                                      ("utilities", "calibrate", "AFC_CALIBRATION"),
                                      ("recovery", "reset", "RESET_FAILURE")):
            self.choose(section)
            if key == "reset":
                self.assertFalse(self.tools.buttons[key]._sensitive)
                self.update(AFC=dict(self.data["AFC"], error_state=True))
            self.tap(key)
            self.assertFalse(self.sent_gcodes)
            self.tap(key)
            self.assertEqual(self.sent_gcodes.pop(), command)
            self.completions.pop()({"result": "ok"})
            self.p._last_motion_gcode_ts = 0
            self.update()
            self.assertIsNone(self.tools.pending)
            self.p.back()

    def test_late_ack_and_late_readback_cannot_confirm(self):
        self.choose("utilities")
        for before_ack in (True, False):
            self.tap("led")
            self.tap("led")
            req = self.tools.pending
            if before_ack:
                req.deadline = 0
            self.completions.pop()({"result": "ok"})
            req.deadline = 0
            self.update(AFC=dict(self.data["AFC"], led_state=True))
            self.assertIsNone(self.tools.pending)
            self.assertIn("Unconfirmed", self.tools.feedback)
            self.p._last_motion_gcode_ts = 0
            self.update()

    def test_live_guards_cancel_confirmation(self):
        self.choose("lane")
        for changes in ({"pause_resume": {"is_paused": True}},
                        {"print_stats": {"state": "paused"}},
                        {PHYSICAL_BYPASS: {"enabled": True, "filament_detected": True}},
                        {"virtual_sdcard": {}}, {"AFC": dict(self.data["AFC"], current_state="Loading")},
                        {"AFC": dict(self.data["AFC"], bypass_state=True)},
                        {"AFC": dict(self.data["AFC"], error_state=True)}):
            self.tap("feed")
            self.update(**changes)
            self.tap("feed")
            self.update()
            self.tap("feed")
            self.p._on_confirmation_timeout()
        self.tap("feed")
        self.p._screen._ws = SimpleNamespace(connected=True, send_method=self.send)
        self.tap("feed")
        self.assertEqual(self.sent_gcodes, [])

    def test_unavailable_command_stale_poll_or_failed_send_fails_closed(self):
        p = self.p
        self.choose("lane")
        for change in ("unadvertised", "stale"):
            self.tap("feed")
            if change == "unadvertised":
                del p._printer.available_commands["LANE_MOVE"]
            else:
                p._last_poll -= 7
            self.tap("feed")
            self.assertIsNone(p._confirmation)
            self.assertFalse(self.sent_gcodes)
            p._printer.available_commands["LANE_MOVE"] = ""
            self.update()
            self.tools.render()
        self.tap("feed")
        p._screen._ws.send_method = lambda *_: False
        self.tap("feed")
        self.assertIsNone(self.tools.pending)
        self.assertIn("Could not send", self.tools.notice.get_text())

    def test_stale_edit_after_reconnect_does_not_send(self):
        p = self.p
        p.back()
        p._on_lane_selected("lane1")
        p._on_open_edit(None)
        p._open_value("weight", "edit")
        p._value_editor.entry.set_text("360")
        p._screen._ws = SimpleNamespace(connected=True, send_method=self.send)
        self.update()
        p._apply_value()
        self.assertEqual(p._stack.get_visible_child_name(), "overview")
        self.assertIsNone(p._selected_lane)
        self.assertFalse(self.sent_gcodes)

    def test_reconnect_closes_armed_lane_controls_even_with_same_names(self):
        self.choose("lane")
        self.tap("feed")
        self.assertIsNotNone(self.p._confirmation)
        self.p._screen._ws = SimpleNamespace(connected=True, send_method=self.send)
        self.update()
        self.assertEqual(self.p._stack.get_visible_child_name(), "overview")
        self.assertIsNone(self.p._confirmation)
        self.tap("feed")
        self.tap("feed")
        self.assertFalse(self.sent_gcodes)

    def test_distance_editor_cannot_apply_to_a_spool(self):
        p = self.p
        p.back()
        p._on_lane_selected("lane1")
        p._on_open_edit(None)
        p._open_value("distance", "edit")
        self.assertEqual(p._stack.get_visible_child_name(), "edit")
        self.assertFalse(self.sent_gcodes)

    def test_mapping_uses_reported_tools_and_readback(self):
        self.choose("lane")
        self.tap("T1")
        self.tap("T1")
        self.assertEqual(self.sent_gcodes, ["SET_MAP LANE=lane1 MAP=T1"])
        self.completions.pop()({"result": "ok"})
        self.update()
        self.assertNotIn("confirmed", self.tools.notice.get_text().lower())
        self.update(**{"AFC_stepper lane1": dict(self.data["AFC_stepper lane1"], map=["T1"])})
        self.assertIsNotNone(self.tools.pending)
        self.update(**{"AFC_stepper lane1": dict(self.data["AFC_stepper lane1"], map=["T1"]),
                       "AFC_stepper lane2": dict(self.data["AFC_stepper lane2"], map=["T0"])})
        self.assertIn("confirmed", self.tools.notice.get_text().lower())
        self.assertEqual(len(self.sent_gcodes), 1)

    def test_utilities_prep_requires_two_taps(self):
        self.p._printer.available_commands["PREP"] = ""
        self.choose("utilities")
        self.assertIn("prep", self.tools.buttons)
        self.tap("prep")
        self.assertEqual(self.sent_gcodes, [])
        self.assertIn("Run AFC startup prep", self.tools.notice.get_text())
        self.tap("prep")
        self.assertEqual(self.sent_gcodes, ["PREP"])

    def test_supported_macros_led_and_timeout(self):
        self.p._settings = replace(self.p._settings, macro_shortcuts=("purge", "kick"))
        save_settings(self.p._settings)
        self.assertEqual(load_settings().macro_shortcuts, ("purge", "kick"))
        self.choose("utilities")
        self.assertNotIn("cut", self.tools.buttons)
        self.assertFalse(self.tools.buttons["kick"]._sensitive)
        self.tap("kick")
        self.tap("kick")
        self.tap("led")
        self.tap("led")
        self.assertEqual(self.sent_gcodes, ["TURN_ON_AFC_LED"])
        self.completions.pop()({"result": "ok"})
        self.update()
        self.assertTrue(self.p._actions_locked())
        self.tools.pending.deadline = 0
        self.p._on_poll_timer()
        self.assertFalse(self.p._status_current())
        self.p._last_motion_gcode_ts = 0
        self.update()
        self.tap("purge")
        self.tap("purge")
        self.assertEqual(self.sent_gcodes, ["TURN_ON_AFC_LED", "AFC_POOP"])

    def test_recovery_requires_load_switch_and_readback(self):
        self.choose("recovery")
        self.update(**{"AFC_stepper lane1": {"load": False, "prep": True}})
        self.assertFalse(self.tools.buttons["set"]._sensitive)
        self.update()
        self.tap("set")
        self.tap("set")
        self.assertEqual(self.sent_gcodes, ["SET_LANE_LOADED LANE=lane1"])
        self.completions.pop()({"result": "ok"})
        self.p._last_motion_gcode_ts = 0
        self.update(AFC=dict(self.data["AFC"], current_load="lane1"))
        self.assertIsNotNone(self.tools.pending)
        self.update(AFC=dict(self.data["AFC"], current_load="lane1"),
                    **{"AFC_stepper lane1": dict(self.data["AFC_stepper lane1"], tool_loaded=True)})
        self.tap("unset")
        self.tap("unset")
        self.assertEqual(self.sent_gcodes[-1], "UNSET_LANE_LOADED")
        self.completions.pop()({"error": {"message": "failed"}})
        self.assertIn("rejected", self.tools.notice.get_text())

    def test_custom_distance_validation_and_back(self):
        self.choose("lane")
        self.tap("distance")
        for invalid in ("0", "51", "-5", "nan", "1\nG28", "1.5", "1e4"):
            self.p._value_editor.entry.set_text(invalid)
            self.p._apply_value()
            self.assertEqual(self.p._stack.get_visible_child_name(), "value")
        self.p._value_editor.entry.set_text("17")
        self.p._apply_value()
        self.assertEqual(self.tools.distance, 17)
        self.tap("feed")
        self.p.back()
        self.choose("lane")
        self.tap("feed")
        self.assertEqual(self.sent_gcodes, [])

    def test_custom_edit_fields_validate_and_submit_one_at_a_time(self):
        p = self.p
        p.back()
        p._on_lane_selected("lane1")
        p._on_open_edit(None)
        for key, bad, value, command in (
            ("material", "PLA\nG28", "pa-cf", "SET_MATERIAL LANE=lane1 MATERIAL=PA-CF"),
            ("color", "256,0,5", "255, 0, 10", "SET_COLOR LANE=lane1 COLOR=FF000A"),
            ("color", "#888", "#c0ffee", "SET_COLOR LANE=lane1 COLOR=C0FFEE"),
            ("weight", "10001", "717", "SET_WEIGHT LANE=lane1 WEIGHT=717"),
        ):
            p._open_value(key, "edit")
            p._value_editor.entry.set_text(bad)
            p._apply_value()
            self.assertEqual(self.sent_gcodes, [])
            p._value_editor.entry.set_text(value)
            p._apply_value()
            self.assertEqual(self.sent_gcodes, [command])
            self.completions.pop()({"result": "ok"})
            self.sent_gcodes.clear()

    def test_custom_new_spool_is_local_until_save(self):
        p = self.p
        p.back()
        p._on_lane_selected("lane1")
        p._open_new_spool(p._state.get_lane("lane1"))
        for key, value in (("weight", "723"), ("color", "#AABBCC"), ("material", "PETG-CF")):
            p._open_value(key, "new_spool")
            p._value_editor.entry.set_text(value)
            p._apply_value()
        self.assertEqual((p._new_weight, p._new_color_hex, p._new_material), (723, "#AABBCC", "PETG-CF"))
        self.assertFalse(self.sent_gcodes)

    def test_stale_host_boot_snapshot_does_not_block_maintenance(self):
        p = self.p
        p._printer.data["AFC"] = {
            "current_state": "Init",
            "current_load": "lane2",
            "bypass_state": True,
            "error_state": True,
        }
        p._printer.data["AFC_extruder extruder"] = {"tool_start_status": True}
        self.update()
        self.assertEqual(self.tools._lock_reason(), "")
        self.assertFalse(self.tools._toolhead_occupied())
