from unittest.mock import Mock
import pytest
from logic_mcp import background as bg, background_controls as c


@pytest.fixture
def ui(monkeypatch):
    state = dict(play=False, record=False, cycle=True, position=dict(bar=8, beat=2))
    monkeypatch.setattr(bg, "project", lambda: ("root", "win"))
    monkeypatch.setattr(c.ax, "title", lambda win: "Song")
    monkeypatch.setattr(
        c.ax,
        "attr",
        lambda el, key: {
            "AXFrontmost": False,
            "AXHelp": "Click to insert Mastering Assistant.",
        }.get(key),
    )
    monkeypatch.setattr(c.ax, "actions", lambda el: ["AXPress"])
    monkeypatch.setattr(c.logic, "transport_snapshot", lambda win: dict(state))
    monkeypatch.setattr(
        c.logic, "bar_control", lambda w, key: None if key == "Go to Beginning" else key
    )
    monkeypatch.setattr(c.time, "sleep", lambda _: None)

    def click(button):
        if button == "cycle":
            state["cycle"] = not state["cycle"]
        if button == "Stop":
            assert state["cycle"] is False
            state["position"] = dict(bar=1, beat=1)
        return True

    mock = Mock(side_effect=click)
    monkeypatch.setattr(c.ax, "press", mock)
    return state, mock


def test_stop_and_restore(ui):
    state, click = ui
    result = c.background_go_to_beginning("Song", 8, 2, True)
    assert result["state"] == "confirmed" and state["cycle"]
    assert [call.args[0] for call in click.call_args_list] == ["cycle", "Stop", "cycle"]


def test_accepted_without_move(ui):
    state, click = ui
    state["cycle"] = False
    click.side_effect = lambda button: True
    assert c.background_go_to_beginning("Song", 8, 2, False)["state"] == "uncertain"


def test_guard(ui):
    state, click = ui
    with pytest.raises(ValueError):
        c.background_go_to_beginning("Song", 8, 1, True)
    state["record"] = True
    with pytest.raises(ValueError):
        c.background_go_to_beginning("Song", 8, 2, True)
    click.assert_not_called()


def test_direct(ui, monkeypatch):
    state, click = ui
    monkeypatch.setattr(c.logic, "bar_control", lambda w, k: k)

    def move(button):
        state["position"] = dict(bar=1, beat=1)
        return True

    click.side_effect = move
    assert c.background_go_to_beginning("Song", 8, 2, True)["state"] == "confirmed"
    click.assert_called_once_with("Go to Beginning")


def test_mastering(ui, monkeypatch):
    _, click = ui
    monkeypatch.setattr(c, "assistant_slot", lambda win: "slot")
    monkeypatch.setattr(
        bg, "master", lambda root: {"Width": "0"} if click.called else None
    )
    assert c.background_open_mastering("Song")["state"] == "needs_insert_permission"
    click.assert_not_called()
    assert c.background_open_mastering("Song", True)["state"] == "confirmed"
    assert c.background_open_mastering("Song")["state"] == "unchanged"
    click.assert_called_once_with("slot")


def test_frontmost(ui, monkeypatch):
    _, click = ui
    monkeypatch.setattr(c.ax, "attr", lambda el, key: True)
    with pytest.raises(ValueError):
        c.background_open_mastering("Song", True)
    click.assert_not_called()
