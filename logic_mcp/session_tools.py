"""Register the Session Player tools without importing foreground input channels."""

import hashlib
import json
import subprocess
import time
from pathlib import Path
from typing import Literal

from . import session_score as score
from .channels import ax
from .channels import ax_logic as logic
from .session import ROLES, Session


def fingerprint(buf):
    return {
        k: hashlib.sha256(repr(v).encode()).hexdigest()
        for k, v in score.notes(buf).items()
    }


def validate_profile(profile):
    if set(profile) != set(ROLES) or any(not row for row in profile.values()):
        raise ValueError("Provide settings for keyboard, bass and drums")
    for role, params in profile.items():
        for name in params:
            if name not in score.PARAMS:
                raise ValueError(f"Unsupported parameter: {role}/{name}")


def register(mcp):
    @mcp.tool()
    def session_prepare(
        template: str, destination: str, chords: list[str], request_open: bool = False
    ) -> dict:
        """Copy a closed Azure-style eight-bar .logicx to a new path and write eight chords. Only request_open explicitly asks Logic with no open documents to open the copy with macOS open -g; Logic alerts can interrupt focus.
        Chords: C G Am7 Em7 Dm7 Fmaj7 Cmaj7 E7 A7 G7 Dm9 Cmaj9 G13. Then use session_generate.
        """
        from . import target

        app = target.find()
        if app and app.running:
            if not ax.trusted():
                raise ValueError("Cannot identify open documents")
            from urllib.parse import unquote, urlsplit

            for win in ax.windows(ax.app(app.pid)):
                url = ax.attr(win, "AXDocument")
                if (
                    url
                    and Path(unquote(urlsplit(str(url)).path)).resolve()
                    == Path(template).expanduser().resolve()
                ):
                    raise ValueError("Use a closed template")

        def idle():
            apps = target.running()
            if not app or not ax.trusted() or len(apps) > 1:
                return False
            if not apps:
                return True
            root = ax.app(apps[0].pid)
            return ax.attr(root, "AXFrontmost") == 0 and not ax.windows(root)

        if request_open and not idle():
            raise ValueError("Need Logic closed or in background with no windows")
        result = score.prepare(template, destination, chords)
        if request_open:
            if not idle():
                return dict(**result, state="open_manually")
            subprocess.run(
                ["/usr/bin/open", "-g", "-b", app.bundle_id, result["path"]],
                check=True,
                timeout=8,
            )
            deadline = time.monotonic() + 38
            while time.monotonic() < deadline:
                current = target._running_via_ps()
                if len(current) != 1:
                    time.sleep(0.25)
                    continue
                root = ax.app(current[0].pid)
                if ax.attr(root, "AXFrontmost") == 1:
                    return dict(**result, state="focus_changed")
                title = Path(result["path"]).name + " - Tracks"
                if any(ax.title(win) == title for win in ax.windows(root)):
                    return dict(**result, state="opened", project_title=title)
                time.sleep(0.1)
            return dict(**result, state="open_unconfirmed")
        return result

    @mcp.tool()
    def session_player(
        project_title: str,
        role: Literal["keyboard", "bass", "drums"],
        changes: dict[str, float] | None = None,
        regenerate: bool = False,
    ) -> dict:
        """Select a player in the background. Read Main/Details controls or set raw sliders/switches by exact label.
        This changes editor selection. Regenerate requests a new performance. No menus or foreground fallback.
        """
        session = Session(project_title)
        if not changes and not regenerate:
            return session.inspect(role)
        return session.apply(role, changes or {}, regenerate)

    @mcp.tool()
    def session_generate(
        project_title: str, chords: list[str], profile: dict[str, dict[str, float]]
    ) -> dict:
        """Apply all three profiles and regenerate each part once. Pass returned before hashes to session_export.
        Use the fresh prepared copy. A pending result needs Logic autosave, not another regeneration.
        """
        validate_profile(profile)
        s = Session(project_title)
        _, buf = score.newest(s.path)
        if score.progression(buf) != chords or "?" in chords:
            raise ValueError(
                "Current project does not match the requested chord progression"
            )
        before = fingerprint(buf)
        report = {}
        for role in ROLES:
            s.preflight(role, profile[role])
        for role in ROLES:
            report[role] = s.apply(role, profile[role], True)
            if report[role]["state"] != "pending_snapshot":
                return dict(state="uncertain", players=report, failed=role)
        return dict(state="pending_snapshot", players=report, before=before)

    @mcp.tool()
    def session_export(
        project_title: str,
        chords: list[str],
        profile: dict[str, dict[str, float]],
        before: dict[str, str],
        output_dir: str,
        capture_logic_audio: bool = False,
        wait_seconds: int = 10,
    ) -> dict:
        """Verify the regenerated Logic autosave and write a MIDI file. Optionally PLAY the 8-bar cycle audibly
        to capture Logic-only WAV. Use a new folder. On pending_snapshot repeat export, never regenerate.
        """
        validate_profile(profile)
        if set(before) != set(ROLES) or not 0 <= wait_seconds <= 45:
            raise ValueError(
                "Need session_generate hashes and a wait between 0 and 45 seconds"
            )
        s = Session(project_title)
        dest = Path(output_dir).expanduser().resolve()
        if dest.exists() or s.path in dest.parents:
            raise ValueError("Use a new destination outside the project")
        deadline = time.monotonic() + wait_seconds
        while True:
            s.check()
            try:
                location, buf = score.newest(s.path)
                counts = score.verify(buf, profile, chords)
                after = fingerprint(buf)
                stale = [role for role in ROLES if before[role] == after[role]]
                if stale:
                    raise ValueError(f"Unchanged player notes: {stale}")
                break
            except (ValueError, FileNotFoundError) as e:
                if time.monotonic() >= deadline:
                    return dict(state="pending_snapshot", reason=str(e))
                time.sleep(1)
        for role in ROLES:
            view = s.inspect(role)
            controls = {
                k: d["value"]
                for panel in view.values()
                for k, d in panel["controls"].items()
            }
            for key, val in profile[role].items():
                if controls.get(key) is None or abs(controls[key] - val) > 0.011:
                    raise ValueError(f"Live control differs: {role}/{key}")
        s.check()
        state = logic.transport_snapshot(s.win)
        if state["time_signature"] != "4/4" or not state["tempo"]:
            raise ValueError("Requires a fixed 4/4 tempo")
        dest.mkdir()
        report = dict(
            chords=chords,
            profile=profile,
            tempo=state["tempo"],
            counts=counts,
            snapshot=location.name,
            midi=str(dest / "Performance.mid"),
        )
        score.write_midi(buf, state["tempo"], report["midi"])
        if capture_logic_audio:
            from .session_audio import capture

            try:
                report["audio"] = capture(
                    s,
                    dest / "Performance.wav",
                    state["tempo"],
                    score.notes(buf)["drums"],
                )
                report["wav"] = str(dest / "Performance.wav")
                if fingerprint(score.newest(s.path)[1]) != after:
                    return dict(
                        state="uncertain",
                        reason="Performance changed during playback",
                        **report,
                    )
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as e:
                return dict(state="uncertain", reason=str(e), **report)
        (dest / "Performance.json").write_text(json.dumps(report, indent=2))
        return dict(state="confirmed", **report)
