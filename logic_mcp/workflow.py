"""Logic document discovery, library patch and MIDI routing with AX readback."""

import re
import subprocess
import time
from pathlib import Path
from urllib.parse import unquote, urlsplit

import ApplicationServices as AS

from . import target
from .channels import ax, dialogs, keys, mouse, screen
from .channels import ax_logic as logic


def windows():
    apps = target._running_via_ps()
    if not apps:
        return {"state": "not_running", "windows": []}
    if len(apps) != 1 or not ax.trusted():
        return {
            "state": "access_required" if len(apps) == 1 else "multiple_instances",
            "windows": [],
        }
    root = ax.app(apps[0].pid)
    if ax.attr(root, ax.A_WINDOWS) is None:
        return {"state": "unavailable", "windows": []}
    wins = ax.windows(root)
    tracks = [str(ax.title(w)) for w in wins if str(ax.title(w)).endswith("- Tracks")]
    state = (
        "blocked"
        if dialogs.blockers(root)
        else (
            "idle"
            if not tracks
            else "ready"
            if len(tracks) == 1
            else "multiple_projects"
        )
    )
    return {
        "state": state,
        "windows": [str(ax.title(w) or "") for w in wins],
        "projects": tracks,
        "frontmost": bool(ax.attr(root, "AXFrontmost")),
    }


def document(win):
    url = urlsplit(str(ax.attr(win, "AXDocument")))
    return (
        Path(unquote(url.path)).resolve()
        if url.scheme == "file" and url.netloc in ("", "localhost")
        else None
    )


def project_data(path):
    return path is not None and any(
        f.is_file() and f.stat().st_size > 0
        for f in path.glob("Alternatives/*/ProjectData")
    )


def check_open(source, seconds):
    from .background import project

    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        state = windows()
        if state["state"] == "blocked":
            return {"state": "attention_required", "status": state}
        if state["state"] == "ready":
            try:
                _, win = project()
                regions = logic.list_regions(win)
                transport = logic.transport_snapshot(win)
                if regions and transport.get("tempo"):
                    named = any(
                        r["name"] in (source.name, source.stem) for r in regions
                    )
                    return {
                        "state": "opened" if named else "open_unconfirmed",
                        "project_title": str(ax.title(win)),
                        "regions": regions,
                        "transport": transport,
                    }
            except ValueError:
                pass
        time.sleep(0.25)
    return {"state": "open_unconfirmed", "status": windows()}


def close_project(title):
    from .background import project

    _root, win = project()
    state = logic.transport_snapshot(win)
    if (
        ax.title(win) != title
        or state["play"] is not False
        or state["record"] is not False
    ):
        raise ValueError("Check the stopped document")
    path = document(win)
    if not project_data(path):
        raise ValueError("Save a local package first")
    button = ax.attr(win, "AXCloseButton")
    if button is None:
        raise ValueError("No close button")
    AS.AXUIElementSetMessagingTimeout(button, 1.0)
    ax.press(button)
    for _ in range(20):
        status = windows()
        if status["state"] in ("blocked", "idle", "not_running"):
            break
        time.sleep(0.2)
    return {
        "state": "confirmed"
        if status["state"] in ("idle", "not_running")
        else "uncertain",
        "status": status,
        "path": str(path),
    }


def select(win, track, name):
    item = logic.find_track(win, index=track)
    if item is None or logic.track_info(item)["name"] != name:
        raise ValueError("Track identity changed")
    if [t["index"] for t in logic.list_tracks(win) if t["selected"]] != [track]:
        AS.AXUIElementSetAttributeValue(
            logic.tracks_header(win), "AXSelectedChildren", [item]
        )
        time.sleep(0.45)
    from .editor import selected

    selected(win, track, name)


def inspect_strip(win, name):
    inspector = ax.find(win, role_="AXGroup", desc_="Inspector", max_depth=3)
    if inspector is None:
        return {"kind": "unknown", "slots": []}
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
        from .studio import mixer_strip

        try:
            strips = [mixer_strip(win, name)]
        except ValueError:
            return {"kind": "unknown", "slots": []}
    controls = ax.children(strips[0])
    slots = [str(ax.desc(c)) for c in controls if ax.role(c) in ("AXGroup", "AXButton")]
    editors = [
        str(ax.desc(c))
        for c in controls
        if ax.role(c) == "AXGroup"
        and ax.find(c, role_="AXButton", desc_="open", max_depth=1) is not None
    ]
    kind = (
        "software_instrument"
        if "MIDI plug-in" in slots and editors
        else "external_midi"
        if any("gm device" in s.lower() for s in slots)
        else "unknown"
    )
    return {"kind": kind, "slots": slots, "editors": editors}


def studio_patch(
    project_title: str,
    track: int,
    name: str,
    foreground_approved: bool = False,
    patch: str | None = None,
    required_slots: list[str] | None = None,
) -> dict:
    """Select an exact track and inspect its actual channel strip. Supply patch to search the Library and load a unique exact software-instrument patch. Verify the slot chain with required_slots."""
    from .editor import context

    root, win, pid = context(project_title, foreground_approved)
    select(win, track, name)
    for key in ("inspector", "library") if patch else ("inspector",):
        b = logic.bar_control(win, key)
        if b is not None and logic._truthy(ax.value(b)) is False:
            ax.press(b)
            time.sleep(0.4)
    before = inspect_strip(win, name)
    if before["kind"] == "unknown":
        toggle = logic.bar_control(win, "mixer")
        if toggle is not None and logic._truthy(ax.value(toggle)) is False:
            ax.press(toggle)
            time.sleep(0.6)
            before = inspect_strip(win, name)
    if patch is None:
        return {"track": track, "name": name, **before}
    if (
        before["kind"] != "software_instrument"
        or not patch.strip()
        or not patch.isprintable()
        or len(patch) > 100
    ):
        raise ValueError("Need a verified software instrument and a literal patch name")
    library = ax.find(win, role_="AXGroup", desc_="Library", max_depth=2)
    if library is None:
        raise ValueError("Show Library")
    fields = ax.find_all(
        library,
        lambda e: (
            ax.role(e) == "AXTextField"
            and ax.attr(e, "AXPlaceholderValue") == "Search Sounds"
        ),
        8,
    )
    if len(fields) != 1:
        raise ValueError("Need the Library Search Sounds field")
    field = fields[0]
    AS.AXUIElementSetAttributeValue(field, "AXFocused", True)
    time.sleep(0.25)

    def focused():
        return (
            ax.attr(root, "AXFrontmost") == 1
            and ax.attr(root, "AXFocusedUIElement") == field
            and ax.title(win) == project_title
        )

    if not focused():
        raise ValueError("Search field did not take focus")
    keys.press("cmd+a", pid)
    if not focused():
        raise ValueError("Search field lost focus")
    keys.type_text(patch, pid)
    time.sleep(0.8)
    if str(ax.value(field)) != patch or not focused():
        raise ValueError("Search text unverified")
    rows = ax.find_all(
        library,
        lambda e: (
            ax.role(e) == "AXRow"
            and any(
                ax.role(v) == "AXStaticText" and ax.value(v) == patch
                for _, v in ax.walk(e, 3)
            )
        ),
        10,
    )
    if len(rows) != 1:
        return {"state": "unavailable", "matches": len(rows)}
    box = screen.element_rect(rows[0])
    if not box or not focused():
        raise ValueError("Uncover the unique patch row")
    x, y = box[0] + 30, box[1] + box[3] / 2
    if screen.topmost_owner_pid(x, y) != pid:
        raise ValueError("Library is covered")
    from .editor import selected

    selected(win, track, name)
    if not focused() or screen.topmost_owner_pid(x, y) != pid:
        raise ValueError("Check Library focus")
    mouse.click(x, y)
    deadline = time.monotonic() + 10
    after = {}
    while time.monotonic() < deadline:
        time.sleep(0.4)
        if ax.title(win) != project_title or dialogs.blockers(root):
            break
        tracks = [t for t in logic.list_tracks(win) if t["selected"]]
        if len(tracks) != 1 or tracks[0]["index"] != track:
            break
        current = tracks[0]["name"]
        after = inspect_strip(win, current)
        label = ax.find(library, role_="AXStaticText", id_="_NS:137", max_depth=6)
        if (
            label
            and ax.value(label) == patch
            and after["kind"] == "software_instrument"
            and set(required_slots or []) <= set(after["slots"])
        ):
            return {
                "state": "confirmed",
                "track": track,
                "name": current,
                "patch": patch,
                **after,
            }
    return {"state": "uncertain", "before": before, "after": after}


def register(mcp):
    from .render_check import verify_render

    for fn in (studio_patch, studio_route_region, studio_render_midi, verify_render):
        mcp.tool()(fn)


def studio_route_region(
    project_title: str,
    source_track: int,
    region: str,
    destination_track: int,
    destination_name: str,
    foreground_approved: bool = False,
    required_slots: list[str] | None = None,
) -> dict:
    """Move a unique MIDI region vertically to an empty software instrument lane. Preserves musical start and length. Requires an unobstructed Tracks view and foreground approval."""
    from .editor import context

    _root, win, pid = context(project_title, foreground_approved)
    select(win, destination_track, destination_name)
    strip = inspect_strip(win, destination_name)
    if strip["kind"] != "software_instrument" or not set(required_slots or []) <= set(
        strip["slots"]
    ):
        raise ValueError("Verify destination instrument in Inspector")
    lanes = {}
    for lane in logic.region_items(logic.tracks_area(win)):
        match = logic.TRACK_RE.match(str(ax.desc(lane)))
        if match:
            lanes[int(match[1])] = lane
    if source_track not in lanes or destination_track not in lanes:
        raise ValueError("Show both tracks")
    before = logic.list_regions(win)
    if any(row["track"] == destination_track for row in before):
        raise ValueError("Only empty destination tracks supported")
    hits = [
        el
        for el in ax.children(lanes[source_track])
        if ax.role(el) == "AXLayoutItem" and ax.desc(el) == region
    ]
    if len(hits) != 1 or "MIDI region" not in str(ax.attr(hits[0], "AXHelp")):
        raise ValueError("Need one named MIDI region")
    el = hits[0]
    area = screen.element_rect(logic.tracks_area(win))
    box = screen.element_rect(el)
    dest = screen.element_rect(lanes[destination_track])
    if not area or not box or not dest or box[2] < 28:
        raise ValueError("Zoom and show both lanes")
    x = box[0] + min(60, box[2] / 2)
    y = box[1] + box[3] / 2
    target_y = dest[1] + dest[3] / 2
    if not area[0] + 4 < x < area[0] + area[2] - 5 or not all(
        area[1] < cy < area[1] + area[3] and screen.topmost_owner_pid(x, cy) == pid
        for cy in (y, target_y)
    ):
        raise ValueError("Uncover source and destination")
    if any(
        row["selected"] and (row["track"], row["name"]) != (source_track, region)
        for row in before
    ):
        raise ValueError("Deselect unrelated regions")
    AS.AXUIElementSetAttributeValue(el, "AXSelected", True)
    time.sleep(0.25)
    current = logic.list_regions(win)
    if [(row["track"], row["name"]) for row in current if row["selected"]] != [
        (source_track, region)
    ] or screen.element_rect(el) != box:
        raise ValueError("Cannot confirm exclusive region selection")
    context(project_title, foreground_approved)
    mouse.drag(x, y, x, target_y)
    time.sleep(0.6)
    after = logic.list_regions(win)
    moved = [
        row
        for row in after
        if row["track"] == destination_track and row["name"] == region
    ]
    good = (
        len(moved) == 1
        and len(before) == len(after)
        and not any(
            row["track"] == source_track and row["name"] == region for row in after
        )
        and all(
            abs((moved[0]["screen"] or {}).get(k, -10000) - v) < 1
            for k, v in (("x", box[0]), ("w", box[2]))
        )
    )
    return {
        "state": "confirmed" if good else "uncertain",
        "regions": after,
        "strip": strip,
    }


def render_plan(source):
    from .midi_file import load

    _, mid = load(source)
    sounding = [
        i
        for i, lane in enumerate(mid.tracks)
        if any(m.type == "note_on" and m.velocity for m in lane)
    ]
    if (
        len(sounding) != 1
        or len(mid.tracks) > 2
        or any(
            not m.is_meta
            for i, lane in enumerate(mid.tracks)
            if i not in sounding
            for m in lane
        )
    ):
        raise ValueError("Need one musical track and at most one metadata-only track")
    tempos = {m.tempo for m in mid.merged_track if m.type == "set_tempo"}
    meters = {
        (m.numerator, m.denominator)
        for m in mid.merged_track
        if m.type == "time_signature"
    }
    if len(tempos) > 1 or meters - {(4, 4)}:
        raise ValueError("Constant tempo and 4/4 required")
    tick = 0
    for m in mid.merged_track:
        tick += m.time
        if m.type == "set_tempo":
            if tick and m.tempo != 500000:
                raise ValueError("First tempo change must occur at the beginning")
            break
    ticks = sum(m.time for m in mid.merged_track)
    bars = (ticks + 4 * mid.ticks_per_beat - 1) // (4 * mid.ticks_per_beat)
    if not 1 <= bars <= 9999:
        raise ValueError("Unsupported bar range")
    metadata = [lane.name for i, lane in enumerate(mid.tracks) if i not in sounding]
    return {
        "tempo": 60000000 / next(iter(tempos), 500000),
        "bars": bars,
        "end_bar": bars + 1,
        "seconds": mid.length,
        "metadata": metadata,
    }


def studio_render_midi(
    path: str,
    output: str,
    patch: str,
    required_slots: list[str],
    foreground_approved: bool = False,
    close_after: bool = True,
) -> dict:
    """Render one 4/4 constant-tempo MIDI part in Logic from idle, using a fresh output directory and an exact Library patch.
    Explicit foreground approval permits activation and removal of the matching metadata-only region in this new import.
    Saves a package, bounces 48 kHz/24-bit WAV with tail, verifies audio, and closes only that saved copy. Stop on uncertain and inspect stages."""
    from . import editor, midi_file
    from .background import project
    from .render_check import verify_render

    if not foreground_approved:
        raise ValueError("Requires explicit approval to operate Logic in front")
    source = Path(path).expanduser().resolve(strict=True)
    plan = render_plan(source)
    folder = Path(output).expanduser()
    if (
        not folder.is_absolute()
        or folder.exists()
        or not patch.strip()
        or not required_slots
    ):
        raise ValueError(
            "Provide a fresh absolute directory, patch and required channel-strip slots"
        )
    if windows()["state"] not in ("idle", "not_running"):
        raise ValueError("Close all other projects and dialogs before importing")
    folder.mkdir()
    log = {"plan": plan}
    stage = "open"

    def record(key, result, expected="confirmed"):
        log[key] = result
        if result.get("state") != expected:
            raise ValueError(f"{key} not verified")

    try:
        record(
            stage,
            midi_file.open_midi(str(source), wait_seconds=25, foreground_approved=True),
            "opened",
        )
        title = log["open"]["project_title"]
        root, win = project()
        if (
            ax.title(win) != title
            or not title.startswith("Untitled ")
            or abs(log["open"]["transport"]["tempo"] - plan["tempo"]) > 0.05
        ):
            raise ValueError("Expected new untitled document at the source tempo")
        stage = "prepare"
        app = target.find()

        def focus():
            actual_root, actual_win = project()
            if actual_root != root or ax.title(actual_win) != title:
                raise ValueError("The active project changed")
            if ax.attr(root, "AXFrontmost") != 1:
                subprocess.run(
                    ["/usr/bin/open", "-b", app.bundle_id], timeout=5, check=True
                )
                dialogs.wait_for(lambda: ax.attr(root, "AXFrontmost") == 1, 2)
            editor.context(title, True)

        time.sleep(1.4)
        focus()
        regions = logic.list_regions(win)
        parts = [row for row in regions if row["name"] in (source.name, source.stem)]
        if len(parts) != 1 or parts[0]["length_text"] not in (
            f"{plan['bars']} bars",
            "1 bar" if plan["bars"] == 1 else "",
        ):
            raise ValueError("Unexpected MIDI region length or name")
        part = parts[0]
        tracks = logic.list_tracks(win)
        if not tracks or tracks[0]["index"] != 1:
            raise ValueError("Expected a software instrument on track one")
        click = logic.bar_control(win, "Metronome Click")
        if click is not None and logic._truthy(ax.value(click)) is True:
            ax.press(click)
            time.sleep(0.3)
        if click is None or logic._truthy(ax.value(click)) is not False:
            raise ValueError("Metronome state unknown")
        stage = "patch"
        focus()
        record(
            stage,
            studio_patch(title, 1, tracks[0]["name"], True, patch, required_slots),
        )
        name = log[stage]["name"]
        if ax.value(logic.bar_control(win, "library")):
            ax.press(logic.bar_control(win, "library"))
            time.sleep(0.45)
        stage = "route"
        if part["track"] != 1:
            destination = [row for row in logic.list_regions(win) if row["track"] == 1]
            if destination:
                if (
                    len(destination) != 1
                    or not destination[0]["name"]
                    or destination[0]["name"] not in plan["metadata"]
                    or not destination[0]["selected"]
                ):
                    raise ValueError("Destination contains an unverified region")
                focus()
                editor.studio_region(
                    title, "delete", True, 1, destination[0]["name"], True, True
                )
                if any(row["track"] == 1 for row in logic.list_regions(win)):
                    raise ValueError("Metadata region still present")
            focus()
            record(
                stage,
                studio_route_region(
                    title, part["track"], part["name"], 1, name, True, required_slots
                ),
            )
        lane = next(
            l
            for l in logic.region_items(logic.tracks_area(win))
            if str(ax.desc(l)).startswith("Track 1 ")
        )
        matches = [e for e in ax.children(lane) if ax.desc(e) == part["name"]]
        if len(matches) != 1 or not re.search(
            r"starts at 1 bar\s+and ends at " + str(plan["end_bar"]) + r" bars?\s*,",
            str(ax.attr(matches[0], "AXHelp")),
        ):
            raise ValueError("Check region start and end before saving")
        stage = "save"
        focus()
        record(
            stage,
            editor.studio_project(
                title, "save_as", True, output=str(folder / "Performance.logicx")
            ),
        )
        title = log[stage]["project_title"]
        stage = "bounce"
        focus()
        _, saved = project()
        if document(saved) != (folder / "Performance.logicx").resolve():
            raise ValueError("Check saved document path")
        if (
            logic._truthy(ax.value(logic.bar_control(saved, "Metronome Click")))
            is not False
        ):
            raise ValueError("Check metronome before bounce")
        if not set(required_slots) <= set(inspect_strip(saved, name)["slots"]):
            raise ValueError("Check saved instrument routing")
        record(
            stage,
            editor.studio_project(
                title,
                "bounce",
                True,
                output=str(folder / "Bounce"),
                new_name="Performance",
                start_bar=1,
                end_bar=plan["end_bar"],
            ),
        )
        stage = "verify"
        record(
            stage, verify_render(str(source), str(folder / "Bounce/Performance.wav"))
        )
        if close_after:
            stage = "close"
            if document(project()[1]) != (folder / "Performance.logicx").resolve():
                raise ValueError("Document changed before close")
            record(stage, close_project(title))
        return {"state": "confirmed", "stages": log}
    except (
        ValueError,
        RuntimeError,
        OSError,
        subprocess.SubprocessError,
        StopIteration,
    ) as exc:
        return {
            "state": "uncertain",
            "stage": stage,
            "reason": str(exc),
            "stages": log,
            "status": windows(),
        }
