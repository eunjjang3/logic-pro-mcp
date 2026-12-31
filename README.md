# Logic Pro MCP

Control Logic Pro on macOS from an MCP client. The default server can inspect a session, adjust tracks and plug-ins, edit MIDI files and capture audio while you work in another app.

## Set up Codex

Install [uv](https://docs.astral.sh/uv/) and the Codex CLI on the Mac running Logic. Use Python 3.12. For live control, grant the host app **Accessibility** access in System Settings → Privacy & Security.

```sh
git clone https://github.com/eunjjang3/logic-pro-mcp.git
cd logic-pro-mcp
export UV_PROJECT_ENVIRONMENT="$HOME/Library/Application Support/LogicProMCP/venv"
uv sync --frozen --no-dev --no-editable --python 3.12
codex mcp add logic-pro -- "$UV_PROJECT_ENVIRONMENT/bin/logic-pro-mcp"
codex mcp get logic-pro
unset UV_PROJECT_ENVIRONMENT
```

Reconnect Codex and try this read-only request.

> Call `background_snapshot`. Tell me which project is open, where the playhead is and which tracks are muted. Leave the session unchanged.

With no project open, expect `idle` or `not_running`. For live edits, use one English-language Tracks window, stop playback and take a fresh snapshot. If a command returns `uncertain`, check the result before retrying.

## Choose a workflow

| Goal | Start here |
| --- | --- |
| Adjust playback, tracks, regions or effects | [Studio controls](docs/studio.md) and [background settings](docs/background.md) |
| Edit a MIDI file or preview it without Logic | `inspect_midi`, `edit_midi` and `bounce_midi` use local files. The preview uses Apple General MIDI and requires Swift. |
| Record Logic playback in real time | `capture_mix` needs Swift and Screen & System Audio Recording access. |
| Render a MIDI part with a Logic instrument | [Native MIDI rendering](docs/midi-render.md) covers patch selection, routing, saving, bounce and WAV checks. |
| Generate a Session Player performance | [Template setup](docs/session-player.md) and [example profile](examples/session.json) |

**Foreground control requires approval.** Studio UI actions can use the keyboard, mouse and clipboard. The native renderer can activate Logic and needs an uninterrupted desktop. Its single-part, constant-tempo 4/4 workflow is experimental. Focus changes can interrupt a run.

## Update an existing installation

From the checkout, run the following commands and reconnect the MCP client. The registration stays in place.

```sh
git pull --ff-only
export UV_PROJECT_ENVIRONMENT="$HOME/Library/Application Support/LogicProMCP/venv"
uv sync --frozen --no-dev --no-editable --python 3.12 --reinstall-package logic-pro-mcp
unset UV_PROJECT_ENVIRONMENT
```

Project details are shared with the connected MCP client. Audio files stay on the Mac. See [full control and testing](docs/full-control.md), [OSC](docs/osc.md) and [gesture and voice control](docs/gesture.md) for optional features.

[MIT license](LICENSE) · Independent project. Logic Pro is a trademark of Apple Inc.
