# Background control

Run `uv run --frozen logic-pro-mcp` from a checkout on a Mac with Accessibility access. Both CLI names default to the AX-only server. It does not send global input, open menus, request activation, own MIDI ports or call the foreground dispatchers. The optional Session Player opener requests a background launch and stops if Logic comes to the front. The full server requires `--full`.

Use one already open English-language Tracks window. Read `background_snapshot` before writing. The exact project title, stopped transport and expected control value are required. Use the 1-based index of a visible track. Raw pan and volume are one step at a time. Use the displayed dB value to check the result. Use `background_open_mastering` before adjusting Width, Loudness and Excite. The tool targets the dedicated Stereo Out button. If Logic describes an insertion or the action is ambiguous, confirm the potential mix change before passing `allow_insert=true`. Analysis can take time. Check `background_snapshot` after an uncertain result.

For `background_go_to_beginning` supply `project_title`, `expected_bar`, `expected_beat` and `expected_cycle` from the latest snapshot. If the direct button is hidden, the stopped Stop button goes to the left locator during cycle playback. The tool temporarily turns cycle off for that path. Recheck cycle and playhead after interruption. A custom project start may differ from bar 1. For numeric assistant controls use the signed display string returned in the snapshot. The unnamed percentage is exposed without guessing its identity.

The endpoint does not expose mute/solo. AXPress reported success without a state change on Logic 12.0.1. With the existing MCU owner, mute/solo worked via MIDI strip messages verified independently by AX. Verify the current bank before sending any strip message. See [Session Player](session-player.md) for template editing, MIDI extraction and playback capture.

## Opt-in live probe

Use a disposable copy with no automation writing, no solo or recording, and a neutral open assistant if testing plug-in controls. Keep Logic in the background. No one else should edit the project during the probe. Writes can dirty the project and add undo history even after the values are restored. If interrupted, check the listed controls manually. The probe does not save or undo.

```sh
uv run --frozen python scripts/probe_background.py --test-project 'Example.logicx - Tracks' --track 1 --assistant
```

The probe sends MCP requests over stdio. Each test reads back the change and attempts restoration before moving on. It listens for macOS activation notifications and polls the frontmost app on a separate run loop. Clipboard monitoring uses the change counter only. Neither measurement proves that another Logic version, a modal window or another plug-in cannot take focus.
