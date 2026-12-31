from unittest.mock import Mock

import mido
import numpy as np
import pytest
import soundfile as sf

from logic_mcp import editor, midi_file, studio, timeline
from logic_mcp.session_audio import stream_mix


def test_absolute_note_edits(tmp_path):
    source = tmp_path / "before.mid"
    output = tmp_path / "after.mid"
    midi = mido.MidiFile()
    lane = midi.add_track()
    lane.extend(
        [
            mido.Message("note_on", note=60, time=70),
            mido.Message("control_change", control=7, value=78, time=10),
            mido.Message("note_off", note=60, time=10),
            mido.Message("note_on", note=64, time=150),
            mido.Message("note_on", note=64, velocity=0, time=120),
            mido.MetaMessage("end_of_track", time=120),
        ]
    )
    midi.save(source)
    original = source.read_bytes()
    midi_file.edit_midi(
        str(source),
        str(output),
        track=0,
        note_edits={
            "0": {"pitch": 61, "duration": 90, "velocity": 112, "start_tick": 110},
            "1": {"delete": 1},
        },
        add_notes=[{"start_tick": 210, "pitch": 61, "duration": 50, "channel": 0}],
        quantize_ticks=120,
    )
    notes = midi_file.inspect_midi(str(output))["notes"]
    assert [
        (n["start_tick"], n["end_tick"], n["pitch"], n["velocity"]) for n in notes
    ] == [(120, 210, 61, 112), (210, 260, 61, 90)]
    lane = mido.MidiFile(output).tracks[0]
    assert (
        lane[0].type == "control_change"
        and lane[0].time == 80
        and sum(m.time for m in lane) == 480
    )
    assert source.read_bytes() == original
    for bad in ({"duration": 0}, {"unknown": 1}, {"velocity": 0}, {"start_tick": -1}):
        with pytest.raises(ValueError):
            midi_file.edit_midi(
                str(source), str(tmp_path / "bad.mid"), track=0, note_edits={"0": bad}
            )
        assert not (tmp_path / "bad.mid").exists()


def test_long_mix(tmp_path):
    raw = tmp_path / "raw"
    out = tmp_path / "out.wav"
    rate = 48000
    count = rate * 100 + 23
    x = np.memmap(raw, dtype=np.float32, mode="w+", shape=(count, 2))
    x[:] = 0.1
    x[rate * 98] = 1.84
    x.flush()
    result = stream_mix(raw, out, rate * 100, rate)
    assert sf.info(out).frames == count and sf.info(out).subtype == "PCM_24"
    assert result["seconds"] > 100
    samples, _ = sf.read(out, frames=10, start=rate * 98)
    assert samples[0, 0] == pytest.approx(0.92, abs=1e-5)
    assert samples[1, 0] == pytest.approx(0.05, abs=1e-5)
    with pytest.raises(ValueError):
        stream_mix(raw, out, count + 1, rate)


def test_foreground_gate(monkeypatch):
    mock = Mock(side_effect=AssertionError("no input allowed"))
    monkeypatch.setattr(editor.keys, "press", mock)
    with pytest.raises(ValueError, match="explicit"):
        editor.studio_project("Song", "undo")
    with pytest.raises(ValueError, match="explicit"):
        editor.studio_channel("Song", "insert", plugin="EQ")
    with pytest.raises(ValueError, match="explicit"):
        editor.studio_region("Song", "delete", confirm_delete=True)
    monkeypatch.setattr(editor, "context", lambda *args: ("root", "win", 1))
    monkeypatch.setattr(
        editor.logic,
        "list_regions",
        lambda win: [{"track": 1, "name": "A", "selected": True}],
    )
    with pytest.raises(ValueError, match="single selected"):
        editor.studio_region(
            "Song", "delete", True, 1, "B", confirm_delete=True, expected_selection=True
        )
    with pytest.raises(ValueError, match="separately"):
        editor.studio_region("Song", "delete", True, 1, "A", expected_selection=True)
    mock.assert_not_called()


def test_no_false_transport_success(monkeypatch):
    monkeypatch.setattr(
        studio, "read", lambda title: ("win", {"play": False, "record": False})
    )
    press = Mock(return_value=True)
    monkeypatch.setattr(studio, "press", press)
    monkeypatch.setattr(studio.logic, "bar_control", lambda win, key: key)
    assert studio.background_transport("Song", "play", False)["state"] == "uncertain"
    with pytest.raises(ValueError):
        studio.background_transport("Song", "play", True)
    press.assert_called_once_with("play")


def test_step_is_one_raw_unit(monkeypatch):
    values = [1]
    monkeypatch.setattr(studio.ax, "value", lambda _: values[-1])
    monkeypatch.setattr(
        studio.ax, "set_value", lambda _, value: values.append(value) or True
    )
    studio.step(1, 4, studio.ax.value, 10, lambda: None)
    assert values == [1, 2, 3, 4]


def test_grid():
    grid = (571, 48, 562, 1905, 6715)
    assert timeline.bar_at(955, grid) == 9
    for x in (500, 596, 2500):
        with pytest.raises(ValueError):
            timeline.bar_at(x, grid)


def test_track_identity(monkeypatch):
    monkeypatch.setattr(studio, "stopped", lambda *_: ("root", "win", {}))
    monkeypatch.setattr(studio.logic, "find_track", lambda *args, **kwargs: "track")
    monkeypatch.setattr(
        studio.logic, "track_info", lambda item: {"name": "Piano", "mute": False}
    )
    with pytest.raises(ValueError, match="identity"):
        studio.background_track("Song", 1, "Drums", "mute", False, True)
    with pytest.raises(ValueError, match="starting"):
        studio.background_track("Song", 1, "Piano", "mute", True, False)


def test_automation(tmp_path):
    source = tmp_path / "source.mid"
    out = tmp_path / "automated.mid"
    midi = mido.MidiFile()
    midi.add_track().append(
        mido.Message("control_change", control=11, value=1, time=12)
    )
    midi.save(source)
    midi_file.edit_midi(
        str(source),
        str(out),
        track=0,
        cc_points=[
            {"tick": 12, "control": 11, "value": 35},
            {"tick": 24, "control": 11, "value": 100},
        ],
    )
    assert [
        (m.value, m.time) for m in mido.MidiFile(out).tracks[0] if not m.is_meta
    ] == [(35, 12), (100, 12)]


def test_new_export_location_and_reuse(monkeypatch, tmp_path):
    from logic_mcp import server

    monkeypatch.setattr(editor, "context", lambda *args, **kwargs: ("root", "win", 1))
    export = Mock(return_value={"state": "confirmed"})
    monkeypatch.setattr(server, "logic_export", export)
    location = tmp_path / "mix"
    editor.studio_project(
        "Song", "bounce", True, output=str(location), start_bar=2, end_bar=10
    )
    assert (
        export.call_args.kwargs["start_bar"] == 2
        and export.call_args.kwargs["end_bar"] == 10
    )
    (location/"existing.wav").touch()
    with pytest.raises(ValueError):
        editor.studio_project("Song", "stems", True, output=str(location))
    export.assert_called_once()


def test_approved_import_refuses_unknown_panel(monkeypatch, tmp_path):
    path = tmp_path / "clip.mid"
    midi = mido.MidiFile()
    midi.add_track()
    midi.save(path)
    monkeypatch.setattr(editor, "context", lambda *_: ("root", "win", 1))
    monkeypatch.setattr(editor, "selected", lambda *_: None)
    monkeypatch.setattr(editor.logic, "list_regions", lambda _: [])
    monkeypatch.setattr(editor.ax, "windows", lambda _: [])
    menu = Mock(return_value=True)
    monkeypatch.setattr(editor.logic, "press_menu_item", menu)
    monkeypatch.setattr(editor.dialogs, "wait_for", lambda *_: None)
    key = Mock()
    monkeypatch.setattr(editor.keys, "press", key)
    assert (
        editor.studio_import("Song", str(path), 1, "Piano", True)["state"]
        == "uncertain"
    )
    menu.assert_called_once_with("root", "File", "Import", "MIDI File…")
    key.assert_not_called()


def test_menu_rejects_ambiguous_match(monkeypatch):
    press = Mock(return_value=True)
    monkeypatch.setattr(editor.ax, "press", press)
    monkeypatch.setattr(editor.ax, "find", lambda *_a, **_kw: "menu")
    monkeypatch.setattr(editor.ax, "children", lambda _: ["one", "two"])
    monkeypatch.setattr(editor.ax, "role", lambda _: "AXMenuItem")
    monkeypatch.setattr(editor.ax, "title", lambda _: "Bus 1")
    monkeypatch.setattr(editor.ax, "attr", lambda *_: True)
    monkeypatch.setattr(editor.keys, "press", Mock())
    assert editor.choose("slot", ["Bus 1"], 1)["state"] == "failed"
    press.assert_called_once_with("slot")
