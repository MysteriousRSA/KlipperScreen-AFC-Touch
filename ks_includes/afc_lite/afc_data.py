"""AFC Klipper status normalization and G-code command builders.

Pure-Python module (no GTK dependency) so it can be unit-tested on any host
and reused cleanly by the KlipperScreen GTK3 panel.
"""

from __future__ import annotations

import colorsys
import re
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Tuple


DEFAULT_SPOOL_COLOR = "#64748B"
VIRTUAL_BYPASS = "filament_switch_sensor virtual_bypass"
PHYSICAL_BYPASS = "filament_switch_sensor bypass"
TOOLHEAD_SWITCH = "filament_switch_sensor toolhead_sensor"

STATUS_LOADED = "loaded"
STATUS_READY = "ready"
STATUS_EMPTY = "empty"
STATUS_ERROR = "error"
STATUS_BUSY = "busy"

STATUS_LABELS: Dict[str, str] = {
    STATUS_LOADED: "Loaded",
    STATUS_READY: "Ready",
    STATUS_EMPTY: "Empty",
    STATUS_ERROR: "Error",
    STATUS_BUSY: "Busy",
}

# Shape/icon per status so state never relies on color alone.
STATUS_ICONS: Dict[str, str] = {
    STATUS_LOADED: "✓",
    STATUS_READY: "●",
    STATUS_EMPTY: "–",
    STATUS_ERROR: "⚠",
    STATUS_BUSY: "…",
}

_IDLE_STATES = {"", "idle", "none", "ready", "error"}

_SAFE_MATERIAL_RE = re.compile(r"^[A-Za-z0-9_.+\-]{1,16}$")

_HEX_RE = re.compile(r"^#?([0-9a-fA-F]{6})([0-9a-fA-F]{2})?$")
_SAFE_TOKEN_RE = re.compile(r"^[A-Za-z0-9_.\-]+$")
_NAT_SORT_RE = re.compile(r"(\d+)")


def is_busy(current_state: Any) -> bool:
    return str(current_state or "").strip().lower() not in _IDLE_STATES


def natural_sort_key(text: str) -> List[Any]:
    """Sort 'lane2' before 'lane10'."""
    parts = _NAT_SORT_RE.split(str(text).lower())
    return [int(p) if p.isdigit() else p for p in parts]


def normalize_hex_color(value: Any, default: str = DEFAULT_SPOOL_COLOR) -> Tuple[str, bool]:
    """Normalize an AFC hex color string to '#RRGGBB'.

    Returns (normalized_hex, is_custom_color).
    """
    if value is None:
        return default, False
    raw = str(value).strip()
    if not raw or raw.lower() in ("none", "null", "n/a"):
        return default, False
    match = _HEX_RE.match(raw)
    if not match:
        return default, False
    return f"#{match.group(1).upper()}", True


def hex_to_rgb_float(hex_color: str) -> Tuple[float, float, float]:
    """Convert '#RRGGBB' to (r, g, b) floats in [0.0, 1.0] for Cairo."""
    norm, _ = normalize_hex_color(hex_color)
    r = int(norm[1:3], 16) / 255.0
    g = int(norm[3:5], 16) / 255.0
    b = int(norm[5:7], 16) / 255.0
    return r, g, b


def relative_luminance(hex_color: str) -> float:
    """Compute WCAG relative luminance in [0.0, 1.0]."""
    r, g, b = hex_to_rgb_float(hex_color)

    def _linear(c: float) -> float:
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    return 0.2126 * _linear(r) + 0.7152 * _linear(g) + 0.0722 * _linear(b)


def is_dark_color(hex_color: str) -> bool:
    """Return True if the filament color is dark enough to need a light ring."""
    return relative_luminance(hex_color) < 0.14


def is_very_light_color(hex_color: str) -> bool:
    """Return True if the filament color is very bright (e.g. white/ivory)."""
    return relative_luminance(hex_color) > 0.78


def format_lane_display_name(raw_name: str) -> str:
    """Turn 'lane1' -> 'Lane 1', 'leg2' -> 'Leg 2', 'lane_3' -> 'Lane 3'."""
    cleaned = str(raw_name).strip()
    if not cleaned:
        return "Lane"
    cleaned = cleaned.replace("_", " ")
    match = re.match(r"^([A-Za-z]+)\s*(\d+)$", cleaned)
    if match:
        prefix = match.group(1).capitalize()
        num = match.group(2)
        return f"{prefix} {num}"
    return cleaned.title()


def _clean_optional_str(value: Any) -> str:
    if value is None:
        return ""
    text = str(value).strip()
    if text.lower() in ("none", "null", "n/a", ""):
        return ""
    return text


def _nonnegative_int(value: Any) -> Optional[int]:
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
        return int(round(number)) if number >= 0 else None
    except (ValueError, TypeError, OverflowError):
        return None


def _clean_optional_int(value: Any) -> Optional[int]:
    """Positive identifiers and temperatures where zero means unset."""
    return _nonnegative_int(value) or None


def _to_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        return value.strip().lower() in ("true", "1", "yes", "on")
    return False


@dataclass(frozen=True)
class ExtruderInfo:
    """Normalized UI model for one AFC_extruder (single or toolchanger head)."""

    name: str
    extruder_name: str = "extruder"
    lane_loaded: Optional[str] = None
    on_shuttle: bool = False
    is_standalone: bool = False
    next_pickup: bool = False
    status: str = ""
    lanes: Tuple[str, ...] = field(default_factory=tuple)
    tool_start_status: Optional[bool] = None
    tool_end_status: Optional[bool] = None
    tool_start_type: str = ""
    temp_c: Optional[float] = None
    target_c: Optional[float] = None


@dataclass(frozen=True)
class LaneInfo:
    """Normalized UI model for a single AFC filament lane."""

    name: str
    display_name: str
    tool_map: str = ""
    unit: str = ""
    color_hex: str = DEFAULT_SPOOL_COLOR
    has_custom_color: bool = False
    material: str = ""
    weight_g: Optional[int] = None
    spool_id: Optional[int] = None
    spool_id_known: bool = False
    remember_spool: bool = False
    status: str = STATUS_EMPTY
    prep_sensor: bool = False
    load_sensor: bool = False
    is_active: bool = False
    raw_status: str = ""
    is_next: bool = False
    extruder_temp: Optional[int] = None
    bed_temp: Optional[int] = None
    loaded_to_hub: Optional[bool] = None
    runout_lane: Optional[str] = None
    extruder_name: str = ""
    on_shuttle: bool = False
    is_standalone: bool = False
    is_docked_loaded: bool = False

    @property
    def status_label(self) -> str:
        if self.on_shuttle:
            return "On Shuttle"
        if self.is_docked_loaded:
            return "Docked"
        return STATUS_LABELS.get(self.status, "Ready")

    @property
    def visual_state(self) -> str:
        """CSS state key for card/badge styling ('next' when up next & ready)."""
        if self.on_shuttle and self.status != STATUS_ERROR and self.status != STATUS_BUSY:
            return "loaded"
        if self.is_docked_loaded and self.status != STATUS_ERROR and self.status != STATUS_BUSY:
            return "next" if self.is_next else "ready"
        if self.is_next and self.status == STATUS_READY:
            return "next"
        return self.status

    @property
    def badge_text(self) -> str:
        """Badge text with a leading shape icon; 'UP NEXT' marks the upcoming lane."""
        if self.status not in (STATUS_ERROR, STATUS_BUSY):
            if self.on_shuttle:
                return "✓ ACTIVE"
            if self.is_next and (self.status == STATUS_READY or self.is_docked_loaded):
                return "→ UP NEXT"
            if self.is_docked_loaded:
                return "● DOCKED"
        if self.is_next and self.status == STATUS_READY:
            return "→ UP NEXT"
        icon = STATUS_ICONS.get(self.status, "")
        return f"{icon} {self.status_label.upper()}".strip()

    @property
    def color_name(self) -> str:
        return color_name(self.color_hex) if self.has_custom_color else ""

    def path_summary(self, toolhead_sensor: Optional[bool] = None) -> str:
        """Plain-language sensor path line for error diagnosis."""
        parts = [f"Lane {'✓' if (self.prep_sensor or self.load_sensor) else '✗'}"]
        if self.loaded_to_hub is not None:
            parts.append(f"Hub {'✓' if self.loaded_to_hub else '✗'}")
        if toolhead_sensor is not None:
            parts.append(f"Toolhead {'✓' if toolhead_sensor else '✗'}")
        return "Sensors: " + " · ".join(parts)

    @property
    def material_display(self) -> str:
        if self.status == STATUS_EMPTY:
            return "No Filament"
        if self.material:
            return self.material
        return "Unknown"

    @property
    def weight_display(self) -> str:
        if self.weight_g is None:
            return ""
        if self.weight_g >= 1000:
            return f"{self.weight_g / 1000.0:.1f}kg"
        return f"{self.weight_g}g"


@dataclass(frozen=True)
class AFCState:
    """Normalized top-level AFC state for KlipperScreen rendering."""

    available: bool = False
    current_load: Optional[str] = None
    next_lane: Optional[str] = None
    bypass_active: bool = False
    error_state: bool = False
    message: str = ""
    is_printing: bool = False
    is_paused: bool = False
    lanes: Tuple[LaneInfo, ...] = field(default_factory=tuple)
    units: Tuple[str, ...] = field(default_factory=tuple)
    current_state: str = ""
    extruder_temp_c: Optional[float] = None
    extruder_target_c: Optional[float] = None
    bed_temp_c: Optional[float] = None
    bed_target_c: Optional[float] = None
    toolhead_sensor: Optional[bool] = None
    # None means no unambiguous, matching virtual switch and AFC report.
    virtual_bypass: Optional[bool] = None
    toolchange_progress: str = ""
    extruders: Tuple[ExtruderInfo, ...] = field(default_factory=tuple)
    is_toolchanger: bool = False
    shuttle_extruder: Optional[str] = None
    multiple_tool_mapping: bool = False

    def needs_bed_heat(self, target_c: Optional[int]) -> bool:
        """True if lane defines a bed temp > 0 and the bed is not yet heated/heating to it."""
        if target_c is None or target_c <= 0:
            return False
        if self.bed_target_c is not None and self.bed_target_c >= float(target_c) - 1.0:
            return False
        if self.bed_temp_c is not None and self.bed_temp_c >= float(target_c) - 2.0:
            return False
        return True

    @property
    def is_nozzle_cold(self) -> bool:
        """True if nozzle temperature is known and below safe filament-swap temp."""
        if self.extruder_temp_c is None:
            return False
        if self.extruder_target_c is not None and self.extruder_target_c >= 170.0:
            return False
        return self.extruder_temp_c < 170.0

    def extruder_temp_for_lane(self, lane: Optional[LaneInfo]) -> Optional[float]:
        """Return temperature in C for the lane's assigned extruder (or default)."""
        if lane is not None and lane.extruder_name:
            for ext in self.extruders:
                if ext.extruder_name == lane.extruder_name and ext.temp_c is not None:
                    return ext.temp_c
        return self.extruder_temp_c

    def is_lane_nozzle_cold(self, lane: Optional[LaneInfo]) -> bool:
        """True if the lane's assigned extruder (or default extruder) is known cold."""
        if lane is not None and lane.extruder_name:
            for ext in self.extruders:
                if ext.extruder_name == lane.extruder_name and ext.temp_c is not None:
                    if ext.target_c is not None and ext.target_c >= 170.0:
                        return False
                    return ext.temp_c < 170.0
        return self.is_nozzle_cold

    def extruder_for_lane(self, lane_name: str) -> Optional[ExtruderInfo]:
        for ext in self.extruders:
            if ext.lane_loaded == lane_name or lane_name in ext.lanes:
                return ext
        return None

    def toolhead_sensor_for_lane(self, lane: Optional[LaneInfo]) -> Optional[bool]:
        """Return tool_start/tool_end sensor state for a specific lane's extruder."""
        if lane is not None:
            ext = self.extruder_for_lane(lane.name)
            if ext is not None:
                if ext.tool_start_status is not None:
                    return ext.tool_start_status
                if ext.tool_end_status is not None:
                    return ext.tool_end_status
        return self.toolhead_sensor

    @property
    def busy_stage(self) -> str:
        """Current AFC activity (e.g. 'Loading'), or '' when idle/errored."""
        state = self.current_state.strip()
        return state if is_busy(state) else ""

    @property
    def active_lane(self) -> Optional[LaneInfo]:
        if self.is_toolchanger:
            for lane in self.lanes:
                if lane.on_shuttle:
                    return lane
        for lane in self.lanes:
            if lane.is_active:
                return lane
        return None

    def get_lane(self, name: str) -> Optional[LaneInfo]:
        for lane in self.lanes:
            if lane.name == name:
                return lane
        return None


def _merge_lane_dict(target: Dict[str, Dict[str, Any]], lane_name: str, data: Any) -> None:
    if not lane_name or not isinstance(data, dict):
        return
    existing = target.setdefault(lane_name, {})
    for key, val in data.items():
        if val is not None or key not in existing:
            existing[key] = val


def extract_raw_lanes(printer_data: Dict[str, Any], afc_obj: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    """Collect lane dictionaries across all AFC Klipper object schema variants."""
    raw_lanes: Dict[str, Dict[str, Any]] = {}

    # 1. Nested under AFC["lanes"] (either list of names or dict of lane_name -> dict)
    afc_lanes = afc_obj.get("lanes")
    if isinstance(afc_lanes, dict):
        for lane_name, lane_data in afc_lanes.items():
            _merge_lane_dict(raw_lanes, str(lane_name), lane_data)
    elif isinstance(afc_lanes, list):
        for lane_name in afc_lanes:
            if isinstance(lane_name, str) and lane_name.strip():
                raw_lanes.setdefault(lane_name.strip(), {})

    # 2. Nested under AFC unit dicts (e.g., AFC["Turtle_1"]["lane1"] = {...})
    reserved_keys = {
        "current_load",
        "current_lane",
        "next_lane",
        "current_state",
        "error_state",
        "bypass_state",
        "bypass",
        "quiet_mode",
        "led_state",
        "lanes",
        "units",
        "system",
        "message",
        "extruders",
        "hubs",
        "buffers",
    }
    for key, val in afc_obj.items():
        if key in reserved_keys or not isinstance(val, dict):
            continue
        for sub_key, sub_val in val.items():
            if isinstance(sub_val, dict) and any(
                k in sub_val for k in ("load", "prep", "color", "material", "map", "status", "lane")
            ):
                merged = dict(sub_val)
                merged.setdefault("unit", key)
                _merge_lane_dict(raw_lanes, str(sub_key), merged)

    # 3. Direct Klipper objects: "AFC_stepper <lane>" and "AFC_lane <lane>"
    for obj_name, obj_val in printer_data.items():
        if not isinstance(obj_val, dict):
            continue
        if obj_name.startswith("AFC_stepper "):
            lane_name = obj_name[len("AFC_stepper "):].strip()
            _merge_lane_dict(raw_lanes, lane_name, obj_val)
        elif obj_name.startswith("AFC_lane "):
            lane_name = obj_name[len("AFC_lane "):].strip()
            _merge_lane_dict(raw_lanes, lane_name, obj_val)

    return raw_lanes


def _determine_lane_status(
    lane_name: str,
    data: Dict[str, Any],
    current_load: Optional[str],
    global_error: bool,
    current_state: str,
) -> Tuple[str, bool]:
    """Determine normalized status and whether the lane is active in the toolhead."""
    raw_status = _clean_optional_str(data.get("status"))
    raw_lower = raw_status.lower()

    prep = _to_bool(data.get("prep"))
    load = _to_bool(data.get("load"))
    tool_loaded = _to_bool(data.get("tool_loaded"))

    is_active = bool(
        (current_load and lane_name == current_load)
        or tool_loaded
        or raw_lower == "tooled"
    )

    if "error" in raw_lower or "fault" in raw_lower or "jam" in raw_lower:
        return STATUS_ERROR, is_active

    if any(word in raw_lower for word in ("loading", "unloading", "ejecting", "busy")):
        return STATUS_BUSY, is_active

    if is_active:
        if global_error and current_state.lower() == "error":
            return STATUS_ERROR, True
        return STATUS_LOADED, True

    # If prep sensor explicitly reports empty (e.g. CFS slot emptied while load stays latched),
    # or filament_status reports Not Ready, treat the lane as empty.
    filament_status = _clean_optional_str(data.get("filament_status")).lower()
    if "prep" in data and not prep:
        return STATUS_EMPTY, False
    if filament_status in ("not ready", "empty"):
        return STATUS_EMPTY, False

    # Filament present and prepped in lane, not yet loaded into toolhead
    if prep or load or raw_lower in ("loaded", "ready", "prepped"):
        return STATUS_READY, False

    return STATUS_EMPTY, False


def _toolchange_progress(afc: Dict[str, Any]) -> str:
    current, total = afc.get("current_toolchange"), afc.get("number_of_toolchanges")
    if type(current) is int and type(total) is int and 0 <= current <= total and total > 0:
        return f"{current}/{total}"
    return ""


def complete_afc_snapshot(status: Dict[str, Any], objects: Iterable[str]) -> bool:
    """Missing Klipper objects return {}. Never fill missing lane data from an older poll."""
    afc, stats = status.get("AFC"), status.get("print_stats")
    if not isinstance(afc, dict) or not afc or not isinstance(stats, dict) or "state" not in stats:
        return False
    for name in objects:
        if name.startswith(("AFC_stepper ", "AFC_lane ")):
            if not isinstance(status.get(name), dict) or not status[name]:
                return False
    # A name in AFC.lanes alone is insufficient. Some AFC versions embed the
    # lane readings directly in the AFC object instead of separate steppers.
    return all(extract_raw_lanes(status, afc).values())


def sd_print_active(printer_data: Dict[str, Any]) -> bool:
    sd = printer_data.get("virtual_sdcard")
    return isinstance(sd, dict) and _to_bool(sd.get("is_active"))


def parse_afc_state(printer_data: Optional[Dict[str, Any]]) -> AFCState:
    """Parse Moonraker/KlipperScreen printer status dict into a clean AFCState."""
    if not isinstance(printer_data, dict):
        return AFCState(available=False)

    afc_obj = printer_data.get("AFC")
    if not isinstance(afc_obj, dict):
        afc_obj = {}

    raw_lanes = extract_raw_lanes(printer_data, afc_obj)
    available = bool(afc_obj or raw_lanes)

    print_stats = printer_data.get("print_stats")
    print_state = ""
    if isinstance(print_stats, dict):
        print_state = _clean_optional_str(print_stats.get("state")).lower()
    is_printing = print_state == "printing" or sd_print_active(printer_data)
    is_paused = print_state == "paused"

    if not available:
        return AFCState(
            available=False,
            is_printing=is_printing,
            is_paused=is_paused,
        )

    current_load = _clean_optional_str(
        afc_obj.get("current_load") or afc_obj.get("current_lane")
    ) or None
    next_lane = _clean_optional_str(afc_obj.get("next_lane")) or None
    current_state = _clean_optional_str(afc_obj.get("current_state"))

    bypass_active = _to_bool(afc_obj.get("bypass_state")) or _to_bool(afc_obj.get("bypass"))
    toolhead_sensor: Optional[bool] = None
    extruders: List[ExtruderInfo] = []
    lane_to_ext: Dict[str, ExtruderInfo] = {}
    ext_by_name: Dict[str, ExtruderInfo] = {}
    shuttle_extruder: Optional[str] = None
    for obj_name in sorted(printer_data.keys(), key=natural_sort_key):
        obj_val = printer_data.get(obj_name)
        if obj_name.startswith("AFC_extruder") and isinstance(obj_val, dict):
            if not bypass_active and _to_bool(obj_val.get("bypass_state")):
                bypass_active = True
            t_start = _to_bool(obj_val["tool_start_status"]) if "tool_start_status" in obj_val else None
            t_end = _to_bool(obj_val["tool_end_status"]) if "tool_end_status" in obj_val else None
            if toolhead_sensor is None:
                if t_start is not None:
                    toolhead_sensor = t_start
                elif t_end is not None:
                    toolhead_sensor = t_end
            short_name = obj_name.split(" ", 1)[1].strip() if " " in obj_name else obj_name
            th_name = _clean_optional_str(obj_val.get("extruder_name")) or short_name or "extruder"
            heater_obj = printer_data.get(th_name)
            h_temp: Optional[float] = None
            h_target: Optional[float] = None
            if isinstance(heater_obj, dict):
                try:
                    if heater_obj.get("temperature") is not None:
                        h_temp = float(heater_obj.get("temperature"))
                    if heater_obj.get("target") is not None:
                        h_target = float(heater_obj.get("target"))
                except (ValueError, TypeError):
                    pass
            ext_lanes = tuple(
                str(ln).strip() for ln in (obj_val.get("lanes") or ()) if str(ln).strip()
            ) if isinstance(obj_val.get("lanes"), (list, tuple)) else ()
            ext_info = ExtruderInfo(
                name=short_name,
                extruder_name=th_name,
                lane_loaded=_clean_optional_str(obj_val.get("lane_loaded")) or None,
                on_shuttle=_to_bool(obj_val.get("on_shuttle")),
                is_standalone=_to_bool(obj_val.get("is_standalone")),
                next_pickup=_to_bool(obj_val.get("next_pickup")),
                status=_clean_optional_str(obj_val.get("status")),
                lanes=ext_lanes,
                tool_start_status=t_start,
                tool_end_status=t_end,
                tool_start_type=_clean_optional_str(obj_val.get("tool_start")).lower(),
                temp_c=h_temp,
                target_c=h_target,
            )
            extruders.append(ext_info)
            ext_by_name[short_name] = ext_info
            ext_by_name[th_name] = ext_info
            if ext_info.on_shuttle and shuttle_extruder is None:
                shuttle_extruder = ext_info.extruder_name
            for ln in ext_lanes:
                lane_to_ext.setdefault(ln, ext_info)
            if ext_info.lane_loaded:
                lane_to_ext.setdefault(ext_info.lane_loaded, ext_info)

    is_toolchanger = len(extruders) > 1 or any(e.is_standalone for e in extruders)

    # Physical bypass uses filament presence. AFC's virtual switch uses enabled
    # and can be switched back off by AFC when a lane is loaded.
    physical = printer_data.get(PHYSICAL_BYPASS)
    virtual = printer_data.get(VIRTUAL_BYPASS)
    virtual_bypass = None
    if isinstance(physical, dict) and _to_bool(physical.get("filament_detected")):
        bypass_active = True
    if not physical and isinstance(virtual, dict):
        enabled = virtual.get("enabled")
        if isinstance(enabled, bool) and enabled is afc_obj.get("bypass_state") and enabled is bypass_active:
            virtual_bypass = enabled

    extruder_obj = printer_data.get("extruder")
    extruder_temp_c: Optional[float] = None
    extruder_target_c: Optional[float] = None
    if isinstance(extruder_obj, dict):
        try:
            if extruder_obj.get("temperature") is not None:
                extruder_temp_c = float(extruder_obj.get("temperature"))
            if extruder_obj.get("target") is not None:
                extruder_target_c = float(extruder_obj.get("target"))
        except (ValueError, TypeError):
            pass

    bed_obj = printer_data.get("heater_bed")
    bed_temp_c: Optional[float] = None
    bed_target_c: Optional[float] = None
    if isinstance(bed_obj, dict):
        try:
            if bed_obj.get("temperature") is not None:
                bed_temp_c = float(bed_obj.get("temperature"))
            if bed_obj.get("target") is not None:
                bed_target_c = float(bed_obj.get("target"))
        except (ValueError, TypeError):
            pass

    explicit_error = afc_obj.get("error_state")
    error_state = _to_bool(explicit_error) or current_state.lower() == "error"

    message = ""
    msg_val = afc_obj.get("message")
    if isinstance(msg_val, dict):
        message = _clean_optional_str(msg_val.get("message"))
        if explicit_error in (None, "") and _clean_optional_str(msg_val.get("type")).lower() == "error":
            error_state = True
    else:
        message = _clean_optional_str(msg_val)

    lanes: List[LaneInfo] = []
    unit_order: List[str] = []

    for lane_name in sorted(raw_lanes.keys(), key=natural_sort_key):
        data = raw_lanes[lane_name]
        status, is_active = _determine_lane_status(
            lane_name=lane_name,
            data=data,
            current_load=current_load,
            global_error=error_state,
            current_state=current_state,
        )
        color_hex, has_custom_color = normalize_hex_color(data.get("color"))
        material = _clean_optional_str(data.get("material")).upper()
        mapping = data.get("map")
        if isinstance(mapping, list):
            mapping = ", ".join(str(tool) for tool in mapping)
        tool_map = _clean_optional_str(mapping).upper()
        unit = _clean_optional_str(data.get("unit"))
        if unit and unit not in unit_order:
            unit_order.append(unit)

        if is_active and current_load is None and not is_toolchanger:
            current_load = lane_name

        runout_raw = _clean_optional_str(data.get("runout_lane"))
        runout_lane = None if runout_raw.upper() in ("", "NONE") else runout_raw
        loaded_to_hub = _to_bool(data["loaded_to_hub"]) if "loaded_to_hub" in data and data["loaded_to_hub"] is not None else None
        extruder_temp = _clean_optional_int(data.get("extruder_temp"))
        bed_temp = _nonnegative_int(data.get("bed_temp"))

        raw_ext_ref = _clean_optional_str(data.get("extruder"))
        ext_info = lane_to_ext.get(lane_name) or (ext_by_name.get(raw_ext_ref) if raw_ext_ref else None)
        ext_name = ext_info.extruder_name if ext_info is not None else (raw_ext_ref if is_toolchanger else "")
        is_standalone = bool(ext_info.is_standalone) if ext_info is not None else False
        lane_loaded_here = bool(
            is_active or (ext_info is not None and ext_info.lane_loaded == lane_name)
        )
        lane_on_shuttle = bool(is_toolchanger and ext_info is not None and ext_info.on_shuttle and lane_loaded_here)
        lane_docked_loaded = bool(is_toolchanger and lane_loaded_here and not lane_on_shuttle)
        lane_is_next = bool(
            (next_lane and lane_name == next_lane and not lane_on_shuttle and not (is_active and not is_toolchanger))
            or (
                is_toolchanger and ext_info is not None and ext_info.next_pickup
                and not lane_on_shuttle
                and (lane_loaded_here or ext_info.is_standalone)
            )
        )

        lanes.append(
            LaneInfo(
                name=lane_name,
                display_name=format_lane_display_name(lane_name),
                tool_map=tool_map,
                unit=unit,
                color_hex=color_hex,
                has_custom_color=has_custom_color,
                material=material,
                weight_g=_nonnegative_int(data.get("weight")),
                spool_id=_clean_optional_int(data.get("spool_id")),
                spool_id_known="spool_id" in data and (
                    data["spool_id"] in (None, "") or _clean_optional_int(data["spool_id"]) is not None
                ),
                remember_spool=_to_bool(data.get("remember_spool")),
                status=status,
                prep_sensor=_to_bool(data.get("prep")),
                load_sensor=_to_bool(data.get("load")),
                is_active=is_active,
                raw_status=_clean_optional_str(data.get("status")),
                is_next=lane_is_next,
                extruder_temp=extruder_temp,
                bed_temp=bed_temp,
                loaded_to_hub=loaded_to_hub,
                runout_lane=runout_lane,
                extruder_name=ext_name,
                on_shuttle=lane_on_shuttle,
                is_standalone=is_standalone,
                is_docked_loaded=lane_docked_loaded,
            )
        )

    return AFCState(
        available=True,
        current_load=current_load,
        next_lane=next_lane,
        bypass_active=bypass_active,
        virtual_bypass=virtual_bypass,
        error_state=error_state,
        message=message,
        is_printing=is_printing,
        is_paused=is_paused,
        lanes=tuple(lanes),
        units=tuple(unit_order),
        current_state=current_state,
        extruder_temp_c=extruder_temp_c,
        extruder_target_c=extruder_target_c,
        bed_temp_c=bed_temp_c,
        bed_target_c=bed_target_c,
        toolhead_sensor=toolhead_sensor,
        toolchange_progress=_toolchange_progress(afc_obj),
        extruders=tuple(extruders),
        is_toolchanger=is_toolchanger,
        shuttle_extruder=shuttle_extruder,
        multiple_tool_mapping=_to_bool(afc_obj.get("multiple_tool_mapping")),
    )


def _validate_lane_name(lane_name: str) -> str:
    cleaned = str(lane_name).strip()
    if not cleaned or not _SAFE_TOKEN_RE.match(cleaned):
        raise ValueError(f"Invalid AFC lane name: {lane_name!r}")
    return cleaned


def gcode_virtual_bypass(enabled: bool) -> str:
    return f"SET_FILAMENT_SENSOR SENSOR=virtual_bypass ENABLE={1 if enabled else 0}"


def gcode_toolhead_smart(enabled: bool) -> str:
    return f"SET_FILAMENT_SENSOR SENSOR=toolhead_sensor SMART={1 if enabled else 0}"


def gcode_load_lane(lane_name: str) -> str:
    """Build AFC G-code to load the specified lane into the toolhead."""
    safe = _validate_lane_name(lane_name)
    return f"CHANGE_TOOL LANE={safe}"


def gcode_unload_tool() -> str:
    """Build AFC G-code to unload the currently active lane from the toolhead."""
    return "TOOL_UNLOAD"


def gcode_eject_lane(lane_name: str) -> str:
    """Build AFC G-code to eject/unload a spool out of its lane."""
    safe = _validate_lane_name(lane_name)
    return f"LANE_UNLOAD LANE={safe}"


def gcode_prep() -> str:
    """Build AFC G-code to run lane preparation check."""
    return "PREP"


def gcode_reset() -> str:
    """Build AFC G-code to clear/reset an AFC error state."""
    return "RESET_FAILURE"


def blend_hex(fg_hex: str, bg_hex: str, alpha: float) -> str:
    """Composite fg over bg at the given alpha; returns '#RRGGBB'."""
    fr, fg, fb = hex_to_rgb_float(fg_hex)
    br, bg, bb = hex_to_rgb_float(bg_hex)
    mixed = [alpha * f + (1.0 - alpha) * b for f, b in ((fr, br), (fg, bg), (fb, bb))]
    return "#{:02X}{:02X}{:02X}".format(*[int(round(c * 255)) for c in mixed])


def contrast_ratio(hex_a: str, hex_b: str) -> float:
    """WCAG 2.x contrast ratio between two colors (1.0 to 21.0)."""
    la = relative_luminance(hex_a)
    lb = relative_luminance(hex_b)
    lighter, darker = max(la, lb), min(la, lb)
    return (lighter + 0.05) / (darker + 0.05)


def color_name(hex_color: str) -> str:
    """Plain-language color name so color is never conveyed by swatch alone."""
    r, g, b = hex_to_rgb_float(hex_color)
    h, s, v = colorsys.rgb_to_hsv(r, g, b)
    hue = h * 360.0

    if v < 0.18:
        return "Black"
    if s < 0.15:
        if v > 0.92:
            return "White"
        if v > 0.65:
            return "Light Gray"
        if v > 0.35:
            return "Gray"
        return "Dark Gray"

    if hue < 15 or hue >= 345:
        return "Pink" if (s < 0.5 and v > 0.8) else "Red"
    if hue < 45:
        return "Brown" if v < 0.6 else "Orange"
    if hue < 70:
        return "Olive" if v < 0.5 else "Yellow"
    if hue < 160:
        return "Green"
    if hue < 190:
        return "Teal"
    if hue < 215:
        return "Sky Blue"
    if hue < 255:
        return "Blue"
    if hue < 300:
        return "Purple"
    return "Pink"


def custom_color(value: str) -> Optional[str]:
    value = value.strip()
    if re.fullmatch(r"#?[0-9a-fA-F]{6}", value):
        return "#" + value.lstrip("#").upper()
    parts = [part.strip() for part in value.split(",")]
    if len(parts) == 3 and all(re.fullmatch(r"[0-9]{1,3}", n) and int(n) <= 255 for n in parts):
        return "#" + "".join(f"{int(n):02X}" for n in parts)
    return None


def gcode_set_color(lane_name: str, color_hex: str) -> str:
    """Build AFC G-code to set a lane's filament color (no Spoolman needed)."""
    safe_lane = _validate_lane_name(lane_name)
    normalized, ok = normalize_hex_color(color_hex)
    if not ok:
        raise ValueError(f"Invalid color: {color_hex!r}")
    return f"SET_COLOR LANE={safe_lane} COLOR={normalized[1:]}"


def valid_material(material: str) -> bool:
    return bool(_SAFE_MATERIAL_RE.fullmatch(material.strip()))


def gcode_set_material(lane_name: str, material: str) -> str:
    """Build AFC G-code to set a lane's filament material (no Spoolman needed)."""
    safe_lane = _validate_lane_name(lane_name)
    cleaned = str(material).strip()
    if not valid_material(cleaned):
        raise ValueError(f"Invalid material: {material!r}")
    return f"SET_MATERIAL LANE={safe_lane} MATERIAL={cleaned.upper()}"


def nozzle_target(temp_c: Optional[int]) -> int:
    return min(320, int(temp_c)) if temp_c is not None and temp_c >= 170 else 200


def bed_target(temp_c: int) -> int:
    return max(0, min(160, int(temp_c)))


def gcode_preheat(temp_c: int, heater: str = "extruder") -> str:
    target = nozzle_target(temp_c)
    clean = (heater or "extruder").strip()
    if clean == "extruder":
        return f"M104 S{target}"
    if not re.fullmatch(r"[a-zA-Z0-9_]+", clean):
        raise ValueError(f"Invalid heater name: {heater!r}")
    return f"SET_HEATER_TEMPERATURE HEATER={clean} TARGET={target}"


def gcode_select_tool(extruder_name: str) -> str:
    """Build AFC_Toolchanger command to select/pick up a toolhead."""
    clean = (extruder_name or "").strip()
    if not clean or not re.fullmatch(r"[a-zA-Z0-9_]+", clean):
        raise ValueError(f"Invalid tool/extruder name: {extruder_name!r}")
    return f"AFC_SELECT_TOOL TOOL={clean}"


def gcode_unselect_tool() -> str:
    """Build AFC_Toolchanger command to unselect/dock the current toolhead."""
    return "AFC_UNSELECT_TOOL"


def gcode_set_toolhead_led(tool_map: str, turn_on: bool) -> str:
    """Build AFC_Toolchanger command to toggle a specific toolhead's LEDs."""
    clean = (tool_map or "").strip().upper()
    if not clean or not re.fullmatch(r"T\d+", clean):
        raise ValueError(f"Invalid tool map: {tool_map!r}")
    return f"AFC_SET_TOOLHEAD_LED MAP={clean} TURN_ON={1 if turn_on else 0}"


def gcode_virtual_tool_start(afc_extruder_name: str, enabled: bool) -> str:
    """Build command to toggle a standalone toolhead's virtual tool_start sensor."""
    clean = (afc_extruder_name or "").strip()
    if not clean or not re.fullmatch(r"[a-zA-Z0-9_]+", clean):
        raise ValueError(f"Invalid AFC extruder name: {afc_extruder_name!r}")
    return f"SET_FILAMENT_SENSOR SENSOR={clean}_tool_start ENABLE={1 if enabled else 0}"


def gcode_preheat_bed(temp_c: int) -> str:
    return f"M140 S{bed_target(temp_c)}"


def gcode_set_runout(lane_name: str, backup_lane: Optional[str]) -> str:
    """Build AFC G-code to set or clear infinite-spool runout backup lane."""
    safe_lane = _validate_lane_name(lane_name)
    if not backup_lane or str(backup_lane).strip().upper() == "NONE":
        return f"SET_RUNOUT LANE={safe_lane} RUNOUT=NONE"
    safe_backup = _validate_lane_name(str(backup_lane))
    if safe_backup == safe_lane:
        raise ValueError("Backup lane cannot be the same as target lane")
    return f"SET_RUNOUT LANE={safe_lane} RUNOUT={safe_backup}"


def gcode_set_weight(lane_name: str, weight_g: int) -> str:
    """Build AFC G-code to set remaining spool weight (grams) on a lane."""
    safe_lane = _validate_lane_name(lane_name)
    safe_w = max(0, min(10000, int(weight_g)))
    return f"SET_WEIGHT LANE={safe_lane} WEIGHT={safe_w}"


def gcode_set_spool_temp(lane_name: str, extruder_temp: int, bed_temp: int) -> str:
    """Build AFC G-code to set extruder and bed temperatures on a lane."""
    safe_lane = _validate_lane_name(lane_name)
    safe_ext = max(0, min(450, int(extruder_temp)))
    safe_bed = max(0, min(160, int(bed_temp)))
    return f"AFC_SET_SPOOL_TEMP LANE={safe_lane} BED_TEMP={safe_bed} EXTRUDER_TEMP={safe_ext}"
