"""Narrow Logic 12.0.1 eight-bar format adapter. Work only on fresh template copies."""

import io
import json
import re
import shutil
import struct
import zlib
from pathlib import Path

import mido

DATA = Path("Alternatives/000/ProjectData")
ROLES = ("keyboard", "bass", "drums")
NAMES = (b"Keyboard Player - ", b"Bass Player - ", b"Drummer - ")
TICK = 960
START = 38400
LENGTH = 32 * TICK
# Chord descriptors observed in the test projects, including Logic's associated scales.
CHORDS = {
    name: bytes.fromhex(raw)
    for name, raw in {
        "Am7": "8904070f020900b2000000008029ad05",
        "Fmaj7": "9108070f020500b2000000008025d50a",
        "C": "9100070f020000b2000000008020b50a",
        "G": "9100070f020700b2000000008027b506",
        "Em7": "8904070f020400b2000000008024ab05",
        "Dm7": "8904070f020200b2000000008022ad06",
        "E7": "9104070f020400b2000000008024b305",
        "Cmaj7": "9108070f020000b2000000008020b50a",
        "G7": "9104070f020700b2000000008027b506",
        "Dm9": "8d04070f020200b2000000008022ad06",
        "G13": "9506070f020700b2000000008027b506",
        "Cmaj9": "9508070f020000b2000000008020b50a",
        "A7": "9104070f020900b2000000008029b506",
    }.items()
}


def u32(buf, pos):
    return struct.unpack_from("<I", buf, pos)[0]


def events(buf):
    if buf[:4] != b"#G\xc0\xab" or u32(buf, 16) != len(buf) - 24:
        raise ValueError("Unknown ProjectData layout")
    for m in re.finditer(rb"qSvE\x01\x00\x17\x00", buf):
        start = m.start() + 36
        length = u32(buf, start - 8)
        if start + length <= len(buf) and length % 16 == 0:
            yield start, buf[start : start + length]


def chord_offsets(buf):
    hits = []
    for start, q in events(buf):
        if len(q) != 304 or u32(buf, start - 26) != 32 or q[:1] != b"2":
            continue
        indexes = range(32, 288, 32)
        if all(
            q[k] == 112
            and q[k + 12] == 103
            and q[k + 15] in (1, 128)
            and q[k + 23] == 178
            and u32(q, k + 4) == START + (k // 32 - 1) * 3840
            for k in indexes
        ):
            hits.append([start + k + 16 for k in indexes])
    if len(hits) != 1:
        raise ValueError(
            "Need a single grouped eight-bar chord track like the Azure template"
        )
    return hits[0]


def prepare(template, destination, chords):
    if len(chords) != 8 or any(c not in CHORDS for c in chords):
        raise ValueError(f"Expected eight chords from {list(CHORDS)}")
    src = Path(template).expanduser().resolve(strict=True)
    dst = Path(destination).expanduser().resolve()
    if (
        src.suffix != ".logicx"
        or dst.suffix != ".logicx"
        or dst.exists()
        or src in dst.resolve().parents
    ):
        raise ValueError("Use a new .logicx destination outside the source")
    if any(p.is_symlink() for p in src.rglob("*")):
        raise ValueError("Template must be self-contained")
    buf = bytearray((src / DATA).read_bytes())
    offsets = chord_offsets(buf)
    for pos, chord in zip(offsets, chords):
        buf[pos : pos + 16] = CHORDS[chord]
    dst.mkdir()
    try:
        shutil.copytree(
            src,
            dst,
            dirs_exist_ok=True,
            ignore=shutil.ignore_patterns(
                "Autosave",
                "Project File Backups",
                "Undo Data.nosync",
                "WindowImage.jpg",
            ),
        )
        (dst / DATA).write_bytes(buf)
        if (dst / DATA).read_bytes() != buf:
            raise ValueError("Copy failed verification")
    except Exception:
        shutil.rmtree(dst)
        raise
    return dict(path=str(dst), chords=chords, requires_regeneration=True)


def notes(buf, controls=None):
    tracks = {}
    for start, q in events(buf):
        if len(q) < 320:
            continue
        label = buf[start - 410 : start - 344]
        for key, tag in zip(ROLES, NAMES):
            if tag not in label:
                continue
            if key in tracks:
                raise ValueError("Multiple regions per player are unsupported")
            rows = []
            for i in range(0, len(q) - 31, 16):
                status = q[i] & 240
                tick = u32(q, i + 4) - START
                if not -TICK <= tick < LENGTH:
                    continue
                if (
                    controls is not None
                    and status == 176
                    and q[i + 23] in (167, 187)
                    and max(q[i + 11], q[i + 12]) < 128
                ):
                    controls[key].append((max(tick, 0), q[i + 12], q[i + 11]))
                if (
                    status == 144
                    and q[i + 23] == 137
                    and 0 < q[i + 11] <= 127
                    and q[i + 12] < 128
                ):
                    length = u32(q, i + 28)
                    if 0 < length <= LENGTH:
                        rows.append((tick, q[i + 12], q[i + 11], length))
            if not rows:
                raise ValueError(f"No playable notes in {key}")
            tracks[key] = rows
    if set(tracks) != set(ROLES):
        raise ValueError("Expected one Keyboard Player, Bass Player and Drummer region")
    return tracks


def settings(buf):
    result = {}
    for m in re.finditer(rb"MneG\x01\x00", buf):
        start = m.start() + 72
        if buf[start : start + 1] != b"{":
            continue
        data = json.loads(buf[start : start + u32(buf, start - 8)])
        if "GeneratorMemento" not in data:
            continue
        key = {
            "Type_AcousticPianoV2": "keyboard",
            "Type_ElectricBassV2": "bass",
            "Type_AcousticDrummerV2": "drums",
        }.get(data.get("RegionType"))
        if key:
            result[key] = {
                k: v for k, v in data.items() if type(v) in (bool, int, float, str)
            }
    return result


def snapshot(path):
    p = Path(path)
    buf = p.read_bytes()
    if p.suffix == ".songData":
        if len(buf) < 16 or not 0 < u32(buf, 8) <= 64 * 1024 * 1024:
            raise ValueError("Invalid autosave header")
        dec = zlib.decompressobj()
        buf = dec.decompress(buf[16:], u32(buf, 8) + 1)
        if not dec.eof:
            raise ValueError("Truncated autosave")
    return buf


def midi(buf, bpm):
    controls = {k: [] for k in ROLES}
    tracks = notes(buf, controls)
    mid = mido.MidiFile(type=1, ticks_per_beat=TICK)
    meta = mid.add_track("Tempo")
    meta.append(mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(bpm)))
    meta.append(mido.MetaMessage("time_signature", numerator=4, denominator=4))
    meta.append(mido.MetaMessage("end_of_track", time=LENGTH))
    for role, ch in zip(ROLES, [0, 1, 9]):
        t = mid.add_track(role.title())
        last = 0
        ordered = []
        for tick, note, velocity, duration in tracks[role]:
            if tick + duration <= 0:
                continue
            ordered.extend(
                [
                    (max(tick, 0), 1, note, velocity),
                    (min(tick + duration, LENGTH), 0, note, 64),
                ]
            )
        for tick, cc, value in controls[role]:
            ordered.append((tick, -1, cc, value))
        for tick, on, note, v in sorted(ordered, key=lambda p: p[:2]):
            if on == -1:
                t.append(
                    mido.Message(
                        "control_change",
                        channel=ch,
                        control=note,
                        value=v,
                        time=tick - last,
                    )
                )
                last = tick
                continue
            t.append(
                mido.Message(
                    "note_on" if on else "note_off",
                    time=tick - last,
                    note=note,
                    velocity=v,
                    channel=ch,
                )
            )
            last = tick
        t.append(mido.MetaMessage("end_of_track", time=LENGTH - last))
    return mid


def newest(project):
    main = Path(project) / DATA
    candidates = [main, *main.parent.glob("Autosave/*.songData")]
    latest = max(candidates, key=lambda p: p.stat().st_mtime_ns)
    return latest, snapshot(latest)


def progression(buf):
    inverse = {v: k for k, v in CHORDS.items()}
    return [inverse.get(buf[i : i + 16], "?") for i in chord_offsets(buf)]


def write_midi(buf, bpm, dest):
    mid = midi(buf, bpm)
    data = io.BytesIO()
    mid.save(file=data)
    data.seek(0)
    check = mido.MidiFile(file=data)
    if abs(check.length - 1920 / bpm) > 0.0001:
        raise ValueError("Unexpected MIDI duration")
    with Path(dest).open("xb") as f:
        f.write(data.getvalue())
    return {role: len(rows) for role, rows in notes(buf).items()}


PARAMS = {
    "Complexity": "rComp",
    "Intensity": "intensity",
    "Fill Amount": "fillsAmount",
    "Fill Complexity": "fillsComp",
    "Swing": "swing",
    "Feel": "pushPull",
    "Humanize": "humanize",
    "Dynamics": "dynamics",
    "Grace Notes": "graceNotesAmount",
    "Left Hand": "lowerPosition",
    "Right Hand": "upperPosition",
    "Left hand": "lowerEnabled",
    "Right hand": "upperEnabled",
    "Lowest Note": "lowestNote",
    "Dead Notes": "deadNotes",
    "Slides": "slidesAmount",
    "Double Stops": "doubleStops",
    "Ghost Notes": "ghostNotes",
    "Pickup Hits": "pickupHits",
    "Dynamic Mute": "dynamicMute",
    "Mute Offset": "muteGradeOffset",
    "Kick": "kickEnabled",
    "Snare": "snareEnabled",
    "Fill Amount lock": "FillLock",
    "Swing lock": "SwingLock",
    "Align Root": "autoRoot",
}


def verify(buf, expected, chords):
    if progression(buf) != chords or "?" in chords:
        raise ValueError("Unexpected saved chords")
    data = settings(buf)
    for role in ROLES:
        for label, value in expected[role].items():
            actual = data[role].get(PARAMS[label])
            if actual is None or abs(actual - value) > 0.011:
                raise ValueError(
                    f"Waiting for {role} {label}: saved={actual} requested={value}"
                )
    return {role: len(v) for role, v in notes(buf).items()}
