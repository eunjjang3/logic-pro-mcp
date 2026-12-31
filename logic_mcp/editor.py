"""Explicit foreground operations. No automatic activation or fallback from background tools."""

import time
from pathlib import Path
from typing import Literal

from . import target
from .channels import ax, dialogs, keys, mouse, screen
from .channels import ax_logic as logic
from .result import fail, unsure


def context(title, approved, *, editor=False):
    if not approved:
        raise ValueError("Requires explicit user approval for foreground UI control")
    from .background import project

    root, win = project()
    apps = target._running_via_ps()
    if len(apps) != 1 or ax.title(win) != title or ax.attr(root, "AXFrontmost") != 1:
        raise ValueError("Bring the named Logic project to front")
    state = logic.transport_snapshot(win)
    if state["play"] is not False or state["record"] is not False:
        raise ValueError("Stop playback and recording")
    if not editor and ax.attr(root, "AXFocusedWindow") != win:
        raise ValueError("Focus the Tracks window")
    focus = ax.attr(root, "AXFocusedUIElement")
    if focus is not None and ax.role(focus) in (
        "AXTextField",
        "AXComboBox",
        "AXTextArea",
    ):
        raise ValueError("Finish editing text first")
    return root, win, apps[0].pid


def selected(win, track, name):
    rows = [t for t in logic.list_tracks(win) if t["selected"]]
    if len(rows) != 1 or (rows[0]["index"], rows[0]["name"]) != (track, name):
        raise ValueError("Select the single specified track first")


def studio_project(
    project_title: str,
    action: Literal[
        "save",
        "save_as",
        "close",
        "undo",
        "redo",
        "create_audio",
        "create_instrument",
        "create_drummer",
        "create_external_midi",
        "rename",
        "delete",
        "bounce",
        "stems",
        "analyse",
        "reanalyse",
    ],
    foreground_approved: bool = False,
    track: int | None = None,
    name: str | None = None,
    new_name: str | None = None,
    confirm_delete: bool = False,
    output: str | None = None,
    start_bar: int | None = None,
    end_bar: int | None = None,
) -> dict:
    """Foreground only after explicit approval. Track edits require a uniquely selected index and name.
    Save As takes a fresh absolute .logicx path. Bounce/stems use a new directory (output), WAV basename new_name.
    close requests closing a saved project, never answers a save prompt. analyse measures an existing audio file offline. reanalyse presses Stereo Out Reanalyze."""
    if action == "close":
        from .workflow import close_project

        return close_project(project_title)
    if action == "analyse":
        if not output or not Path(output).is_file():
            raise ValueError("Provide an audio file")
        from .leveling import analyse

        return {"stems": analyse([output])}
    root, win, pid = context(
        project_title, foreground_approved, editor=action == "reanalyse"
    )
    from . import server

    if action == "reanalyse":
        from .background import assistant_nodes

        buttons = [
            e
            for e in assistant_nodes(root)
            if ax.desc(e) == "Reanalyze" and "AXPress" in ax.actions(e)
        ]
        if len(buttons) != 1:
            raise ValueError("Open Stereo Out Mastering Assistant")
        return unsure("ax", "Check analysis progress", accepted=ax.press(buttons[0]))
    if action in ("bounce", "stems"):
        if (
            not output
            or not Path(output).is_absolute()
            or (
                new_name
                and (Path(new_name).name != new_name or new_name in (".", ".."))
            )
        ):
            raise ValueError("Specify a new absolute directory and simple filename")
        if (start_bar is None) != (end_bar is None) or (
            start_bar is not None and not 1 <= start_bar < end_bar
        ):
            raise ValueError("Use a valid bar range")
        if action == "stems" and start_bar is not None:
            raise ValueError("Stems use Logic's export range")
        folder = Path(output)
        if folder.is_symlink() or (folder.exists() and any(folder.iterdir())):
            raise ValueError("Use an empty output directory")
        folder.mkdir(exist_ok=True)
        return server.logic_export(
            action,
            directory=output,
            filename=new_name or "Mix",
            formats=["wav"],
            start_bar=start_bar,
            end_bar=end_bar,
            sample_rate="48 kHz",
            bit_depth="24-bit",
            mode="Automatic",
            normalize="Off",
            include_tail=True,
            timeout=1800,
        )
    if action.startswith("create_"):
        return server.logic_tracks(action)
    if action in ("rename", "delete"):
        selected(win, track, name)
        if action == "delete" and not confirm_delete:
            raise ValueError("Explicitly confirm deleting the named track")
        if action == "rename" and not new_name:
            raise ValueError("Provide a new name")
        return server.logic_tracks(action, index=track, name=name, new_name=new_name)
    if action == "save_as":
        from .midi_file import destination

        if not output or not Path(output).is_absolute():
            raise ValueError("Provide a new absolute path")
        path = destination(output, {".logicx"})
        keys.press("cmd+shift+s", pid)
        panel = dialogs.save_panel(root)
        if panel is None or ax.attr(root, "AXFrontmost") != 1:
            return unsure("save", "Inspect Save As panel")
        package = ax.find(panel, role_="AXRadioButton", title_="Package", max_depth=8)
        if package is not None and not ax.value(package):
            ax.press(package)
            time.sleep(0.3)
            if not ax.value(package):
                return unsure("save", "Choose Package")
        report = dialogs.prepare_save(panel, pid, path.parent, path.stem)
        if not report["ok"]:
            return unsure("save", "Check destination in panel", report)
        if (
            path.exists()
            or ax.attr(root, "AXFrontmost") != 1
            or not dialogs.confirm_save(panel)
        ):
            return unsure("save", "Check Save As before retry")
        from .workflow import document, project_data

        def saved():
            wins = [
                x for x in ax.windows(root) if str(ax.title(x)).endswith("- Tracks")
            ]
            return (
                len(wins) == 1
                and document(wins[0]) == path.resolve()
                and project_data(path)
            )

        verified = dialogs.wait_for(saved, 12)
        return {
            "state": "confirmed" if verified else "uncertain",
            "path": str(path),
            "project_title": str(ax.title(logic.main_window(root))),
        }
    return server.logic_project(action)


def studio_import(
    project_title: str,
    path: str,
    track: int,
    name: str,
    foreground_approved: bool = False,
) -> dict:
    """With foreground approval use File > Import in the current project at the current playhead.
    Select the destination track first. Logic may distribute MIDI across tracks or ask about tempo."""
    source = Path(path).expanduser().resolve(strict=True)
    if not source.is_file():
        raise ValueError("Provide a media file")
    if source.suffix.lower() in (".mid", ".midi"):
        from .midi_file import load

        load(str(source))
        label = "MIDI File…"
    elif source.suffix.lower() in (
        ".wav",
        ".aif",
        ".aiff",
        ".mp3",
        ".m4a",
        ".caf",
        ".flac",
    ):
        label = "Audio File…"
    else:
        raise ValueError("Unsupported media")
    root, win, _pid = context(project_title, foreground_approved)
    selected(win, track, name)
    before = logic.list_regions(win)
    previous = ax.windows(root)
    if not logic.press_menu_item(root, "File", "Import", label):
        return fail("menu", "Import command unavailable")

    def panel_lookup():
        panels = [w for w in ax.windows(root) if w not in previous] + list(
            ax.attr(win, "AXSheets") or []
        )
        return next(
            (p for p in panels if dialogs.find_by_id(p, dialogs.OK_BUTTON) is not None),
            None,
        )

    panel = dialogs.wait_for(panel_lookup)
    if panel is None or ax.attr(root, "AXFrontmost") != 1:
        return unsure("import", "Check import panel")
    keys.press("cmd+shift+g")
    time.sleep(0.65)
    field = dialogs.focused_field_in(panel)
    if (
        field is None
        or ax.ident(field) != dialogs.GOTO_FIELD
        or not ax.set_value(field, str(source))
        or str(ax.value(field)) != str(source)
    ):
        return unsure("import", "Path entry not verified. Inspect the panel")
    if ax.attr(root, "AXFrontmost") != 1 or dialogs.focused_field_in(panel) != field:
        return unsure("import", "Focus changed")
    keys.press("return")
    time.sleep(0.8)
    if panel_lookup() != panel or ax.attr(root, "AXFrontmost") != 1:
        return unsure("import", "Check whether Logic opened the selected file")
    rows = ax.find_all(
        panel, lambda e: ax.role(e) == "AXRow" and ax.attr(e, "AXSelected") == 1, 12
    )
    matches = [
        row
        for row in rows
        if any(
            str(ax.value(e)) == source.name or str(ax.title(e)) == source.name
            for _, e in ax.walk(row, 5)
        )
    ]
    if len(matches) != 1 or not dialogs.confirm_save(panel):
        return unsure(
            "import", "Could not verify selected filename. Inspect import dialog"
        )
    time.sleep(0.8)
    return unsure(
        "import",
        "Inspect new regions and resolve any import options",
        {"before": before, "after": logic.list_regions(win)},
    )


def studio_region(
    project_title: str,
    action: Literal[
        "select",
        "copy",
        "paste",
        "duplicate",
        "move_to_playhead",
        "split",
        "delete",
        "join",
        "cycle_selection",
        "automation",
        "automation_points",
        "piano_roll",
        "quantize",
        "transpose_up",
        "transpose_down",
        "lengthen",
        "shorten",
        "nudge_left",
        "nudge_right",
    ],
    foreground_approved: bool = False,
    track: int | None = None,
    region: str | None = None,
    confirm_delete: bool = False,
    expected_selection: bool = False,
) -> dict:
    """Foreground only. Select by track and unique visible region name. Other commands target the
    current selection with expected_selection=True and Logic default bindings. For single-region edits pass track and region. Focus Tracks or Piano Roll
    as appropriate. Move uses the pickup clock command.
    Copy/paste use the system clipboard. Inspect selection and undo history after uncertain results."""
    root, win, pid = context(project_title, foreground_approved)
    before = logic.list_regions(win)
    if action == "select":
        hits = [
            r
            for r in before
            if r["track"] == track and r["name"] == region and r["visible"]
        ]
        if len(hits) != 1:
            raise ValueError("Need exactly one matching visible region")
        rect = hits[0]["screen"]
        x, y = rect["x"] + rect["w"] / 2, rect["y"] + rect["h"] / 2
        if screen.topmost_owner_pid(x, y) != pid:
            raise ValueError("Uncover the region")
        context(project_title, foreground_approved)
        mouse.click(x, y)
    elif not expected_selection:
        raise ValueError("Confirm selection and editor focus before acting")
    elif action in (
        "delete",
        "split",
        "duplicate",
        "move_to_playhead",
        "copy",
        "quantize",
        "transpose_up",
        "transpose_down",
        "lengthen",
        "shorten",
        "nudge_left",
        "nudge_right",
    ) and (
        not region
        or not track
        or [(r["track"], r["name"]) for r in before if r["selected"]]
        != [(track, region)]
    ):
        raise ValueError("Specify the single selected parent region by track and name")
    elif action == "delete" and not confirm_delete:
        raise ValueError("Confirm deletion separately")
    elif action in ("cycle_selection", "automation_points"):
        path = (
            ("Navigate", "Set Locators by Selection and Enable Cycle")
            if action == "cycle_selection"
            else (
                "Mix",
                "Create Track Automation",
                "Create 1 Automation Point each for Volume, Pan, Sends",
            )
        )
        if not logic.press_menu_item(root, *path):
            return fail("menu", "Selection command unavailable")
    else:
        chord = {
            "copy": "cmd+c",
            "paste": "cmd+v",
            "duplicate": "cmd+r",
            "move_to_playhead": ";",
            "split": "cmd+t",
            "delete": "delete",
            "join": "cmd+j",
            "automation": "a",
            "piano_roll": "p",
            "quantize": "q",
            "transpose_up": "alt+up",
            "transpose_down": "alt+down",
            "lengthen": "alt+shift+right",
            "shorten": "alt+shift+left",
            "nudge_left": "alt+left",
            "nudge_right": "alt+right",
        }[action]
        context(project_title, foreground_approved)
        if not keys.press(chord, pid):
            return fail("selection", "Key dispatch failed")
    time.sleep(0.35)
    return unsure(
        "selection",
        "Verify selection and editor readback before retrying",
        {"before": before, "after": logic.list_regions(win)},
    )


def choose(button, path, pid):
    """Follow only exact, unique menu labels. Do not guess items by screen position."""
    if not path or not all(p.strip() for p in path) or len(path) > 10:
        raise ValueError("Provide the exact menu path")
    if not ax.press(button):
        return fail("menu", "Slot press refused")
    try:
        for label in path:
            menu = dialogs.wait_for(
                lambda button=button: ax.find(button, role_="AXMenu", max_depth=2), 1
            )
            if menu is None:
                return unsure("menu", "Menu not exposed through Accessibility")
            items = [
                i
                for i in ax.children(menu)
                if ax.role(i) == "AXMenuItem"
                and ax.title(i) == label
                and ax.attr(i, "AXEnabled") == 1
            ]
            if len(items) != 1:
                return fail(
                    "menu",
                    "No unique enabled match",
                    options=[str(ax.title(i)) for i in ax.children(menu)][:80],
                )
            button = items[0]
            if not ax.press(button):
                return unsure("menu", "Menu selection refused")
        return unsure("menu", "Verify the selected slot or preset", path=path)
    finally:
        if ax.find(button, role_="AXMenu", max_depth=2) is not None:
            keys.press("escape", pid)


def studio_channel(
    project_title: str,
    action: Literal[
        "describe",
        "set",
        "switch",
        "insert",
        "preset",
        "replace",
        "send",
        "output",
        "automation_mode",
        "slots",
    ],
    foreground_approved: bool = False,
    track: int | None = None,
    name: str | None = None,
    window: str | None = None,
    plugin: str | None = None,
    parameter: str | None = None,
    value: str | float | None = None,
    expected: str | None = None,
    on: bool | None = None,
    menu_path: list[str] | None = None,
    slot: int = 1,
) -> dict:
    """Requires explicit foreground approval. describe/set/switch/preset use an exact editor window title.
    For set supply expected displayed string, switch expects 'on'/'off'. Select one track before insert or
    Inspector slot operations. Use slots to list controls, then replace an instrument/effect by current plugin
    name, or route send/output, using an exact menu_path such as ["Bus","Bus 1"]. Slot index is 1-based.
    Automation mode supports Read and Off. Custom-drawn menus can refuse AX."""
    from . import plugins

    editing = action in ("describe", "set", "switch", "preset")
    root, win, pid = context(project_title, foreground_approved, editor=editing)
    from . import server

    if editing:
        wins = [w for w in plugins.plugin_windows(root) if ax.title(w) == window]
        if not window or len(wins) != 1:
            raise ValueError("Specify a unique open editor title")
        editor = wins[0]
        info = plugins.describe(editor)
        if action == "describe":
            return info
        if action == "preset":
            if expected is None or info["preset"] != expected:
                raise ValueError("Check current preset name")
            popup = ax.find(editor, role_="AXPopUpButton", max_depth=2)
            if popup is None:
                raise ValueError("Preset control unavailable")
            result = choose(popup, menu_path, pid)
            result["after"] = plugins.describe(editor)["preset"]
            return result
        kind = "parameters" if action == "set" else "switches"
        hits = [v for v in info[kind] if v["name"] == parameter]
        if len(hits) != 1 or expected is None:
            raise ValueError("Use exact unique parameter and expected display")
        current = (
            hits[0]["display"]
            if action == "set"
            else {True: "on", False: "off"}.get(hits[0]["on"])
        )
        if current != expected or (action == "switch" and on is None):
            raise ValueError("Check starting value")
        return server.logic_plugins(
            action,
            window=window,
            parameter=parameter,
            value=value,
            on=bool(on),
            enable_band=False,
        )
    if action == "slots":
        from .workflow import select

        select(win, track, name)
        inspector_button = logic.bar_control(win, "inspector")
        if (
            inspector_button is not None
            and logic._truthy(ax.value(inspector_button)) is False
        ):
            ax.press(inspector_button)
            time.sleep(0.35)
    selected(win, track, name)
    if action == "insert":
        if not plugin or not plugin.strip():
            raise ValueError("Specify effect name")
        return server.logic_plugins("insert", plugin=plugin)
    inspector = ax.find(win, role_="AXGroup", desc_="Inspector", max_depth=3)
    if inspector is None:
        raise ValueError("Show Inspector")
    strips = ax.find_all(
        inspector,
        lambda e: (
            ax.role(e) == "AXLayoutItem"
            and ax.desc(e) == name
            and ax.desc(ax.attr(e, "AXParent")) == "Mixer"
        ),
        8,
    )
    if len(strips) != 1:
        raise ValueError("Need a uniquely named matching Inspector channel strip")
    children = ax.children(strips[0])
    if action == "slots":
        return {
            "slots": [
                {
                    "role": ax.role(e),
                    "name": str(ax.desc(e)),
                    "help": str(ax.attr(e, "AXHelp") or "")[:100],
                }
                for e in children
                if ax.role(e) in ("AXButton", "AXGroup")
            ]
        }
    if action == "replace":
        groups = [
            e for e in children if ax.role(e) == "AXGroup" and ax.desc(e) == plugin
        ]
        controls = [
            ax.find(e, role_="AXButton", desc_="list", max_depth=1) for e in groups
        ]
    elif action == "automation_mode":
        if menu_path not in (["Read"], ["Off"]):
            raise ValueError("Choose Read or Off")
        controls = [
            b
            for e in children
            if "automation" in str(ax.desc(e)).lower()
            for b in ax.children(e)
            if ax.role(b) in ("AXPopUpButton", "AXButton")
        ]
    elif action == "send":
        controls = [
            e
            for e in children
            if ax.role(e) == "AXButton" and ax.desc(e) == "send button"
        ]
    else:
        controls = [
            e
            for e in children
            if ax.role(e) == "AXButton"
            and str(ax.attr(e, "AXHelp")).startswith("Output slot")
        ]
    if not 1 <= slot <= len(controls) or controls[slot - 1] is None:
        raise ValueError("Check available slots")
    return choose(controls[slot - 1], menu_path, pid)


def register(mcp):
    for fn in (studio_project, studio_import, studio_region, studio_channel):
        mcp.tool()(fn)
