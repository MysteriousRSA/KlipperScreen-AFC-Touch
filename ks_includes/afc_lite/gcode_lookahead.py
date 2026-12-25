"""Lightweight mid-print G-code toolchange lookahead for AFC Touch.

AFC only populates ``AFC.next_lane`` while ``CHANGE_TOOL`` is actively running
and clears it back to ``None`` in ``finally:`` once the swap finishes. When
Klipper's ``virtual_sdcard.file_path`` is readable locally, this pure-Python
helper scans the G-code file once per ``(file_path, file_size)`` to index
toolchange byte offsets and resolves the next upcoming lane in O(log N) time.
"""

from __future__ import annotations

import bisect
import re
from dataclasses import replace
from typing import Callable, Dict, Optional, Sequence, Tuple

from ks_includes.afc_lite.afc_data import AFCState, STATUS_EMPTY, LaneInfo

ToolchangeEvent = Tuple[int, str, bool]

_START_BYTES = frozenset(b"TtCcNn \t")
_LINE_NUM_RE = re.compile(rb"^N\d+[ \t]+", re.I)
_TOOL_CMD_RE = re.compile(rb"^T(\d+)(?:[ \t\r\n]|$)", re.I)
_CHANGE_TOOL_RE = re.compile(rb"^CHANGE_TOOL\b.*\bLANE=([A-Za-z0-9_.\-]+)", re.I)


def scan_gcode_toolchanges(
    file_path: str,
    *,
    max_bytes: int = 256 * 1024 * 1024,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> Tuple[ToolchangeEvent, ...]:
    """Stream-scan a G-code file and return ``(byte_offset, target, is_lane)`` tuples.

    Matches top-level ``T<n>`` toolchange lines (with optional ``N<num>`` prefix)
    and ``CHANGE_TOOL LANE=<name>`` macro lines, ignoring comments and inline
    parameters such as ``M104 T0``.
    """
    if not file_path:
        return ()

    events = []
    offset = 0
    line_idx = 0

    try:
        with open(file_path, "rb") as fh:
            for raw_line in fh:
                line_start = offset
                offset += len(raw_line)
                line_idx += 1

                if (line_idx & 0xFFF) == 0 and cancel_check is not None and cancel_check():
                    return ()
                if line_start > max_bytes:
                    break
                if not raw_line or raw_line[0] not in _START_BYTES:
                    continue

                comment_idx = raw_line.find(b";")
                cmd = raw_line[:comment_idx] if comment_idx >= 0 else raw_line
                cmd = cmd.lstrip(b" \t")
                if not cmd:
                    continue

                first = cmd[0]
                if first in (78, 110):  # N / n
                    cmd = _LINE_NUM_RE.sub(b"", cmd, count=1)
                    if not cmd:
                        continue
                    first = cmd[0]

                if first in (84, 116):  # T / t
                    match = _TOOL_CMD_RE.match(cmd)
                    if match is not None:
                        events.append((line_start, f"T{int(match.group(1))}", False))
                elif first in (67, 99):  # C / c
                    match = _CHANGE_TOOL_RE.match(cmd)
                    if match is not None:
                        events.append((line_start, match.group(1).decode("ascii"), True))
    except OSError:
        return ()

    return tuple(events)


def _build_tool_map(lanes: Sequence[LaneInfo]) -> Tuple[Dict[str, str], Dict[str, LaneInfo]]:
    tool_to_lane: Dict[str, str] = {}
    tool_non_empty: Dict[str, bool] = {}
    name_to_lane: Dict[str, LaneInfo] = {}

    for lane in lanes:
        name_to_lane[lane.name.lower()] = lane
        raw_map = (lane.tool_map or "").strip()
        if not raw_map:
            continue
        is_ready = lane.status != STATUS_EMPTY
        for token in raw_map.split(","):
            key = token.strip().upper()
            if not key:
                continue
            if key not in tool_to_lane or (is_ready and not tool_non_empty.get(key, False)):
                tool_to_lane[key] = lane.name
                tool_non_empty[key] = is_ready

    return tool_to_lane, name_to_lane


def predict_next_lane(
    events: Sequence[ToolchangeEvent],
    offsets: Sequence[int],
    file_position: object,
    lanes: Sequence[LaneInfo],
    current_load: Optional[str],
    *,
    is_toolchanger: bool = False,
) -> Optional[str]:
    """Return the next upcoming lane name after ``file_position``, or ``None``."""
    if not events or not offsets or file_position is None or isinstance(file_position, bool):
        return None
    try:
        pos = int(file_position)
    except (TypeError, ValueError):
        return None

    tool_to_lane, name_to_lane = _build_tool_map(lanes)
    active_names = set()
    if current_load:
        active_names.add(current_load.strip().lower())
    if is_toolchanger:
        for lane in lanes:
            if lane.on_shuttle:
                active_names.add(lane.name.lower())

    start_idx = bisect.bisect_right(offsets, pos)
    for idx in range(start_idx, len(events)):
        _offset, target, is_lane = events[idx]
        if is_lane:
            lane_obj = name_to_lane.get(target.lower())
            lane_name = lane_obj.name if lane_obj is not None else None
        else:
            lane_name = tool_to_lane.get(target.upper())
        if not lane_name:
            continue
        if lane_name.lower() in active_names:
            continue
        return lane_name

    return None


def with_predicted_next_lane(state: AFCState, predicted_lane: Optional[str]) -> AFCState:
    """Apply a predicted next lane without overriding native AFC ``next_lane`` / ``next_pickup``."""
    if not predicted_lane or state.next_lane or any(lane.is_next for lane in state.lanes):
        return state
    target = state.get_lane(predicted_lane)
    if target is None:
        return state
    if (state.is_toolchanger and target.on_shuttle) or (target.is_active and not state.is_toolchanger):
        return state

    updated_lanes = tuple(
        replace(lane, is_next=(lane.name == target.name))
        for lane in state.lanes
    )
    return replace(state, next_lane=target.name, lanes=updated_lanes)
