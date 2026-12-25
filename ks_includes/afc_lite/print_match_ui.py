"""GTK3 pre-print spool & material matching workflow for AFC Touch."""

from __future__ import annotations

import logging
import time
from typing import Any, Dict, List, Optional, Tuple

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk, Pango  # noqa: E402

from . import afc_data
from .afc_data import STATUS_EMPTY, LaneInfo
from .print_match import (
    FileToolReq,
    GcodeFileEntry,
    matching_lanes_for_req,
    materials_match,
    parse_file_tool_reqs,
    parse_gcode_files,
    plan_map_commands,
    suggest_tool_mapping,
)
from .widgets import _ActionIcon, _StatusDot, sync_css_classes


class PrintMatchController:
    """Two-step G-code picker and pre-print spool/tool mapping confirmation view."""

    def __init__(self, panel: Any) -> None:
        self.panel = panel
        self.mode: str = "files"
        self.files: Tuple[GcodeFileEntry, ...] = ()
        self.selected_file: Optional[GcodeFileEntry] = None
        self.reqs: Tuple[FileToolReq, ...] = ()
        self.desired: Dict[str, Optional[str]] = {}
        self.loading: bool = False
        self.error: str = ""
        self.armed: bool = False
        self._armed_until: float = 0.0
        self._request_token: int = 0
        self._file_buttons: List[Gtk.Button] = []
        self._row_buttons: Dict[str, Gtk.Button] = {}

        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        page.set_hexpand(True)
        page.set_vexpand(True)
        page.get_style_context().add_class("afc-page")
        self.page = page

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        header.get_style_context().add_class("afc-header-bar")
        header.get_style_context().add_class("afc-spool-header")
        self.title = Gtk.Label(label="Print & Match Spools")
        self.title.set_xalign(0.0)
        self.title.set_ellipsize(Pango.EllipsizeMode.END)
        self.title.get_style_context().add_class("afc-header-text")
        header.pack_start(self.title, True, True, 0)

        self.refresh_btn = Gtk.Button()
        self._refresh_icon = _ActionIcon("refresh", size=24, symbolic=True)
        self.refresh_btn.set_image(self._refresh_icon)
        self.refresh_btn.set_always_show_image(True)
        self.refresh_btn.set_tooltip_text("Refresh files")
        self.refresh_btn.set_can_focus(False)
        self.refresh_btn.set_valign(Gtk.Align.CENTER)
        self.refresh_btn.get_style_context().add_class("afc-pager-btn")
        self.refresh_btn.get_style_context().add_class("afc-header-icon")
        self.refresh_btn.connect("clicked", lambda _w: self.refresh_files())
        header.pack_end(self.refresh_btn, False, False, 0)
        page.pack_start(header, False, False, 0)

        self.notice = Gtk.Label()
        self.notice.set_xalign(0.0)
        self.notice.set_line_wrap(True)
        self.notice.get_style_context().add_class("afc-notice-banner")
        page.pack_start(self.notice, False, False, 0)

        self.scroll = Gtk.ScrolledWindow()
        self.scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.scroll.set_hexpand(True)
        self.scroll.set_vexpand(True)
        self.scroll.set_kinetic_scrolling(True)
        self.scroll.set_capture_button_press(True)
        panel._constrain_scrolled_window(self.scroll, horizontal=False)
        if hasattr(self.scroll, "set_min_content_height"):
            self.scroll.set_min_content_height(44)
        self.body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.scroll.add(self.body)
        page.pack_start(self.scroll, True, True, 0)

        self.start_btn = panel._make_choice_button("Start Print")
        self.start_btn.set_hexpand(True)
        self.start_btn.get_style_context().add_class("afc-btn-primary")
        self.start_btn.connect("clicked", self._on_start_clicked)
        page.pack_start(self.start_btn, False, False, 0)

    def clear_session(self) -> None:
        self._request_token += 1
        self.mode = "files"
        self.files = ()
        self.selected_file = None
        self.reqs = ()
        self.desired = {}
        self.loading = False
        self.error = ""
        self.armed = False
        self._armed_until = 0.0

    def open(self) -> None:
        p = self.panel
        if p._actions_locked():
            return
        p._reset_confirmation()
        self.mode = "files"
        self.selected_file = None
        self.reqs = ()
        self.desired = {}
        self.armed = False
        self.error = ""
        p._stack.set_visible_child_name("print_match")
        self.refresh_files()

    def back(self) -> bool:
        if self.mode == "match":
            self._request_token += 1
            self.mode = "files"
            self.selected_file = None
            self.reqs = ()
            self.desired = {}
            self.armed = False
            self.error = ""
            self.loading = False
            self.render()
            return True
        return False

    def _clear_body(self) -> None:
        self._file_buttons = []
        self._row_buttons = {}
        for child in self.body.get_children():
            self.body.remove(child)
            child.destroy()

    def _set_notice(self, text: str, level: Optional[str]) -> None:
        self.notice.set_text(text)
        sync_css_classes(
            self.notice.get_style_context(),
            ("afc-notice-info", "afc-notice-warn", "afc-notice-error", "afc-notice-ok"),
            (f"afc-notice-{level}",) if level else (),
        )
        self.panel._set_visible(self.notice, bool(text))

    def refresh_files(self) -> None:
        p = self.panel
        self._request_token += 1
        token = self._request_token
        self.mode = "files"
        self.loading = True
        self.error = ""
        self.armed = False
        self.render()

        ws = getattr(p._screen, "_ws", None)
        if ws is None or not hasattr(ws, "send_method"):
            self.loading = False
            self.error = "Moonraker connection unavailable."
            self.render()
            return
        session = p._session

        def _on_reply(response: Any, *_args) -> None:
            if (
                token != self._request_token
                or not p._panel_active
                or session is not p._session
                or self.mode != "files"
            ):
                return
            self.loading = False
            if isinstance(response, dict) and response.get("error"):
                self.files = ()
                self.error = "Could not list G-code files."
            else:
                self.files = parse_gcode_files(response)
                self.error = "" if self.files else "No G-code files found."
            self.render()

        try:
            sent = ws.send_method("server.files.list", {"root": "gcodes"}, _on_reply)
            if sent is False:
                self.loading = False
                self.error = "Moonraker socket not connected."
                self.render()
        except Exception as exc:
            logging.debug("AFC Touch files.list failed: %s", exc)
            self.loading = False
            self.error = "Could not list G-code files."
            self.render()

    def select_file(self, entry: GcodeFileEntry) -> None:
        p = self.panel
        self._request_token += 1
        token = self._request_token
        self.mode = "match"
        self.selected_file = entry
        self.reqs = ()
        self.desired = {}
        self.armed = False
        self.loading = True
        self.error = ""
        self.render()

        ws = getattr(p._screen, "_ws", None)
        if ws is None or not hasattr(ws, "send_method"):
            self.loading = False
            self.error = "Moonraker connection unavailable."
            self.render()
            return
        session = p._session

        def _on_reply(response: Any, *_args) -> None:
            if (
                token != self._request_token
                or not p._panel_active
                or session is not p._session
                or self.mode != "match"
            ):
                return
            self.loading = False
            if isinstance(response, dict) and response.get("error"):
                self.error = "Could not read file metadata."
            else:
                self.reqs = parse_file_tool_reqs(response)
                self.desired = suggest_tool_mapping(self.reqs, p._state.lanes)
                self.error = ""
            self.render()

        try:
            sent = ws.send_method("server.files.metadata", {"filename": entry.filename}, _on_reply)
            if sent is False:
                self.loading = False
                self.error = "Moonraker socket not connected."
                self.render()
        except Exception as exc:
            logging.debug("AFC Touch files.metadata failed: %s", exc)
            self.loading = False
            self.error = "Could not read file metadata."
            self.render()

    def cycle_tool_lane(self, tool: str) -> None:
        req = next((r for r in self.reqs if r.tool == tool), None)
        if req is None:
            return
        candidates = matching_lanes_for_req(req, self.panel._state.lanes)
        if not candidates:
            return
        current = self.desired.get(tool)
        names = [c.name for c in candidates]
        if current in names:
            nxt = names[(names.index(current) + 1) % len(names)]
        else:
            nxt = names[0]
        # Keep assignments unique by swapping with any other tool holding `nxt`.
        for other_tool, other_lane in list(self.desired.items()):
            if other_tool != tool and other_lane == nxt:
                self.desired[other_tool] = current
        self.desired[tool] = nxt
        self.armed = False
        self.render()

    def _can_start(self) -> bool:
        p = self.panel
        return bool(
            self.mode == "match"
            and self.selected_file is not None
            and not self.loading
            and not self.error
            and p._status_current()
            and not p._actions_locked()
            and not p._state.bypass_active
        )

    def _on_start_clicked(self, widget: Gtk.Widget) -> None:
        if not self._can_start():
            self.armed = False
            self.render()
            return
        now = time.monotonic()
        if not self.armed or now >= self._armed_until:
            self.armed = True
            self._armed_until = now + 4.0
            self.render()
            return

        self.armed = False
        p = self.panel
        entry = self.selected_file
        if entry is None:
            return
        cmds = plan_map_commands(
            self.desired, p._state.lanes, multiple_tool_mapping=p._state.multiple_tool_mapping
        )
        for cmd in cmds:
            if not p._send_gcode(widget, cmd):
                self._set_notice("Could not apply tool mapping. Print not started.", "error")
                return

        ws = getattr(p._screen, "_ws", None)
        started = False
        if ws is not None and hasattr(ws, "send_method"):
            try:
                res = ws.send_method("printer.print.start", {"filename": entry.filename}, lambda *_a: None)
                started = res is not False
            except Exception as exc:
                logging.debug("AFC Touch print.start failed: %s", exc)
                started = False
        elif hasattr(p._screen, "_send_action"):
            p._screen._send_action(widget, "printer.print.start", {"filename": entry.filename})
            started = True

        if not started:
            self._set_notice("Could not start print. Check Moonraker.", "error")
            return

        p._refresh_banner = f"Starting {entry.display_name}..."
        self.clear_session()
        p._stack.set_visible_child_name("overview")
        p._render()

    def render(self) -> None:
        p = self.panel
        if p._stack.get_visible_child_name() != "print_match":
            return
        self._clear_body()
        self.refresh_btn.set_sensitive(not self.loading)

        if self.mode == "files":
            self.title.set_text("Print & Match Spools")
            p._set_visible(self.start_btn, False)
            p._set_visible(self.refresh_btn, True)
            if self.loading:
                self._set_notice("Loading recent G-code files...", "info")
                return
            if self.error:
                self._set_notice(self.error, "warn")
                return
            self._set_notice("Pick a sliced file to verify loaded spools before printing.", "info")
            for entry in self.files:
                btn = p._make_choice_button(entry.display_name)
                btn.connect("clicked", lambda _w, e=entry: self.select_file(e))
                self.body.pack_start(btn, False, False, 0)
                self._file_buttons.append(btn)
            self.body.show_all()
            return

        entry = self.selected_file
        self.title.set_text(entry.display_name if entry else "Match Spools")
        p._set_visible(self.refresh_btn, False)
        p._set_visible(self.start_btn, True)

        if self.loading:
            self._set_notice("Reading filament metadata...", "info")
            self.start_btn.set_sensitive(False)
            return
        if self.error:
            self._set_notice(self.error, "error")
            self.start_btn.set_sensitive(False)
            return

        by_name: Dict[str, LaneInfo] = {l.name: l for l in p._state.lanes}
        mismatches = 0
        for req in self.reqs:
            assigned_name = self.desired.get(req.tool)
            lane = by_name.get(assigned_name) if assigned_name else None
            match_kind = materials_match(req.material, lane.material) if lane else "none"
            if req.material and (lane is None or match_kind == "none"):
                mismatches += 1
            needs_swap = bool(lane and lane.tool_map != req.tool)

            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            dot = _StatusDot(size=14)
            dot.set_color(req.color_hex or afc_data.DEFAULT_SPOOL_COLOR)
            row.pack_start(dot, False, False, 0)

            req_label = f"{req.tool} · {req.material or 'Any'}"
            lbl = Gtk.Label(label=req_label)
            lbl.set_xalign(0.0)
            lbl.set_ellipsize(Pango.EllipsizeMode.END)
            lbl.get_style_context().add_class("afc-spool-name")
            row.pack_start(lbl, True, True, 0)

            if lane is None:
                status = "No lane"
            else:
                badge = "✓ Match" if match_kind in ("exact", "base") or not req.material else "! Mismatch"
                if needs_swap:
                    badge = f"Swap · {badge}"
                status = f"{lane.display_name} · {lane.material_display} · {badge}"

            btn = p._make_choice_button(status)
            btn.set_hexpand(False)
            btn.connect("clicked", lambda _w, t=req.tool: self.cycle_tool_lane(t))
            btn.set_sensitive(bool([l for l in p._state.lanes if l.status != STATUS_EMPTY]))
            row.pack_end(btn, False, False, 0)
            self._row_buttons[req.tool] = btn
            self.body.pack_start(row, False, False, 0)

        cmds = plan_map_commands(
            self.desired, p._state.lanes, multiple_tool_mapping=p._state.multiple_tool_mapping
        )
        if not self.reqs:
            self._set_notice("No tool metadata found in file. You can still start the print.", "info")
        elif mismatches:
            self._set_notice(f"{mismatches} material mismatch(es) — tap a lane to change.", "warn")
        elif cmds:
            self._set_notice(f"{len(cmds)} tool map swap(s) will run before starting.", "info")
        else:
            self._set_notice("All required tools match loaded lanes.", "ok")

        if self.armed:
            label = "Tap Again to Map & Start" if cmds else "Tap Again to Start"
        else:
            label = "Map & Start Print" if cmds else "Start Print"
        child = self.start_btn.get_children()[0] if self.start_btn.get_children() else None
        if child is not None and hasattr(child, "set_text"):
            child.set_text(label)
        else:
            self.start_btn.set_label(label)
        sync_css_classes(
            self.start_btn.get_style_context(),
            ("afc-btn-primary", "afc-btn-warn", "afc-btn-danger", "afc-armed"),
            ("afc-btn-danger", "afc-armed") if self.armed else (("afc-btn-warn",) if mismatches else ("afc-btn-primary",)),
        )
        self.start_btn.set_sensitive(self._can_start())
        self.body.show_all()
