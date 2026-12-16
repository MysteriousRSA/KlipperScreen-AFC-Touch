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

        remaining = _clean_optional_int(entry.get("remaining_weight"))
        initial = _clean_optional_int(
            entry.get("initial_weight") or filament.get("weight")
        )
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


def extract_materials(spools: Iterable[SpoolInfo]) -> Tuple[str, ...]:
    """Return sorted unique non-empty material names for 1-tap filter pills."""
    mats = {s.material for s in spools if s.material}
    return tuple(sorted(mats))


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
) -> Tuple[SpoolInfo, ...]:
    """Pick and order spools for the picker.

    selection: None/'ALL', 'RECENT' (most recently used first), or a material.
    Spools matching the lane's current material sort first.
    """
    pool = tuple(spools)
    if selection and selection.upper() == "RECENT":
        by_id = {s.spool_id: s for s in pool}
        return tuple(by_id[i] for i in recent_ids if i in by_id)

    filtered = filter_spools(pool, selection)
    target = (lane_material or "").strip().upper()
    return tuple(
        sorted(filtered, key=lambda s: (0 if target and s.material == target else 1, s.spool_id))
    )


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
    """Build AFC G-code to unlink/clear the Spoolman spool from a lane."""
    safe_lane = _validate_lane_name(lane_name)
    return f"SET_SPOOL_ID LANE={safe_lane} SPOOL_ID=0"
