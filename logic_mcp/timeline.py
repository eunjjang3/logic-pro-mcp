"""Whole-bar operations on a calibrated visible Tracks ruler, without mouse input."""

import re
import time
from typing import Literal

import ApplicationServices as AS
from Quartz import CGPointMake

from .background_controls import stopped
from .channels import ax, screen
from .channels import ax_logic as logic


def rect(el):
    box = screen.element_rect(el) if el is not None else None
    if not box:
        raise ValueError("Expose ruler endpoints, locators and the complete region")
    return box


def ruler_grid(win):
    ruler = ax.find(win, desc_="Tracks time ruler", max_depth=8)
    if ruler is None:
        raise ValueError("Show the Tracks time ruler")
    start = ax.find(ruler, desc_="Start Marker", max_depth=1)
    end = ax.find(ruler, desc_="End Marker", max_depth=1)
    left, _, width, _ = rect(ruler)
    x, _, size, _ = rect(start)
    origin = x + size
    last = rect(end)[0]
    count = re.fullmatch(
        r"(\d+) bars?", str(ax.attr(end, "AXValueDescription")).strip()
    )
    if (
        not count
        or not int(count[1])
        or str(ax.attr(start, "AXValueDescription")).strip() != "1 bar"
    ):
        raise ValueError("Need project start at bar 1 and whole-bar end marker")
    scale = (last - origin) / int(count[1])
    if scale < 10:
        raise ValueError("Zoom in for bar resolution")
    return ruler, (origin, scale, left, left + width, last)


def bar_at(x, grid):
    origin, scale, left, right, last = grid
    bar = round((x - origin) / scale)
    if abs(x - (origin + bar * scale)) > 1.5 or not left <= x <= min(right, last):
        raise ValueError("Need whole-bar alignment and visible endpoints")
    return bar + 1


def move(el, x):
    y = rect(el)[1]
    point = AS.AXValueCreate(AS.kAXValueCGPointType, CGPointMake(x, y))
    error = AS.AXUIElementSetAttributeValue(el, "AXPosition", point)
    time.sleep(0.13)
    return error == 0


def background_timeline(
    project_title: str,
    action: Literal["cycle", "move", "resize", "loop"],
    track: int | None = None,
    region: str | None = None,
    expected_start: int | None = None,
    expected_end: int | None = None,
    start_bar: int | None = None,
    end_bar: int | None = None,
    preview: bool = True,
) -> dict:
    """Preview whole-bar positions on the visible 4/4 ruler. End bars are exclusive.
    To write pass preview=false, expected_start/end and target start_bar and/or end_bar.
    Cycle requires cycle enabled. Other actions require one selected named region. Check for partial movement after uncertainty."""
    _, win, state = stopped(project_title, preview=preview)
    if state["time_signature"] != "4/4":
        raise ValueError("Only constant 4/4 supported")
    ruler, grid = ruler_grid(win)
    origin, scale, left, right, last = grid

    def scan():
        if action == "cycle":
            if state["cycle"] is not True:
                raise ValueError("Enable cycle first")
            cycle = ax.find(ruler, desc_="cycle region", max_depth=1)
            rect(cycle)
            elements = [
                ax.find(cycle, role_="AXHandle", desc_=label, max_depth=1)
                for label in ("Left Locator", "Right Locator")
            ]
            positions = tuple(bar_at(rect(e)[0], grid) for e in elements)
            length = str(ax.attr(cycle, "AXSizeDescription")).strip()
            if length != (
                "1 bar"
                if positions[1] - positions[0] == 1
                else f"{positions[1] - positions[0]} bars"
            ):
                raise ValueError("Cycle length disagrees with ruler")
            return positions, elements
        hits = []
        for lane in logic.region_items(logic.tracks_area(win)):
            match = logic.TRACK_RE.match(str(ax.desc(lane)))
            if match and int(match[1]) == track:
                hits.extend(
                    e
                    for e in ax.children(lane)
                    if ax.role(e) == "AXLayoutItem" and ax.desc(e) == region
                )
        if len(hits) != 1 or not region:
            raise ValueError("Specify a unique region on the target track")
        el = hits[0]
        x, _, width, _ = rect(el)
        return (bar_at(x, grid), bar_at(x + width, grid)), [
            el,
            ax.find(
                el,
                role_="AXHandle",
                desc_="loop" if action == "loop" else "move right border",
                max_depth=1,
            ),
        ]

    before, els = scan()
    if preview:
        return {"state": "preview", "start_bar": before[0], "end_bar": before[1]}
    if before != (expected_start, expected_end):
        raise ValueError("Read preview again")
    start = before[0] if start_bar is None else start_bar
    end = before[1] if end_bar is None else end_bar
    if action == "move":
        if end_bar is not None:
            raise ValueError("Specify only start_bar")
        end = start + before[1] - before[0]
    if action in ("resize", "loop") and start != before[0]:
        raise ValueError("Specify only end_bar")
    if not (
        1 <= start < end
        and left
        <= origin + (start - 1) * scale
        < origin + (end - 1) * scale
        <= min(right, last)
    ):
        raise ValueError("Target must fit visible ruler")
    if action != "cycle":
        regions = logic.list_regions(win)
        if [(r["track"], r["name"]) for r in regions if r["selected"]] == [
            (track, region)
        ]:
            for other in regions:
                if other["track"] == track and other["name"] != region:
                    box = other["screen"]
                    if not box or (
                        box["x"] < origin + (max(end, before[1]) - 1) * scale - 1
                        and box["x"] + box["w"]
                        > origin + (min(start, before[0]) - 1) * scale + 1
                    ):
                        raise ValueError("Could overlap another region")
        else:
            raise ValueError("Select only the named region")
    goal = (start, end)
    current = before
    order = (
        ([1, 0] if end > before[1] else [0, 1])
        if action == "cycle"
        else [0 if action == "move" else 1]
    )
    for index in order:
        for _ in range(128):
            delta = goal[index] - current[index]
            if not delta:
                break
            _, _, now = stopped(project_title, win)
            if (
                (action == "cycle" and not now["cycle"])
                or ruler_grid(win)[1] != grid
                or scan()[0] != current
            ):
                raise ValueError("Timeline changed. Recheck selection and positions")
            # Logic bounds AXPosition increments. Advance one bar and re-read each time.
            dx = scale if delta > 0 else -scale
            el = els[index]
            if action != "cycle" and not ax.attr(els[0], "AXSelected"):
                raise ValueError("Region selection changed")
            if not move(el, rect(el)[0] + dx):
                return {
                    "state": "uncertain",
                    "before": before,
                    "fix": "Inspect current positions",
                }
            try:
                updated, els = scan()
            except ValueError as exc:
                return {"state": "uncertain", "before": before, "fix": str(exc)}
            if updated[index] - current[index] != (1 if delta > 0 else -1):
                return {"state": "uncertain", "before": before, "after": updated}
            current = updated
    return {
        "state": "confirmed" if current == goal else "uncertain",
        "before": before,
        "after": current,
    }
