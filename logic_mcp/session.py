"""Background control of a single, already open Session Player lab."""

import math
import time
from pathlib import Path
from urllib.parse import unquote, urlsplit

import ApplicationServices as AS

from .channels import ax
from .channels import ax_logic as logic
from .session_score import NAMES, ROLES

COMMON = {
    "Intensity",
    "Complexity",
    "Swing",
    "Fill Amount",
    "Fill Complexity",
    "Swing lock",
    "Fill Amount lock",
}
DETAIL = {"Feel", "Dynamics", "Humanize"}
SLIDERS = {
    "keyboard": (
        {"Left Hand", "Right Hand", "Left hand", "Right hand"},
        {"Grace Notes"},
    ),
    "bass": (
        {"Lowest Note"},
        {
            "Slides",
            "Dead Notes",
            "Double Stops",
            "Mute Offset",
            "Pickup Hits",
            "Dynamic Mute",
            "Align Root",
        },
    ),
    "drums": ({"Kick", "Snare"}, {"Ghost Notes"}),
}
TABS = ("Main", "Details")


def number(v):
    return float(v) if isinstance(v, (float, int)) else None


class Playback:
    def __init__(self, title):
        from .background import project

        self.root, self.win = project()
        self.title = title
        self.check()

    def check(self):
        if ax.title(self.win) != self.title or ax.attr(self.root, "AXFrontmost") != 0:
            raise ValueError("Project changed or Logic is in front")
        if any(
            ax.attr(w, "AXModal") or ax.attr(w, "AXSheets")
            for w in ax.windows(self.root)
        ):
            raise ValueError("Dialog open")
        for key in ("play", "record"):
            button = logic.bar_control(self.win, key)
            if button is None or ax.value(button) != 0:
                raise ValueError("Transport must be stopped")


class Session(Playback):
    def __init__(self, title):
        super().__init__(title)
        url = urlsplit(str(ax.attr(self.win, "AXDocument")))
        if url.scheme != "file" or url.netloc not in ("", "localhost"):
            raise ValueError("Save a local .logicx project first")
        self.path = Path(unquote(url.path)).resolve(strict=True)
        if self.path.suffix != ".logicx":
            raise ValueError("Package project required")

    def regions(self):
        result = {}
        area = logic.tracks_area(self.win)
        if not area:
            raise ValueError("No Tracks contents")
        for lane in logic.region_items(area):
            for e in ax.children(lane):
                if ax.role(e) != "AXLayoutItem":
                    continue
                key = next(
                    (
                        k
                        for k, tag in zip(ROLES, NAMES)
                        if str(ax.desc(e)).startswith(tag.decode())
                    ),
                    None,
                )
                if not key or key in result:
                    raise ValueError("Expected one unrenamed region per player")
                result[key] = e
        if set(result) != set(ROLES):
            raise ValueError("Use the three-player template")
        return result

    def selected(self):
        return [k for k, v in self.regions().items() if ax.attr(v, "AXSelected")]

    def select(self, role):
        if role not in ROLES:
            raise ValueError("Unknown player")
        expected = {
            "keyboard": "Keyboard Player",
            "bass": "Bass Player",
            "drums": "Acoustic Drummer",
        }[role]
        # A fresh project can report several selected regions until its editor is ready.
        for attempt in range(12):
            self.check()
            selected = self.selected()
            if selected != [role]:
                for k in selected:
                    if k != role:
                        self.check()
                        AS.AXUIElementSetAttributeValue(
                            self.regions()[k], "AXSelected", False
                        )
                time.sleep(0.13)
                self.check()
                AS.AXUIElementSetAttributeValue(
                    self.regions()[role], "AXSelected", True
                )
                time.sleep(0.32)
            editor = ax.find(self.win, role_="AXGroup", desc_="Session Player")
            if editor and self.selected() == [role]:
                player = ax.find(editor, role_="AXButton", desc_="Session Player")
                if player is not None and ax.value(player) == expected:
                    return editor
            time.sleep(0.33)
        raise RuntimeError(
            "Could not confirm one selected region and the matching Session Player editor"
        )

    def page(self, role, tab):
        editor = self.select(role)
        button = ax.find(editor, role_="AXRadioButton", desc_=tab)
        if tab not in TABS or not button:
            raise ValueError("Missing editor tab")
        if not ax.value(button):
            self.check()
            if not ax.press(button):
                raise RuntimeError("Tab switch failed")
            time.sleep(0.23)
            editor = self.select(role)
            if not ax.value(ax.find(editor, role_="AXRadioButton", desc_=tab)):
                raise RuntimeError("Tab readback failed")
        controls, display = {}, {}
        allowed = (COMMON if tab == "Main" else DETAIL) | SLIDERS[role][TABS.index(tab)]
        for _, e in ax.walk(editor):
            label = str(ax.desc(e) or "")
            kind = ax.role(e)
            if (
                kind in ("AXMenuButton", "AXButton")
                and label
                and ax.value(e)
                and label not in ("play", "Session Player")
            ):
                display[label] = str(ax.value(e))
            if label not in allowed or kind not in ("AXSlider", "AXCheckBox"):
                continue
            if label in controls:
                raise ValueError("Ambiguous control: " + label)
            switch = kind == "AXCheckBox"
            lo, hi = (
                (0, 1)
                if switch
                else (
                    number(ax.attr(e, "AXMinValue")),
                    number(ax.attr(e, "AXMaxValue")),
                )
            )
            controls[label] = (
                e,
                dict(
                    value=number(ax.value(e)),
                    minimum=lo,
                    maximum=hi,
                    enabled=bool(ax.attr(e, "AXEnabled")),
                    switch=switch,
                    display=str(ax.attr(e, "AXValueDescription") or ""),
                ),
            )
        return controls, display

    def inspect(self, role):
        result = {}
        for tab in TABS:
            controls, display = self.page(role, tab)
            result[tab] = dict(
                controls={k: v for k, (_, v) in controls.items()}, read_only=display
            )
        return result

    def preflight(self, role, changes):
        pages = self.inspect(role)
        known = {
            label: info
            for page in pages.values()
            for label, info in page["controls"].items()
        }
        for label, value in changes.items():
            if label not in known:
                raise ValueError(f"{role}: unavailable control {label}")
            info = known[label]
            if (
                not info["enabled"]
                or info["value"] is None
                or not math.isfinite(value)
                or info["minimum"] is None
                or info["maximum"] is None
                or not info["minimum"] <= value <= info["maximum"]
                or (info["switch"] and value not in (0, 1))
            ):
                raise ValueError(f"{label} outside live range or disabled: {info}")
            if label == "Double Stops" and value % 10:
                raise ValueError(
                    "Double Stops uses 10-unit increments in this template"
                )
        return pages

    def apply(self, role, changes, regenerate):
        pages = self.preflight(role, changes)
        changed = {}
        for tab in TABS:
            for label, value in changes.items():
                if label not in pages[tab]["controls"]:
                    continue
                el, info = self.page(role, tab)[0][label]
                before = info["value"]
                self.check()
                if not math.isclose(value, before, abs_tol=0.001):
                    if info["switch"]:
                        ax.press(el)
                    else:
                        ax.set_value(el, float(value))
                    time.sleep(0.15)
                read = self.page(role, tab)[0][label][1]["value"]
                changed[label] = dict(before=before, after=read)
                if read is None or not math.isclose(value, read, abs_tol=0.01):
                    return dict(state="uncertain", changes=changed, failed=label)
        if regenerate:
            editor = self.select(role)
            button = ax.find(editor, role_="AXButton", desc_="Regenerate")
            self.check()
            if (
                button is None
                or not ax.attr(button, "AXEnabled")
                or not ax.press(button)
            ):
                return dict(state="uncertain", changes=changed, failed="Regenerate")
            time.sleep(0.45)
        self.check()
        return dict(
            state="confirmed" if not regenerate else "pending_snapshot",
            changes=changed,
            regenerate_requested=regenerate,
        )
