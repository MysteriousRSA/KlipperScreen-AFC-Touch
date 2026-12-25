"""Pure-Python pre-print spool/material matching helpers for AFC Touch.

Parses Moonraker `server.files.list` and `server.files.metadata` responses,
ranks candidate loaded lanes by material match and color proximity, suggests
minimal unique tool assignments, and builds validated `SET_MAP` commands.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from ks_includes.afc_lite.afc_data import (
    STATUS_EMPTY,
    LaneInfo,
    _validate_lane_name,
    hex_to_rgb_float,
    normalize_hex_color,
)

_GCODE_EXTS = (".gcode", ".gco", ".g")
_TOOL_RE = re.compile(r"^T?(\d+)$", re.I)


@dataclass(frozen=True)
class GcodeFileEntry:
    """Normalized G-code file entry returned by Moonraker."""

    filename: str
    modified: float = 0.0
    size: int = 0

    @property
    def display_name(self) -> str:
        base = os.path.basename(self.filename.replace("\\", "/"))
        lower = base.lower()
        for ext in _GCODE_EXTS:
            if lower.endswith(ext):
                return base[: -len(ext)]
        return base


@dataclass(frozen=True)
class FileToolReq:
    """Filament requirement for one tool index declared in G-code metadata."""

    tool: str
    material: str = ""
    color_hex: str = ""
    filament_name: str = ""


def parse_gcode_files(payload: Any, limit: int = 40) -> Tuple[GcodeFileEntry, ...]:
    """Parse Moonraker `server.files.list` responses into recent G-code files."""
    items: Any = payload
    if isinstance(payload, dict):
        items = payload.get("result", payload.get("files", []))
    if not isinstance(items, list):
        return ()

    entries: List[GcodeFileEntry] = []
    for raw in items:
        if not isinstance(raw, dict):
            continue
        name = str(raw.get("path") or raw.get("filename") or "").strip()
        if not name:
            continue
        if not name.lower().endswith(_GCODE_EXTS):
            continue
        mod_raw = raw.get("modified", 0.0)
        size_raw = raw.get("size", 0)
        try:
            modified = float(mod_raw) if not isinstance(mod_raw, bool) else 0.0
        except (TypeError, ValueError):
            modified = 0.0
        try:
            size = int(size_raw) if not isinstance(size_raw, bool) else 0
        except (TypeError, ValueError):
            size = 0
        entries.append(GcodeFileEntry(filename=name, modified=modified, size=size))

    entries.sort(key=lambda e: (-e.modified, e.filename.lower()))
    return tuple(entries[: max(1, int(limit))])


def _split_meta_field(raw: Any) -> List[str]:
    if raw is None:
        return []
    if isinstance(raw, (list, tuple)):
        return [str(v).strip() for v in raw]
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return []
        sep = ";" if ";" in text else "," if ("," in text and not text.startswith("#")) else None
        if sep is None:
            return [text]
        return [part.strip() for part in text.split(sep)]
    return []


def _parse_tool_index(raw: Any) -> Optional[int]:
    if isinstance(raw, bool):
        return None
    if isinstance(raw, int) and raw >= 0:
        return raw
    if isinstance(raw, str):
        m = _TOOL_RE.match(raw.strip())
        if m:
            return int(m.group(1))
    return None


def parse_file_tool_reqs(metadata: Any) -> Tuple[FileToolReq, ...]:
    """Parse Moonraker `server.files.metadata` into per-tool filament requirements."""
    meta: Any = metadata
    if isinstance(metadata, dict) and isinstance(metadata.get("result"), dict):
        meta = metadata["result"]
    if not isinstance(meta, dict):
        return ()

    types = _split_meta_field(meta.get("filament_type"))
    colors_raw = meta.get("filament_colors")
    if not colors_raw:
        colors_raw = meta.get("extruder_colour")
    colors = _split_meta_field(colors_raw)
    names = _split_meta_field(meta.get("filament_name"))

    # Determine which tool indices the sliced file actually uses.
    indices: List[int] = []
    ref_raw = meta.get("referenced_tools")
    if isinstance(ref_raw, (list, tuple)):
        for item in ref_raw:
            idx = _parse_tool_index(item)
            if idx is not None and idx not in indices:
                indices.append(idx)
    if not indices:
        count = max(len(types), len(colors))
        if count == 0 and names:
            count = len(names)
        if count == 0:
            return ()
        # If slicer emitted a full filament table with blank entries, keep populated slots.
        indices = list(range(count))

    reqs: List[FileToolReq] = []
    for idx in sorted(indices):
        mat = types[idx].strip().upper() if idx < len(types) else ""
        color_hex = ""
        if idx < len(colors) and colors[idx]:
            parsed, ok = normalize_hex_color(colors[idx])
            if ok:
                color_hex = parsed
        fname = names[idx].strip() if idx < len(names) else ""
        reqs.append(FileToolReq(tool=f"T{idx}", material=mat, color_hex=color_hex, filament_name=fname))
    return tuple(reqs)


def _base_material(material: str) -> str:
    clean = (material or "").strip().upper()
    if not clean:
        return ""
    return re.split(r"[\s+\-/]", clean, maxsplit=1)[0]


def materials_match(req_material: str, lane_material: str) -> str:
    """Compare requested vs loaded material: 'exact' | 'base' | 'none'."""
    req = (req_material or "").strip().upper()
    loaded = (lane_material or "").strip().upper()
    if not req or not loaded:
        return "none"
    if req == loaded:
        return "exact"
    req_base = _base_material(req)
    loaded_base = _base_material(loaded)
    if req_base and req_base == loaded_base:
        return "base"
    return "none"


def _color_distance(hex_a: str, hex_b: str) -> float:
    if not hex_a or not hex_b:
        return 999999.0
    ra, ga, ba = hex_to_rgb_float(hex_a)
    rb, gb, bb = hex_to_rgb_float(hex_b)
    dr, dg, db = ra - rb, ga - gb, ba - bb
    return dr * dr + dg * dg + db * db


def _eligible_lanes(lanes: Iterable[LaneInfo]) -> List[LaneInfo]:
    return [
        lane for lane in lanes
        if lane.status != STATUS_EMPTY and "," not in (lane.tool_map or "")
    ]


def matching_lanes_for_req(req: FileToolReq, lanes: Iterable[LaneInfo]) -> Tuple[LaneInfo, ...]:
    """Return non-empty, single-mapped lanes sorted from best to worst match for `req`."""
    candidates = _eligible_lanes(lanes)

    def _rank(lane: LaneInfo):
        kind = materials_match(req.material, lane.material)
        if kind == "exact":
            mat_rank = 0
        elif kind == "base":
            mat_rank = 1
        elif lane.tool_map == req.tool:
            mat_rank = 2
        else:
            mat_rank = 3
        dist = _color_distance(req.color_hex, lane.color_hex if lane.has_custom_color else "")
        map_rank = 0 if lane.tool_map == req.tool else 1
        return (mat_rank, dist, map_rank, lane.name)

    candidates.sort(key=_rank)
    return tuple(candidates)


def suggest_tool_mapping(
    reqs: Sequence[FileToolReq],
    lanes: Iterable[LaneInfo],
) -> Dict[str, Optional[str]]:
    """Suggest unique lane assignments for every tool requirement."""
    eligible = _eligible_lanes(lanes)
    by_tool: Dict[str, LaneInfo] = {}
    for lane in eligible:
        if lane.tool_map and lane.tool_map not in by_tool:
            by_tool[lane.tool_map] = lane

    assigned: Dict[str, Optional[str]] = {r.tool: None for r in reqs}
    used: set = set()

    # Pass 1: preserve currently mapped lanes that already satisfy material (or no req material).
    for req in reqs:
        current = by_tool.get(req.tool)
        if current is None or current.name in used:
            continue
        if not req.material or materials_match(req.material, current.material) in ("exact", "base"):
            assigned[req.tool] = current.name
            used.add(current.name)

    # Pass 2: assign best unused exact/base material match.
    for req in reqs:
        if assigned[req.tool] is not None:
            continue
        for cand in matching_lanes_for_req(req, eligible):
            if cand.name in used:
                continue
            if req.material and materials_match(req.material, cand.material) in ("exact", "base"):
                assigned[req.tool] = cand.name
                used.add(cand.name)
                break

    # Pass 3: fall back to current mapped lane (even if mismatched) or first unused non-empty lane.
    for req in reqs:
        if assigned[req.tool] is not None:
            continue
        current = by_tool.get(req.tool)
        if current is not None and current.name not in used:
            assigned[req.tool] = current.name
            used.add(current.name)
            continue
        for cand in matching_lanes_for_req(req, eligible):
            if cand.name not in used:
                assigned[req.tool] = cand.name
                used.add(cand.name)
                break

    return assigned


def plan_map_commands(
    desired: Dict[str, Optional[str]],
    lanes: Iterable[LaneInfo],
    *,
    multiple_tool_mapping: bool = False,
) -> Tuple[str, ...]:
    """Build minimal validated `SET_MAP` commands to realize `desired`."""
    if multiple_tool_mapping:
        return ()
    by_name = {lane.name: lane for lane in lanes}
    commands: List[str] = []
    seen = set()
    for tool, lane_name in desired.items():
        if not lane_name:
            continue
        clean_tool = (tool or "").strip().upper()
        if not re.fullmatch(r"T\d+", clean_tool):
            continue
        lane = by_name.get(lane_name)
        if lane is None or "," in (lane.tool_map or ""):
            continue
        if lane.tool_map == clean_tool:
            continue
        safe_lane = _validate_lane_name(lane.name)
        cmd = f"SET_MAP LANE={safe_lane} MAP={clean_tool}"
        if cmd not in seen:
            seen.add(cmd)
            commands.append(cmd)
    return tuple(commands)
