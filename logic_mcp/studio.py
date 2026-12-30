"""Background transport and channel strip controls. Never post keystrokes."""

import math
import time
from typing import Literal

import ApplicationServices as AS

from .background_controls import press, stopped
from .channels import ax
from .channels import ax_logic as logic


def snapshot(win):
    state = logic.transport_snapshot(win)
    click = logic.bar_control(win, "Metronome Click")
    state["metronome"] = logic._truthy(ax.value(click)) if click is not None else None
    return state


def read(title):
    from .background import project

    root, win = project()
    if ax.title(win) != title or ax.attr(root, "AXFrontmost") != 0:
        raise ValueError("Check title and keep Logic behind other apps")
    state = snapshot(win)
    if state["record"] is not False or state["play"] is None:
        raise ValueError("Recording active or transport unavailable")
    return win, state


def step(el, target, read_value, limit, check, tolerance=0):
    value = read_value(el)
    for i in range(limit):
        if value is None or abs(value - target) <= tolerance:
            break
        if i % 8 == 0:
            check()
        delta = target - value
        raw = logic._num(ax.value(el))
        if raw is None or not ax.set_value(el, raw + (1 if delta > 0 else -1)):
            break
        new = read_value(el)
        if new == value:
            time.sleep(0.06)
            new = read_value(el)
        if new is None or new == value or (target - new) * delta <= 0:
            break
        value = new


def background_transport(
    project_title: str,
    action: Literal["play", "stop", "goto", "metronome"],
    expected: bool | None = None,
    on: bool | None = None,
    expected_bar: int | None = None,
    expected_beat: int | None = None,
    bar: int | None = None,
    beat: int = 1,
) -> dict:
    """Play/stop without recording. Pass expected play or metronome state and desired metronome on.
    For goto supply expected_bar, expected_beat, bar and beat. Moves visible bar/beat controls only."""
    win, before = read(project_title)
    if action == "goto":
        p = before["position"] or {}
        if (
            before["play"]
            or not bar
            or not 1 <= bar <= 9999
            or not 1 <= beat <= 64
            or not expected_bar
            or not expected_beat
            or (p.get("bar"), p.get("beat")) != (expected_bar, expected_beat)
        ):
            raise ValueError("Check stopped position and destination")
        for label, target in (("bar", bar), ("beat", beat)):
            sliders = logic.playhead_sliders(win)
            if label not in sliders:
                raise ValueError("Show bar and beat in LCD")
            step(
                sliders[label],
                target,
                lambda e: logic._num(ax.value(e)),
                1024,
                lambda: stopped(project_title, win),
            )
            if (logic.transport_snapshot(win)["position"] or {}).get(label) != target:
                break
        _, after = read(project_title)
        pos = after["position"] or {}
        ok = not after["play"] and (pos.get("bar"), pos.get("beat")) == (bar, beat)
    else:
        key = "metronome" if action == "metronome" else "play"
        target = on if key == "metronome" else action == "play"
        if expected is None or target is None or before[key] is not expected:
            raise ValueError("Use snapshot expected state and desired on for metronome")
        if expected == target:
            return {"state": "unchanged", "after": before}
        press(
            logic.bar_control(
                win,
                {"stop": "Stop", "play": "play", "metronome": "Metronome Click"}[
                    action
                ],
            )
        )
        _, after = read(project_title)
        ok = after[key] is target
    return {
        "state": "confirmed" if ok else "uncertain",
        "before": before,
        "after": after,
    }


def background_track(
    project_title: str,
    track: int,
    name: str,
    control: Literal["select", "mute", "solo", "arm", "monitor", "volume_db", "pan"],
    expected: float | bool | str,
    value: float | bool,
    use_mcu: bool = False,
) -> dict:
    """Stopped track control. Use exact 1-based index and name. For volume_db pass expected volume_text and numeric dB, pan uses raw 0..127. Switches use booleans.
    Mute and solo may show the Mixer. Optional use_mcu=True opens a MIDI control surface only for a uniquely matched bank."""
    _, win, _ = stopped(project_title)

    def fresh():
        item = logic.find_track(win, index=track)
        if item is None or logic.track_info(item)["name"] != name:
            raise ValueError("Track identity changed")
        return item

    item = fresh()
    key = {"select": "selected", "volume_db": "volume_text"}.get(control, control)
    before = logic.track_info(item)[key]
    if before is None or before != expected:
        raise ValueError("Check starting value")

    def check():
        stopped(project_title, win)
        fresh()

    if control in ("volume_db", "pan"):
        db = control == "volume_db"
        if (
            isinstance(value, bool)
            or not math.isfinite(value)
            or not (
                -100 <= value <= 6
                if db
                else 0 <= value <= 127 and float(value).is_integer()
            )
        ):
            raise ValueError("Check fader range")
        el = (
            ax.find(item, role_="AXSlider", desc_="Volume", max_depth=1)
            if db
            else logic._pan_slider(item)
        )
        if el is None:
            raise ValueError("Slider unavailable")
        reader = (
            (lambda e: logic.parse_db(ax.attr(e, "AXValueDescription")))
            if db
            else (lambda e: logic._num(ax.value(e)))
        )
        step(el, value, reader, 400, check, 0.05 if db else 0)
    else:
        if not isinstance(value, bool) or (control == "select" and not value):
            raise ValueError("Specify a boolean. Select requires true")
        if before == value and control != "select":
            return {"state": "unchanged", "after": before}
        if use_mcu:
            if control == "monitor":
                raise ValueError("Monitoring uses AX")
            from .channels.midi import bus

            b = bus()
            b.wait_ready(timeout=3)
            tracks = logic.list_tracks(win)
            if (
                not b.mcu.handshake
                or time.time() - b.mcu.last_rx > 30
                or [t["index"] for t in tracks] != list(range(1, len(tracks) + 1))
            ):
                raise ValueError("Cannot verify live MCU bank")
            strip = b.strip_for(track, [t["name"] for t in tracks])
            if strip is None:
                raise ValueError("Ambiguous or unavailable MCU strip")
            check()
            if logic.track_info(fresh())[key] != before:
                raise ValueError("Track state changed")
            b.mcu_strip("rec" if control == "arm" else control, strip)
        elif control == "select":
            AS.AXUIElementSetAttributeValue(
                logic.tracks_header(win), "AXSelectedChildren", [item]
            )
        elif control in ("mute", "solo"):
            if sum(t["name"] == name for t in logic.list_tracks(win)) != 1:
                raise ValueError("Need a unique strip name")
            mixer = logic.bar_control(win, "mixer")
            if mixer is not None and logic._truthy(ax.value(mixer)) is False:
                press(mixer)
                time.sleep(0.3)
            check()
            strip_el = mixer_strip(win, name)
            if logic.track_info(fresh())[key] != before:
                raise ValueError("Track changed")
            button = ax.find(strip_el, role_="AXButton", desc_=control, max_depth=1)
            if (
                button is None
                or "AXPress" not in ax.actions(button)
                or logic._truthy(ax.value(button)) is not before
            ):
                raise ValueError("Mixer button and header disagree")
            ax.press(button)
        else:
            press(logic.track_toggle_el(item, control))
    for _ in range(4):
        time.sleep(0.15)
        after = logic.track_info(fresh())[key]
        number = logic.parse_db(after) if control == "volume_db" else after
        if number is not None and abs(number - value) <= 0.051:
            break
    check()
    ok = number is not None and abs(number - value) <= 0.051
    if control == "select":
        ok = ok and [t["index"] for t in logic.list_tracks(win) if t["selected"]] == [
            track
        ]
    return {
        "state": "confirmed" if ok else "uncertain",
        "before": before,
        "after": after,
    }


def background_plugin(
    project_title: str, strip: str, plugin: str | None = None
) -> dict:
    """List visible Inspector/Mixer plug-ins on a uniquely named strip, or open one by exact name. Never inserts effects."""
    from .plugins import plugin_windows

    root, win, _ = stopped(project_title)
    strip_el = mixer_strip(win, strip)
    slots = []
    for group in ax.children(strip_el):
        if ax.role(group) == "AXGroup":
            button = ax.find(group, role_="AXButton", desc_="open", max_depth=1)
            if button is not None:
                slots.append((str(ax.desc(group)), button))
    if plugin is None:
        return {"plugins": [s for s, _ in slots]}
    controls = [b for s, b in slots if s == plugin]
    if len(controls) != 1:
        raise ValueError("Need one exact plugin slot")
    if any(ax.title(w) == strip for w in plugin_windows(root)):
        raise ValueError("Check existing editor before toggling")
    stopped(project_title, win)
    if "AXPress" not in ax.actions(controls[0]):
        raise ValueError("Editor button unavailable")
    ax.press(controls[0])
    time.sleep(0.7)
    stopped(project_title, win)
    titles = [str(ax.title(w)) for w in plugin_windows(root)]
    if titles.count(strip) == 1:
        return {"state": "confirmed", "window": strip}
    return {
        "state": "uncertain",
        "windows": titles,
        "fix": "Verify editor parameters before writing",
    }


def mixer_strip(win, name):
    mixers = ax.find_all(
        win, lambda e: ax.role(e) == "AXLayoutArea" and ax.desc(e) == "Mixer", 9
    )
    full = [e for e in mixers if ax.desc(ax.attr(e, "AXParent")) == "Mixer"]
    candidates = [
        c
        for m in (full or mixers)
        for c in ax.children(m)
        if ax.role(c) == "AXLayoutItem" and ax.desc(c) == name
    ]
    if len(candidates) != 1:
        raise ValueError("Expose one uniquely named channel strip in Mixer")
    return candidates[0]


def background_region(
    project_title: str, track: int, name: str, expected: bool, selected: bool
) -> dict:
    """Set AXSelected on a single named region. Other selections are preserved. Read regions before and after."""
    _, win, _ = stopped(project_title)

    def resolve():
        matches = []
        for lane in logic.region_items(logic.tracks_area(win)):
            match = logic.TRACK_RE.match(str(ax.desc(lane)))
            if match and int(match[1]) == track:
                matches.extend(
                    e
                    for e in ax.children(lane)
                    if ax.role(e) == "AXLayoutItem" and ax.desc(e) == name
                )
        if len(matches) != 1:
            raise ValueError("Need one exact region on this track")
        return matches[0]

    element = resolve()
    if logic._truthy(ax.attr(element, "AXSelected")) is not expected:
        raise ValueError("Selection changed")
    if expected == selected:
        return {"state": "unchanged", "after": expected}
    AS.AXUIElementSetAttributeValue(element, "AXSelected", selected)
    time.sleep(0.3)
    stopped(project_title, win)
    after = logic._truthy(ax.attr(resolve(), "AXSelected"))
    return {"state": "confirmed" if after is selected else "uncertain", "after": after}


def background_parameter(
    project_title: str,
    window: str,
    action: Literal["describe", "set", "switch", "close"] = "describe",
    parameter: str | None = None,
    expected: str | None = None,
    value: str | float | None = None,
    on: bool | None = None,
) -> dict:
    """Read an open editor by unique window title. For numeric edits pass exact parameter, expected display
    and target value in matching units. For a switch pass expected 'on'/'off' and on. No insertion or menus."""
    from . import plugins

    root, win, _ = stopped(project_title)
    editors = [e for e in plugins.plugin_windows(root) if ax.title(e) == window]
    if len(editors) != 1:
        raise ValueError("Need one matching open editor")
    editor = editors[0]
    if action == "describe":
        return plugins.describe(editor)
    if action == "close":
        button = ax.find(editor, role_="AXButton", desc_="close", max_depth=2)
        if button is None:
            raise ValueError("Missing close button")
        ax.press(button)
        time.sleep(0.4)
        return {"state": "confirmed" if editor not in ax.windows(root) else "uncertain"}
    if not parameter or expected is None:
        raise ValueError("Pass exact parameter and expected display")
    role = "AXCheckBox" if action == "switch" else "AXSlider"
    el, why = plugins.resolve_control(editor, parameter, role=role)
    info = plugins.describe(editor)
    if (
        el is None
        or sum(
            row["name"] == parameter
            for row in info["switches" if action == "switch" else "parameters"]
        )
        != 1
    ):
        raise ValueError(f"Need an exact unique control ({why})")
    stopped(project_title, win)
    if action == "switch":
        if (
            on is None
            or expected not in ("on", "off")
            or logic._truthy(ax.value(el)) is not (expected == "on")
        ):
            raise ValueError("Check switch state")
        if (expected == "on") != on:
            press(el)
        after = logic._truthy(ax.value(el))
        return {"state": "confirmed" if after is on else "uncertain", "after": after}
    display = str(ax.attr(el, "AXValueDescription"))
    if display != expected or value is None:
        raise ValueError("Check parameter display and target")
    target, unit = plugins.parse_target(value)
    current = plugins.parse_value(display)
    if not current or (unit and unit.lower() != current[1].lower()):
        raise ValueError("Check parameter units")
    result = plugins.set_parameter(el, target, tolerance=0.05, max_moves=40)
    stopped(project_title, win)
    return {
        "state": "confirmed" if result.get("ok") else "uncertain",
        "readback": result,
    }


def register(mcp):
    from .timeline import background_timeline

    mcp.tool()(background_timeline)
    mcp.tool()(background_parameter)
    for fn in (
        background_transport,
        background_track,
        background_region,
        background_plugin,
    ):
        mcp.tool()(fn)
