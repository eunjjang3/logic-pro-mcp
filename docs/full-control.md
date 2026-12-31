# Full control and testing

The default launchers, `logic-pro-mcp` and `logic-mcp`, expose the [studio workflow](studio.md). The separate `--full` mode can activate Logic, send UI input and open control surfaces. Use it only with explicit approval. It may need Automation permission for System Events in addition to Accessibility.

To start a full-control stdio process without changing the Codex registration, run this command.

```sh
"$HOME/Library/Application Support/LogicProMCP/venv/bin/logic-pro-mcp" --full
```

Call `logic_system(action="health")` first. Check `logic://transport` before transport changes. Check the reported state and readback after a write. A MIDI send confirms delivery to the port only.

| Tool | Typical use |
| --- | --- |
| `logic_system` | Check permissions, windows, devices and available channels |
| `logic_project`, `logic_transport`, `logic_tracks` | Manage projects, transport, track selection, levels and colors |
| `logic_plugins` | Inspect an editor, insert an effect or adjust parameters in display units |
| `logic_level`, `logic_export` | Measure stems, plan fader changes and export audio |
| `logic_midi`, `logic_osc` | Send MIDI events and control a mapped surface |
| `logic_offline` | Inspect or rename items in a saved project with Logic closed |
| `logic_keys` | Send a named command or shortcut |

The file tools `inspect_midi`, `edit_midi`, `bounce_midi` and `open_midi` are available in both modes. The full server also exposes `logic://health`, `logic://tracks`, `logic://app`, `logic://markers`, `logic://mixer` and `logic://regions`.

## Plug-ins and levels

Inspect open editors with `logic_plugins(action="windows")` and describe the target window before changing it. Plug-ins expose different controls. Use exact labels and units, and check the displayed result for rounding. A label such as `Gain` can refer to several sliders.

```python
logic_plugins(action="describe", window="Strings")
logic_plugins(action="set", window="Strings", parameter="Peak 2 Gain", value="-2.5 dB")
```

For stem balancing, review the plan and track mapping first. The relative plan can shift the reference fader to preserve headroom. The report includes `global_shift_db` and individual gain adjustments.

```python
logic_level(action="plan", directory="/absolute/path/to/stems")
logic_level(action="apply", directory="/absolute/path/to/stems", dry_run=True)
```

## Local services and data

The MCP client receives project information and controls how it uses that context. Bounces and stems are local files. [OSC](osc.md) uses UDP and Bonjour on the local network. MCU control uses virtual CoreMIDI ports. Only one process should own them. Check the displayed bank before addressing a strip.

[Gesture and voice processes](gesture.md) start separately. The server disables OpenTelemetry SDK exporters and propagation before loading MCP. Installation can download dependencies.

## Tests

Run from the checkout on macOS.

```sh
uv sync --frozen
uv run --frozen pytest -m 'not live'
uv run --frozen python scripts/check_inspection.py
```

The inspection check verifies discovery and refusal of tool and resource calls under `LOGIC_MCP_INSPECT_ONLY=1`. It also runs on Linux. For live checks use a disposable project and review the [probe instructions](background.md) first.
