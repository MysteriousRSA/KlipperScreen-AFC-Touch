"""Exercise settings against local GTK stubs and recorded Moonraker requests."""

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from test_accessibility_and_panel import PanelFixture
from ks_includes.afc_lite.afc_data import TOOLHEAD_SWITCH
from ks_includes.afc_lite.settings import load_settings, save_settings


class SettingsFixture(PanelFixture):
    def setUp(self):
        super().setUp()
        self.polls = []
        self.completions = []
        p = self.panel
        p.deactivate()
        p._screen._ws = SimpleNamespace(connected=True, send_method=self.send)
        p.activate()

    def send(self, method, params, callback):
        if method == "printer.objects.query":
            self.polls.append((params["objects"], callback))
        else:
            self.assertEqual(method, "printer.gcode.script")
            self.sent_gcodes.append(params["script"])
            self.completions.append(callback)
        return True

    def snapshot(self, loaded=True, target=225, **changes):
        data = {
            **self.panel._printer.data,
            "AFC": {"current_load": "lane2" if loaded else None, "current_state": "Idle",
                    "lanes": ["lane1", "lane2"], "error_state": False},
            "AFC_stepper lane2": {"prep": True, "status": "Tooled" if loaded else "Ready",
                                  "tool_loaded": loaded},
            "extruder": {"temperature": 220, "target": target},
            "pause_resume": {"is_paused": False},
            "virtual_sdcard": {"is_active": False},
            "toolhead": {"extruder": "extruder"},
            **changes,
        }
        return {"result": {"status": data}}

    def report(self, *args, **changes):
        if not self.polls:
            self.panel._poll_afc_status()
        self.polls.pop()[1](self.snapshot(*args, **changes))

    def open_tab(self, name):
        self.panel._settings_btn.click()
        self.panel._settings_tabs[name].click()


class TestStatusGuards(SettingsFixture):
    def test_sd_print_overrides_idle_stats_in_poll_and_at_dispatch(self):
        p = self.panel
        self.report(virtual_sdcard={"is_active": True})
        self.assertTrue(p._state.is_printing)
        self.assertFalse(p._quick_action_btn._sensitive)
        p._on_quick_action(None)
        p._on_quick_action(None)
        self.report()
        p._quick_action_btn.click()
        p._printer.data["virtual_sdcard"] = {"is_active": True}
        p._quick_action_btn.click()
        self.assertEqual(self.sent_gcodes, [])
        p._printer.data["virtual_sdcard"]["is_active"] = False
        p._quick_action_btn.click()
        self.assertEqual(self.sent_gcodes, [])
        p._quick_action_btn.click()
        self.assertEqual(self.sent_gcodes, ["TOOL_UNLOAD"])

    def test_replacement_socket_requires_its_own_report_and_new_confirmation(self):
        p = self.panel
        self.report()
        p._poll_afc_status()
        old = self.polls.pop()[1]
        p._quick_action_btn.click()
        p._screen._ws = SimpleNamespace(connected=True, send_method=self.send)
        old(self.snapshot())
        p._quick_action_btn.click()
        self.assertFalse(p._status_current())
        self.report()
        p._quick_action_btn.click()
        self.assertEqual(self.sent_gcodes, [])
        p._quick_action_btn.click()
        self.assertEqual(self.sent_gcodes, ["TOOL_UNLOAD"])

    def test_empty_required_objects_invalidate_the_entire_poll(self):
        p = self.panel
        for name in ("AFC", "AFC_stepper lane1", "AFC_stepper lane2", "AFC_lane lane1"):
            with self.subTest(name=name):
                self.report()
                p._quick_action_btn.click()
                if name.startswith("AFC_lane "):
                    p._afc_objects.append(name)
                self.report(False, **{name: {}})
                self.assertFalse(p._status_current())
                self.assertFalse(p._quick_action_btn._sensitive)
                p._on_quick_action(None)
                self.assertEqual(self.sent_gcodes, [])

    def test_discovery_cannot_restore_old_lanes_after_socket_change(self):
        p = self.panel
        self.report()
        replies = []
        p._screen._ws.send_method = lambda method, params, callback: replies.append(callback)
        p._refresh_moonraker_connection()
        p._screen._ws = SimpleNamespace(connected=True, send_method=self.send)
        replies.pop()({"result": {"objects": ["AFC", "AFC_stepper lane2"]}})
        self.assertEqual(self.polls, [])
        p._on_objects_list_response({"result": {"objects": ["AFC", "AFC_stepper lane1"]}})
        snapshot = self.snapshot(False)
        status = snapshot["result"]["status"]
        del status["AFC_stepper lane2"]
        status["AFC"]["lanes"] = ["lane1"]
        self.polls.pop()[1](snapshot)
        self.assertTrue(p._status_current())
        self.assertIsNone(p._state.get_lane("lane2"))

    def test_named_lane_needs_data_but_nested_lanes_are_supported(self):
        p = self.panel
        self.report()
        p._on_objects_list_response({"result": {"objects": ["AFC"]}})
        snapshot = self.snapshot(False)
        status = snapshot["result"]["status"]
        del status["AFC_stepper lane1"]
        del status["AFC_stepper lane2"]
        self.polls.pop()[1](snapshot)
        self.assertFalse(p._status_current())
        status["AFC"]["lanes"] = {"lane3": {"prep": True, "status": "Ready"}}
        p._poll_afc_status()
        self.polls.pop()[1](snapshot)
        self.assertTrue(p._status_current())
        self.assertEqual([lane.name for lane in p._state.lanes], ["lane3"])


class TestEditFeedback(SettingsFixture):
    def setUp(self):
        super().setUp()
        self.report()
        self.panel._on_lane_selected("lane1")
        self.panel._on_open_edit(None)

    def test_failed_dispatch_never_confirms_or_records_an_edit(self):
        p = self.panel
        p._screen._ws.send_method = p._screen._send_action = lambda *_: False
        initial = p._settings, p._edit_extruder_temp, p._edit_bed_temp
        for handler, args in (
            (p._on_pick_material, ("TPU",)),
            (p._on_pick_runout, (None, "None")),
            (p._on_pick_color, ("#123456", "Blue")),
            (p._on_apply_edit_temps, ()),
            (p._on_pick_material_from_more, ("ASA-CF",)),
        ):
            with self.subTest(handler=handler.__name__):
                if handler == p._on_pick_material_from_more:
                    p._on_open_more_materials("edit")
                p._edit_notice.set_text("")
                handler(p._settings_btn, *args)
                self.assertEqual(p._stack.get_visible_child_name(), "edit")
                self.assertIn("Could not", p._edit_notice.get_text())
                self.assertIn("afc-notice-error", p._edit_notice.get_style_context().classes)
                self.assertEqual((p._settings, p._edit_extruder_temp, p._edit_bed_temp), initial)

    def test_material_waits_for_acceptance_and_ignores_superseded_replies(self):
        p = self.panel
        original = p._settings
        p._on_pick_material(p._settings_btn, "TPU")
        self.assertEqual(p._settings, original)
        self.completions.pop()({"error": {"message": "denied"}})
        self.assertIn("Could not", p._edit_notice.get_text())
        self.assertEqual(p._settings, original)
        p._on_pick_material(p._settings_btn, "ABS")
        old = self.completions.pop()
        p._on_open_more_materials("edit")
        p._on_pick_material_from_more(p._settings_btn, "TPU")
        self.completions.pop()({"result": "ok"})
        old({"result": "ok"})
        self.assertIn("TPU", p._edit_notice.get_text())
        self.assertEqual(load_settings().recent_materials[0], "TPU")
        self.assertEqual((p._edit_extruder_temp, p._edit_bed_temp), (225, 50))
        active = [b.get_children()[0].get_text() for b in p._edit_material_grid.get_children()
                  if "afc-choice-current" in b.get_style_context().classes]
        self.assertEqual(active, ["TPU"])

    def test_edit_reply_cannot_update_a_reopened_page(self):
        p = self.panel
        p._on_pick_color(p._settings_btn, "#123456", "Blue")
        p.back()
        p._on_open_edit(None)
        self.completions.pop()({"result": "ok"})
        self.assertEqual(p._edit_notice.get_text(), "")

    def test_missing_edit_reply_expires_without_retry_or_false_success(self):
        p = self.panel
        p._on_pick_material(p._settings_btn, "TPU")
        with patch("panels.afc_lite.time.monotonic", return_value=10**12):
            p._on_poll_timer()
        self.completions.pop()({"result": "ok"})
        self.assertIn("unconfirmed", p._edit_notice.get_text())
        self.assertFalse(p._settings.recent_materials)
        self.assertEqual(self.sent_gcodes, ["SET_MATERIAL LANE=lane1 MATERIAL=TPU"])

    def test_reply_from_previous_socket_cannot_confirm_edit(self):
        p = self.panel
        p._on_pick_material(p._settings_btn, "TPU")
        p._screen._ws = SimpleNamespace(connected=True, send_method=self.send)
        self.completions.pop()({"result": "ok"})
        p._on_poll_timer()
        self.assertIn("unconfirmed", p._edit_notice.get_text())
        self.assertFalse(p._settings.recent_materials)


class TestSettings(SettingsFixture):
    def test_controls_share_picker_settings_without_sending_commands(self):
        p = self.panel
        self.report()
        self.open_tab("filament")
        self.assertFalse(p._smart_row._visible)
        self.assertFalse(p._filter_btns["RECENT"]._sensitive)
        p._settings = replace(p._settings, recent_spools=(7,), spool_filter="PLA")
        p._render()
        self.assertIn("PLA", p._filter_hdr.get_text())
        p._filter_btns["RECENT"].click()
        p._prompt_btns[False].click()
        self.assertEqual(load_settings().spool_filter, "RECENT")
        self.assertFalse(load_settings().auto_prompt_insert)
        p._printer.spoolman = False
        p._render()
        p._settings_page.show_all()
        self.assertFalse(p._filter_row._visible)
        p._settings_tabs["display"].click()
        p._anim_btns["auto"].click()
        self.assertEqual(load_settings().animations, "auto")
        self.assertEqual(self.sent_gcodes, [])

    def test_standby_persists_in_cfg_and_json_and_invalid_config_is_inert(self):
        p = self.panel
        self.open_tab("nozzle")
        self.assertEqual(p._settings.after_unload, "keep")
        p._unload_btns["standby"].click()
        for _ in range(12):
            p._standby_btns[5].click()
        self.assertEqual(load_settings().standby_temp, 200)
        self.assertFalse(p._standby_btns[5]._sensitive)
        for _ in range(32):
            p._standby_btns[-5].click()
        self.assertEqual(load_settings().standby_temp, 50)
        self.assertFalse(p._standby_btns[-5]._sensitive)
        path = str(Path(self._tmp.name) / "settings.cfg")
        self.assertTrue(save_settings(p._settings, path))
        self.assertEqual(load_settings(path), p._settings)
        for mode, temp in (("standby", "-1"), ("standby", "350"), ("standby", "bad"), ("typo", "100")):
            Path(path).write_text(f"[afc_touch]\nafter_unload={mode}\nstandby_temp={temp}\n")
            self.assertEqual(load_settings(path).after_unload, "keep")
        self.assertEqual(self.sent_gcodes, [])


class TestSmartMode(SettingsFixture):
    def smart(self, value, enabled=True, **extra):
        self.report(**{TOOLHEAD_SWITCH: {"smart": value, "enabled": enabled}}, **extra)

    def test_only_explicit_standalone_smart_capability(self):
        p = self.panel
        self.assertIn("smart", self.polls[-1][0][TOOLHEAD_SWITCH])
        p._printer.data[TOOLHEAD_SWITCH] = {"smart": True, "enabled": True}
        self.open_tab("filament")
        for sensor in ({}, None, {"enabled": True}, {"smart": 1}, {"smart": "False"}):
            self.report(**{TOOLHEAD_SWITCH: sensor,
                           "filament_switch_sensor extruder_tool_start": {"smart": True, "enabled": True}})
            p._settings_page.show_all()
            self.assertFalse(p._smart_row._visible)
            p._smart_btns[True].click()
            p._smart_btns[True].click()
        self.assertFalse(self.sent_gcodes)

    def test_both_directions_need_two_taps_and_a_new_report(self):
        p = self.panel
        self.smart(False)
        self.open_tab("filament")
        initial = p._settings
        for target in (True, False):
            btn = p._smart_btns[target]
            self.assertTrue(btn._sensitive)
            p._poll_afc_status()
            old = self.polls.pop()[1]
            btn.click()
            self.assertEqual(btn.get_children()[0].get_text(), "Tap Again")
            btn.click()
            btn.click()
            self.assertIs(p._smart_target, target)
            self.assertIs(p._smart_mode(), not target)
            old(self.snapshot(**{TOOLHEAD_SWITCH: {"smart": target, "enabled": True}}))
            self.assertIs(p._smart_target, target)
            p.process_update("notify_status_update", {TOOLHEAD_SWITCH: {"smart": target}})
            self.assertIs(p._smart_target, target)
            self.assertFalse(btn._sensitive)
            p._poll_afc_status()
            self.smart(target)
            self.assertIsNone(p._smart_target)
            self.assertIn("afc-choice-current", btn.get_style_context().classes)
        self.assertEqual(p._settings, initial)
        self.assertEqual(self.sent_gcodes, [
            "SET_FILAMENT_SENSOR SENSOR=toolhead_sensor SMART=1",
            "SET_FILAMENT_SENSOR SENSOR=toolhead_sensor SMART=0",
        ])

    def test_confirmation_is_cancelled_on_tab_change_timeout_and_lost_status(self):
        p = self.panel
        self.smart(False)
        self.open_tab("filament")
        btn = p._smart_btns[True]
        btn.click()
        p._settings_tabs["display"].click()
        p._settings_tabs["filament"].click()
        btn.click()
        p._on_confirmation_timeout()
        btn.click()
        self.report()
        self.assertFalse(btn._sensitive)
        self.smart(False)
        btn.click()
        p._last_poll -= 10
        btn.click()
        self.assertFalse(self.sent_gcodes)

    def test_smart_guards_and_failed_send(self):
        p = self.panel
        self.open_tab("filament")
        btn = p._smart_btns[True]
        for case in ({"enabled": False}, {"print_stats": {"state": "paused"}},
                     {"pause_resume": {"is_paused": True}}, {"virtual_sdcard": {"is_active": True}},
                     {"AFC": {"current_state": "Loading"}}, {"AFC": {"error_state": True}}):
            self.smart(False, **case)
            self.assertFalse(btn._sensitive)
            btn.click()
            btn.click()
        self.smart(False)
        # Active SD printing returns the panel to the overview.
        self.assertEqual(p._stack.get_visible_child_name(), "overview")
        self.open_tab("filament")
        btn.click()
        p._printer.data["print_stats"]["state"] = "printing"
        btn.click()
        self.assertFalse(self.sent_gcodes)
        p._printer.data["print_stats"]["state"] = "standby"
        p._screen._send_action = lambda *_: False
        btn.click()
        btn.click()
        self.assertIsNone(p._smart_target)
        self.assertIn("Could not", p._smart_hint.get_text())

    def test_smart_timeout_never_retries_and_late_update_wins(self):
        p = self.panel
        self.smart(True)
        self.open_tab("filament")
        p._smart_btns[False].click()
        p._smart_btns[False].click()
        self.smart(True)
        p._smart_deadline = 0
        p._on_poll_timer()
        self.assertIn("unconfirmed", p._smart_hint.get_text())
        self.assertTrue(p._smart_mode())
        self.smart(False)
        self.assertFalse(p._smart_mode())
        self.assertNotIn("unconfirmed", p._smart_hint.get_text())
        self.assertEqual(len(self.sent_gcodes), 1)


class TestManualUnload(SettingsFixture):
    def setUp(self):
        super().setUp()
        # A deliberately incomplete lane report followed by a complete one
        # should not start an unrelated insert prompt in these tests.
        self.panel._on_set_auto_prompt(False)

    def unload(self, mode, detail=False):
        p = self.panel
        self.open_tab("nozzle")
        p._unload_btns[mode].click()
        p._on_settings_back(None)
        if detail:
            p._on_lane_selected("lane2")
        btn = p._primary_action_btn if detail else p._quick_action_btn
        btn.click()
        self.assertEqual(self.sent_gcodes, [])
        btn.click()
        self.assertEqual(self.sent_gcodes, ["TOOL_UNLOAD"])

    def test_default_preserves_afc_behavior(self):
        self.report()
        self.unload("keep")
        self.report(False)
        self.assertFalse(self.completions)
        self.assertEqual(self.sent_gcodes, ["TOOL_UNLOAD"])

    def test_off_only_after_success_and_a_fresh_empty_report(self):
        p = self.panel
        self.report()
        self.unload("off")
        self.report(False)
        p._poll_afc_status()
        old = self.polls.pop()[1]
        done = self.completions.pop()
        done({"result": "ok"})
        old(self.snapshot(False))
        self.assertEqual(self.sent_gcodes, ["TOOL_UNLOAD"])
        self.report(False, **{"AFC_stepper lane2": {"status": None, "tool_loaded": False, "prep": True}})
        done({"result": "ok"})
        self.report(False)
        self.assertEqual(self.sent_gcodes, ["TOOL_UNLOAD", "SET_HEATER_TEMPERATURE HEATER=extruder TARGET=0"])

    def test_detail_standby_waits_for_idle_even_during_unload(self):
        self.report()
        self.unload("standby", detail=True)
        self.report(AFC={"current_state": "Unloading", "current_load": "lane2"})
        self.completions.pop()({"result": "ok"})
        self.report(False)
        self.assertEqual(self.sent_gcodes, ["TOOL_UNLOAD", "SET_HEATER_TEMPERATURE HEATER=extruder TARGET=150"])

    def test_last_load_uses_observed_target_not_later_preheat(self):
        self.report(False)
        self.report(True, 205)
        self.report(True, 240)
        self.unload("last")
        self.completions.pop()({"result": "ok"})
        self.report(False, 240)
        self.assertEqual(self.sent_gcodes[-1], "SET_HEATER_TEMPERATURE HEATER=extruder TARGET=205")

    def test_last_load_unknown_or_already_lower_never_reheats(self):
        self.report()
        self.unload("last")
        self.assertFalse(self.completions)
        self.report(False)
        self.sent_gcodes.clear()
        self.panel._last_motion_gcode_ts = 0
        self.report(True, 205)
        self.unload("last")
        self.completions.pop()({"result": "ok"})
        self.report(False, 0)
        self.assertEqual(self.sent_gcodes, ["TOOL_UNLOAD"])

    def test_no_secondary_command_for_invalid_or_unsafe_results(self):
        for changes in (
            {"target": 0}, {"target": 120}, {"target": 150}, {"target": None}, {"target": float("nan")},
            {"extruder": {"temperature": 110, "target": 210}}, {"extruder": {}}, {"loaded": True},
            {"print_stats": {"state": "printing"}}, {"print_stats": {"state": "paused"}},
            {"pause_resume": {"is_paused": True}}, {"pause_resume": {}}, {"virtual_sdcard": {"is_active": True}},
            {"toolhead": {"extruder": "extruder1"}}, {"AFC_extruder extruder": {"tool_start_status": True}},
            {TOOLHEAD_SWITCH: {"enabled": True, "filament_detected": True}}, {"AFC_stepper lane2": {}},
            {"AFC": {"current_state": "Idle"}}, {"AFC": {"current_state": "Loading", "current_load": None}},
            {"AFC": {"current_state": "Idle", "error_state": True, "current_load": None}},
            {"AFC": {"current_state": "Idle", "bypass_state": True, "current_load": None}},
        ):
            with self.subTest(changes=changes):
                self.sent_gcodes.clear()
                self.panel._last_motion_gcode_ts = 0
                self.report()
                self.unload("standby")
                self.completions.pop()({"result": "ok"})
                self.report(**{"loaded": False, **changes})
                self.report(False)
                self.assertEqual(self.sent_gcodes, ["TOOL_UNLOAD"])

    def test_new_heater_target_wins_over_outstanding_query(self):
        self.report()
        self.unload("standby")
        self.completions.pop()({"result": "ok"})
        self.panel.process_update("notify_status_update", {"extruder": {"target": 0}})
        self.report(False)
        self.assertEqual(self.sent_gcodes, ["TOOL_UNLOAD"])

    def test_spool_edit_does_not_cancel_cooling(self):
        p = self.panel
        self.report()
        self.unload("off")
        done = self.completions.pop()
        self.report(False)
        p._on_lane_selected("lane1")
        p._on_open_edit(None)
        p._on_pick_material(p._settings_btn, "PLA")
        done({"result": "ok"})
        self.report(False)
        self.assertEqual(self.sent_gcodes, [
            "TOOL_UNLOAD", "SET_MATERIAL LANE=lane1 MATERIAL=PLA",
            "SET_HEATER_TEMPERATURE HEATER=extruder TARGET=0",
        ])

    def test_new_preheat_supersedes_pending_cooling(self):
        p = self.panel
        self.report()
        self.unload("off")
        self.report(False)
        p._on_lane_selected("lane1")
        p._on_preheat_clicked(p._settings_btn)
        self.completions.pop()({"result": "ok"})
        self.report(False)
        self.assertEqual(len(self.sent_gcodes), 2)
        self.assertNotIn("TARGET=0", self.sent_gcodes[-1])

    def test_spoolman_background_sync_does_not_discard_pending_cooling(self):
        p = self.panel
        self.report()
        self.unload("off")
        self.report(False, **{"AFC_stepper lane1": {"prep": True, "spool_id": 7, "material": ""}})
        with patch.object(p, "_fetch_spoolman_spools"):
            p._resync_incomplete_spool_lanes(force=True)
        self.completions.pop()({"result": "ok"})
        self.report(False)
        self.assertEqual(self.sent_gcodes, [
            "TOOL_UNLOAD", "SET_SPOOL_ID LANE=lane1 SPOOL_ID=7",
            "SET_HEATER_TEMPERATURE HEATER=extruder TARGET=0",
        ])

    def test_refresh_honors_changed_cooling_preference(self):
        p = self.panel
        self.report()
        self.unload("off")
        self.completions.pop()({"result": "ok"})
        save_settings(replace(p._settings, after_unload="keep"))
        with patch.object(p, "_refresh_moonraker_connection", side_effect=p._poll_afc_status):
            p._refresh_btn.click()
        with patch.object(p, "_fetch_spoolman_spools"):
            self.report(False)
        self.assertEqual(self.sent_gcodes, ["TOOL_UNLOAD"])

    def test_a_new_socket_cannot_finish_a_previous_unload(self):
        self.report()
        self.unload("off")
        self.panel._screen._ws = SimpleNamespace(connected=True, send_method=self.send)
        self.completions.pop()({"result": "ok"})
        self.report(False)
        self.assertEqual(self.sent_gcodes, ["TOOL_UNLOAD"])

    def test_abandoned_commands_cannot_cool_a_later_unload(self):
        p = self.panel
        for reason in ("rejected", "pause", "timeout", "deactivate", "poll failed", "target changed"):
            with self.subTest(reason=reason):
                p.deactivate()
                p.activate()
                p._last_motion_gcode_ts = 0
                self.sent_gcodes.clear()
                self.report()
                self.unload("off")
                done = self.completions.pop()
                if reason == "pause":
                    p.process_update("notify_status_update", {"print_stats": {"state": "paused"}})
                    p.process_update("notify_status_update", {"print_stats": {"state": "standby"}})
                if reason == "timeout":
                    p._unload_request.deadline = 0
                if reason == "deactivate":
                    p.deactivate()
                    p.activate()
                if reason == "target changed":
                    p._on_set_after_unload("standby")
                done({"error": "failed"} if reason == "rejected" else {"result": "ok"})
                if reason == "poll failed":
                    self.polls.pop()[1](None)
                self.report(False)
                self.assertEqual(self.sent_gcodes, ["TOOL_UNLOAD"])
