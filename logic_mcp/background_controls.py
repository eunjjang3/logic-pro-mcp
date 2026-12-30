"""Verified AX transport and Stereo Out actions for the background endpoint."""

import time

from .channels import ax, ax_logic as logic


def stopped(title, window=None, *, preview=False):
    from .background import project

    root, win = project()
    if ax.title(win) != title or (window is not None and win != window):
        raise ValueError("Tracks project changed")
    state = logic.transport_snapshot(win)
    if state["play"] is not False or state["record"] is not False:
        raise ValueError("Stop playback and recording first")
    if not preview and ax.attr(root, "AXFrontmost") != 0:
        raise ValueError("Keep Logic in the background")
    return root, win, state


def press(button):
    # Stereo Out's mastering button on Logic 12 omits AXEnabled entirely.
    if (
        button is None
        or ax.attr(button, "AXEnabled") == 0
        or "AXPress" not in ax.actions(button)
    ):
        raise ValueError("AX button unavailable")
    accepted = ax.press(button)
    time.sleep(0.25)
    return accepted


def background_go_to_beginning(
    project_title: str,
    expected_bar: float,
    expected_beat: float,
    expected_cycle: bool,
    preview: bool = False,
) -> dict:
    """Move the stopped playhead to bar 1 beat 1. Use background_snapshot position and cycle.
    Set preview=True to inspect without moving. If only Stop is available, temporarily disable cycle and restore it after returning.
    """
    _, win, before = stopped(project_title, preview=preview)
    position = before["position"] or {}
    if (position.get("bar"), position.get("beat"), before["cycle"]) != (
        expected_bar,
        expected_beat,
        expected_cycle,
    ):
        raise ValueError("Position or cycle changed. Read background_snapshot again")
    direct = logic.bar_control(win, "Go to Beginning")
    label = "Stop" if direct is None else "Go to Beginning"
    if (
        direct is None
        and logic.bar_control(win, label) is None
        and not (
            expected_cycle and logic.bar_control(win, "Go to Left Locator") is not None
        )
    ):
        raise ValueError("Show Stop or Go to Beginning in the Control Bar")
    temporary = direct is None and expected_cycle
    if preview:
        return dict(
            state="preview",
            control=label,
            position=position,
            temporary_cycle_off=temporary,
        )
    sent = False
    try:
        if temporary:
            press(logic.bar_control(win, "cycle"))
        _, _, current = stopped(project_title, win)
        if (
            current["cycle"] is (False if temporary else expected_cycle)
            and current["position"] == position
        ):
            if temporary and logic.bar_control(win, "Go to Beginning") is not None:
                label = "Go to Beginning"
            sent = press(logic.bar_control(win, label))
    finally:
        if temporary:
            _, _, current = stopped(project_title, win)
            if current["cycle"] is False:
                press(logic.bar_control(win, "cycle"))
    _, _, after = stopped(project_title, win)
    pos = after["position"] or {}
    good = (
        sent
        and pos.get("bar") == 1
        and pos.get("beat") == 1
        and after["cycle"] is expected_cycle
    )
    return dict(
        state="confirmed" if good else "uncertain",
        control=label,
        before=position,
        after=pos,
        cycle=after["cycle"],
        accepted=sent,
    )


def assistant_slot(win):
    """Only accept the dedicated button on Stereo Out, never a generic insert."""
    strips = ax.find_all(
        win, lambda el: ax.role(el) == "AXLayoutItem" and ax.desc(el) == "Stereo Out", 8
    )
    for strip in strips:
        buttons = [
            b
            for b in ax.children(strip)
            if ax.role(b) == "AXButton"
            and str(ax.desc(b)).lower() == "mastering assistant"
        ]
        if len(buttons) == 1:
            return buttons[0]
    return None


def background_open_mastering(
    project_title: str, allow_insert: bool = False, preview: bool = False
) -> dict:
    """Open Stereo Out Mastering Assistant while stopped. May reveal the Inspector.
    Set preview=True to inspect without pressing any button. Only allow_insert=True permits inserting the effect and starting analysis, which can
    change the mix. On uncertain, inspect background_snapshot before any retry.
    """
    from .background import master

    root, win, _ = stopped(project_title, preview=preview)
    values = master(root)
    if values is not None:
        return dict(state="unchanged", mastering=values)
    slot = assistant_slot(win)
    if preview and slot is None:
        return dict(state="unavailable", fix="Expose Stereo Out in Inspector or Mixer")
    if slot is None:
        inspector = logic.bar_control(win, "inspector")
        if inspector is not None and logic._truthy(ax.value(inspector)) is False:
            stopped(project_title, win)
            press(inspector)
            stopped(project_title, win)
            slot = assistant_slot(win)
    if slot is None:
        return dict(
            state="unavailable",
            fix="Expose the Stereo Out strip in the Inspector or Mixer",
        )
    help_text = str(ax.attr(slot, "AXHelp") or "")
    if not allow_insert and (
        "insert" in help_text.lower() or "open" not in help_text.lower()
    ):
        return dict(
            state="needs_insert_permission",
            help=help_text,
            fix="Confirm possible plug-in insertion and analysis before using allow_insert=True",
        )
    if preview:
        return dict(state="preview", help=help_text)
    stopped(project_title, win)
    if master(root) is not None:
        return dict(state="unchanged", mastering=master(root))
    sent = press(slot)
    deadline = time.monotonic() + 5
    while True:
        if ax.attr(root, "AXFrontmost") != 0 or ax.title(win) != project_title:
            break
        values = master(root)
        if values is not None:
            return dict(state="confirmed", mastering=values)
        if not sent or time.monotonic() >= deadline:
            break
        time.sleep(0.2)
    return dict(
        state="uncertain",
        accepted=sent,
        fix="Analysis or a dialog may be pending. Inspect before retrying",
    )


def register(mcp):
    mcp.tool()(background_go_to_beginning)
    mcp.tool()(background_open_mastering)
