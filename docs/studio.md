# Studio workflow

The default launcher exposes two groups. A background call never switches to a foreground action. Use one English Tracks window, read `background_snapshot` and verify the project title, stopped state and target before editing. Changes can dirty the project. Do not retry uncertain operations automatically.

## Background example

Keep another application in front. Substitute values from the latest snapshot, including the full window title. Logic track indices start at one. MIDI-file tracks, channels and note indices start at zero.

- `background_transport(project_title=title, action="goto", expected_bar=1, expected_beat=1, bar=3, beat=2)` moves in bounded steps. Play with `action="play", expected=false` and stop with `action="stop", expected=true`. Recording is excluded. Set the click with `action="metronome", expected=false, on=true`.
- `background_track(project_title=title, track=1, name="Studio Grand", control="volume_db", expected="+0.0 dB", value=-1)` uses the displayed dB value. Fader resolution can make targets unreachable. Pan uses 0–127. Select, mute, solo, arm and monitor expect booleans. Mixer mute and solo require a unique strip name. Optional MCU use publishes ports and can cause Logic to discover a control surface.
- Select a unique region with `background_region`. Use `background_timeline(action="move", project_title=title, track=1, region="Piano")` to preview. To move a region spanning bars 1–9 to bar 2 pass `preview=false, expected_start=1, expected_end=9, start_bar=2`. Use `resize` or `loop` with an exclusive `end_bar`. For `cycle` enable cycle first and supply the two desired boundaries. Use a constant 4/4 grid, bar-one project origin and visible whole-bar endpoints. Geometry is checked after each step. Changes can be partial if focus, zoom, selection or snapping changes.
- Use `background_plugin(project_title=title, strip="Studio Grand")` then pass an exact `plugin` to open an existing slot. Use `background_parameter` with its window title and `action="describe"`. Supply an exact parameter name and starting display, for example `action="set", parameter="Peak 1 Gain", expected="+2.2 dB", value="+2.4 dB"`. Custom plug-ins may omit AX controls.
- `capture_mix` records real-time Logic audio for up to 1800 seconds plus pre-roll and release. Leave disk space for raw float data and WAV (about 1.3 GB combined for 30 minutes) and allow for the client timeout. The duration is explicit. Stop or a focus change can interrupt capture.

## Files

`edit_midi` writes a fresh copy. On one track, use `note_edits={"0":{"start_tick":240,"duration":120,"pitch":60,"velocity":85},"2":{"delete":1}}` and optionally `quantize_ticks=120`. Grid rounding applies to existing onsets after edits. Explicit additions use `add_notes=[{"start_tick":480,"duration":240,"pitch":64}]`. Add or replace individual MIDI automation points with `cc_points=[{"tick":0,"channel":0,"control":11,"value":100}]`. This edits Standard MIDI Files. Logic track automation is separate.

## Explicit foreground operations

Obtain approval before passing `foreground_approved=true`. Focus Logic and the intended editor. Keep other dialogs closed and leave the mouse and keyboard alone. These tools use the default launcher. The separate `--full` launcher retains its existing API.

| Tool | Scope |
| --- | --- |
| `studio_project` | Save, Save As to a new package, undo, redo, track creation, rename, deletion, native Bounce, stems, Mastering Assistant reanalysis. Offline `analyse` accepts an audio path via `output` without foreground approval. Native bounce requires a new or empty absolute directory. Use close for a saved project. |
| `studio_import` | MIDI or audio into an existing project. Select the exact destination track and set the playhead first. Logic may create tracks or request tempo/import choices. Inspect unresolved panels manually. |
| `studio_region` | Tracks or Piano Roll selection commands, copy/paste, repeat, move to playhead, split, join, delete, transpose, nudge, change length, quantize, show automation and create points. Confirm the editor selection via `expected_selection=true`. For single-region operations supply the parent track and region. Deletion also requires `confirm_delete=true`. Key mappings follow [Apple’s default commands](https://support.apple.com/en-az/guide/logicpro/lgcpe8314fe2/mac) and can be remapped. |
| `studio_channel` | Effect insertion and parameter controls. Inspect slots before choosing a send, output, replacement instrument, preset or automation mode. Use exact menu labels. Custom menus that expose no AX items require manual handling. |

Testing on Logic Pro 12.0.1 covered background play/stop, seek, cycle restoration, click, track selection, mute/solo, dB/pan, region selection/move/resize/loop, cycle boundaries, opening Channel EQ, gain adjustment, closing the editor, short capture and audio analysis. The long writer has a synthetic 100-second test. The full 30-minute duration, foreground UI workflows and third-party instruments require live validation. See the [native rendering guide](midi-render.md) for the separate foreground workflow. Tests do not authorize changes to a user's active production project.
