"""Absolute-tick edits to one MIDI track. Retain unrelated events and the original end tick."""

import mido


def retime(lane, pairs, changes, grid, additions, cc_points):
    if grid is not None and not 1 <= grid <= 0xFFFF:
        raise ValueError("quantize_ticks must be positive")
    if changes.keys() - {str(i) for i in range(len(pairs))}:
        raise ValueError("Unknown note index")
    tick = 0
    events = {}
    for i, msg in enumerate(lane):
        tick += msg.time
        if msg.type != "end_of_track":
            events[i] = (tick, msg)
    for n, (i, start, j, end) in enumerate(pairs):
        update = changes.get(str(n), {})
        if update.keys() - {"start_tick", "duration", "velocity", "pitch", "delete"}:
            raise ValueError("Unknown note field")
        if not update and grid is None:
            continue
        if j is None:
            raise ValueError("Unpaired note")
        if update.get("delete"):
            if update != {"delete": 1}:
                raise ValueError("Use delete=1 alone")
            del events[i], events[j]
            continue
        duration = update.get("duration", end - start)
        start = update.get("start_tick", start)
        if start < 0 or duration < 1:
            raise ValueError("Invalid start or duration")
        if grid:
            start = ((start + grid // 2) // grid) * grid
        on, off = lane[i], lane[j]
        note = update.get("pitch", on.note)
        velocity = update.get("velocity", on.velocity)
        if not 1 <= velocity <= 127:
            raise ValueError("Invalid velocity")
        events[i] = (start, on.copy(note=note, velocity=velocity))
        events[j] = (start + duration, off.copy(note=note))
    for idx, item in enumerate(additions):
        if (
            item.keys() - {"start_tick", "duration", "velocity", "pitch", "channel"}
            or not {"start_tick", "duration", "pitch"} <= item.keys()
        ):
            raise ValueError("Provide start_tick, duration and pitch")
        start = item["start_tick"]
        if start < 0 or item["duration"] < 1 or item.get("velocity", 90) < 1:
            raise ValueError("Invalid additional note")
        key = len(lane) + 2 * idx
        fields = {"channel": item.get("channel", 0), "note": item["pitch"]}
        events[key] = (
            start,
            mido.Message("note_on", velocity=item.get("velocity", 90), **fields),
        )
        events[key + 1] = (
            start + item["duration"],
            mido.Message("note_off", velocity=0, **fields),
        )
    automation = {}
    for point in cc_points:
        if (
            point.keys() - {"tick", "channel", "control", "value"}
            or not {"tick", "control", "value"} <= point.keys()
            or point["tick"] < 0
        ):
            raise ValueError("Provide tick, control, value and optional channel")
        msg = mido.Message(
            "control_change",
            channel=point.get("channel", 0),
            control=point["control"],
            value=point["value"],
        )
        key = (point["tick"], msg.channel, msg.control)
        if key in automation:
            raise ValueError("Duplicate CC point")
        automation[key] = (point["tick"], msg)
    if automation:
        events = {
            i: (at, m)
            for i, (at, m) in events.items()
            if m.type != "control_change"
            or (at, m.channel, m.control) not in automation
        }
        events = {**{-(i + 1): e for i, e in enumerate(automation.values())}, **events}
    # Preserve CC/program order and put releases before retriggers of the same key.
    ordered = sorted(events.values(), key=lambda pair: pair[0])
    grouped = {}
    for idx, (at, msg) in enumerate(ordered):
        if msg.type in ("note_on", "note_off"):
            grouped.setdefault((at, msg.channel, msg.note), []).append(idx)
    for indices in grouped.values():
        if len(indices) > 1:
            values = sorted(
                (ordered[k] for k in indices),
                key=lambda p: p[1].type == "note_on" and p[1].velocity > 0,
            )
            for k, pair in zip(indices, values):
                ordered[k] = pair
    lane.clear()
    prev = 0
    for at, msg in ordered:
        if at - prev > 0xFFFFFFF:
            raise ValueError("MIDI delta too large")
        lane.append(msg.copy(time=at - prev))
        prev = at
    lane.append(mido.MetaMessage("end_of_track", time=max(0, tick - prev)))
