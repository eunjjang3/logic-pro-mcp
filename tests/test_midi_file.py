import sys
from types import SimpleNamespace

import mido
import pytest

from logic_mcp import midi_file as mf


@pytest.fixture
def song(tmp_path):
    path = tmp_path / "in.mid"
    midi = mido.MidiFile(ticks_per_beat=480)
    midi.add_track().append(mido.MetaMessage("set_tempo", tempo=1000000, time=480))
    for ch in (0, 9):
        lane = midi.add_track()
        lane.extend(
            [
                mido.Message("note_on", channel=ch, note=60, velocity=90),
                mido.Message("note_on", channel=ch, note=60, velocity=0, time=480),
                mido.Message("note_on", channel=ch, note=62, velocity=80),
                mido.Message("note_off", channel=ch, note=62, time=480),
            ]
        )
    midi.save(path)
    return str(path)


def test_edit(song, tmp_path):
    out = str(tmp_path / "out.mid")
    assert mf.inspect_midi(song, 1, 1)["notes"][0]["end_tick"] == 960
    result = mf.edit_midi(song, out, transpose=3, velocity_scale=2, tempo_scale=2)
    assert result["seconds"] == pytest.approx(0.75)
    assert mf.inspect_midi(song)["seconds"] == 1.5
    midi = mido.MidiFile(out)
    assert [m.note for m in midi.tracks[1] if not m.is_meta] == [63, 63, 65, 65]
    assert midi.tracks[1][0].velocity == 127 and midi.tracks[1][1].velocity == 0
    assert midi.tracks[2][0].note == 60
    with pytest.raises(FileExistsError):
        mf.edit_midi(song, out)
    with pytest.raises(ValueError):
        mf.edit_midi(song, str(tmp_path / "bad.mid"), transpose=80)
    assert not (tmp_path / "bad.mid").exists()


def test_note_override(song, tmp_path):
    out = str(tmp_path / "out.mid")
    mf.edit_midi(song, out, track=1, pitches={"1": 43})
    assert [m.note for m in mido.MidiFile(out).tracks[1] if not m.is_meta] == [
        60,
        60,
        43,
        43,
    ]


@pytest.mark.skipif(sys.platform != "darwin", reason="Apple DLS")
def test_render(song, tmp_path):
    import soundfile as sf

    out = str(tmp_path / "mix.wav")
    mf.bounce_midi(song, out, tail_seconds=0.5)
    data, rate = sf.read(out)
    assert data.shape == (96000, 2) and rate == 48000
    assert abs(data).max() > 0.001
    with pytest.raises(FileExistsError):
        mf.bounce_midi(song, out)


@pytest.mark.skipif(sys.platform != "darwin", reason="Logic AX")
def test_open_guard(song, monkeypatch):
    from logic_mcp import target
    from logic_mcp.channels import ax

    app = SimpleNamespace(bundle_id="test", running=True, pid=10)
    monkeypatch.setattr(target, "find", lambda: app)
    monkeypatch.setattr(target, "_running_via_ps", lambda: [app])
    monkeypatch.setattr(ax, "trusted", lambda: True)
    monkeypatch.setattr(ax, "app", lambda pid: object())
    monkeypatch.setattr(ax, "attr", lambda *a: 0)
    monkeypatch.setattr(ax, "windows", lambda root: ["Open File"])
    calls = []
    monkeypatch.setattr(mf.subprocess, "run", lambda cmd, **kw: calls.append(cmd))
    with pytest.raises(ValueError):
        mf.open_midi(song)
    assert not calls
    monkeypatch.setattr(ax, "windows", lambda root: [])
    assert mf.open_midi(song,wait_seconds=0)["state"] == "open_unconfirmed"
    assert calls == [["/usr/bin/open", "-g", "-b", "test", song]]
