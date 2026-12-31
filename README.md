# Logic Pro MCP

Control Logic Pro on a Mac while you work in another app. Both `logic-pro-mcp` and
`logic-mcp` start the **background server** by default. Background tools use macOS Accessibility (AX). The separate `studio_*` UI tools
require explicit user approval for foreground control. The renderer can activate Logic from idle.
They can post keyboard and mouse events, change the clipboard and open dialogs.
Never use them as an automatic fallback.

## Install for Codex

Install [uv](https://docs.astral.sh/uv/) and Python 3.12 on the Mac running Logic.
Grant the host Accessibility access in System Settings → Privacy & Security.

```sh
git clone https://github.com/eunjjang3/logic-pro-mcp.git
cd logic-pro-mcp
export UV_PROJECT_ENVIRONMENT="$HOME/Library/Application Support/LogicProMCP/venv"
uv sync --frozen --no-dev --no-editable --python 3.12
codex mcp add logic-pro -- "$UV_PROJECT_ENVIRONMENT/bin/logic-pro-mcp"
codex mcp get logic-pro
unset UV_PROJECT_ENVIRONMENT
```

The installed copy runs independently of the checkout. To update it, pull the new
revision and repeat the install commands from `export` onward, adding
`--reinstall-package logic-pro-mcp` to `uv sync`.

The registration uses the existing name `logic-pro`. Check that the command points
to the installed executable with no arguments. Reconnect the MCP client or open a
fresh session if it still lists the old tools. Restart the client if necessary.

## Native Logic MIDI rendering

The default launcher includes [a single-part MIDI rendering workflow](docs/midi-render.md).
After foreground approval, `studio_render_midi` can activate Logic from idle, apply a Library patch,
route a region, save a new project and bounce a WAV. `studio_patch`, `studio_route_region`
and `verify_render` are also available separately. Check `background_snapshot` for idle and dialog states.

## MIDI files and WAV

Both modes accept local Standard MIDI files (type 0 or 1, PPQ). No Logic window
is needed for the first three calls. Choose fresh output paths. See the [native workflow](docs/midi-render.md) for rendering through Logic.

1. `inspect_midi(path="/tmp/song.mid", track=1)` lists tracks and pages through notes. Track and note indexes start at zero.
2. `edit_midi(path="/tmp/song.mid", output="/tmp/take.mid", track=1, transpose=2, velocity_scale=0.9, tempo_scale=1.1, pitches={"0": 60})` edits a copy. Tempo scales the whole map. Explicit pitches override transposition. Transpose skips drum channel 10 by default. Note pairing uses FIFO per track, channel and key.
3. `bounce_midi(path="/tmp/take.mid", output="/tmp/preview.wav")` renders stereo 48 kHz 24-bit PCM with Apple's General MIDI synth. Requires Swift. SysEx is skipped. The preview excludes Logic instruments, effects and automation.
4. `open_midi(path="/tmp/take.mid")` requests a new Logic document via macOS `open -g`. Close existing documents first. Logic may show import options or take focus. Verify the result before continuing. This does not insert regions into an existing project.
5. For Logic sounds in background mode, check `background_snapshot` then use `capture_mix(project_title=..., output="/tmp/mix.wav", seconds=30)`. Requires a stopped project, Logic in the background, Swift and Screen & System Audio Recording access. Pass the expected current `start_bar`, `start_beat` and `cycle` (defaults 1, 1, false). No automatic seek. Plays audibly for 1–1800 seconds, stops and leaves the playhead at the stop position. Records Logic audio including pre-roll and release, with short edge fades and peak limiting by gain reduction. For the native Bounce dialog use `logic_export(action="bounce", ...)` in explicit full mode.

## Background tools

Open one English-language Logic project in Tracks view and close modal dialogs.
Start with `background_snapshot`. Project opening is opt-in.

| Tool | What it does |
| --- | --- |
| `background_snapshot` | Reads the project title, transport, tracks, regions and available Stereo Out Mastering Assistant controls. |
| `background_transport` | Play, stop, seek by bar and beat, or change the metronome. |
| `background_track` | Select, mute, solo, arm, monitor, set dB and raw pan, optionally using a verified MCU bank. |
| `background_region` | Change selection on one named region. |
| `background_timeline` | Preview and change whole-bar cycle or region positions, length and loops. |
| `background_plugin` | List slots or open an existing effect or instrument. |
| `background_parameter` | Read an open editor, adjust a parameter or switch, or close it. |
| `background_set` | Adjusts tempo, cycle, count-in, track volume or pan. Volume and pan move one raw slider step per request. |
| `background_go_to_beginning` | Pass the exact project title and expected bar, beat and cycle. Uses Go to Beginning or stopped Stop. With Stop, cycle is temporarily disabled and restored. Verify bar 1 beat 1 and cycle in the result. |
| `background_open_mastering` | Opens the Stereo Out Mastering Assistant and verifies its controls. May show the Inspector. Only pass `allow_insert=true` with approval to add the effect and analyze the mix. |
| `background_master_step` | Nudges Width or Loudness or switches Excite in an already open Stereo Out Mastering Assistant. |
| `session_prepare` | Writes eight chord symbols to a fresh copy of a supported template. Optional background open. |
| `session_player` | Inspects Main and Details or adjusts a player and requests regeneration. |
| `session_generate` | Preflights the three profiles, applies them and regenerates each performance. |
| `session_export` | Verifies saved notes and settings, writes MIDI and optionally captures Logic playback as WAV. |

See the [Session Player walkthrough](docs/session-player.md) and [example profile](examples/session.json).
Stop transport before edits. Use the exact project title and read back uncertain results before retrying.
Edits may affect undo history. See [Studio workflow](docs/studio.md) for the foreground boundary, editing examples and test coverage.
See the [background guide](docs/background.md) for value formats and the opt-in probe.

## Full control (explicit opt-in)

The full server **can take focus**. Start it only when UI automation is wanted.
It also uses Automation permission for System Events. This command runs it
directly without changing the Codex registration.

```sh
"$HOME/Library/Application Support/LogicProMCP/venv/bin/logic-pro-mcp" --full
```

The remaining control channels and full-server tools below apply to this mode.
The fork supports Logic Pro desktop and Creator Studio on macOS.

*Not affiliated with or endorsed by Apple. Logic Pro is a trademark of Apple Inc.*

| Channel | What it does | Readback |
|---|---|---|
| **OSC** (a fake TouchOSC control surface) | mixer strips, pan, selection, transport, plug-in parameters, Channel EQ — the best path for anything with a value | Logic echoes its own state back |
| **MCU** (Mackie Control emulation over virtual CoreMIDI) | transport, and per-strip mute/solo/arm/select/faders for the eight tracks Logic currently shows on the surface | LED echo, LCD text, fader echo |
| **Accessibility** | control bar (Play/Record/Cycle/Count In, tempo, playhead), track headers, dialogs | live UI values |
| **CGEvent** key commands | anything with a shortcut (new track, save, undo, editors) | via AX |
| **AppleScript** | launch / activate / open / quit | – |
| **Logic Pro Virtual In** MIDI | notes, chords, sequences, CC, program, pitch bend, SysEx, MMC | – |

## Data handling

- The server reads project details for the connected MCP client. The client controls where it sends its context.
- Bounces and stems stay on disk. The full server supports OSC over UDP with Bonjour discovery on the local network.
- The MCP Python package requires the OpenTelemetry API. The servers disable SDK exporters and propagation before importing MCP.
- Optional camera and voice processes start separately. Speech uses cached Parakeet weights or a local whisper.cpp model. Unmatched speech stays local.
- Installation may fetch packages. Once installed, the executable uses the local environment.

## Schema inspection

Run `uv run --frozen python scripts/check_inspection.py` to test all 15 full-server tools and
7 resources under `LOGIC_MCP_INSPECT_ONLY=1`. This mode refuses execution without importing
macOS backends and is suitable for Linux CI.

## Full server tools
- `logic_system` — health/doctor, permissions, midi_ports, key_map, `ax_dump` / `ax_find` (explore Logic's UI tree)
- `logic_transport` — play, stop, record, go_to_beginning, rewind, fast_forward, toggle_cycle, toggle_count_in, toggle_metronome, set_tempo, goto, state
- `logic_tracks` — list (optionally with colors), select, mute, solo, arm, monitor, set_volume (dB), set_pan, set_color / get_color (96-swatch palette: index, name like `dark green`, or hex), palette, create_*, delete, rename
- `logic_midi` — note, chord, sequence, cc, program, pitch_bend, aftertouch, sysex, mmc, mcu_button/strip/fader
- `logic_plugins` — insert by name, describe/get/set parameters in real units (dB, Hz, %), switches, presets
- `logic_level` — measure rendered audio (LUFS, true peak, crest, correlation, spectrum) and balance the mix from it
- `logic_export` — bounce (several formats in one pass), stems, read bounce settings, dismiss stray dialogs
- `logic_project` — launch, activate, quit, open, save, save_as, new, close, undo, redo, info
- `logic_osc` — control surface: transport, select, mute, solo, volume, pan, bank, channel strip, Channel EQ, plug-in parameters
- `logic_offline` — rename tracks, folders and mixer groups inside the saved project file, Logic closed
- `logic_keys` — escape hatch: any key chord or named Logic command

Resources: `logic://health`, `logic://transport`, `logic://tracks`, `logic://app`,
`logic://markers`, `logic://mixer`, `logic://regions`

## Full server readback
Use the returned state and readback together. A confirmed MIDI send alone does not prove a change in Logic.
Destructive track ops require an explicit index/name and a confirmed selection, or they refuse.

The MCU surface only ever addresses the eight tracks Logic is currently showing on it — its bank buttons do
nothing here. Which track sits on which strip is **read back from the surface's own display**, never assumed,
and anything it cannot prove is routed through Accessibility instead. An earlier version assumed the bank and
silently moved faders on tracks nobody had asked for.

## Layout
```
logic_mcp/
  cli.py             default background launcher and explicit --full switch
  background.py      AX controls and Session Player tools
  server.py          full server tools and resources
  doctor.py          channel health + fix plan
  target.py          find Logic (desktop / Creator Studio), pid, version
  result.py          confirmed / uncertain / failed envelope
  channels/
    midi.py          rtmidi + CoreMIDI: Logic Virtual In, MCU handshake/LEDs/LCD/faders/banks, MMC
    ax.py            generic Accessibility helpers (walk, find, press, set, dump)
    ax_logic.py      Logic-specific AX map (verified on 12.3 Creator Studio)
    palette.py       track color palette: swatch grid, names/hex, selection-ring readback
    screen.py        pixel readback (screen capture) for what AX can't see
    dialogs.py       macOS save panels, Logic alerts, popups, segmented bar/beat fields
    mouse.py         real HID clicks for controls whose AXPress is inert
    keys.py          CGEvent key posting + Logic default key commands
    applescript.py   osascript lifecycle helpers
  plugins.py         insert plugins, read/write parameters in real units
  audio.py           BS.1770 loudness, true peak, crest, correlation, spectral balance
  leveling.py        stem measurements -> gain and pan moves
  export.py          bounce / stem export, with completion proven on disk
```
See `FEATURES.md` for the full matrix.

## Gesture and voice control

Hands and speech drive Logic through the same channels, via four small processes. Full write-up in
[`docs/gesture.md`](docs/gesture.md); research and decisions in [`GESTURE_VOICE_PLAN.md`](GESTURE_VOICE_PLAN.md).

**Voice carries the nouns and the verbs; the hand carries the value.** Say *"volume on strings"* and
your hand is that fader until you let go. A DAW has ~1000 commands and ~100 tracks; a hand has six poses
you can hit without looking, so the hand never names anything.

```
handd  (Swift, camera)  --UDP-->  gestured  --unix sock-->  logicpadd  --> Logic
voiced (Python, mic)    --UDP-->     |                          ^
                                     +--UDP--> hud              +-- logic-mcp
```

`logicpadd` exists because only one process can hold UDP 9000 plus the Bonjour advert, and Logic
**segfaults** if that advert disappears while it has the device bound. It owns the one surface and
serves both the MCP server and the gesture daemon. With no daemon running everything falls back to
binding directly, exactly as before.

The arbiter is a pure state machine with three rules: no target means no motion; poses are suppressed
while the clutch is closed; and releasing the clutch *freezes* the value rather than resetting it —
losing the hand is treated the same way.

```bash
logicpadd &          # owns the OSC surface; start first
gestured --dry-run   # decides everything, sends nothing
gesture-fakehand     # synthetic hand, no camera needed
gesture-hud          # always-on-top readout
```

## Plugin control

Both reference projects declared plugin parameters unreachable. They are reachable, but the mechanics are odd:

* `AXValue` is settable and reports success, yet moves **one internal unit per call** whatever number you pass.
* `AXIncrement` / `AXDecrement` move **ten**.
* Internal units map non-linearly to real ones (frequency is logarithmic), so the engine steps, re-reads the
  plugin's own readout, learns what a step is worth locally, and repeats until it is inside tolerance.

```python
logic_plugins("insert", track=1, plugin="Channel EQ")
logic_plugins("set", parameter="Low Cut Frequency", value="90 Hz")     # -> confirmed, 20.0 Hz -> 90.0 Hz
logic_plugins("set", parameter="Peak 2 Gain", value="-2.5 dB")         # -> confirmed, 0.0 dB -> -2.6 dB
```

Values are checked for unit agreement first — a target in Hz aimed at a control that reads in percent is
refused rather than driven somewhere absurd. Ratio readouts (`4:1`) and signed infinities parse correctly.
Plugin editors are identified by structure (a bypass control plus a close button) rather than by "any window
that is not the arrange window", so an open Mixer is never mistaken for one.

**Coverage varies by plugin, and the tool is honest about it.** Channel EQ names every control, so all 26
parameters and 14 switches are exact. The Compressor leaves its sliders anonymous with the names in separate
text elements and readouts in percent; those are matched by on-screen position and marked `labelled_by:
"position"`. Any name that matches more than one control — Channel EQ has two sliders called `Gain` — is
refused rather than guessed at. A parameter whose EQ band is switched off reports `AXEnabled: false`, and is
either enabled first or refused.

## Auto-leveling

Logic's meters report clipping only, with no numbers, so levels are measured from rendered audio instead —
which is what a human engineer does anyway. Loudness follows ITU-R BS.1770-4 (K-weighting, 400 ms blocks,
absolute and relative gating), alongside 4x-oversampled true peak, crest factor, stereo correlation and a
seven-band spectral balance.

```python
logic_level("plan",  directory="~/stems")            # measure and propose, nothing touched
logic_level("apply", directory="~/stems", dry_run=True)
logic_level("apply", directory="~/stems")            # set the faders, verified in dB
logic_level("export_and_plan", directory="~/stems")  # render stems out of Logic first
```

The reference stem — the lead vocal when it can find one — defines the balance: everything else is placed
relative to it by role, so the mix keeps its character instead of being flattened to a number. Roles are
guessed from stem names. Peaks are checked against a headroom line and moves are pulled back if they would
breach it, and if any stem wants a boost the whole set is shifted down instead so nothing is pushed into
the ceiling.

That shift moves the reference's own fader too — it is fixed *relative* to the others, not pinned at 0 dB.
The plan reports it (`global_shift_db`, and `shifted_by_db` per move), and `gain_uncapped_db` keeps the
pre-shift intent visible, so "this stem wanted to be louder" is not lost. After a downward shift no
`gain_db` is positive; that is the design, not a clamp bug.

Measured on a real 5-stem session (460 s each): 6 s to analyse, 14 s to apply.

```
reference: VOX (vocal) at -17.3 LUFS
  Other    other     -16.7 LUFS   gain  -6.6 dB   pan +25
  GTR      guitar    -18.3 LUFS   gain  -5.0 dB   pan -40
  Bass     bass      -15.1 LUFS   gain  -4.7 dB
  Drums    drums     -15.3 LUFS   gain  -4.0 dB
  VOX      vocal     -17.3 LUFS   gain  +0.0 dB
```

Gains land within about 0.2 dB and are confirmed against Logic's own fader readout. Pan goes over OSC when
the track is on the surface bank, where the readback is Logic's own value and the result is `confirmed`;
otherwise it falls back to the track-header slider, which only moves by Increment/Decrement and settles
within about 4 of 127, and that path stays `uncertain` rather than overstating itself.

## Mix engine

Plain language in, stock plug-in settings out. The engine is a Python module (`logic_mcp/mix.py`); it is not exposed as an MCP tool. *"cut the mud in the strings"* resolves the STRINGS family
track, opens or creates its Channel EQ, and drives a recipe of parameter targets with readback.

34 recipes, each carrying synonyms, the plug-in it needs, per-source frequency overrides
(vocals/strings/drums/bass/guitar/keys/mix), a caution, and cited sources. Third-party plug-ins work —
FabFilter Pro-Q 3 lands on 300.00 Hz / −3.00 dB / Q 1.000 exactly. Targets are reached by bisection against
the display string Logic echoes back, so the final number is Logic's own quantisation rather than ours.

Direction is never assumed: the DeEsser's Range runs backwards (0.0 = 25 dB), so the engine probes both
endpoints, requires a fresh echo from each, works out which way the parameter runs, and refuses targets
outside the achievable range.

## Dialogue cues → markers

Finds where speech starts and stops in a mixed programme and writes the result into Logic as markers.

```
audio ──► detect_cues()  ──►  ASR (optional, pluggable)  ──►  cue-marker WAV  ──►  Logic markers
          no model, language-free
```

Detection never looks at phonemes or words, so the same code works in any language: it combines formant-band
energy concentration (300 Hz–3.4 kHz) with syllabic amplitude modulation (3–8 Hz), both as percentile ranks
within the file rather than fixed dB, so it self-calibrates to any programme level. Put 132 Tamil dialogue
markers into a real episode.

Cues are capped at `max_duration` and split at their least speech-like interior frame, so a marker never
covers half a scene. A measured music gate (`off` / `safe` / `strict`) drops cues whose spectrum is too
steady to be speech — `safe` removes about 42 % of music false positives at a cost of about 5 % of dialogue,
and rejected segments stay in the payload with their reason so a wrong call is auditable.

> The gate is deliberately biased toward recall: a spurious marker is one click to delete, a missing one is
> a missed line. An earlier modulation-based gate that "obviously" made sense cut a real 132-cue run to 11.

## Tests

```bash
uv sync --group dev
uv run pytest -m 'not live'
uv run pytest -m live      # the few that need the app
```

The suite covers the parts that decide what is true: the result envelope, the OSC wire format and its
measured address quirks, the ProjectData binary layout (against a synthetic file built independently to the
documented format), dialogue detection, cue WAVs including UTF-8 Tamil labels, loudness maths, recipe
resolution and MCU ownership.
