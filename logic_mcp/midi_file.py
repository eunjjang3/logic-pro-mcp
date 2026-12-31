"""Standard MIDI files. File operations never send events to physical MIDI ports."""

from collections import defaultdict, deque
from io import BytesIO
import json
import math
from pathlib import Path
import subprocess
import tempfile

import mido


def load(path):
    source = Path(path).expanduser().resolve(strict=True)
    if not source.is_file() or source.suffix.lower() not in (".mid", ".midi"):
        raise ValueError("Expected a .mid or .midi file")
    if source.stat().st_size > 8 * 1024**2:
        raise ValueError("Maximum MIDI file size is 8 MiB")
    midi = mido.MidiFile(source)
    if midi.type not in (0, 1) or midi.ticks_per_beat <= 0:
        raise ValueError("Only synchronous PPQ MIDI types 0 and 1 are supported")
    return source, midi


def destination(path, suffixes):
    out = Path(path).expanduser().absolute()
    if out.suffix.lower() not in suffixes or not out.parent.is_dir():
        raise ValueError(f"Use an existing directory and extension in {suffixes}")
    if out.exists() or out.is_symlink():
        raise FileExistsError(out)
    return out


def pairs(track):
    active = defaultdict(deque)
    notes = []
    tick = 0
    for i, msg in enumerate(track):
        tick += msg.time
        if msg.type not in ("note_on", "note_off"):
            continue
        queue = active[msg.channel, msg.note]
        if msg.type == "note_on" and msg.velocity:
            queue.append(len(notes))
            notes.append([i, tick, None, None])
        elif queue:
            notes[queue.popleft()][2:] = [i, tick]
    return notes


def inspect_midi(path: str, track: int = 0, offset: int = 0, limit: int = 64) -> dict:
    """Read a MIDI file without opening Logic. Track and note indexes start at zero. Page notes by offset."""
    source, midi = load(path)
    if not 0 <= track < len(midi.tracks) or offset < 0 or not 1 <= limit <= 256:
        raise ValueError("Check track, offset and limit (1..256)")
    summary, page = [], []
    for index, lane in enumerate(midi.tracks):
        notes = pairs(lane)
        summary.append(dict(track=index, name=lane.name, notes=len(notes)))
        if index == track:
            for n, (i, start, _, end) in enumerate(
                notes[offset : offset + limit], offset
            ):
                msg = lane[i]
                page.append(
                    dict(
                        index=n,
                        pitch=msg.note,
                        velocity=msg.velocity,
                        channel=msg.channel,
                        start_tick=start,
                        end_tick=end,
                    )
                )
    return dict(
        path=str(source),
        seconds=midi.length,
        ppq=midi.ticks_per_beat,
        tracks=summary,
        track=track,
        notes=page,
    )


def edit_midi(
    path: str,
    output: str,
    track: int | None = None,
    transpose: int = 0,
    velocity_scale: float = 1,
    tempo_scale: float = 1,
    pitches: dict[str, int] | None = None,
    include_drums: bool = False,
    note_edits: dict[str, dict[str, int]] | None = None,
    add_notes: list[dict[str, int]] | None = None,
    quantize_ticks: int | None = None,
    cc_points: list[dict[str, int]] | None = None,
) -> dict:
    """Save a new MIDI. Scale all tempos (2 = twice as fast). Transpose/scale velocity on one
    zero-based track or all. Skip channel 10 for transpose by default. Optional pitches maps
    inspect_midi note indexes like {"0":60} to absolute pitches on one specified track.
    On one track, note_edits maps indexes to start_tick, duration (ticks), pitch, velocity
    or delete=1. quantize_ticks snaps existing onsets after edits. add_notes appends
    objects with start_tick, duration, pitch and optional velocity, channel (0..15).
    cc_points sets MIDI automation by tick, channel (default 0), control and value.
    """
    _, midi = load(path)
    out = destination(output, {".mid", ".midi"})
    if track is not None and not 0 <= track < len(midi.tracks):
        raise ValueError("Invalid track")
    if not 0 < velocity_scale <= 10 or not 0.01 <= tempo_scale <= 100:
        raise ValueError("Invalid scale")
    if (
        pitches or note_edits or add_notes or cc_points or quantize_ticks is not None
    ) and track is None:
        raise ValueError("Specify track for individual notes")
    if tempo_scale != 1:
        tick = 0
        for msg in midi.merged_track:
            tick += msg.time
            if msg.type == "set_tempo":
                break
        else:
            tick = None
        if tick != 0:
            midi.tracks[0].insert(0, mido.MetaMessage("set_tempo", tempo=500000))
        for lane in midi.tracks:
            for msg in lane:
                if msg.type == "set_tempo":
                    tempo = round(msg.tempo / tempo_scale)
                    if not 1 <= tempo <= 0xFFFFFF:
                        raise ValueError("Tempo outside MIDI range")
                    msg.tempo = tempo
    for index, lane in enumerate(midi.tracks):
        if track is not None and index != track:
            continue
        notes = pairs(lane)
        if pitches and pitches.keys() - {str(n) for n in range(len(notes))}:
            raise ValueError("Unknown note index")
        for n, (i, _, j, _) in enumerate(notes):
            on = lane[i]
            pitch = on.note + (
                0 if on.channel == 9 and not include_drums else transpose
            )
            pitch = (pitches or {}).get(str(n), pitch)
            if pitch != on.note:
                if j is None or not 0 <= pitch <= 127:
                    raise ValueError(
                        f"Unpaired note or pitch outside 0..127 at {index}/{n}"
                    )
                on.note = lane[j].note = pitch
            on.velocity = max(1, min(127, round(on.velocity * velocity_scale)))
        if note_edits or add_notes or cc_points or quantize_ticks is not None:
            from .note_edit import retime

            retime(
                lane,
                notes,
                note_edits or {},
                quantize_ticks,
                add_notes or [],
                cc_points or [],
            )
    buf = BytesIO()
    midi.save(file=buf)
    buf.seek(0)
    verified = mido.MidiFile(file=buf)
    with out.open("xb") as stream:
        stream.write(buf.getvalue())
    return dict(path=str(out), tracks=len(verified.tracks), seconds=verified.length)


def bounce_midi(path: str, output: str, tail_seconds: float = 2) -> dict:
    """Offline stereo WAV via macOS General MIDI. No Logic plug-ins or mixer. Requires Swift.
    Maximum 10 minutes including tail. Existing files are refused.
    """
    import numpy as np
    import soundfile as sf

    _, midi = load(path)
    out = destination(output, {".wav"})
    if not 0 <= tail_seconds <= 15:
        raise ValueError("Tail must be 0..15 seconds")
    events = []
    seconds = 0
    for msg in midi:
        seconds += msg.time
        if not msg.is_meta and msg.type != "sysex":
            events.append([round(seconds * 48000), *msg.bytes()])
    seconds += tail_seconds
    if not events or not math.isfinite(seconds) or not 0 < seconds <= 600:
        raise ValueError("Need MIDI events and 0..600 seconds of audio")
    frames = round(seconds * 48000)
    with tempfile.TemporaryDirectory() as folder:
        raw = Path(folder) / "render.wav"
        result = subprocess.run(
            [
                "/usr/bin/swift",
                str(Path(__file__).with_name("MidiRender.swift")),
                str(raw),
            ],
            input=json.dumps(dict(frames=frames, events=events)),
            text=True,
            capture_output=True,
            timeout=180,
        )
        if result.returncode:
            raise RuntimeError(result.stderr[-500:])
        audio, rate = sf.read(raw, dtype="float32")
    if rate != 48000 or audio.shape != (frames, 2) or not np.isfinite(audio).all():
        raise ValueError("Incomplete or invalid render")
    peak = float(np.max(np.abs(audio)))
    if peak < 1e-6:
        raise ValueError("Silent render")
    with sf.SoundFile(str(out), "x", rate, 2, subtype="PCM_24", format="WAV") as stream:
        stream.write(audio / max(1, peak / 0.98))
    return dict(
        path=str(out), seconds=frames / rate, rate=rate, engine="Apple DLS General MIDI"
    )


def open_midi(
    path: str, wait_seconds: float = 12, foreground_approved: bool = False
) -> dict:
    """Open a MIDI in a new document with no open windows. Default open -g. Only foreground_approved=True permits activation. Logic may prompt or take
    focus. Never inserts into an existing project. Verify import with the Tracks window or background_snapshot in background mode.
    """
    from . import target
    from .channels import ax

    if not 0 <= wait_seconds <= 45:
        raise ValueError("Use 0..45 seconds")
    source, _ = load(path)
    app = target.find()
    running = target._running_via_ps()
    if not app or not ax.trusted() or len(running) > 1 or app.running != bool(running):
        raise ValueError("Need one Logic installation and Accessibility permission")
    if running:
        root = ax.app(running[0].pid)
        if (
            running[0].bundle_id != app.bundle_id
            or (not foreground_approved and ax.attr(root, "AXFrontmost") != 0)
            or ax.attr(root, ax.A_WINDOWS) is None
            or ax.windows(root)
        ):
            raise ValueError("Close Logic documents and keep Logic in the background")
    subprocess.run(
        [
            "/usr/bin/open",
            *([] if foreground_approved else ["-g"]),
            "-b",
            app.bundle_id,
            str(source),
        ],
        check=True,
        timeout=10,
    )
    if wait_seconds:
        from .workflow import check_open

        return {"path": str(source), **check_open(source, wait_seconds)}
    return dict(
        path=str(source),
        state="open_unconfirmed",
        check="Verify Tracks and any Logic prompts",
    )


def register(mcp, guard=lambda fn: fn):
    for fn in (inspect_midi, edit_midi, bounce_midi, open_midi):
        mcp.tool()(guard(fn))
