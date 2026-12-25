"""AFC maintenance. Only advertised commands and reported lane/tool names are eligible."""

from __future__ import annotations

import re
import time
from dataclasses import dataclass

from gi.repository import Gtk, Pango

from . import afc_data
from .settings import MACRO_SHORTCUTS


def _flag(value):
    return "Yes" if value is True else "No" if value is False else "—"


def path_signals(data, lanes, raw, switches):
    """Report device readings independently of the lane switch table."""
    lines = []
    for lane in lanes:
        d = raw.get(lane.name, {})
        if lane.is_active:
            lines.append(f"Extruder · {d.get('extruder') or '—'}")
            if d.get("buffer"):
                lines.append(f"{d['buffer']} · {d.get('buffer_status') or '—'}")
    for name, obj in sorted(data.items()):
        if not isinstance(obj, dict):
            continue
        device = name.split(" ", 1)[-1]
        if name.startswith("AFC_hub "):
            lines.append(f"Hub {device} · {_flag(obj.get('state'))}")
        elif name.startswith("AFC_buffer "):
            lines.append(f"Buffer {device} · {obj.get('state') or '—'} · Enabled {_flag(obj.get('enabled'))}")
        elif name.startswith("AFC_extruder "):
            parts = [device]
            if "on_shuttle" in obj:
                parts.append("On shuttle" if obj.get("on_shuttle") else "Docked")
            if obj.get("lane_loaded"):
                parts.append(str(obj["lane_loaded"]))
            parts.append(
                f"Start {'(virtual) ' if obj.get('tool_start') == 'virtual' else ''}{_flag(obj.get('tool_start_status'))}"
            )
            parts.append(f"End {_flag(obj.get('tool_end_status'))}")
            lines.append("   ".join(parts))
    for name, obj in sorted(switches.items()):
        if name != afc_data.VIRTUAL_BYPASS:
            label = name.split(" ", 1)[-1].replace("_", " ")
            lines.append(f"{label} · {_flag(obj.get('filament_detected'))}" +
                         (" (disabled)" if obj.get("enabled") is False else ""))
    return "\n".join(lines)


@dataclass
class Request:
    socket: object
    script: str
    deadline: float
    acknowledged: bool = False
    swap: tuple = ()


class Maintenance:
    SECTIONS = {"diagnostics": "Diagnostics", "lane": "Lane control",
                "recovery": "Recovery", "utilities": "Utilities"}

    def __init__(self, panel, menu):
        self.panel = panel
        self.pending = None
        self.needs_poll = False
        self.section = None
        self.lane_name = None
        self.distance = 5
        self._switch_request = None
        self.switch_names = ()
        self.switches = {}
        self.feedback = ""
        self.buttons = {}
        self.menu = {}
        self.layout_key = None
        grid = self._grid()
        for i, (name, label) in enumerate(self.SECTIONS.items()):
            btn = self._button(label, lambda n=name: self.open(n))
            self.menu[name] = btn
            grid.attach(btn, i % 2, i // 2, 1, 1)
        menu.pack_start(grid, False, False, 0)
        self.page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.page.get_style_context().add_class("afc-page")
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.prev_lane = self._button("◀", lambda: self.select(-1))
        self.next_lane = self._button("▶", lambda: self.select(1))
        self.title = panel._make_section_header("")
        for btn in (self.prev_lane, self.next_lane):
            btn.set_hexpand(False)
            btn.set_size_request(48, 40)
        row.pack_start(self.prev_lane, False, False, 0)
        row.pack_start(self.title, True, True, 0)
        row.pack_start(self.next_lane, False, False, 0)
        self.page.pack_start(row, False, False, 0)
        self.scroll = Gtk.ScrolledWindow()
        self.scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.scroll.set_kinetic_scrolling(True)
        self.scroll.set_capture_button_press(True)
        panel._constrain_scrolled_window(self.scroll)
        # Leave room for a wrapped confirmation on short panels.
        self.scroll.set_min_content_height(40)
        self.body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.scroll.add(self.body)
        self.page.pack_start(self.scroll, True, True, 0)
        self.notice = self._label()
        self.page.pack_start(self.notice, False, False, 0)

    @staticmethod
    def _grid():
        grid = Gtk.Grid()
        grid.set_column_homogeneous(True)
        grid.set_row_spacing(6)
        grid.set_column_spacing(6)
        return grid

    @staticmethod
    def _label():
        label = Gtk.Label()
        label.set_xalign(0)
        label.set_line_wrap(True)
        if hasattr(label, "set_line_wrap_mode"):
            label.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        label.get_style_context().add_class("afc-settings-hint")
        return label

    def _button(self, text, callback):
        button = self.panel._make_choice_button(text)
        button.get_style_context().add_class("afc-setting-choice")
        button.connect("clicked", lambda _w: callback())
        return button

    def clear_session(self):
        self.pending = None
        self.needs_poll = False
        self.feedback = ""
        self._switch_request = None
        self.switches = {}
        self.switch_names = ()

    def require_poll(self):
        self.needs_poll = True
        if self.panel._confirmation and self.panel._confirmation[0] == "maintenance":
            self.panel._reset_confirmation()

    def open(self, section):
        p = self.panel
        if (not p._panel_active or p._stack.get_visible_child_name() != "settings"
                or p._settings_stack.get_visible_child_name() != "tools"):
            return
        p._reset_confirmation()
        self.section = section
        self.layout_key = None
        self.feedback = ""
        self.switch_names = ()
        self.switches = {}
        lane = p._state.active_lane or next(iter(p._state.lanes), None)
        self.lane_name = lane.name if lane else None
        self.distance = 5
        p._stack.set_visible_child_name("maintenance")
        self.render()
        if hasattr(self.scroll, "get_vadjustment"):
            self.scroll.get_vadjustment().set_value(0)
        if section == "diagnostics":
            self._discover_switches()

    def _discover_switches(self):
        p = self.panel
        ws, session = getattr(p._screen, "_ws", None), p._session
        request = self._switch_request = object()

        def receive(response, *_):
            if (not p._panel_active or p._session is not session or ws is not getattr(p._screen, "_ws", None)
                    or self._switch_request is not request or not self.diagnosing):
                return
            self._switch_request = None
            result = response.get("result") if isinstance(response, dict) else None
            names = result.get("objects") if isinstance(result, dict) else None
            if isinstance(names, list):
                self.switch_names = tuple(n for n in names if isinstance(n, str)
                                          and n.startswith("filament_switch_sensor "))
                p._poll_afc_status()

        if hasattr(ws, "send_method"):
            try:
                ws.send_method("printer.objects.list", {}, receive)
            except Exception:
                # The regular AFC poll still provides lane and path data.
                self.switch_names = ()

    @property
    def diagnosing(self):
        return self.section == "diagnostics" and self.panel._stack.get_visible_child_name() == "maintenance"

    def add_switch_queries(self, objects):
        """Extend just the AFC query, keeping the dedicated toolhead and bypass fields."""
        if self.diagnosing:
            for key in self.switch_names:
                objects.setdefault(key, ["enabled", "filament_detected"])

    def select(self, delta):
        names = [lane.name for lane in self.panel._state.lanes]
        if names:
            idx = names.index(self.lane_name) if self.lane_name in names else 0
            self.lane_name = names[(idx + delta) % len(names)]
            self.panel._reset_confirmation()
            self.feedback = ""
            self.render()

    def set_distance(self, distance):
        if type(distance) is int and 1 <= distance <= 50:
            self.panel._reset_confirmation()
            self.distance = distance
            self.feedback = ""
            self.render()

    def _maps(self):
        p = self.panel
        afc = p._afc_live_data.get("AFC", {})
        if afc.get("multiple_tool_mapping") or any("," in lane.tool_map for lane in p._state.lanes):
            return ()
        maps = afc.get("maps")
        if not isinstance(maps, list):
            maps = [lane.tool_map for lane in p._state.lanes]
        assigned = [lane.tool_map for lane in p._state.lanes]
        return tuple(dict.fromkeys(m for m in maps if isinstance(m, str)
                                   and re.fullmatch(r"T[0-9]{1,3}", m) and assigned.count(m) == 1))

    def _choices(self, options, columns=2):
        grid = self._grid()
        for i, (key, label) in enumerate(options):
            btn = self._button(label, lambda k=key: self.click(k))
            self.buttons[key] = btn
            grid.attach(btn, i % columns, i // columns, 1, 1)
        self.body.pack_start(grid, False, False, 0)

    def _build_signals(self):
        grid = self._grid()
        self.signals = {}
        for column, text in enumerate(("Lane", "Prep", "Load")):
            label = self.panel._make_section_header(text)
            if column:
                label.set_xalign(0.5)
            grid.attach(label, column, 0, 1, 1)
        for row, lane in enumerate(self.panel._state.lanes, 1):
            name = self._label()
            name.set_text(lane.display_name)
            grid.attach(name, 0, row, 1, 1)
            for column, key in enumerate(("prep", "load"), 1):
                cell = Gtk.Label()
                cell.get_style_context().add_class("afc-signal")
                self.signals[lane.name, key] = cell
                grid.attach(cell, column, row, 1, 1)
        self.body.pack_start(grid, False, False, 0)
        self.readout = self._label()
        self.body.pack_start(self.readout, False, False, 0)

    def _update_signals(self):
        p = self.panel
        fresh = p._status_current() and not self.needs_poll
        data = p._afc_live_data if fresh else {}
        raw = afc_data.extract_raw_lanes(data, data.get("AFC", {}))
        for (name, key), cell in self.signals.items():
            value = raw.get(name, {}).get(key)
            cell.set_text(_flag(value))
            ctx = cell.get_style_context()
            if value is True:
                ctx.add_class("afc-badge-loaded")
            else:
                ctx.remove_class("afc-badge-loaded")
        self.readout.set_text(path_signals(data, p._state.lanes, raw, self.switches) if fresh else "")
        self.notice.set_text("Live signals · — means unavailable" if fresh else "Waiting for printer status…")

    def _populate(self, maps):
        self.buttons = {}
        for child in self.body.get_children():
            self.body.remove(child)
            child.destroy()
        if self.diagnosing:
            self._build_signals()
        elif self.section == "lane":
            self._choices([(str(d), f"{d} mm") for d in (5, 10, 25, 50)], 4)
            self._choices([("feed", "Feed"), ("retract", "Retract")])
            self._choices([("distance", "Custom mm"), ("test", "Test spooler")])
            if maps:
                self.body.pack_start(self.panel._make_section_header("Swap tool mapping"), False, False, 0)
                self._choices([(m, m) for m in maps], min(len(maps), 4))
        elif self.section == "recovery":
            self._choices([("set", "Mark lane loaded"), ("unset", "Clear loaded lane"), ("reset", "Reset AFC")], 1)
            lane = self.panel._state.get_lane(self.lane_name)
            ext = self.panel._state.extruder_for_lane(self.lane_name) if lane else None
            if lane and lane.is_standalone and ext and ext.tool_start_type == "virtual":
                self._choices([("vstart_on", "Filament present"), ("vstart_off", "Filament absent")])
        else:
            self._choices([("led", "AFC LEDs"), ("calibrate", "Calibration"), ("prep", "Prep")])
            cmds = getattr(self.panel._printer, "available_commands", None) or {}
            if "AFC_SET_TOOLHEAD_LED" in cmds:
                self._choices([("tool_led_on", "Tool LED on"), ("tool_led_off", "Tool LED off")])
            shortcuts = self.panel._settings.macro_shortcuts
            self._choices([(name, name.title()) for name in shortcuts if name in MACRO_SHORTCUTS])
        self.body.show_all()

    def _lock_reason(self):
        p = self.panel
        afc = p._afc_live_data.get("AFC", {})
        if self.pending:
            return "Waiting for AFC…"
        if not p._status_current() or p._last_poll is None or self.needs_poll:
            return "Waiting for printer status…"
        host = getattr(p._printer, "data", None) or {}
        live = afc_data.parse_afc_state(host)
        if (p._state.bypass_active or live.bypass_active or (host.get(afc_data.VIRTUAL_BYPASS) or {}).get("enabled")
                or (host.get(afc_data.PHYSICAL_BYPASS) or {}).get("filament_detected")):
            return "Turn bypass off first."
        if ((live.current_load and live.current_load != p._state.current_load)
                or (afc.get("current_load") or None) != p._state.current_load
                or any(
                    lane.is_active and not lane.is_docked_loaded and lane.name != p._state.current_load
                    for lane in p._state.lanes
                )):
            return "Check loaded lane."
        if (p._actions_locked() or not p._job_idle() or p._manual_refresh or p._unload_request
                or p._smart_target is not None or p._spool_changes or p._submission or p._edit_pending
                or p._afc_live_data.get("pause_resume", {}).get("is_paused") is not False
                or p._afc_live_data.get("virtual_sdcard", {}).get("is_active") is not False
                or afc.get("bypass_state") is not False or "current_load" not in afc
                or str(afc.get("current_state")).lower() not in ("idle", "ready", "error")):
            return "Requires fresh idle status."
        if self.section != "recovery" and (afc.get("error_state") is not False or live.error_state
                                           or str(afc["current_state"]).lower() == "error"):
            return "Check AFC in Recovery."
        if p._last_motion_gcode_ts and p._last_poll - p._last_motion_gcode_ts < 1.5:
            return self.feedback or "Waiting for printer status…"
        return ""

    def _toolhead_occupied(self, lane_only=False):
        p = self.panel
        ext = p._state.extruder_for_lane(self.lane_name) if lane_only else None
        ext_key = f"AFC_extruder {ext.name}" if ext else None
        for data in (p._afc_live_data, getattr(p._printer, "data", None) or {}):
            if (data.get(afc_data.TOOLHEAD_SWITCH) or {}).get("filament_detected"):
                return True
            for name, obj in data.items():
                if not (name.startswith("AFC_extruder ") and isinstance(obj, dict)):
                    continue
                if ext_key is not None:
                    if name != ext_key:
                        continue
                elif obj.get("is_standalone") and obj.get("on_shuttle") is False:
                    continue
                if obj.get("tool_start_status") or obj.get("tool_end_status"):
                    return True
        if ext_key is not None:
            return False
        if any(e.is_standalone and not e.on_shuttle for e in p._state.extruders):
            return any(
                (e.tool_start_status or e.tool_end_status)
                for e in p._state.extruders
                if not (e.is_standalone and not e.on_shuttle)
            )
        return bool(p._state.toolhead_sensor)

    def _script(self, key):
        p = self.panel
        lane = p._state.get_lane(self.lane_name)
        afc = p._afc_live_data.get("AFC", {})
        current = p._state.current_load
        if not lane or not re.fullmatch(r"[a-zA-Z0-9_.-]+", lane.name):
            return ""
        name = lane.name
        script = ""
        if self.section == "lane":
            if lane.is_standalone and key in ("feed", "retract", "test"):
                return ""
            if key in ("feed", "retract") and not current and not self._toolhead_occupied(lane_only=True):
                if type(self.distance) is int and 1 <= self.distance <= 50:
                    dist = self.distance if key == "feed" else -self.distance
                    script = f"LANE_MOVE LANE={name} DISTANCE={dist}"
            elif key == "test" and not current and not self._toolhead_occupied(lane_only=True):
                script = f"TEST LANE={name}"
            elif key.startswith("T") and key != lane.tool_map and lane.tool_map in self._maps() and key in self._maps():
                script = f"SET_MAP LANE={name} MAP={key}"
        elif self.section == "recovery":
            if key == "set" and not current and lane.load_sensor:
                script = f"SET_LANE_LOADED LANE={name}"
            elif key == "unset" and current == name:
                script = "UNSET_LANE_LOADED"
            elif key in ("vstart_on", "vstart_off") and lane.is_standalone:
                ext = p._state.extruder_for_lane(name)
                if ext and ext.tool_start_type == "virtual":
                    want = key == "vstart_on"
                    if ext.tool_start_status is not want:
                        try:
                            script = afc_data.gcode_virtual_tool_start(ext.name, want)
                        except ValueError:
                            script = ""
            elif key == "reset" and p._state.error_state and not current:
                script = afc_data.gcode_reset()
        elif self.section == "utilities":
            if key == "led" and isinstance(afc.get("led_state"), bool):
                script = "TURN_OFF_AFC_LED" if afc["led_state"] else "TURN_ON_AFC_LED"
            elif key in ("tool_led_on", "tool_led_off") and lane.tool_map:
                try:
                    script = afc_data.gcode_set_toolhead_led(lane.tool_map, key == "tool_led_on")
                except ValueError:
                    script = ""
            elif key == "calibrate" and not current and not self._toolhead_occupied():
                script = "AFC_CALIBRATION"
            elif key == "prep" and not current and not self._toolhead_occupied():
                script = afc_data.gcode_prep()
            elif key in p._settings.macro_shortcuts:
                script = MACRO_SHORTCUTS.get(key, "")
        commands = getattr(p._printer, "available_commands", None) or {}
        return script if script and script.split()[0] in commands else ""

    def render(self):
        p = self.panel
        if p._stack.get_visible_child_name() != "maintenance":
            return
        lane = p._state.get_lane(self.lane_name)
        maps = self._maps() if self.section == "lane" else ()
        layout = (self.section, maps, p._settings.macro_shortcuts)
        if self.section == "recovery":
            ext = p._state.extruder_for_lane(self.lane_name) if lane else None
            layout += (
                self.lane_name,
                bool(lane and lane.is_standalone),
                ext.tool_start_type if ext else "",
            )
        elif self.section == "utilities":
            cmds = getattr(p._printer, "available_commands", None) or {}
            layout += ("AFC_SET_TOOLHEAD_LED" in cmds,)
        if self.diagnosing:
            layout += (tuple((l.name, l.display_name) for l in p._state.lanes),)
        if layout != self.layout_key:
            self.layout_key = layout
            self._populate(maps)
        select = self.section in ("lane", "recovery")
        for b in (self.prev_lane, self.next_lane):
            p._set_visible(b, select)
            b.set_sensitive(len(p._state.lanes) > 1 and not self.pending)
        title = self.SECTIONS[self.section]
        if select:
            title = f"{lane.display_name} · {lane.tool_map or 'Unmapped'}" if lane else "Select a lane"
        self.title.set_text(title)
        if self.diagnosing:
            self._update_signals()
            return
        reason = self._lock_reason()
        if reason:
            p._reset_confirmation()
        narrow = p._layout.panel_width < 360
        hint = {"lane": ("Unload before moving." if p._state.current_load or self._toolhead_occupied(lane_only=True)
                         else "Distance in mm"),
                "recovery": "Verify filament path first.",
                "utilities": "Tap twice to run."}[self.section]
        if self.section == "lane":
            for d in ("5", "10", "25", "50"):
                self.buttons[d].get_children()[0].set_text(d if narrow else f"{d} mm")
            self.buttons["feed"].get_children()[0].set_text(f"Feed {self.distance} mm")
            self.buttons["retract"].get_children()[0].set_text(f"Retract {self.distance}" + ("" if narrow else " mm"))
        if self.section == "utilities":
            state = p._afc_live_data.get("AFC", {}).get("led_state")
            self.buttons["led"].get_children()[0].set_text("LEDs off" if state is True else
                                                         "LEDs on" if state is False else "No LED status")
        armed = None
        for key, btn in self.buttons.items():
            if key.isdigit() or key == "distance":
                btn.set_sensitive(not self.pending)
                continue
            script = self._script(key)
            btn.set_sensitive(bool(script) and not reason)
            if script and p._confirmation == ("maintenance", script, self.lane_name):
                armed = key
        if p._confirmation and not armed:
            p._reset_confirmation()
        selected = armed or (str(self.distance) if self.section == "lane" else None)
        p._mark_choice(self.buttons, selected)
        if armed:
            warning = {"set": "Engage motor and select lane", "unset": "Clear lane (selector may move)",
                       "test": "Spin spooler", "calibrate": "Open calibration",
                       "prep": "Run AFC startup prep"}.get(armed)
            if armed in maps:
                warning = (
                    f"Assign {armed} to {lane.display_name}"
                    if p._state.multiple_tool_mapping
                    else f"Swap {lane.tool_map} with {armed}"
                )
            if armed in MACRO_SHORTCUTS:
                warning = "Macro may move or heat"
            label = warning or self.buttons[armed].get_children()[0].get_text()
            hint = f"{label}? Tap again."
        self.notice.set_text(hint if armed else reason or self.feedback or hint)

    def click(self, key):
        p = self.panel
        if p._stack.get_visible_child_name() != "maintenance" or key not in self.buttons or self.pending:
            return
        if key.isdigit():
            self.set_distance(int(key))
            return
        if key == "distance":
            p._open_value("distance", "maintenance")
            return
        script = self._script(key)
        if not script or self._lock_reason():
            p._reset_confirmation()
            self.render()
            return
        self.feedback = ""
        if not p._confirmed("maintenance", script, self.lane_name):
            return
        p._reset_confirmation()
        request = Request(p._poll_ws, script, time.monotonic() + 120)
        if script.startswith("SET_MAP ") and not p._state.multiple_tool_mapping:
            partner = next((l for l in p._state.lanes if l.tool_map == key), None)
            if partner is not None:
                request.swap = (partner.name, p._state.get_lane(self.lane_name).tool_map)

        # Use the normal dispatch guard. A transport may reply before it returns
        # the send result, so hold that reply until we know the request was sent.
        session = p._session
        immediate = []

        def completed(response, *_):
            if not p._panel_active or p._session is not session or request.socket is not getattr(p._screen, "_ws", None):
                return
            if immediate is not None:
                immediate.append(response)
            elif self.pending is request and not request.acknowledged:
                self._complete(request, response)

        sent = p._send_gcode(None, script, completed)
        replies, immediate = immediate, None
        if not p._panel_active or p._session is not session or request.socket is not getattr(p._screen, "_ws", None):
            return
        if not sent:
            self.feedback = "Could not send command."
        else:
            self.pending = request
            p._last_motion_gcode_ts = time.monotonic()
            if replies:
                completed(replies[0])
                return
        p._render()

    def _complete(self, request, response):
        p = self.panel
        if time.monotonic() >= request.deadline:
            self.tick()
        else:
            request.acknowledged = (isinstance(response, dict) and "error" not in response
                                    and response.get("result") == "ok")
            if not request.acknowledged:
                self.pending = None
                self.feedback = "Command rejected. Check AFC."
            request.deadline = time.monotonic() + 6
            p._accepted_serial = p._poll_serial
            p._poll_afc_status()
        p._render()

    def tick(self):
        req = self.pending
        if req and (req.socket is not getattr(self.panel._screen, "_ws", None) or time.monotonic() >= req.deadline):
            self.pending = None
            self.feedback = "Unconfirmed. Check AFC first."
            self.panel._last_poll = None
            self.panel._accepted_serial = self.panel._poll_serial

    def observe(self, status):
        p = self.panel
        self.needs_poll = False
        if self.diagnosing:
            self.switches = {key: status[key] if isinstance(status.get(key), dict) else {}
                             for key in self.switch_names}
        req = self.pending
        if req and time.monotonic() >= req.deadline:
            self.tick()
            return True
        if not req or not req.acknowledged or req.socket is not p._poll_ws:
            return False
        afc = status["AFC"]
        command, *args = req.script.split()
        values = dict(arg.split("=") for arg in args)
        if command == "SET_MAP":
            lanes = afc_data.extract_raw_lanes(status, afc)
            checks = [(values["LANE"], values["MAP"])]
            if req.swap:
                checks.append(req.swap)
            confirmed = all(lanes.get(name, {}).get("map") in (tool, [tool])
                            for name, tool in checks)
        elif command == "AFC_SET_TOOLHEAD_LED":
            confirmed = True
        elif command == "SET_FILAMENT_SENSOR" and values.get("SENSOR", "").endswith("_tool_start"):
            ext_name = values["SENSOR"][: -len("_tool_start")]
            ext_obj = status.get(f"AFC_extruder {ext_name}", {})
            expected_on = values.get("ENABLE") == "1"
            confirmed = isinstance(ext_obj, dict) and ext_obj.get("tool_start_status") is expected_on
        elif command in ("TURN_ON_AFC_LED", "TURN_OFF_AFC_LED"):
            confirmed = afc.get("led_state") is (command == "TURN_ON_AFC_LED")
        elif command in ("SET_LANE_LOADED", "UNSET_LANE_LOADED"):
            expected = values.get("LANE")
            lanes = afc_data.extract_raw_lanes(status, afc)
            confirmed = ("current_load" in afc and (afc["current_load"] or None) == expected
                         and (expected is None or expected in lanes)
                         and all(d.get("tool_loaded", name == expected) is (name == expected)
                                 and (name == expected or str(d.get("status")).lower() != "tooled")
                                 for name, d in lanes.items()))
        elif command == "RESET_FAILURE":
            confirmed = afc.get("error_state") is False
        else:
            confirmed = None
        if confirmed is False:
            return False
        self.pending = None
        self.feedback = "Change confirmed." if confirmed else "Command accepted. Check AFC."
        return True
