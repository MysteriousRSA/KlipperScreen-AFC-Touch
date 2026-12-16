"""AFC Klipper status normalization and G-code command builders.

Pure-Python module (no GTK dependency) so it can be unit-tested on any host
and reused cleanly by the KlipperScreen GTK3 panel.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple


DEFAULT_SPOOL_COLOR = "#64748B"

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

_HEX_RE = re.compile(r"^#?([0-9a-fA-F]{6})([0-9a-fA-F]{2})?$")
_SAFE_TOKEN_RE = re.compile(r"^[A-Za-z0-9_.\-]+$")
_NAT_SORT_RE = re.compile(r"(\d+)")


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


def _clean_optional_int(value: Any) -> Optional[int]:
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    try:
        num = int(round(float(value)))
        return num if num > 0 else None
    except (ValueError, TypeError):
        return None


def _to_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        return value.strip().lower() in ("true", "1", "yes", "on")
    return False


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
    status: str = STATUS_EMPTY
    prep_sensor: bool = False
    load_sensor: bool = False
    is_active: bool = False
    raw_status: str = ""

    @property
    def status_label(self) -> str:
        return STATUS_LABELS.get(self.status, "Ready")

    @property
    def material_display(self) -> str:
        if self.material:
            return self.material
        if self.status == STATUS_EMPTY:
            return "No Filament"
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

    @property
    def active_lane(self) -> Optional[LaneInfo]:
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


def _extract_raw_lanes(printer_data: Dict[str, Any], afc_obj: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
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

    # Filament present and prepped in lane, not yet loaded into toolhead
    if prep or load or raw_lower in ("loaded", "ready", "prepped"):
        return STATUS_READY, False

    return STATUS_EMPTY, False


def parse_afc_state(printer_data: Optional[Dict[str, Any]]) -> AFCState:
    """Parse Moonraker/KlipperScreen printer status dict into a clean AFCState."""
    if not isinstance(printer_data, dict):
        return AFCState(available=False)

    afc_obj = printer_data.get("AFC")
    if not isinstance(afc_obj, dict):
        afc_obj = {}

    raw_lanes = _extract_raw_lanes(printer_data, afc_obj)
    available = bool(afc_obj or raw_lanes)

    print_stats = printer_data.get("print_stats")
    print_state = ""
    if isinstance(print_stats, dict):
        print_state = _clean_optional_str(print_stats.get("state")).lower()
    is_printing = print_state == "printing"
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
    if not bypass_active:
        # Check AFC_extruder or AFC_hub bypass indicators if present
        for obj_name, obj_val in printer_data.items():
            if obj_name.startswith("AFC_extruder") and isinstance(obj_val, dict):
                if _to_bool(obj_val.get("bypass_state")):
                    bypass_active = True
                    break

    error_state = _to_bool(afc_obj.get("error_state")) or current_state.lower() == "error"

    message = ""
    msg_val = afc_obj.get("message")
    if isinstance(msg_val, dict):
        message = _clean_optional_str(msg_val.get("message"))
        if _clean_optional_str(msg_val.get("type")).lower() == "error":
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
        tool_map = _clean_optional_str(data.get("map")).upper()
        unit = _clean_optional_str(data.get("unit"))
        if unit and unit not in unit_order:
            unit_order.append(unit)

        if is_active and current_load is None:
            current_load = lane_name

        lanes.append(
            LaneInfo(
                name=lane_name,
                display_name=format_lane_display_name(lane_name),
                tool_map=tool_map,
                unit=unit,
                color_hex=color_hex,
                has_custom_color=has_custom_color,
                material=material,
                weight_g=_clean_optional_int(data.get("weight")),
                spool_id=_clean_optional_int(data.get("spool_id")),
                status=status,
                prep_sensor=_to_bool(data.get("prep")),
                load_sensor=_to_bool(data.get("load")),
                is_active=is_active,
                raw_status=_clean_optional_str(data.get("status")),
            )
        )

    return AFCState(
        available=True,
        current_load=current_load,
        next_lane=next_lane,
        bypass_active=bypass_active,
        error_state=error_state,
        message=message,
        is_printing=is_printing,
        is_paused=is_paused,
        lanes=tuple(lanes),
        units=tuple(unit_order),
    )


def _validate_lane_name(lane_name: str) -> str:
    cleaned = str(lane_name).strip()
    if not cleaned or not _SAFE_TOKEN_RE.match(cleaned):
        raise ValueError(f"Invalid AFC lane name: {lane_name!r}")
    return cleaned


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
    return "AFC_PREP"


def gcode_reset() -> str:
    """Build AFC G-code to clear/reset an AFC error state."""
    return "AFC_RESET"
