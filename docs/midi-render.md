# Rendering a single MIDI part with Logic instruments

Use the default server on an English-language Mac with Logic Pro and the desired sound library installed. The renderer uses Logic's own Bounce dialog. It requires Accessibility access, explicit approval for foreground interaction and an uninterrupted desktop. Do not switch apps or use the keyboard while it is running. Allow time for the render and analysis in the MCP client.

Start with `background_snapshot`. The status can be `idle`, `not_running`, `ready`, `blocked`, `multiple_projects`, `multiple_instances`, `unavailable` or `access_required`. Check `windows` for unexpected dialogs. The renderer starts only from idle or not running. Close other Logic windows first.

Example arguments for `studio_render_midi` after approval

```json
{
  "path": "/absolute/path/Prelude.mid",
  "output": "/absolute/path/new-take",
  "patch": "Studio Cellos",
  "required_slots": ["Strings", "Compressor", "Channel EQ", "Phat FX", "Bus 1", "Stereo Output"],
  "foreground_approved": true,
  "close_after": true
}
```

Provide a fresh directory in an existing parent. The supported input is a synchronous PPQ MIDI file with one musical track and at most one metadata-only track, a constant tempo and 4/4 meter. The region must span the expected whole bars starting at bar one, and its name must match the MIDI filename or stem. Logic must create a new Untitled project with a software instrument on track one. Keep the source and destination visible. A named metadata-only region may be removed from the new import after checking its identity and selection. Existing projects are never used as the destination.

The result carries a stage log. Expected outputs are `Performance.logicx` and `Bounce/Performance.wav`. The end bar is exclusive. A 42-bar MIDI at 80 BPM has an end boundary of 43.1.1.1 and nominal duration of 126 seconds. Bounce requests WAVE, 48 kHz, 24-bit interleaved, Automatic mode, Normalize Off and audio tail on. Native Logic instrument settings can differ across systems.

## Individual operations

- `open_midi` waits for a matching region and tempo. For asynchronous requests use `wait_seconds=0`. Do not issue another open request on an unconfirmed result.
- `studio_patch` selects the exact track index and name. Omit patch to read the current strip. A matching track name alone does not establish the active instrument. Supply patch and the expected slot names to search the library.
- `studio_route_region` moves a single visible MIDI region to an empty instrument lane while preserving horizontal position. It checks the destination and verifies both lane and geometry after the move.
- `studio_project` with `save_as` verifies the package path and ProjectData. Use `bounce` with an empty directory. Closing with `action="close"` only requests closure of the named stopped local package and checks the resulting window list. A save prompt is left for the user.
- `verify_render` accepts `midi_path` and `wav_path` offline. It checks format, length and audibility and reports silence intervals, levels and onset pitch ranks. Level analysis uses up to 600 seconds. Up to 2500 evenly spaced note events are compared in 55–195 ms windows against seven weighted harmonics. Overlaps, rests, percussion and articulation affect this diagnostic. A successful technical check does not imply perfect pitch transcription or a listening evaluation.

On `uncertain`, inspect the failed stage, current window list and partial output. Do not retry a write blindly. A user prompt, missing library content, duplicate patch names, an unexpected track layout or loss of focus can require intervention. Never approve replacing an existing output as part of recovery.
