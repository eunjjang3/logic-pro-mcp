"""Synthetic fixtures exercise offline Logic data handling without a running DAW."""

import struct
import zlib

import mido
import numpy as np
import pytest

from logic_mcp import session_score as score


def block(data, key=32):
    h = bytearray(36)
    h[:8] = b"qSvE\x01\x00\x17\x00"
    struct.pack_into("<I", h, 10, key)
    struct.pack_into("<I", h, 28, len(data))
    return h + data


def template():
    buf = bytearray(24)
    buf[:4] = b"#G\xc0\xab"
    seq = bytearray(304)
    seq[0] = 50
    for i in range(8):
        pos = 32 * (i + 1)
        seq[pos] = 112
        struct.pack_into("<I", seq, pos + 4, 38400 + 3840 * i)
        seq[pos + 12 : pos + 16] = bytes([103, 0, 0, 1])
        seq[pos + 16 : pos + 32] = score.CHORDS["C"]
    buf += block(seq)
    for i, tag in enumerate(score.NAMES):
        buf += tag.ljust(339, b"\0")
        notes = bytearray(384)
        notes[0] = 144
        struct.pack_into("<I", notes, 4, 38400 + 30 * i)
        notes[11:13] = bytes([80, 60 + i])
        notes[23] = 137
        struct.pack_into("<I", notes, 28, 480)
        buf += block(notes, 28)
    struct.pack_into("<I", buf, 16, len(buf) - 24)
    return bytes(buf)


def test_chord_copy_preserves_input_and_layout(tmp_path):
    source = tmp_path / "Example.logicx"
    target = tmp_path / "New.logicx"
    (source / score.DATA).parent.mkdir(parents=True)
    buf = template()
    (source / score.DATA).write_bytes(buf)
    chords = "Fmaj7 G Em7 Am7 Dm7 G7 Cmaj7 E7".split()
    score.prepare(source, target, chords)
    changed = (target / score.DATA).read_bytes()
    assert (source / score.DATA).read_bytes() == buf
    assert score.progression(changed) == chords
    assert len(changed) == len(buf)
    assert score.notes(changed) == score.notes(buf)
    with pytest.raises(ValueError):
        score.prepare(source, target, chords)


def test_skips_invalid_input(tmp_path):
    with pytest.raises(ValueError):
        score.chord_offsets(b"unknown")
    with pytest.raises(ValueError):
        score.prepare(tmp_path, tmp_path / "oops.logicx", ["unrecognised"] * 8)
    assert not (tmp_path / "oops.logicx").exists()


def test_autosave_and_performance(tmp_path):
    path = tmp_path / "file.songData"
    buf = template()
    path.write_bytes(bytes(8) + struct.pack("<Q", len(buf)) + zlib.compress(buf))
    assert score.snapshot(path) == buf
    dest = tmp_path / "test.mid"
    assert score.write_midi(buf, 128, dest) == dict(keyboard=1, bass=1, drums=1)
    mid = mido.MidiFile(dest)
    assert mid.length == pytest.approx(15)
    assert mid.ticks_per_beat == 960
    assert [m.note for t in mid.tracks for m in t if m.type == "note_on"] == [
        60,
        61,
        62,
    ]
    with pytest.raises(FileExistsError):
        score.write_midi(buf, 128, dest)


def test_time_alignment():
    from logic_mcp.session_audio import aligned_start

    rate = 48000
    x = np.zeros((rate * 17, 2))
    beats = [(960 * i, 36, 90, 240) for i in range(32)]
    for i in range(32):
        x[rate + 22500 * i, :] = 0.3
    assert abs(aligned_start(x, 128, beats) - rate) <= rate * 0.004
    with pytest.raises(ValueError):
        aligned_start(x * 0, 128, beats)
