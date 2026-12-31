from unittest.mock import Mock

import mido
import numpy as np
import pytest
import soundfile as sf

from logic_mcp import background, render_check
from logic_mcp import workflow as wf
from logic_mcp.channels import dialogs


def fixture(path):
    midi = mido.MidiFile(ticks_per_beat=384)
    meta = midi.add_track("control track")
    meta.append(mido.MetaMessage("set_tempo", tempo=750000))
    part = midi.add_track()
    part.append(mido.Message("note_on", note=60, velocity=79))
    part.append(mido.Message("note_off", note=60, time=42 * 384 * 4))
    midi.save(path)
    return midi


def test_range_and_tempo(tmp_path):
    src = tmp_path / "test.mid"
    mid = fixture(src)
    plan = wf.render_plan(src)
    assert (plan["bars"], plan["end_bar"], plan["tempo"], plan["seconds"]) == (
        42,
        43,
        80,
        126,
    )
    mid.tracks[0].append(mido.Message("control_change", control=1, value=70))
    mid.save(src)
    with pytest.raises(ValueError):
        wf.render_plan(src)


def test_snapshot_idle(monkeypatch):
    monkeypatch.setattr(wf, "windows", lambda: {"state": "idle", "windows": []})
    result = background.background_snapshot()
    assert result["state"] == "idle" and result["project"] is None
    assert not result["tracks"]


def test_nonmodal_helper(monkeypatch):
    monkeypatch.setattr(
        dialogs.ax, "windows", lambda _: ["Window", "A - Tracks", "Mixer", "Save"]
    )
    monkeypatch.setattr(dialogs.ax, "attr", lambda e, k: e == "Save" and k == "AXModal")
    monkeypatch.setattr(dialogs.ax, "desc", lambda e: None)
    monkeypatch.setattr(dialogs.ax, "title", lambda e: e)
    assert dialogs.blockers("root") == ["Save"]


def test_range_no_keyboard_if_unchanged(monkeypatch):
    monkeypatch.setattr(dialogs, "segment_values", lambda _: [43, 1, 1, 1])
    key = Mock(side_effect=AssertionError())
    monkeypatch.setattr(dialogs.keys, "press", key)
    assert dialogs.set_segments("group", [43, 1, 1, 1], 42)["ok"]
    key.assert_not_called()


def test_renderer_refuses_active_project(tmp_path, monkeypatch):
    src = tmp_path / "source.mid"
    fixture(src)
    out = tmp_path / "out"
    monkeypatch.setattr(wf, "windows", lambda: {"state": "ready"})
    with pytest.raises(ValueError, match="approval"):
        wf.studio_render_midi(str(src), str(out), "Studio Cellos", ["Strings"])
    with pytest.raises(ValueError, match="Close"):
        wf.studio_render_midi(str(src), str(out), "Studio Cellos", ["Strings"], True)
    assert not out.exists()


def test_render_truncation(tmp_path):
    src = tmp_path / "source.mid"
    fixture(src)
    audio = tmp_path / "short.wav"
    sf.write(audio, np.ones((48000, 2)) * 0.1, 48000, subtype="PCM_24")
    assert render_check.verify_render(str(src), str(audio))["state"] == "failed"


def test_midi_readback(monkeypatch, tmp_path):
    src = tmp_path / "test.mid"
    monkeypatch.setattr(wf, "windows", lambda: {"state": "ready"})
    monkeypatch.setattr(background, "project", lambda: ("root", "win"))
    monkeypatch.setattr(wf.ax, "title", lambda w: "Untitled 7 - Tracks")
    monkeypatch.setattr(wf.logic, "transport_snapshot", lambda w: {"tempo": 80})
    monkeypatch.setattr(wf.logic, "list_regions", lambda w: [{"name": "test"}])
    assert wf.check_open(src, 1)["state"] == "opened"
    monkeypatch.setattr(wf.logic, "list_regions", lambda w: [{"name": "other"}])
    assert wf.check_open(src, 1)["state"] == "open_unconfirmed"


def test_stale_name_refused(monkeypatch, tmp_path):
    monkeypatch.setattr(dialogs.ax, "app", lambda pid: "root")
    monkeypatch.setattr(dialogs, "panel_active", lambda *args: True)
    monkeypatch.setattr(dialogs, "set_directory", lambda *args: {"ok": True})
    monkeypatch.setattr(dialogs, "set_filename", lambda *args: {"ok": True})
    monkeypatch.setattr(dialogs, "find_by_id", lambda p, ident: ident)
    monkeypatch.setattr(
        dialogs.ax,
        "value",
        lambda e: tmp_path.name if e == "where popup" else "Project 7.logicx",
    )
    monkeypatch.setattr(dialogs.time, "sleep", lambda _: None)
    result = dialogs.prepare_save("panel", 42, tmp_path, "Performance")
    assert result["ok"] is False and result["actual"] == "Project 7.logicx"


def test_close_uses_postcondition_not_press(monkeypatch, tmp_path):
    data = tmp_path / "Example.logicx" / "Alternatives" / "000" / "ProjectData"
    data.parent.mkdir(parents=True)
    data.write_bytes(b"test")
    monkeypatch.setattr(background, "project", lambda: ("root", "win"))
    monkeypatch.setattr(
        wf.logic, "transport_snapshot", lambda _: {"play": False, "record": False}
    )
    monkeypatch.setattr(wf.ax, "title", lambda _: "Example")
    monkeypatch.setattr(wf.ax, "attr", lambda *args: "close")
    monkeypatch.setattr(wf, "document", lambda _: tmp_path / "Example.logicx")
    monkeypatch.setattr(wf.AS, "AXUIElementSetMessagingTimeout", lambda *args: None)
    monkeypatch.setattr(wf.ax, "press", lambda _: False)
    monkeypatch.setattr(wf, "windows", lambda: {"state": "idle"})
    assert wf.close_project("Example")["state"] == "confirmed"
    monkeypatch.setattr(wf, "windows", lambda: {"state": "blocked"})
    assert wf.close_project("Example")["state"] == "uncertain"


def test_offline_qa_rejects_silence(tmp_path):
    midi = tmp_path / "piece.mid"
    data = fixture(midi)
    data.tracks[1][1].time = 384
    data.save(midi)
    wav = tmp_path / "silent.wav"
    sf.write(wav, np.zeros((48000, 2)), 48000, subtype="PCM_24")
    assert render_check.verify_render(str(midi), str(wav))["reason"] == "Silent audio"


def test_render_pipeline_requires_real_chain(tmp_path, monkeypatch):
    from logic_mcp import editor, midi_file

    src = tmp_path / "Prelude.mid"
    fixture(src)
    title = "Untitled 11.logicx - Tracks"
    output = tmp_path / "take"
    saved = output / "Performance.logicx"
    monkeypatch.setattr(wf, "windows", lambda: {"state": "idle"})
    monkeypatch.setattr(wf.time, "sleep", lambda _: None)
    monkeypatch.setattr(wf.target, "find", lambda: None)
    monkeypatch.setattr(background, "project", lambda: ("root", "win"))
    monkeypatch.setattr(wf.ax, "title", lambda _: title)
    monkeypatch.setattr(
        wf.ax,
        "attr",
        lambda el, key: {
            "AXFrontmost": True,
            "AXHelp": "Region starts at 1 bar  and ends at 43 bars , MIDI region.",
        }.get(key),
    )
    monkeypatch.setattr(
        wf.ax,
        "desc",
        lambda e: {"lane": "Track 1 “Studio Cellos”", "part": "Prelude"}[e],
    )
    monkeypatch.setattr(wf.ax, "children", lambda _: ["part"])
    monkeypatch.setattr(wf.ax, "value", lambda _: False)
    monkeypatch.setattr(wf.logic, "tracks_area", lambda _: "area")
    monkeypatch.setattr(wf.logic, "region_items", lambda _: ["lane"])
    monkeypatch.setattr(wf.logic, "bar_control", lambda *_: "switch")
    monkeypatch.setattr(
        wf.logic,
        "list_regions",
        lambda _: [{"name": "Prelude", "length_text": "42 bars", "track": 2}],
    )
    monkeypatch.setattr(
        wf.logic, "list_tracks", lambda _: [{"name": "Piano", "index": 1}]
    )
    monkeypatch.setattr(
        midi_file,
        "open_midi",
        lambda *a, **kw: {
            "state": "opened",
            "project_title": title,
            "transport": {"tempo": 80},
        },
    )
    monkeypatch.setattr(editor, "context", lambda *_: None)
    monkeypatch.setattr(wf, "document", lambda _: saved)
    monkeypatch.setattr(
        wf, "studio_patch", lambda *_: {"state": "confirmed", "name": "Studio Cellos"}
    )
    monkeypatch.setattr(wf, "studio_route_region", lambda *_: {"state": "confirmed"})
    monkeypatch.setattr(wf, "inspect_strip", lambda *_: {"slots": ["Strings"]})
    calls = []

    def project_action(name, action, *a, **kw):
        nonlocal title
        calls.append(action)
        if action == "save_as":
            title = "Performance.logicx - Tracks"
            return {"state": "confirmed", "project_title": title}
        assert kw["start_bar"] == 1 and kw["end_bar"] == 43
        return {"state": "confirmed"}

    monkeypatch.setattr(editor, "studio_project", project_action)
    monkeypatch.setattr(
        render_check, "verify_render", lambda *_: {"state": "confirmed"}
    )
    monkeypatch.setattr(wf, "close_project", lambda _: {"state": "confirmed"})
    result = wf.studio_render_midi(
        str(src), str(output), "Studio Cellos", ["Strings"], True
    )
    assert result["state"] == "confirmed" and calls == ["save_as", "bounce"]
    title = "Untitled 12.logicx - Tracks"
    result = wf.studio_render_midi(
        str(src), str(tmp_path / "second"), "Cellos", ["Missing"], True
    )
    assert result["state"] == "uncertain" and calls == ["save_as", "bounce", "save_as"]
