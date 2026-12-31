"""Background controls and separately approved studio actions."""
from __future__ import annotations

import time
from typing import Literal

from . import _privacy  # apply before loading the MCP SDK
from mcp.server.mcpserver import MCPServer
from . import target
from .channels import ax, ax_logic as logic

mcp = MCPServer(
    "logic-background",
    instructions=(
        "File-only inspect_midi, edit_midi and bounce_midi work without Logic. Read background_snapshot before editing an open project. Use the returned project title and starting values. "
        "Keep Logic in the background for background tools. studio_* UI actions require explicit foreground approval. studio_render_midi can activate Logic from idle. Other studio UI tools expect Logic already in front. If unavailable or uncertain, report it and do not "
        "fall back to foreground input. Ask before switching to full control."
    ),
)
Control = Literal["cycle", "count_in", "volume", "pan", "tempo"]


def project():
    app = target.find()
    if not app or not app.running or not ax.trusted():
        raise ValueError("Running Logic Pro and Accessibility access required")
    root = ax.app(app.pid)
    wins = ax.windows(root)
    tracks = [w for w in wins if str(ax.title(w)).endswith("- Tracks")]
    if len(tracks) != 1 or any(ax.attr(w, "AXModal") or ax.attr(w, "AXSheets") for w in wins):
        raise ValueError("Need one open Tracks project with no modal dialog")
    return root, tracks[0]


def assistant_nodes(root):
    for win in ax.windows(root):
        if ax.title(win) != "Stereo Out":
            continue
        nodes = [el for _, el in ax.walk(win, 10)]
        if not {"Reanalyze", "Excite", "Custom EQ"} <= {ax.desc(el) for el in nodes}:
            continue
        return nodes
    return []


def master(root):
    nodes = assistant_nodes(root)
    if nodes:
        values = {}
        for el in nodes:
            label = str(ax.desc(el) or "")
            if ax.role(el) == "AXCheckBox" and label in ("Excite", "Bypass", "Custom EQ"):
                values[label] = logic._truthy(ax.value(el))
            if ax.role(el) == "AXUnknown" and "AXIncrement" in ax.actions(el):
                val = ax.attr(el, "AXValueDescription")
                if val is not None:
                    values[label or "unlabelled"] = str(val)
        return values
    return None


@mcp.tool()
def background_snapshot() -> dict:
    """Report idle, blocked or ready status, plus visible tracks, regions and Mastering Assistant when ready."""
    from .workflow import windows
    status=windows()
    if status["state"]!="ready":
        return dict(project=None,transport=None,tracks=[],regions=[],mastering=None,**status)
    root, win = project()
    return dict(**status,project=str(ax.title(win)), transport=studio.snapshot(win),
                tracks=logic.list_tracks(win), regions=logic.list_regions(win), mastering=master(root))


def resolve(win, control, track):
    if control in ("cycle", "count_in", "tempo"):
        if track is not None:
            raise ValueError("No track for global controls")
        return logic.tempo_slider(win) if control == "tempo" else logic.bar_control(win, control)
    if not track or track < 1:
        raise ValueError("Track index required")
    item = logic.find_track(win, index=track)
    if item is None:
        raise ValueError("Track is not exposed")
    if control == "volume":
        return ax.find(item, role_="AXSlider", desc_="Volume", max_depth=1)
    if control == "pan":
        return logic._pan_slider(item)
    raise ValueError("Unsupported control")


@mcp.tool()
def background_set(project_title: str, control: Control, expected: float, value: float,
                   track: int | None = None) -> dict:
    """Set one control while stopped. Use exact snapshot title and raw expected/value (0 or 1 for switches)."""
    root, win = project()
    state = logic.transport_snapshot(win)
    if ax.title(win) != project_title or state["play"] is not False or state["record"] is not False:
        raise ValueError("Project changed or transport not confirmed stopped")
    el = resolve(win, control, track)
    if el is None or not ax.attr(el, "AXEnabled"):
        raise ValueError("Control not available")
    before = logic._num(ax.value(el))
    if before is None or before != expected:
        raise ValueError("Unexpected starting value")
    if value == before:
        return dict(state="unchanged", before=before, after=before)
    if control in ("volume", "pan") and abs(value - before) != 1:
        raise ValueError("Use one raw step at a time and read back")
    if ax.role(el) == "AXCheckBox" and control in ("cycle", "count_in"):
        if value not in (0, 1) or before not in (0, 1):
            raise ValueError("Switch expects 0 or 1")
        sent = ax.press(el)
    elif ax.role(el) == "AXSlider" and control in ("tempo", "pan", "volume"):
        lo, hi = (logic._num(ax.attr(el, key)) for key in ("AXMinValue", "AXMaxValue"))
        if lo is None or hi is None or not lo <= value <= hi or not float(value).is_integer():
            raise ValueError("Need a whole raw value in the reported slider range")
        sent = ax.set_value(el, float(value) if control == "tempo" else int(value))
    else:
        raise ValueError("Unexpected control role")
    time.sleep(.25)
    fresh = resolve(win, control, track)
    after = logic._num(ax.value(fresh)) if fresh is not None else None
    return dict(state="confirmed" if sent and after == value else "uncertain",
                before=before, after=after, accepted=sent)


@mcp.tool()
def background_master_step(project_title: str, control: Literal["Width", "Loudness", "Excite"],
                           expected: str, direction: Literal["up", "down"]) -> dict:
    """Nudge the open Stereo Out assistant once. Use exact display strings or 'on'/'off' for Excite."""
    root, win = project()
    state = logic.transport_snapshot(win)
    if ax.title(win) != project_title or state["play"] is not False or state["record"] is not False:
        raise ValueError("Project changed or transport not confirmed stopped")
    switch = control == "Excite"
    role = "AXCheckBox" if switch else "AXUnknown"
    nodes = [e for e in assistant_nodes(root) if ax.role(e) == role and ax.desc(e) == control]
    if len(nodes) != 1 or not ax.attr(nodes[0], "AXEnabled"):
        raise ValueError("Need one available assistant control")
    el = nodes[0]

    def display():
        v = (master(root) or {}).get(control)
        if v is None:
            return None
        return ("on" if v else "off") if switch else str(v)

    before = display()
    if before != expected:
        raise ValueError("Unexpected starting value")
    if switch:
        if (direction == "up") == (before == "on"):
            return dict(state="unchanged", before=before, after=before)
        sent = ax.press(el)
    else:
        sent = ax.perform(el, "AXIncrement" if direction == "up" else "AXDecrement")
    time.sleep(.3)
    after = display()
    try:
        good = after != before if switch else (float(after)-float(before)) * (1 if direction == "up" else -1) > 0
    except (ValueError, TypeError):
        good = False
    return dict(state="confirmed" if sent and after is not None and good else "uncertain",
                before=before, after=after, accepted=sent)



@mcp.tool()
def arrangement_marker(project_title: str, create: bool = False) -> dict:
    """Check availability or append ONE default Arrangement marker using Logic's + button.
    Requires visible global Arrangement track. Position, name and length are Logic defaults.
    A press is unverified. Inspect before retrying.
    """
    _, win = project()
    if ax.title(win) != project_title:
        raise ValueError("Project changed")
    buttons = [el for _, el in ax.walk(win, 8)
               if ax.role(el) == "AXButton" and ax.desc(el) == "Create Arrangement Marker"
               and ax.desc(ax.attr(el, "AXParent")) == "Tracks legend"]
    if len(buttons) != 1:
        raise ValueError("Show the Arrangement global track")
    button = buttons[0]
    if not ax.attr(button, "AXEnabled") or "AXPress" not in ax.actions(button):
        raise ValueError("Arrangement button unavailable")
    transport = logic.transport_snapshot(win)
    if transport.get("play") != 0 or transport.get("record") != 0:
        raise ValueError("Stop playback and recording first")
    if not create:
        return dict(state="ready", help=str(ax.attr(button, "AXHelp")))
    if project()[1] != win:
        raise ValueError("Tracks window changed")
    return dict(state="unverified", accepted=ax.press(button))

from . import studio, editor
studio.register(mcp)
editor.register(mcp)
from . import workflow
workflow.register(mcp)
from . import background_controls
background_controls.register(mcp)

from . import midi_file
midi_file.register(mcp)


@mcp.tool()
def capture_mix(project_title: str, output: str, seconds: float,
                start_bar: int = 1, start_beat: int = 1, cycle: bool = False) -> dict:
    """Play the stopped Logic project and record Logic-only WAV with lead-in and tail.
    Supply expected current bar, beat and cycle from background_snapshot. No seek. Keep Logic behind other apps. Plays audibly for 1..1800 seconds.
    """
    from .session import Playback
    from .session_audio import capture

    dest = midi_file.destination(output, {".wav"})
    result = capture(Playback(project_title), dest, seconds=seconds,
                     position={"bar": start_bar, "beat": start_beat}, cycle_enabled=cycle)
    return dict(path=str(dest), engine="Logic realtime playback", **result)


from . import session_tools
session_tools.register(mcp)
from . import arrangement
arrangement.register(mcp)
arrangement.register_remove(mcp)


if __name__ == "__main__":
    mcp.run(transport="stdio")
