# Session Player workflow

This adapter targets the English Logic Pro 12.0.1 Azure template on macOS. Use a disposable, self-contained, closed package. The project is specific to the user's Mac and is not included in this repository. Keep the original. File layout compatibility across releases is unverified.

## Prepare and run

Use the Azure setup with one eight-bar global chord group starting at bar 1, one chord per bar, and exactly three unrenamed Session Player regions. The three styles tested are Keyboard Player (Freely), Bass Player (Pop Songwriter), and Drummer (Pop Rock). The Session Player editor must already be expanded, the cycle set to bars 1–9 and the tempo fixed in 4/4. Install the patches and sound library first.

From the checkout, provide a new project path and a new output directory in an existing parent. For automatic opening, quit Logic or leave it in the background with no open documents or dialogs.

```sh
uv sync --frozen
uv run --no-sync python scripts/session_take.py ./Take01.logicx ./Take01 \
  --template ./Azure.logicx --request-open \
  --chords Cmaj7 Am7 Dm7 G7 Em7 A7 Dm7 G7 \
  --profile examples/session.json --wav
```

- Without `--request-open`, the first invocation prepares the copy and stops. Open it, put another app in front and repeat the command without `--template` or `--request-open`. A background launch uses macOS `open -g`. Logic may still raise a warning or a permission panel. No automatic foreground fallback is attempted.
- The supported symbols are C, G, Am7, Em7, Dm7, Fmaj7, Cmaj7, E7, A7, G7, Dm9, Cmaj9 and G13. Only the eight chord descriptors in a newly copied project are replaced. The notes carried over from the source are stale until regenerated.
- Avoid editing the project while generation runs. Use a dedicated session. Enable Accessibility for the host. A generation may change settings partially if controls become unavailable. Inspect the report and read back any uncertain setting.
- The script waits for Logic's autosave. If the wait expires, run again with `--resume` and the same paths and profile, omitting the template and opener. Keep the adjacent `.take.json` file. A pending status means the MIDI evidence is not ready. Regenerating would create a different performance.
- The copy remains open with edits. Save normally to retain the take as a Logic project. The server never initiates Save or closes your projects.

## Editor controls

Call `session_player` with `project_title` and role `keyboard`, `bass` or `drums` to read controls. Inspection changes the selected region and editor tab. Labels are case-sensitive. The report includes the current raw value, bounds, enabled state and any displayed text. Pass a `changes` object with those labels and raw values. A raw intensity of 57 may display as 56%. Use 0 or 1 for switches. The template rounds Double Stops to steps of ten. Menu-only items are read-only.

| Player | Controls to try |
| --- | --- |
| All | Complexity, Intensity, Swing, Fill Amount, Fill Complexity, Feel, Dynamics, Humanize |
| Keyboard | Grace Notes, Left Hand and Right Hand positions |
| Bass | Dead Notes, Slides, Double Stops, Lowest Note, Mute Offset |
| Drums | Ghost Notes, Kick, Snare |

The example profile contains the tested slider settings. Additional switches and style-specific controls depend on the editor. The server checks actual values after each write. A Regenerate button press alone does not prove new notes. Pass the `before` result from `session_generate` to `session_export`. Export checks the saved chord group, each requested setting and all three note fingerprints.

## Output and permissions

- MIDI is reconstructed from saved or autosaved Session Player events with a resolution of 960 PPQ. It contains note events and supported CCs, with separate channels for the three players. Data outside the cycle is trimmed. Plug-in state and all instrument-specific articulations cannot be reproduced by a standard MIDI file.
- WAV is opt-in. It plays the cycle audibly and captures the Logic process through ScreenCaptureKit. Screen & System Audio Recording permission and Swift command-line tools are required. The helper requests only audio output. No microphone input or screen frames are saved. Keep other Logic tracks and live inputs silent. The process filter includes all audio from Logic.
- The export uses 48 kHz, 24-bit stereo. It aligns the start against drum transients, softens the edges over 2 ms, and reduces peaks above 0.92. This is a real-time recording. It does not use Logic's offline bounce, second cycle pass or tail options. The transport is stopped after playback. If capture fails after writing MIDI, retry with a fresh output path and the same generation hashes.
