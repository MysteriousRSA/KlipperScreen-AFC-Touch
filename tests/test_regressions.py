"""User-visible regressions from the AFC Touch repository review."""

from types import SimpleNamespace
from unittest.mock import patch

from test_accessibility_and_panel import PanelFixture


class TestLaneAlignment(PanelFixture):
    def test_optional_weight_and_different_badges_share_row_heights(self):
        p = self.panel
        p._printer.data["AFC_stepper lane1"]["weight"] = 840
        p._on_root_size_allocate(p._root, SimpleNamespace(width=716, height=444))
        p._sync_from_printer()
        first, second = p._cards["lane1"], p._cards["lane2"]
        self.assertTrue(first.weight_label._visible)
        self.assertFalse(second.weight_label._visible)
        self.assertIs(first.meta_line._size_group, second.meta_line._size_group)
        self.assertIs(first.status_badge._size_group, second.status_badge._size_group)
        self.assertIsNot(first.meta_line._size_group, first.status_badge._size_group)


class TestGuards(PanelFixture):
    def test_legacy_edit_dispatch_failure_is_visible(self):
        p = self.panel
        p._on_lane_selected("lane1")
        p._on_open_edit(None)
        p._screen._send_action = lambda *_: False
        p._on_pick_material(p._settings_btn, "PETG")
        self.assertIn("Could not", p._edit_notice.get_text())
        self.assertFalse(p._settings.recent_materials)

    def test_quick_icon_follows_the_active_action(self):
        p = self.panel
        quick = p._quick_action_btn
        p._printer.data["AFC"].update(current_load=None)
        p._printer.data["AFC_stepper lane2"].update(tool_loaded=False, status="Ready")
        p._sync_from_printer()
        # Idle unloaded overview hides the quick action button (Prep lives in Tools -> Utilities).
        self.assertFalse(quick._visible)
        self.assertEqual(quick.get_text(), "")
        self.assertIsNone(quick._image)
        self.assertIsNone(quick._tooltip)
        quick.click()
        self.assertEqual(self.sent_gcodes, [])

        p._printer.data["AFC"].update(current_load="lane2")
        p._printer.data["AFC_stepper lane2"].update(tool_loaded=True, status="Tooled")
        p._sync_from_printer()
        self.assertTrue(quick._visible)
        self.assertEqual(quick._image.kind, "unload")
        self.assertEqual(quick._tooltip, "Unload Toolhead")
        self.assertEqual(quick.get_text(), "")
        self.assertEqual(quick._accessible_name, "Unload")

    def test_unload_icon_confirms_in_place_and_returns_on_timeout(self):
        p = self.panel
        quick = p._quick_action_btn
        self.assertEqual(quick._image.kind, "unload")
        self.assertEqual(quick._image._size, p._bypass_icon._size)
        quick.click()
        self.assertEqual(self.sent_gcodes, [])
        self.assertEqual(p._header_label.get_text(), "Unload Lane 2?")
        self.assertIsNone(quick._image)
        self.assertIsNone(quick._tooltip)
        self.assertEqual(quick.get_text(), "Tap Again")
        p._on_confirmation_timeout()
        self.assertEqual(quick._image.kind, "unload")
        self.assertEqual(quick._accessible_name, "Unload")
        self.assertEqual(self.sent_gcodes, [])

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


class TestVirtualBypass(PanelFixture):
    sensor = "filament_switch_sensor virtual_bypass"
    physical = "filament_switch_sensor bypass"
    enable = "SET_FILAMENT_SENSOR SENSOR=virtual_bypass ENABLE=1"
    disable = "SET_FILAMENT_SENSOR SENSOR=virtual_bypass ENABLE=0"

    def setUp(self):
        super().setUp()
        p = self.panel
        p.deactivate()
        p._printer.spoolman = False
        p._printer.data["AFC"].update(current_load=None, bypass_state=False)
        p._printer.data["AFC_stepper lane2"].update(tool_loaded=False, status="Ready")
        self.queries = []
        p._screen._ws = SimpleNamespace(connected=True, send_method=self.send)
        p.activate()

    def send(self, method, params, callback):
        if method == "printer.gcode.script":
            self.sent_gcodes.append(params["script"])
            callback({"result": "ok"})
            return True
        self.assertEqual(method, "printer.objects.query")
        self.queries.append((params["objects"], callback))
        return True

    def report(self, active=False, **extra):
        if not self.queries:
            self.panel._poll_afc_status()
        _, receive = self.queries.pop()
        data = dict(self.panel._printer.data)
        data["AFC"] = dict(data["AFC"], bypass_state=active)
        data[self.sensor] = {"enabled": active}
        data[self.physical] = {}
        data.update(extra)
        receive({"result": {"status": data}})

    def test_sd_activity_between_taps_cancels_bypass_confirmation(self):
        p = self.panel
        self.report()
        p._bypass_btn.click()
        p.process_update("notify_status_update", {"virtual_sdcard": {"is_active": True}})
        self.assertFalse(p._bypass_btn._sensitive)
        p._bypass_btn.click()
        self.report(virtual_sdcard={"is_active": False})
        p._bypass_btn.click()
        self.assertEqual(self.sent_gcodes, [])
        p._bypass_btn.click()
        self.assertEqual(self.sent_gcodes, ["SET_FILAMENT_SENSOR SENSOR=virtual_bypass ENABLE=1"])

    def test_round_trip_waits_for_new_poll_and_only_sends_switch(self):
        p = self.panel
        self.assertIn(self.sensor, self.queries[-1][0])
        self.assertIn(self.physical, self.queries[-1][0])
        self.report()
        self.assertTrue(p._bypass_btn._sensitive)
        self.assertEqual(p._bypass_btn.get_text(), "")
        self.assertEqual(p._bypass_btn._image.kind, "bypass")
        self.assertEqual(p._bypass_btn._accessible_name, "Bypass Off")
        p._poll_afc_status()
        _, old = self.queries.pop()
        p._bypass_btn.click()
        self.assertEqual(self.sent_gcodes, [])
        self.assertEqual(p._header_label.get_text(), "Enable bypass?")
        self.assertEqual(p._bypass_btn.get_text(), "Tap Again")
        self.assertFalse(p._quick_action_btn._visible)
        p._quick_action_btn.click()
        self.assertEqual(self.sent_gcodes, [])
        p._bypass_btn.click()
        self.assertEqual(self.sent_gcodes, [self.enable])
        p._bypass_btn.click()
        p._quick_action_btn.click()
        old({"result": {"status": dict(p._printer.data, AFC={"bypass_state": True},
                                      **{self.sensor: {"enabled": True}})}})
        self.assertFalse(p._bypass_btn._sensitive)
        self.report()
        self.assertFalse(p._quick_action_btn._sensitive)
        self.report(True, **{self.sensor: {"enabled": False}})
        self.assertFalse(p._bypass_btn._sensitive)
        self.report(True)
        self.assertEqual(p._bypass_btn._accessible_name, "Bypass On")
        self.assertEqual(p._bypass_btn._image.kind, "bypass")
        self.assertEqual(p._header_label.get_text(), "Bypass On")
        self.assertTrue(p._bypass_btn._sensitive)
        p._quick_action_btn.click()
        p._on_lane_selected("lane1")
        self.assertEqual(p._stack.get_visible_child_name(), "overview")
        self.assertTrue(p._bypass_banner._visible)
        p._bypass_banner.click()
        self.report(True)
        self.assertFalse(p._bypass_banner._visible)
        p._on_lane_selected("lane1")
        self.assertEqual(p._stack.get_visible_child_name(), "detail")
        self.assertTrue(p._edit_trigger_btn._sensitive)
        p._preheat_btn.click()
        p._preheat_bed_btn.click()
        for btn in (p._primary_action_btn, p._secondary_action_btn):
            self.assertFalse(btn._sensitive)
            btn.click()
            btn.click()
        p.back()
        p._bypass_btn.click()
        self.assertIn("Remove", p._header_label.get_text())
        self.assertIsNone(p._bypass_btn._image)
        self.assertEqual(self.sent_gcodes, [self.enable])
        p._bypass_btn.click()
        self.report(True)
        self.assertFalse(p._quick_action_btn._sensitive)
        self.report()
        self.assertFalse(p._quick_action_btn._visible)
        self.assertEqual(self.sent_gcodes, [self.enable, self.disable])
        self.report(True)
        self.assertTrue(p._bypass_banner._visible)

    def test_enable_confirmation_expires_and_cancels_on_navigation_or_changed_status(self):
        p = self.panel
        self.report()
        p._bypass_btn.click()
        p._on_confirmation_timeout()
        self.assertEqual(p._bypass_btn._image.kind, "bypass")
        self.assertFalse(p._quick_action_btn._visible)
        p._bypass_btn.click()
        p._on_lane_selected("lane1")
        p.back()
        p._bypass_btn.click()
        self.report(**{self.physical: {"enabled": True, "filament_detected": False}})
        self.report()
        p._bypass_btn.click()
        self.report(print_stats={"state": "printing"})
        self.report()
        p._bypass_btn.click()
        with patch("panels.afc_lite.time.monotonic", return_value=p._confirm_until + 0.1):
            p._bypass_btn.click()
        self.assertEqual(p._bypass_btn.get_text(), "Tap Again")
        self.assertEqual(self.sent_gcodes, [])

    def test_physical_missing_and_malformed_switch_are_read_only(self):
        p = self.panel
        for value in ({}, {"filament_detected": True}, {"enabled": "false"}):
            self.report(**{self.sensor: value})
            p._bypass_btn.click()
        self.report(True, **{self.physical: {"enabled": True, "filament_detected": True}})
        self.assertFalse(p._bypass_btn._visible)
        self.assertIn("Bypass", p._header_label.get_text())
        p._bypass_btn.click()
        p._quick_action_btn.click()
        self.assertEqual(self.sent_gcodes, [])

    def test_spool_edits_and_external_switch_updates(self):
        p = self.panel
        self.report(True)
        p._bypass_banner.click()
        p._printer.spoolman = True
        p._on_lane_selected("lane1")
        self.assertTrue(p._spool_trigger_btn._sensitive)
        p._edit_trigger_btn.click()
        p._on_pick_material(p._edit_material_grid.get_children()[0], "ABS")
        self.assertEqual(self.sent_gcodes, ["SET_MATERIAL LANE=lane1 MATERIAL=ABS"])
        p.back()
        p.back()
        p._bypass_btn.click()
        self.assertEqual(p._bypass_btn.get_text(), "Use AFC")
        p.process_update("notify_status_update", {self.sensor: {"enabled": False}})
        self.assertFalse(p._bypass_btn._sensitive)
        p._quick_action_btn.click()
        self.report()
        self.assertEqual(p._bypass_btn._accessible_name, "Bypass Off")
        self.assertFalse(p._quick_action_btn._visible)
        self.report(True)
        p._bypass_btn.click()
        self.assertEqual(p._bypass_btn.get_text(), "Use AFC")
        self.assertEqual(len(self.sent_gcodes), 1)

    def test_missing_or_partial_status_never_reuses_cached_switch(self):
        p = self.panel
        self.report()
        p._bypass_btn.click()
        p._bypass_btn.click()
        p.process_update("notify_status_update", {self.sensor: {"enabled": True}, "AFC": {"bypass_state": True}})
        self.assertFalse(p._bypass_banner._visible)
        self.assertFalse(p._bypass_btn._sensitive)
        self.queries.clear()
        self.report(True, **{self.sensor: {}})
        self.assertFalse(p._bypass_banner._visible)
        self.report(True, AFC={"bypass_state": True})
        self.assertFalse(p._bypass_btn._sensitive)
        self.report(True)
        self.assertTrue(p._bypass_banner._visible)
        self.report(False, **{self.sensor: {}})
        p._bypass_btn.click()
        p._quick_action_btn.click()
        self.assertEqual(self.sent_gcodes, [self.enable])
        self.report()
        self.assertFalse(p._quick_action_btn._visible)

    def test_bypass_banner_stacks_on_narrow_screens_and_only_dismisses(self):
        p = self.panel
        self.report(True)
        banner = p._bypass_banner
        self.assertTrue(banner._visible)
        self.assertEqual(banner._accessible_name, "BYPASS ACTIVE Edit spools")
        self.assertEqual(p._bypass_content.get_orientation(), 0)  # Horizontal
        p._on_root_size_allocate(p._root, SimpleNamespace(width=320, height=395))
        self.report(True)
        self.assertEqual(p._bypass_content.get_orientation(), 1)  # Vertical
        self.assertTrue(banner._visible)
        banner.click()
        self.assertFalse(banner._visible)
        self.assertTrue(p._state.bypass_active)
        self.assertEqual(self.sent_gcodes, [])

    def test_narrow_bypass_header_stays_horizontal_and_restores_pager(self):
        p = self.panel
        for i in range(3, 9):
            p._printer.data[f"AFC_stepper lane{i}"] = {"status": "Ready"}
        p._on_root_size_allocate(p._root, SimpleNamespace(width=278, height=214))
        self.report()
        self.assertEqual(p._overview_header.get_orientation(), 0)  # Gtk.Orientation.HORIZONTAL
        self.assertFalse(p._header_dot._visible)
        self.assertTrue(p._pager_box._visible)
        p._bypass_btn.click()
        self.assertFalse(p._pager_box._visible)
        self.assertEqual(p._header_label.get_text(), "Bypass?")
        p._bypass_btn.click()
        self.assertEqual(self.sent_gcodes, [self.enable])
        self.report(True)
        self.assertTrue(p._pager_box._visible)
        p._bypass_btn.click()
        self.assertEqual(p._header_label.get_text(), "Path clear?")
        self.assertFalse(p._pager_box._visible)
        p._bypass_btn.click()
        self.report(False)
        self.assertTrue(p._pager_box._visible)
        self.assertEqual(p._bypass_btn._image.kind, "bypass")

    def test_unload_prompt_borrows_disabled_arrow_space_on_a_narrow_screen(self):
        p = self.panel
        p._on_root_size_allocate(p._root, SimpleNamespace(width=308, height=408))
        self.report(AFC={"current_load": "lane2", "bypass_state": False})
        self.assertTrue(p._bypass_btn._visible)
        self.assertFalse(p._bypass_btn._sensitive)
        p._quick_action_btn.click()
        self.assertFalse(p._bypass_btn._visible)
        self.assertEqual(p._header_label.get_text(), "Unload\nL2?")
        p._on_confirmation_timeout()
        self.assertTrue(p._bypass_btn._visible)
        self.assertFalse(p._bypass_btn._sensitive)
        self.assertEqual(p._quick_action_btn._image.kind, "unload")
        self.assertEqual(self.sent_gcodes, [])

    def test_second_page_shows_print_and_fault_state_even_without_lane_two(self):
        p = self.panel
        for i in range(3, 9):
            p._printer.data[f"AFC_stepper lane{i}"] = {"status": "Ready"}
        p._on_root_size_allocate(p._root, SimpleNamespace(width=320, height=395))
        self.report(AFC={"current_load": "lane2", "bypass_state": False},
                    print_stats={"state": "printing"})
        p._next_btn.click()
        self.assertIn("lane5", p._cards)
        self.assertEqual(p._header_label.get_text().split(), ["Print", "L2"])
        self.assertFalse(p._quick_action_btn._sensitive)
        self.assertFalse(p._bypass_btn._sensitive)
        self.report(AFC={"current_load": "lane2", "bypass_state": False, "error_state": True,
                         "message": "Lane 2 jam — check hub sensor"})
        self.assertEqual(p._header_label.get_text().split(), ["Jam", "L2"])
        self.assertIn("hub sensor", p._header_label._tooltip)
        self.report(AFC={"current_load": None, "bypass_state": False,
                         "current_state": "Loading Lane 3 to toolhead"})
        self.assertEqual(p._header_label.get_text().split(), ["Load", "L3"])
        self.assertEqual(self.sent_gcodes, [])

    def test_narrow_spool_edit_labels_and_unit_names(self):
        p = self.panel
        for i in range(1, 9):
            p._printer.data.setdefault(f"AFC_stepper lane{i}", {})["unit"] = f"Turtle_{1 if i <= 4 else 2}"
        p._on_root_size_allocate(p._root, SimpleNamespace(width=320, height=395))
        self.report(True)
        self.assertEqual(p._layout.unit_position, "title")
        self.assertIn("afc-title-unit", p._cards["lane1"].get_style_context().classes)
        self.assertEqual(p._cards["lane1"].unit_label.get_text(), "Turtle 1")
        p._bypass_banner.click()
        p._next_btn.click()
        self.assertEqual(p._cards["lane5"].unit_label.get_text(), "Turtle 2")
        p._on_lane_selected("lane5")
        self.assertEqual(p._edit_trigger_btn.get_text(), "Edit Details")
        self.assertTrue(p._edit_trigger_btn._sensitive)
        self.assertFalse(p._primary_action_btn._sensitive)

    def test_compact_pager_and_cooldown(self):
        p = self.panel
        data = p._printer.data
        for i in range(3, 9):
            data[f"AFC_stepper lane{i}"] = {"status": "Ready"}
        self.report()
        self.assertEqual(p._next_btn.get_text(), "1/2 ▶")
        self.assertFalse(p._prev_btn._visible)
        p._next_btn.click()
        self.assertIn("lane5", p._cards)
        p._next_btn.click()
        self.assertIn("lane1", p._cards)
        now = p._last_poll + 1
        with patch("panels.afc_lite.time.monotonic", return_value=now):
            p._last_motion_gcode_ts = now
            p._send_gcode(None, "PREP")
            self.report()
            p._bypass_btn.click()
            self.assertFalse(p._bypass_btn._sensitive)
        with patch("panels.afc_lite.time.monotonic", return_value=now + 2):
            self.report()
            self.assertTrue(p._bypass_btn._sensitive)
        self.assertEqual(self.sent_gcodes, ["PREP"])

    def test_dispatch_rechecks_load_print_busy_and_status(self):
        p = self.panel
        self.report(AFC={"current_load": "unknown", "bypass_state": False})
        self.assertFalse(p._bypass_btn._sensitive)
        p._bypass_btn.click()
        self.report(**{"AFC_stepper lane1": {"tool_loaded": True}})
        p._bypass_btn.click()
        self.report()
        for key, change in (("print_stats", {"state": "printing"}), ("AFC", {"current_state": "Loading"}),
                            ("AFC", {"current_load": "lane1"}), (self.physical, {"enabled": True})):
            p._bypass_btn.click()
            with patch.dict(p._printer.data, {key: change}):
                p._bypass_btn.click()
        p._bypass_btn.click()
        with patch("panels.afc_lite.time.monotonic", return_value=10**12):
            p._bypass_btn.click()
        p._bypass_btn.click()
        p._screen._ws.connected = False
        p._bypass_btn.click()
        self.assertEqual(self.sent_gcodes, [])

    def test_failed_dispatch_and_rejection_recover_without_replaying(self):
        p = self.panel
        self.report()
        with patch.object(p._screen, "_send_action", return_value=False):
            p._bypass_btn.click()
            p._bypass_btn.click()
        self.assertIn("failed", p._header_label.get_text())
        p._bypass_btn.click()
        p._bypass_btn.click()
        self.queries.pop()[1]({"error": {"message": "offline"}})
        self.assertFalse(p._bypass_btn._sensitive)
        with patch("panels.afc_lite.time.monotonic", return_value=10**12):
            self.report()
            self.assertIn("unconfirmed", p._header_label.get_text())
            self.assertTrue(p._bypass_btn._sensitive)
        self.report(True)
        self.assertEqual(p._bypass_btn._accessible_name, "Bypass On")
        self.assertEqual(self.sent_gcodes, [self.enable])

    def test_stale_moonraker_message_does_not_disable_bypass(self):
        p = self.panel
        self.report(
            AFC={
                "current_load": None,
                "current_state": "Idle",
                "error_state": False,
                "bypass_state": False,
                "lanes": ["lane1", "lane2"],
                "message": {
                    "type": "error",
                    "message": "Error getting data from moonraker, check AFC.log for more information",
                },
            }
        )
        self.assertFalse(p._state.error_state)
        self.assertTrue(p._bypass_btn._sensitive)
        p._bypass_btn.click()
        p._bypass_btn.click()
        self.assertEqual(self.sent_gcodes, [self.enable])

    def test_stale_host_boot_snapshot_does_not_lock_after_fresh_poll(self):
        p = self.panel
        p._printer.data["AFC"] = {
            "current_state": "Init",
            "current_load": "lane2",
            "bypass_state": True,
            "error_state": True,
        }
        p._printer.data["AFC_stepper lane2"].update(tool_loaded=True, status="Tooled")
        fresh_lane2 = dict(p._printer.data["AFC_stepper lane2"], tool_loaded=False, status="Ready")
        self.report(
            False,
            AFC={
                "current_state": "Idle",
                "current_load": None,
                "bypass_state": False,
                "error_state": False,
                "lanes": ["lane1", "lane2"],
            },
            **{"AFC_stepper lane2": fresh_lane2},
        )
        self.assertFalse(p._actions_locked())
        self.assertTrue(p._bypass_btn._sensitive)
        p._on_lane_selected("lane2")
        self.assertTrue(p._primary_action_btn._sensitive)
        self.assertTrue(p._secondary_action_btn._sensitive)
        self.assertTrue(p._edit_trigger_btn._sensitive)
        self.assertEqual(p._detail_notice.get_text(), "")

        # A genuine post-poll mutation to printer.data must still lock immediately.
        p._printer.data["AFC"] = {"current_state": "Loading"}
        self.assertTrue(p._actions_locked())

    def test_detail_notice_reports_specific_non_busy_lock_reasons(self):
        p = self.panel
        self.report(False)
        p._on_lane_selected("lane1")

        p._bypass_seen = True
        p._bypass_ws = None
        p._render_detail(p._state.get_lane("lane1"))
        self.assertEqual(p._detail_notice.get_text(), "Check bypass status")

        p._bypass_ws = p._screen._ws
        orig_send = p._screen._ws.send_method
        deferred = []

        def hold_gcode(method, params, cb):
            if method == "printer.gcode.script":
                deferred.append(cb)
                return True
            return orig_send(method, params, cb)

        p._screen._ws.send_method = hold_gcode
        self.assertTrue(p._send_gcode(None, "PREP", track=True))
        p._render_detail(p._state.get_lane("lane1"))
        self.assertEqual(p._detail_notice.get_text(), "Waiting for AFC…")
        deferred.pop()({"result": "ok"})
        p._screen._ws.send_method = orig_send

    def test_tracked_command_persists_across_reopen_and_ignores_stale_socket(self):
        p = self.panel
        self.report()
        acks = []

        def send(method, params, cb):
            if method == "printer.gcode.script":
                self.sent_gcodes.append(params["script"])
                acks.append(cb)
                return True
            self.queries.append((params["objects"], cb))
            return True

        old_ws = SimpleNamespace(connected=True, send_method=send)
        p._screen._ws = old_ws
        self.report()
        self.assertTrue(p._send_gcode(None, "PREP", track=True))
        self.assertTrue(p._actions_locked())

        # Reopening on the same socket preserves the in-flight lock and shows waiting status.
        p.deactivate()
        p.activate()
        self.report()
        self.assertTrue(p._actions_locked())
        self.assertIn("Waiting", p._header_label.get_text())

        # Failed reply clears the lock and surfaces feedback.
        acks.pop()({"error": {"message": "boom"}})
        self.assertIsNone(p._afc_command)
        self.assertIn("failed", p._refresh_banner.lower())

        # Starting a new tracked command clears a stale failure banner, and timeout clears lock with notice.
        self.assertTrue(p._send_gcode(None, "PREP", track=True))
        self.assertEqual(p._refresh_banner, "")
        with patch("panels.afc_lite.time.monotonic", return_value=p._afc_command.deadline + 1):
            p._on_poll_timer()
        self.assertIsNone(p._afc_command)
        self.assertIn("timed out", p._refresh_banner.lower())

        # Switching to a new socket clears any pending command from the old socket immediately.
        self.assertTrue(p._send_gcode(None, "PREP", track=True))
        stale_ack = acks.pop()
        p._screen._ws = SimpleNamespace(connected=True, send_method=send)
        self.assertFalse(p._afc_command_active())
        self.assertIsNone(p._afc_command)
        stale_ack({"error": {"message": "stale"}})
        self.assertIsNone(p._afc_command)
        p.deactivate()
        p.activate()
        self.report()
        self.assertFalse(p._actions_locked())

        # Disconnected socket with on_complete returns False cleanly.
        p._screen._ws = None
        self.assertFalse(p._send_gcode(None, "PREP", on_complete=lambda _r: None))

    def test_settings_refresh_button_visible_only_on_narrow_headers(self):
        p = self.panel
        p._on_open_settings(None)
        p._show_settings_tab("display")
        p._on_root_size_allocate(p._root, SimpleNamespace(width=360, height=480))
        p._render_settings_view()
        self.assertTrue(p._settings_refresh._visible)
        self.assertFalse(p._refresh_btn._visible)
        p._settings_refresh.click()
        self.assertEqual(p._settings_refresh.get_children()[0].get_text(), "Refreshing…")
        p._clear_refresh_banner()
        self.assertEqual(p._settings_refresh.get_children()[0].get_text(), "Refresh printer status")
        p._on_root_size_allocate(p._root, SimpleNamespace(width=800, height=480))
        p._render_settings_view()
        self.assertFalse(p._settings_refresh._visible)
        self.assertTrue(p._refresh_btn._visible)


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

    def test_resize_reflows_filtered_picker_without_refetching(self):
        from ks_includes.afc_lite.spoolman_data import SpoolInfo
        p = self.panel
        p._spools = (
            SpoolInfo(7, "Current", material="PLA"),
            SpoolInfo(8, "Other", material="PETG"),
            SpoolInfo(9, "Available", material="PLA"),
        )
        p._spool_trigger_btn.click()
        p._on_select_material_filter("PLA")
        grid = p._spool_list_grid
        with patch.object(p, "_fetch_spoolman_spools") as fetch:
            for width, height, positions in (
                (716, 444, [(0, 0), (1, 0)]),
                (420, 364, [(0, 0), (0, 1)]),
                (320, 395, [(0, 0), (0, 1)]),
            ):
                with self.subTest(width=width), patch.object(grid, "attach", wraps=grid.attach) as attach:
                    p._on_root_size_allocate(p._root, SimpleNamespace(width=width, height=height))
                    self.assertEqual([call.args[1:3] for call in attach.call_args_list], positions)
                    self.assertEqual(p._stack.get_visible_child_name(), "spoolman")
                    self.assertEqual(p._spool_picker_title.get_text(), "Lane 1" if width < 560 else "Spools · Lane 1")
                    self.assertEqual(p._selected_lane, "lane1")
                    self.assertEqual(p._settings.spool_filter, "PLA")
                    self.assertEqual([b._sensitive for b in grid.get_children()], [False, True])
            fetch.assert_not_called()
        self.assertEqual(self.sent_gcodes, [])

    def test_resize_while_spoolman_is_loading_keeps_pending_request(self):
        p = self.panel
        p._spools_loading = True
        p._spool_trigger_btn.click()
        p._on_root_size_allocate(p._root, SimpleNamespace(width=716, height=444))
        self.assertFalse(p._spool_refresh_btn._sensitive)
        self.assertIn("Loading", p._spool_list_grid.get_children()[0].get_text())
        p._on_spoolman_fetch_done(p._session, (), "")
        self.assertTrue(p._spool_refresh_btn._sensitive)
        self.assertEqual(p._spool_list_grid.get_children()[0].get_text(), "No spools found.")
        self.assertEqual(self.sent_gcodes, [])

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


    def test_creation_preserves_temperatures_without_mutating_other_spools(self):
        p = self.panel
        p._printer.data["AFC_stepper lane1"].update(material="PLA", weight=850, extruder_temp=225, bed_temp=65)
        p._sync_from_printer()
        request = self.start_create()
        writes = []

        def proxy(method, path, body=None):
            if method == "GET":
                if path == "/v1/vendor":
                    return [{"id": 5, "name": request.brand}]
                return [{"vendor_id": 5, "id": 77, "material": request.material, "color_hex": request.color_hex,
                         "settings_extruder_temp": 195, "settings_bed_temp": 40}]
            writes.append((method, path, body))
            return {"id": 77 + len(writes)}

        with patch.object(p, "_spoolman_proxy_call", side_effect=proxy):
            p._spoolman_create_worker(request)
        self.assertEqual([(m, path) for m, path, _ in writes], [("POST", "/v1/filament"), ("POST", "/v1/spool")])
        self.assertEqual(writes[0][2]["settings_extruder_temp"], 225)
        self.assertEqual(writes[0][2]["settings_bed_temp"], 65)
        self.assertEqual(writes[1][2]["filament_id"], 78)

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
