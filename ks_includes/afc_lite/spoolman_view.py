"""Spoolman inventory, New Spool sync, and picker mixin for AFC Lite Panel."""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, replace
from typing import Any, Dict, List, Optional, Tuple

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk, Pango  # noqa: E402

from .afc_data import (
    LaneInfo,
    gcode_set_color,
    gcode_set_material,
    gcode_set_spool_temp,
    gcode_set_weight,
)
from .presets import MATERIAL_DENSITIES
from .settings import (
    VALID_SPOOL_SORTS,
    push_recent_brand,
    push_recent_material,
    push_recent_spool,
    save_settings,
)
from .spool_art import fill_fraction
from .spoolman_data import (
    SpoolInfo,
    build_filament_payload,
    build_spool_payload,
    build_vendor_payload,
    extract_created_id,
    extract_materials,
    extract_vendors,
    find_matching_filament_id,
    find_matching_vendor_id,
    gcode_clear_spool_id,
    gcode_set_spool_id,
    map_spools_to_lanes,
    parse_spoolman_spools,
    select_spools,
)
from .widgets import _SpoolSwatch

_SORT_LABELS = {"id": "ID", "weight": "Weight", "name": "A–Z"}


@dataclass(frozen=True)
class _SpoolSubmission:
    session: object
    printer: Any
    socket: Any
    form: object
    lane: LaneInfo
    brand: str
    material: str
    color_name: str
    color_hex: str
    weight: int
    extruder_temp: int
    bed_temp: int


class _SpoolmanMixin:
    """Spoolman proxy, New Spool creation/sync, and chunked picker view."""

    SPOOL_INITIAL_CHUNK = 16
    SPOOL_IDLE_CHUNK = 16

    def _apply_new_spool_to_lane_gcodes(self, widget: Gtk.Widget, lane_name: str) -> bool:
        scripts = (
            gcode_set_material(lane_name, self._new_material),
            gcode_set_color(lane_name, self._new_color_hex),
            gcode_set_weight(lane_name, self._new_weight),
            gcode_set_spool_temp(lane_name, self._new_extruder_temp, self._new_bed_temp),
        )
        return all(self._send_gcode(widget, script) for script in scripts)

    def _on_save_new_spool_lane_only(self, widget: Gtk.Widget) -> None:
        if (self._actions_locked() or self._selected_lane is None
                or self._submission is not None or not self._valid_new_spool()):
            return
        lane = self._state.get_lane(self._selected_lane)
        if lane is None:
            return
        if not self._apply_new_spool_to_lane_gcodes(widget, lane.name):
            self._set_new_spool_notice("Save interrupted. Check the lane before retrying.", "error")
            return
        self._stack.set_visible_child_name("detail")
        self._show_temporary_feedback(
            f"Updating {lane.display_name} with {self._new_material} ({self._new_color_name})..."
        )

    def _on_save_new_spool_sync_spoolman(self, widget: Gtk.Widget) -> None:
        if (self._actions_locked() or self._selected_lane is None
                or self._submission is not None or not self._valid_new_spool()):
            return
        lane = self._state.get_lane(self._selected_lane)
        if lane is None:
            return

        request = _SpoolSubmission(
            self._session, self._printer, getattr(self._screen, "_ws", None), self._form_token,
            lane, self._new_brand, self._new_material, self._new_color_name, self._new_color_hex,
            self._new_weight, self._new_extruder_temp, self._new_bed_temp,
        )
        self._submission = request
        self._set_new_spool_notice("Creating spool in Spoolman...", "info")
        self._update_save_buttons()
        threading.Thread(target=self._spoolman_create_worker, args=(request,), daemon=True).start()

    def _spoolman_proxy_once(
        self,
        method: str,
        path: str,
        body: Optional[Dict[str, Any]] = None,
        query: Optional[str] = None,
    ) -> Any:
        ws = getattr(self._screen, "_ws", None)
        if ws is not None and hasattr(ws, "send_method"):
            if getattr(ws, "connected", True) is False:
                GLib.idle_add(self._reconnect_ws_if_needed_idle)
            params: Dict[str, Any] = {
                "use_v2_response": True,
                "request_method": method,
                "path": path,
            }
            if body is not None:
                params["body"] = body
            if query:
                params["query"] = query

            done = threading.Event()
            box: Dict[str, Any] = {}

            def _on_reply(response: Any, *_args) -> None:
                box["response"] = response
                done.set()

            sent = ws.send_method("server.spoolman.proxy", params, _on_reply)
            if sent is False:
                raise RuntimeError("Moonraker socket not connected")
            if not done.wait(timeout=10.0):
                raise RuntimeError(f"Spoolman {method} {path} timed out")

            resp = box.get("response")
            if not isinstance(resp, dict):
                raise RuntimeError(f"Spoolman {method} {path} returned invalid response")
            if resp.get("error"):
                err = resp["error"]
                if isinstance(err, dict):
                    err = err.get("message") or str(err)
                raise RuntimeError(str(err))
            result = resp.get("result")
            if isinstance(result, dict) and ("response" in result or "error" in result):
                if result.get("error"):
                    err = result["error"]
                    if isinstance(err, dict):
                        err = err.get("message") or str(err)
                    raise RuntimeError(str(err))
                return result.get("response")
            return result

        apiclient = getattr(self._screen, "apiclient", None)
        if apiclient is None:
            raise RuntimeError("Moonraker apiclient unavailable")
        full_path = f"{path}?{query}" if query else path
        payload_body: Dict[str, Any] = {"request_method": method, "path": full_path}
        if body is not None:
            payload_body["body"] = body
        if hasattr(apiclient, "post_request"):
            res = apiclient.post_request("server/spoolman/proxy", json=payload_body)
        elif hasattr(apiclient, "send_request"):
            res = apiclient.send_request("server/spoolman/proxy", payload=payload_body)
        else:
            raise RuntimeError("Moonraker apiclient unavailable")
        if res is False or res is None:
            raise RuntimeError(f"Spoolman {method} {path} returned no data")
        return res

    def _spoolman_proxy_call(
        self,
        method: str,
        path: str,
        body: Optional[Dict[str, Any]] = None,
        query: Optional[str] = None,
    ) -> Any:
        try:
            return self._spoolman_proxy_once(method, path, body=body, query=query)
        except Exception as exc:
            msg = str(exc).lower()
            transient = any(tok in msg for tok in ("503", "not connected", "timed out", "not available"))
            # A lost POST reply may already have committed a new record.
            if method != "GET" or not transient:
                raise
            time.sleep(0.35)
            GLib.idle_add(self._reconnect_ws_if_needed_idle)
            return self._spoolman_proxy_once(method, path, body=body, query=query)

    def _reconnect_ws_if_needed_idle(self) -> bool:
        self._reconnect_ws_if_needed()
        return False

    def _spoolman_create_worker(self, request: _SpoolSubmission) -> None:
        brand, material = request.brand, request.material
        cname, chex, weight_g = request.color_name, request.color_hex, request.weight
        ext_temp, bed_temp = request.extruder_temp, request.bed_temp

        def create(path, payload):
            if (request.session is not self._session or request.printer is not self._printer
                    or request.socket is not getattr(self._screen, "_ws", None)
                    or self._actions_locked()):
                raise RuntimeError("Printer changed or busy")
            return self._spoolman_proxy_call("POST", path, payload)

        try:
            vendors = self._spoolman_proxy_call("GET", "/v1/vendor")
            vendor_id = find_matching_vendor_id(vendors, brand)
            if vendor_id is None:
                created_v = create("/v1/vendor", build_vendor_payload(brand))
                vendor_id = extract_created_id(created_v)

            filaments = self._spoolman_proxy_call("GET", "/v1/filament")
            filament_id = find_matching_filament_id(filaments, vendor_id, material, chex, ext_temp, bed_temp)
            if filament_id is None:
                density = MATERIAL_DENSITIES.get(material, 1.24)
                f_payload = build_filament_payload(
                    brand,
                    vendor_id,
                    material,
                    cname,
                    chex,
                    weight_g,
                    density,
                    extruder_temp=ext_temp,
                    bed_temp=bed_temp,
                )
                created_f = create("/v1/filament", f_payload)
                filament_id = extract_created_id(created_f)
            if filament_id is None:
                raise RuntimeError("Failed to resolve Spoolman filament ID")

            created_s = create("/v1/spool", build_spool_payload(filament_id, weight_g))
            spool_id = extract_created_id(created_s)
            if spool_id is None:
                raise RuntimeError("Failed to create Spoolman spool")

            GLib.idle_add(self._on_spoolman_create_done, request, spool_id, "")
        except Exception as exc:
            logging.warning("AFC Touch Spoolman create failed: %s", exc)
            GLib.idle_add(self._on_spoolman_create_done, request, None, str(exc)[:64])

    def _can_assign_creation(self, request: _SpoolSubmission) -> bool:
        lane = self._state.get_lane(request.lane.name)
        return bool(
            request.session is self._session and request.printer is self._printer
            and request.socket is getattr(self._screen, "_ws", None)
            and request.form is self._form_token and request.lane.spool_id_known and lane and lane.spool_id_known
            and lane.name == self._selected_lane and lane.name not in self._spool_changes
            and lane.spool_id == request.lane.spool_id and lane.prep_sensor == request.lane.prep_sensor
            and self._stack.get_visible_child_name() == "new_spool" and not self._actions_locked()
        )

    def _on_spoolman_create_done(self, request: _SpoolSubmission, spool_id: Optional[int], error: str) -> bool:
        if self._submission is not request:
            return False
        self._spools_loaded = False
        if error or spool_id is None:
            self._submission = None
            if self._panel_active:
                self._update_save_buttons()
            if self._panel_active and request.session is self._session and request.form is self._form_token:
                self._set_new_spool_notice(f"Check inventory before retrying. {error}", "error")
                self._fetch_spoolman_spools(force=True)
            return False

        self._created_id = spool_id
        if self._can_assign_creation(request) and hasattr(request.socket, "send_method"):
            # Discard polls started before creation. Wait for a fresh lane snapshot.
            self._accepted_serial = self._poll_serial
            self._creation_timer = GLib.timeout_add(6000, self._creation_timeout)
            self._force_sync_once = True
            self._poll_afc_status()
        else:
            self._finish_creation()
        return False

    def _creation_timeout(self) -> bool:
        self._creation_timer = None
        self._finish_creation(allow_assignment=False)
        return False

    def _finish_creation(self, allow_assignment=True) -> None:
        if self._creation_timer is not None:
            GLib.source_remove(self._creation_timer)
            self._creation_timer = None
        request, spool_id = self._submission, self._created_id
        if request is None or spool_id is None:
            return
        self._submission = None
        self._created_id = None
        if not self._panel_active:
            return
        self._update_save_buttons()
        if not allow_assignment or not self._can_assign_creation(request):
            message = f"Created #{spool_id} in Spoolman. Assign it manually."
            if request.session is self._session:
                if hasattr(self._screen, "show_popup_message"):
                    self._screen.show_popup_message(message)
                else:
                    self._set_new_spool_notice(message, "info")
            return
        self._settings = push_recent_brand(self._settings, request.brand)
        self._settings = push_recent_material(self._settings, request.material)
        save_settings(self._settings)
        self._request_spool_change(self._new_sync_spoolman_btn, request.lane, spool_id)

    # ------------------------------------------------------------------
    # Spoolman Integration
    # ------------------------------------------------------------------

    def _is_spoolman_enabled(self) -> bool:
        if any(lane.spool_id is not None for lane in self._state.lanes):
            return True
        spoolman_flag = getattr(self._printer, "spoolman", None)
        if isinstance(spoolman_flag, bool):
            return spoolman_flag
        return True

    def _on_open_spoolman(self, _widget: Gtk.Widget) -> None:
        if self._actions_locked() or self._selected_lane is None:
            return
        lane = self._state.get_lane(self._selected_lane)
        if lane is None:
            return
        self._reset_confirmation()
        self._stack.set_visible_child_name("spoolman")
        self._render_spoolman_view(lane)
        self._spoolman_page.show_all()
        self._apply_conditional_visibility()
        stale = (time.monotonic() - self._spools_fetched_at) > 30.0
        if not self._spools_loading and (not self._spools_loaded or stale):
            self._fetch_spoolman_spools(force=True)

    def _update_picker_controls(self, lane: LaneInfo) -> None:
        self._spool_picker_title.set_text(
            lane.display_name if self._layout.panel_width < 560 else f"Spools · {lane.display_name}"
        )
        enabled = not self._actions_locked() and lane.name not in self._spool_changes
        linked = lane.spool_id is not None
        self._spool_clear_btn.set_sensitive(enabled and linked and not lane.remember_spool)
        self._spool_new_btn.set_sensitive(enabled)
        self._clear_hint.set_text(
            "Clear unavailable while remember_spool is enabled." if lane.remember_spool
            else "Clear removes the spool ID, material, color, weight and temperatures."
        )
        self._clear_hint.set_no_show_all(not linked)
        if linked:
            self._clear_hint.show()
        else:
            self._clear_hint.hide()

    def _on_clear_spool(self, widget: Gtk.Widget) -> None:
        lane = self._state.get_lane(self._selected_lane)
        if lane and lane.spool_id is not None and not lane.remember_spool:
            self._request_spool_change(widget, lane, None)

    def _on_pick_spool(self, widget: Gtk.Widget, spool: SpoolInfo) -> None:
        lane = self._state.get_lane(self._selected_lane)
        if lane and spool.spool_id not in map_spools_to_lanes(self._state.lanes):
            self._request_spool_change(widget, lane, spool.spool_id)

    def _request_spool_change(self, widget, lane: LaneInfo, target: Optional[int]) -> None:
        if self._actions_locked() or lane.name in self._spool_changes:
            return
        script = (gcode_clear_spool_id(lane.name) if target is None
                  else gcode_set_spool_id(lane.name, target))
        if not self._send_gcode(widget, script):
            return
        self._accepted_serial = self._poll_serial
        timer = GLib.timeout_add(10000, lambda: self._spool_change_timeout(lane.name))
        self._spool_changes[lane.name] = (target, timer)
        self._stack.set_visible_child_name("detail")
        self._show_temporary_feedback(f"Waiting for AFC to update {lane.display_name}...")
        self._poll_afc_status()

    def _spool_change_timeout(self, name: str) -> bool:
        if self._spool_changes.pop(name, None) is not None and self._selected_lane == name:
            self._clear_feedback_timer()
            self._set_notice("Spool change not confirmed. Check the lane and refresh.", "warn")
        return False

    def _check_spool_changes(self) -> None:
        for name, (target, timer) in list(self._spool_changes.items()):
            lane = self._state.get_lane(name)
            if not lane or not lane.spool_id_known or lane.spool_id != target:
                continue
            GLib.source_remove(timer)
            del self._spool_changes[name]
            if target is not None:
                self._settings = push_recent_spool(self._settings, target)
                save_settings(self._settings)
            if self._selected_lane == name:
                msg = ("Cleared spool from" if target is None else f"Assigned #{target} to")
                self._show_temporary_feedback(f"{msg} {lane.display_name}")

    def _on_select_material_filter(self, material: str) -> None:
        self._settings = replace(self._settings, spool_filter=material)
        save_settings(self._settings)
        self._refresh_open_spoolman_view()

    def _on_cycle_spool_sort(self) -> None:
        cur = self._settings.spool_sort if self._settings.spool_sort in VALID_SPOOL_SORTS else "id"
        nxt = VALID_SPOOL_SORTS[(VALID_SPOOL_SORTS.index(cur) + 1) % len(VALID_SPOOL_SORTS)]
        self._settings = replace(self._settings, spool_sort=nxt)
        save_settings(self._settings)
        self._refresh_open_spoolman_view()

    def _on_cycle_spool_vendor(self) -> None:
        vendors = extract_vendors(self._spools)
        if not vendors:
            return
        options = ("ALL",) + vendors
        cur = self._spool_vendor_filter if self._spool_vendor_filter in options else "ALL"
        self._spool_vendor_filter = options[(options.index(cur) + 1) % len(options)]
        self._refresh_open_spoolman_view()

    def _refresh_open_spoolman_view(self) -> None:
        if self._selected_lane is not None:
            lane = self._state.get_lane(self._selected_lane)
            if lane is not None:
                self._render_spoolman_view(lane)
                self._spoolman_page.show_all()

    def _fetch_spoolman_spools(self, force: bool = False) -> None:
        if self._spools_loading:
            return
        if self._spools_loaded and not force:
            return

        self._spools_loading = True
        self._spools_error = ""
        self._refresh_open_spoolman_view()

        thread = threading.Thread(target=self._spoolman_fetch_worker, args=(self._session,), daemon=True)
        thread.start()

    def _spoolman_fetch_worker(self, session: object) -> None:
        try:
            response = self._spoolman_proxy_call("GET", "/v1/spool", query="allow_archived=false")
            spools = parse_spoolman_spools(response)
            GLib.idle_add(self._on_spoolman_fetch_done, session, spools, "")
        except Exception as exc:
            logging.warning("AFC Lite Spoolman fetch failed: %s", exc)
            detail = str(exc).strip()[:64]
            GLib.idle_add(
                self._on_spoolman_fetch_done,
                session,
                (),
                f"Spoolman unavailable ({detail})." if detail else "Could not reach Spoolman via Moonraker.",
            )

    def _on_spoolman_fetch_done(self, session: object, spools: Tuple[SpoolInfo, ...], error: str) -> bool:
        if session is not self._session:
            return False
        self._spools_loading = False
        if error:
            self._spools_error = error
        else:
            self._spools = spools
            self._spools_loaded = True
            self._spools_fetched_at = time.monotonic()
            self._spools_error = ""
            if self._spool_vendor_filter != "ALL" and self._spool_vendor_filter not in extract_vendors(spools):
                self._spool_vendor_filter = "ALL"

        if not self._panel_active:
            return False
        self._try_spool_fallback()
        if self._selected_lane is not None and self._stack.get_visible_child_name() == "spoolman":
            self._refresh_open_spoolman_view()
        return False

    def _make_spool_row_button(
        self,
        spool: SpoolInfo,
        lane: LaneInfo,
        assigned_lane: Optional[LaneInfo],
        swatch_sz: int,
    ) -> Gtk.Button:
        is_current = assigned_lane is not None and assigned_lane.name == lane.name

        btn = Gtk.Button()
        btn.set_can_focus(False)
        btn.set_hexpand(True)
        btn.get_style_context().add_class("afc-spool-item")
        if is_current:
            btn.get_style_context().add_class("afc-spool-current")
            btn.get_style_context().add_class("active")
        btn.set_sensitive(assigned_lane is None)
        btn.connect("clicked", lambda w, sp=spool: self._on_pick_spool(w, sp))

        row_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        swatch = _SpoolSwatch(size=swatch_sz)
        swatch.set_swatch(
            spool.color_hex,
            dimmed=False,
            active=is_current,
            fill=fill_fraction(spool.remaining_weight_g, spool.initial_weight_g),
        )
        row_box.pack_start(swatch, False, False, 0)

        text_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        text_col.set_hexpand(True)
        text_col.set_valign(Gtk.Align.CENTER)

        name_lbl = Gtk.Label(label=spool.display_title)
        name_lbl.set_xalign(0.0)
        if self._layout.narrow_header:
            name_lbl.set_line_wrap(True)
        else:
            name_lbl.set_ellipsize(Pango.EllipsizeMode.END)
        name_lbl.get_style_context().add_class("afc-spool-name")
        text_col.pack_start(name_lbl, False, False, 0)

        meta_lbl = Gtk.Label(label=spool.subtitle)
        meta_lbl.set_xalign(0.0)
        meta_lbl.set_ellipsize(Pango.EllipsizeMode.END)
        meta_lbl.get_style_context().add_class("afc-spool-meta")
        text_col.pack_start(meta_lbl, False, False, 0)

        row_box.pack_start(text_col, True, True, 0)

        if assigned_lane is not None:
            tag_text = "CURRENT" if is_current else assigned_lane.display_name.upper()
            tag = Gtk.Label(label=tag_text)
            tag.set_valign(Gtk.Align.CENTER)
            tag.get_style_context().add_class("afc-spool-tag")
            tag.get_style_context().add_class(
                "afc-spool-tag-current" if is_current else "afc-spool-tag-other"
            )
            row_box.pack_end(tag, False, False, 0)

        btn.add(row_box)
        return btn

    def _append_spool_chunk(
        self,
        token: int,
        lane_name: str,
        filtered: List[SpoolInfo],
        start_idx: int,
        assigned_map: Dict[int, LaneInfo],
        cols: int,
        swatch_sz: int,
    ) -> bool:
        if (
            token != self._spool_chunk_token
            or not self._panel_active
            or self._stack.get_visible_child_name() != "spoolman"
        ):
            return False
        lane = self._state.get_lane(lane_name)
        if lane is None:
            return False
        end_idx = min(len(filtered), start_idx + self.SPOOL_IDLE_CHUNK)
        for idx in range(start_idx, end_idx):
            spool = filtered[idx]
            btn = self._make_spool_row_button(spool, lane, assigned_map.get(spool.spool_id), swatch_sz)
            self._spool_list_grid.attach(btn, idx % cols, idx // cols, 1, 1)
            btn.show_all()
        if end_idx < len(filtered):
            GLib.idle_add(
                self._append_spool_chunk,
                token,
                lane_name,
                filtered,
                end_idx,
                assigned_map,
                cols,
                swatch_sz,
            )
        return False

    def _render_spoolman_view(self, lane: LaneInfo) -> None:
        self._spool_chunk_token += 1
        token = self._spool_chunk_token
        self._update_picker_controls(lane)
        self._spool_refresh_btn.set_sensitive(not self._spools_loading)

        for child in self._filter_box.get_children():
            self._filter_box.remove(child)
            child.destroy()

        chips: List[str] = ["ALL"]
        if self._settings.recent_spools:
            chips.append("RECENT")
        chips.extend(extract_materials(self._spools))

        active_filter = self._settings.spool_filter
        if active_filter not in chips:
            active_filter = "ALL"

        vendors = extract_vendors(self._spools)
        active_vendor = self._spool_vendor_filter if self._spool_vendor_filter in vendors else "ALL"
        show_bar = len(chips) > 1 or len(self._spools) > 1
        if show_bar:
            sort_key = self._settings.spool_sort if self._settings.spool_sort in VALID_SPOOL_SORTS else "id"
            sort_chip = Gtk.Button(label=f"Sort: {_SORT_LABELS[sort_key]}")
            sort_chip.set_can_focus(False)
            sort_chip.get_style_context().add_class("afc-filter-chip")
            sort_chip.connect("clicked", lambda _w: self._on_cycle_spool_sort())
            self._filter_box.pack_start(sort_chip, False, False, 0)

            if len(vendors) > 1:
                vendor_lbl = "Brand: All" if active_vendor == "ALL" else f"Brand: {active_vendor}"
                vendor_chip = Gtk.Button(label=vendor_lbl)
                vendor_chip.set_can_focus(False)
                vendor_chip.get_style_context().add_class("afc-filter-chip")
                if active_vendor != "ALL":
                    vendor_chip.get_style_context().add_class("afc-filter-active")
                    vendor_chip.get_style_context().add_class("active")
                vendor_chip.connect("clicked", lambda _w: self._on_cycle_spool_vendor())
                self._filter_box.pack_start(vendor_chip, False, False, 0)

            if len(chips) > 1:
                for mat in chips:
                    label = "All" if mat == "ALL" else ("Recent" if mat == "RECENT" else mat)
                    chip = Gtk.Button(label=label)
                    chip.set_can_focus(False)
                    chip.get_style_context().add_class("afc-filter-chip")
                    if mat == active_filter:
                        chip.get_style_context().add_class("afc-filter-active")
                        chip.get_style_context().add_class("active")
                    chip.connect("clicked", lambda _w, m=mat: self._on_select_material_filter(m))
                    self._filter_box.pack_start(chip, False, False, 0)
            self._filter_scroll.show()
        else:
            self._filter_scroll.hide()

        for child in self._spool_list_grid.get_children():
            self._spool_list_grid.remove(child)
            child.destroy()

        if self._spools_loading:
            lbl = Gtk.Label(label="Loading Spoolman inventory...")
            lbl.set_hexpand(True)
            lbl.get_style_context().add_class("afc-spool-status-label")
            self._spool_list_grid.attach(lbl, 0, 0, 1, 1)
            return

        if self._spools_error:
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
            box.set_hexpand(True)
            box.set_halign(Gtk.Align.CENTER)
            box.set_valign(Gtk.Align.CENTER)
            lbl = Gtk.Label(label=self._spools_error)
            lbl.set_line_wrap(True)
            lbl.set_justify(Gtk.Justification.CENTER)
            lbl.get_style_context().add_class("afc-spool-status-label")
            box.pack_start(lbl, False, False, 0)

            retry = Gtk.Button(label="Retry")
            retry.set_can_focus(False)
            retry.get_style_context().add_class("afc-quick-btn")
            retry.connect("clicked", lambda _w: self._fetch_spoolman_spools(force=True))
            box.pack_start(retry, False, False, 0)
            self._spool_list_grid.attach(box, 0, 0, 1, 1)
            return

        filtered = select_spools(
            self._spools,
            selection=active_filter,
            recent_ids=self._settings.recent_spools,
            lane_material=lane.material,
            sort_by=self._settings.spool_sort,
            vendor_filter=active_vendor,
        )
        if not filtered:
            lbl = Gtk.Label(label="No spools found.")
            lbl.set_hexpand(True)
            lbl.get_style_context().add_class("afc-spool-status-label")
            self._spool_list_grid.attach(lbl, 0, 0, 1, 1)
            return

        assigned_map = map_spools_to_lanes(self._state.lanes)
        cols = self._layout.spool_columns
        swatch_sz = 28 if self._layout.compact_header else 36

        first_end = min(len(filtered), self.SPOOL_INITIAL_CHUNK)
        for idx in range(first_end):
            spool = filtered[idx]
            btn = self._make_spool_row_button(spool, lane, assigned_map.get(spool.spool_id), swatch_sz)
            self._spool_list_grid.attach(btn, idx % cols, idx // cols, 1, 1)
        if first_end < len(filtered):
            GLib.idle_add(
                self._append_spool_chunk,
                token,
                lane.name,
                filtered,
                first_end,
                assigned_map,
                cols,
                swatch_sz,
            )
