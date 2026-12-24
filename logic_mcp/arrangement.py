"""Foreground editing of the visible trailing Arrangement marker."""
import time
from typing import Literal
from .channels import ax, mouse, screen

Section = Literal["Intro", "Verse", "Chorus", "Bridge", "Outro"]
PRESETS = set(Section.__args__)


def geometry(win):
    ruler = ax.find(win, desc_="Tracks time ruler", max_depth=8)
    button = ax.find(win, desc_="Create Arrangement Marker", max_depth=8)
    if not ruler or not button or not ax.attr(button, "AXEnabled"):
        raise ValueError("Show Arrangement and global tracks")
    left, top, width, _ = screen.element_rect(ruler)
    _, y, _, height = screen.element_rect(button)
    start = ax.find(ruler, desc_="Start Marker", max_depth=1)
    end = ax.find(ruler, desc_="End Marker", max_depth=1)
    if not start or not end or ax.attr(start, "AXValueDescription").strip() != "1 bar":
        raise ValueError("Need project start at bar 1 and visible ruler endpoints")
    origin = screen.element_rect(start)[0] + screen.element_rect(start)[2]
    limit = screen.element_rect(end)[0]
    count = int(ax.attr(end, "AXValueDescription").split()[0])
    scale = (limit - origin) / count
    if scale < 8 or not top < y < top + 70:
        raise ValueError("Zoom in or place Arrangement first")
    return int(left), int(left + width), int(y + height / 2), origin, scale


def bounds(layout, start_bar, bars):
    left, right, y, origin, scale = layout
    start = round(origin + (start_bar - 1) * scale)
    end = round(origin + (start_bar - 1 + bars) * scale)
    if start < left + 2 or end >= right - 6 or end - start < 32:
        raise ValueError("Show the full marker and zoom in")
    return start, end, y


def check_edges(layout, start_bar, bars, pid):
    start, end, y = bounds(layout, start_bar, bars)
    right = layout[1]
    if any(screen.topmost_owner_pid(x, y) != pid for x in (start, end, right-2)):
        raise ValueError("Bring Logic forward and uncover the ruler")
    grab = screen.grab(start-3, y-21, right-start+3, 30)
    if not grab:
        raise ValueError("Screen capture unavailable")

    def gray(x, row):
        rgb = grab.rgb(x, row)
        return rgb[0] if rgb and max(rgb)-min(rgb) < 5 else -1

    def edge(x):
        return min(gray(x, y-6), gray(x, y+6)) in range(0, 12)

    def locate(x):
        candidates = [i for i in range(x-2, x+3) if edge(i)]
        if len(candidates) != 1:
            raise ValueError("Cannot verify marker edge")
        return candidates[0]

    a, b = locate(start), locate(end)
    if abs((b-a) - bars*layout[4]) > 1.1 or any(edge(x) for x in range(a+1,b)):
        raise ValueError("Unexpected marker span")
    if any(85 < gray(x,y-6) < 245 for x in range(b+1,right-4)):
        raise ValueError("Only the last marker is supported")
    for x in (a,b):
        if not any(90 <= gray(i,y-20) <= 145 for i in range(x-2,x+3)):
            raise ValueError("Check bar grid and zoom")
    return a,b,y


def preset(win, x, y, section):
    mouse.click(x-5,y,restore=False)
    time.sleep(.25)
    items = {ax.title(e): e for _,e in ax.walk(win,14)
             if ax.role(e) == "AXMenuItem" and ax.title(e) in PRESETS}
    if set(items) != PRESETS:
        raise ValueError("Could not identify Logic preset menu")
    checked = [name for name,item in items.items() if ax.attr(item,"AXMenuItemMarkChar")]
    if len(checked) != 1:
        ax.perform(items[section],"AXCancel")
        raise ValueError("Expected a built-in marker")
    mx, my, mw, mh = screen.element_rect(items[section])
    if not mouse.click(mx + mw/2, my + mh/2, restore=False):
        raise ValueError("Preset selection uncertain")
    time.sleep(.65)
    return checked[0]


def register(mcp):
    @mcp.tool()
    def arrangement_edit(project_title: str, start_bar: int, current_bars: int,
                         section: Section, bars: int, foreground_approved: bool = False) -> dict:
        """With explicit foreground approval edit the last existing Arrangement marker.
        Use 1-based start and whole bars. Show Arrangement first, 4/4, one tick/bar,
        full marker and project end visible. Inspect on failure before retrying.
        """
        from .background import project, target, logic
        if not foreground_approved or section not in PRESETS or min(start_bar,current_bars,bars)<1:
            raise ValueError("Need foreground approval, built-in section and positive bars")

        def guard():
            _, win = project()
            status = logic.transport_snapshot(win)
            if (ax.title(win) != project_title or status.get("play") != 0
                    or status.get("record") != 0 or status.get("time_signature") != "4/4"):
                raise ValueError("Check project, transport and meter")
            return win

        win = guard()
        pid = target.find().pid
        layout = geometry(win)
        _, dest, _ = bounds(layout,start_bar,bars)
        a,b,y = check_edges(layout,start_bar,current_bars,pid)
        previous = None
        if geometry(guard()) != layout:
            raise ValueError("Layout changed after selection")
        check_edges(layout,start_bar,current_bars,pid)
        if bars != current_bars:
            mouse.drag(b-2,y+9,dest-2,y+9)
            time.sleep(.3)
        a,b,y = check_edges(geometry(guard()),start_bar,bars,pid)
        previous = preset(win,(a+b)//2,y,section)
        check_edges(geometry(guard()),start_bar,bars,pid)
        if preset(win,(a+b)//2,y,section) != section:
            raise ValueError("Preset unverified, inspect marker")
        return dict(previous=previous, section=section, start_bar=start_bar, bars=bars,
                    verification="menu checkmark and screen edges")


SUSPENDED = "Arrangement (suspended)"


def connection_label(win):
    labels = [ax.desc(el) for _, el in ax.walk(win, 8)
              if ax.role(el) == "AXPopUpButton" and ax.desc(el) in ("Arrangement", SUSPENDED)]
    if len(labels) != 1:
        raise ValueError("Cannot determine Arrangement connection")
    return labels[0]


def toggle_connection(win, pid):
    label = connection_label(win)
    popup = ax.find(win, desc_=label, max_depth=8)
    x, y, width, height = screen.element_rect(popup)
    if screen.topmost_owner_pid(x+min(49,width/2), y+height/2) != pid:
        raise ValueError("Uncover Arrangement header")
    mouse.click(x+min(49,width/2), y+height/2, restore=False)
    time.sleep(.35)
    item = next((el for _, el in ax.walk(win, 14) if ax.role(el) == "AXMenuItem" and ax.title(el) == "Suspend Content Connection"), None)
    if not item or not ax.attr(item, "AXEnabled") or not ax.press(item):
        raise ValueError("Cannot toggle content connection")
    time.sleep(.5)
    if connection_label(win) == label:
        raise ValueError("Check connection state in Logic")


def delete_item(root):
    for _, item in ax.walk(root, 5):
        if ax.title(item) == "Delete" and ax.role(item) == "AXMenuItem":
            parent = ax.attr(item, "AXParent")
            if ax.title(ax.attr(parent, "AXParent")) == "Edit":
                return item
    raise ValueError("Edit > Delete unavailable")


def register_remove(mcp):
    @mcp.tool()
    def arrangement_remove(project_title: str, start_bar: int, bars: int,
                           confirm_remove: bool = False, foreground_approved: bool = False) -> dict:
        """Preview or remove just the last visible Arrangement marker. Explicit foreground
        approval required. 4/4, Arrangement first, one grid tick per bar. Never retry
        uncertain deletion automatically. Preview changes selection. Restore connection on exit.
        """
        from .background import project, target, logic
        if not foreground_approved or min(start_bar, bars) < 1:
            raise ValueError("Need foreground approval and positive bar numbers")
        root, win = project()
        pid = target.find().pid
        layout = geometry(win)
        before = logic.list_regions(win)

        def guard():
            _, current = project()
            status = logic.transport_snapshot(current)
            if (current != win or ax.title(current) != project_title or status.get("play") != 0
                    or status.get("record") != 0 or status.get("time_signature") != "4/4"
                    or geometry(current) != layout or logic.list_regions(current) != before):
                raise ValueError("Project, transport, layout or visible regions changed")
            return check_edges(layout, start_bar, bars, pid)

        a, b, y = guard()
        reconnect = connection_label(win) == "Arrangement"
        if reconnect:
            toggle_connection(win, pid)
        try:
            if connection_label(win) != SUSPENDED:
                raise ValueError("Content still connected")
            guard()
            mouse.click(b+5, y, restore=False)
            time.sleep(.3)
            guard()

            def selected():
                grab = screen.grab(a, y-9, b-a, 18)
                if not grab:
                    raise ValueError("Missing selection image")
                return all(min(grab.rgb(x, y-6)) > 150 for x in (a+4,b-5))

            if selected():
                raise ValueError("Could not clear selection")
            mouse.click(a+8, y-8, restore=False)
            time.sleep(.3)
            guard()
            item = delete_item(root)
            if not selected() or not ax.attr(item, "AXEnabled") or connection_label(win) != SUSPENDED:
                raise ValueError("Cannot verify isolated marker selection")
            if not confirm_remove:
                return dict(state="preview", start_bar=start_bar, bars=bars)
            if not ax.press(item):
                raise ValueError("Delete uncertain. Inspect before retrying")
            time.sleep(.5)
            _, current = project()
            grab = screen.grab(a, y-8, b-a, 16)
            empty = grab and all(max(grab.rgb(x,y-6)) < 85 for x in range(a+2,b-1))
            if current != win or not empty or logic.list_regions(current) != before:
                return dict(state="uncertain", inspect_before_retry=True)
            return dict(state="removed", visible_region_bounds_preserved=True)
        finally:
            if reconnect and project()[1] == win and connection_label(win) == SUSPENDED:
                toggle_connection(win, pid)
