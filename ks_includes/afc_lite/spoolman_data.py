"""Spoolman inventory parsing, filtering, and AFC G-code helpers.

Pure-Python module (no GTK dependency) for full unit testability.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Tuple

from ks_includes.afc_lite.afc_data import (
    DEFAULT_SPOOL_COLOR,
    LaneInfo,
    _clean_optional_int,
    _nonnegative_int,
    _clean_optional_str,
    _to_bool,
    _validate_lane_name,
    normalize_hex_color,
)


@dataclass(frozen=True)
class SpoolInfo:
    """Normalized Spoolman spool record for small-screen display."""

    spool_id: int
    name: str
    vendor: str = ""
    material: str = ""
    color_hex: str = DEFAULT_SPOOL_COLOR
    remaining_weight_g: Optional[int] = None
    initial_weight_g: Optional[int] = None
    archived: bool = False
    location: str = ""

    @property
    def display_title(self) -> str:
        if self.name:
            return self.name
        if self.vendor and self.material:
            return f"{self.vendor} {self.material}"
        if self.material:
            return f"{self.material} Spool"
        return f"Spool #{self.spool_id}"

    @property
    def weight_display(self) -> str:
        if self.remaining_weight_g is None:
            return ""
        if self.remaining_weight_g >= 1000:
            return f"{self.remaining_weight_g / 1000.0:.1f}kg"
        return f"{self.remaining_weight_g}g"

    @property
    def subtitle(self) -> str:
        parts: List[str] = [f"#{self.spool_id}"]
        if self.material:
            parts.append(self.material)
        if self.vendor:
            parts.append(self.vendor)
        if self.weight_display:
            parts.append(self.weight_display)
        return " · ".join(parts)


def _extract_spool_color(filament: Dict[str, Any]) -> str:
    """Resolve primary swatch color from color_hex or multi_color_hexes."""
    direct, ok = normalize_hex_color(filament.get("color_hex"))
    if ok:
        return direct

    multi = _clean_optional_str(filament.get("multi_color_hexes"))
    if multi:
        first = multi.split(",")[0].strip()
        parsed, multi_ok = normalize_hex_color(first)
        if multi_ok:
            return parsed

    return DEFAULT_SPOOL_COLOR


def parse_spoolman_spools(
    payload: Any,
    include_archived: bool = False,
) -> Tuple[SpoolInfo, ...]:
    """Parse Moonraker `/server/spoolman/proxy` (`/v1/spool`) responses.

    Accepts either a raw list of spool dicts or a Moonraker `{"result": [...]}`
    wrapper dict.
    """
    items: Any = payload
    if isinstance(payload, dict):
        items = payload.get("result", payload.get("spools", []))

    if not isinstance(items, list):
        return ()

    spools: List[SpoolInfo] = []
    for entry in items:
        if not isinstance(entry, dict):
            continue

        spool_id = _clean_optional_int(entry.get("id"))
        if spool_id is None:
            continue

        archived = _to_bool(entry.get("archived"))
        if archived and not include_archived:
            continue

        filament = entry.get("filament")
        if not isinstance(filament, dict):
            filament = {}

        vendor_obj = filament.get("vendor")
        vendor_name = ""
        if isinstance(vendor_obj, dict):
            vendor_name = _clean_optional_str(vendor_obj.get("name"))
        elif isinstance(vendor_obj, str):
            vendor_name = _clean_optional_str(vendor_obj)

        material = _clean_optional_str(filament.get("material")).upper()
        name = _clean_optional_str(filament.get("name"))
        color_hex = _extract_spool_color(filament)

        remaining = _nonnegative_int(entry.get("remaining_weight"))
        initial = _nonnegative_int(entry.get("initial_weight"))
        if initial is None:
            initial = _nonnegative_int(filament.get("weight"))
        location = _clean_optional_str(entry.get("location"))

        spools.append(
            SpoolInfo(
                spool_id=spool_id,
                name=name,
                vendor=vendor_name,
                material=material,
                color_hex=color_hex,
                remaining_weight_g=remaining,
                initial_weight_g=initial,
                archived=archived,
                location=location,
            )
        )

    spools.sort(key=lambda s: s.spool_id)
    return tuple(spools)


VALID_SPOOL_SORTS: Tuple[str, ...] = ("id", "weight", "name")


def extract_materials(spools: Iterable[SpoolInfo]) -> Tuple[str, ...]:
    """Return sorted unique non-empty material names for 1-tap filter pills."""
    mats = {s.material for s in spools if s.material}
    return tuple(sorted(mats))


def extract_vendors(spools: Iterable[SpoolInfo]) -> Tuple[str, ...]:
    """Return sorted unique non-empty vendor/brand names for 1-tap filter cycling."""
    vendors = {s.vendor.strip() for s in spools if s.vendor and s.vendor.strip()}
    return tuple(sorted(vendors, key=lambda v: v.lower()))


def filter_spools(
    spools: Iterable[SpoolInfo],
    material_filter: Optional[str] = None,
) -> Tuple[SpoolInfo, ...]:
    """Filter spools by uppercase material tag (or None/'ALL' for all)."""
    if not material_filter or material_filter.upper() == "ALL":
        return tuple(spools)
    target = material_filter.strip().upper()
    return tuple(s for s in spools if s.material == target)


def select_spools(
    spools: Iterable[SpoolInfo],
    selection: Optional[str] = None,
    recent_ids: Iterable[int] = (),
    lane_material: str = "",
    sort_by: str = "id",
    vendor_filter: Optional[str] = None,
) -> Tuple[SpoolInfo, ...]:
    """Pick and order spools for the picker.

    selection: None/'ALL', 'RECENT' (most recently used first), or a material.
    vendor_filter: None/'ALL' or a vendor/brand name (case-insensitive).
    sort_by: 'id' | 'weight' (most remaining first) | 'name' (A-Z).
    Spools matching the lane's current material sort first.
    """
    pool = tuple(spools)
    vendor_key = (vendor_filter or "").strip().lower()
    use_vendor = bool(vendor_key and vendor_key != "all")

    if selection and selection.upper() == "RECENT":
        by_id = {s.spool_id: s for s in pool}
        recent = [by_id[i] for i in recent_ids if i in by_id]
        if use_vendor:
            recent = [s for s in recent if s.vendor.strip().lower() == vendor_key]
        return tuple(recent)

    filtered = filter_spools(pool, selection)
    if use_vendor:
        filtered = tuple(s for s in filtered if s.vendor.strip().lower() == vendor_key)

    sort_key = (sort_by or "id").strip().lower()
    if sort_key not in VALID_SPOOL_SORTS:
        sort_key = "id"

    target = (lane_material or "").strip().upper()

    def _order(s: SpoolInfo):
        mat_rank = 0 if target and s.material == target else 1
        if sort_key == "weight":
            rem = s.remaining_weight_g if s.remaining_weight_g is not None else -1
            return (mat_rank, -rem, s.spool_id)
        if sort_key == "name":
            return (mat_rank, s.display_title.lower(), s.spool_id)
        return (mat_rank, s.spool_id)

    return tuple(sorted(filtered, key=_order))


def map_spools_to_lanes(lanes: Iterable[LaneInfo]) -> Dict[int, LaneInfo]:
    """Map Spoolman spool_id -> currently assigned LaneInfo."""
    mapping: Dict[int, LaneInfo] = {}
    for lane in lanes:
        if lane.spool_id is not None:
            mapping[lane.spool_id] = lane
    return mapping


def gcode_set_spool_id(lane_name: str, spool_id: int) -> str:
    """Build AFC G-code to assign a Spoolman spool ID to a lane."""
    safe_lane = _validate_lane_name(lane_name)
    sid = int(spool_id)
    if sid <= 0:
        raise ValueError(f"Invalid Spoolman spool_id: {spool_id!r}")
    return f"SET_SPOOL_ID LANE={safe_lane} SPOOL_ID={sid}"


def gcode_clear_spool_id(lane_name: str) -> str:
    """AFC treats any non-empty ID (including 0) as a lookup. Omit it to clear."""
    safe_lane = _validate_lane_name(lane_name)
    return f"SET_SPOOL_ID LANE={safe_lane}"


def _unwrap_proxy_list(payload: Any) -> List[Dict[str, Any]]:
    items: Any = payload
    if isinstance(payload, dict):
        items = payload.get("result", payload.get("items", []))
    if not isinstance(items, list):
        return []
    return [entry for entry in items if isinstance(entry, dict)]


def extract_created_id(payload: Any) -> Optional[int]:
    """Extract numeric id from a Spoolman POST response (raw or Moonraker-wrapped)."""
    obj = payload.get("result", payload) if isinstance(payload, dict) else payload
    if isinstance(obj, dict):
        return _clean_optional_int(obj.get("id"))
    return None


def find_matching_vendor_id(payload: Any, brand_name: str) -> Optional[int]:
    """Find an existing Spoolman vendor id by case-insensitive name."""
    target = brand_name.strip().lower()
    if not target:
        return None
    for entry in _unwrap_proxy_list(payload):
        if _clean_optional_str(entry.get("name")).lower() == target:
            return _clean_optional_int(entry.get("id"))
    return None


def find_matching_filament_id(
    payload: Any,
    vendor_id: Optional[int],
    material: str,
    color_hex: str,
    extruder_temp: Optional[int] = None,
    bed_temp: Optional[int] = None,
) -> Optional[int]:
    """Reuse a filament only if it also matches any requested temperature settings."""
    target_mat = material.strip().upper()
    target_hex, ok = normalize_hex_color(color_hex)
    if not ok or not target_mat:
        return None
    for entry in _unwrap_proxy_list(payload):
        v_obj = entry.get("vendor")
        v_id = _clean_optional_int(v_obj.get("id")) if isinstance(v_obj, dict) else _clean_optional_int(entry.get("vendor_id"))
        if vendor_id is not None and v_id != vendor_id:
            continue
        if extruder_temp is not None and _nonnegative_int(entry.get("settings_extruder_temp")) != extruder_temp:
            continue
        if bed_temp is not None and _nonnegative_int(entry.get("settings_bed_temp")) != bed_temp:
            continue
        mat = _clean_optional_str(entry.get("material")).upper()
        hex_val, hex_ok = normalize_hex_color(entry.get("color_hex"))
        if mat == target_mat and hex_ok and hex_val == target_hex:
            return _clean_optional_int(entry.get("id"))
    return None


def build_vendor_payload(brand_name: str) -> Dict[str, Any]:
    return {"name": brand_name.strip() or "Generic"}


def build_filament_payload(
    brand_name: str,
    vendor_id: Optional[int],
    material: str,
    color_label: str,
    color_hex: str,
    weight_g: int,
    density: float = 1.24,
    extruder_temp: Optional[int] = None,
    bed_temp: Optional[int] = None,
) -> Dict[str, Any]:
    norm_hex, _ = normalize_hex_color(color_hex)
    mat = material.strip().upper() or "PLA"
    label = color_label.strip() or norm_hex
    payload: Dict[str, Any] = {
        "name": f"{brand_name.strip()} {mat} {label}".strip(),
        "material": mat,
        "color_hex": norm_hex[1:],
        "weight": max(1, int(weight_g)),
        "density": float(density),
        "diameter": 1.75,
    }
    if vendor_id is not None:
        payload["vendor_id"] = vendor_id
    if extruder_temp is not None:
        payload["settings_extruder_temp"] = max(0, int(extruder_temp))
    if bed_temp is not None:
        payload["settings_bed_temp"] = max(0, int(bed_temp))
    return payload


def build_spool_payload(filament_id: int, weight_g: int) -> Dict[str, Any]:
    w = max(0, int(weight_g))
    return {
        "filament_id": int(filament_id),
        "initial_weight": w,
        "remaining_weight": w,
    }
