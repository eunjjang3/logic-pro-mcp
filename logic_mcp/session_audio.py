"""Render by capturing only the Logic application via ScreenCaptureKit (macOS 13+)."""

import selectors
import subprocess
import tempfile
import time
from pathlib import Path

import numpy as np
import soundfile as sf

from . import target
from .channels import ax
from .channels import ax_logic as logic


def aligned_start(samples, bpm, drums):
    """Find the cycle start from the measured drum attacks, ignoring sub-audible pre-roll."""
    from scipy.signal import butter, sosfilt

    rate = 48000
    peaks = np.max(np.abs(samples), axis=1)
    audible = np.flatnonzero(peaks > max(0.001, peaks.max() * 0.012))
    if len(audible) == 0 or audible[0] < rate * 0.15:
        raise ValueError("Missing clean lead-in")
    energy = abs(
        sosfilt(butter(3, 3500, btype="highpass", fs=rate, output="sos"), samples[:, 0])
    )
    env = energy[: len(energy) // 48 * 48].reshape(-1, 48).mean(1)
    attacks = np.maximum(0, env - np.roll(env, 2))
    events = np.array(
        [(round(max(0, t) / 960 * 60000 / bpm), v) for t, n, v, d in drums], dtype=int
    )
    if len(events) < 8:
        raise ValueError("Insufficient percussion to align playback")
    center = round(audible[0] / 48)
    offsets = np.arange(center - 100, center + 101)
    positions = offsets[:, None] + events[:, 0]
    if positions.min() < 0 or positions.max() >= len(attacks):
        raise ValueError("Incomplete audio capture")
    scores = attacks[positions] @ events[:, 1].astype(float)
    if scores.max() < 2 * np.median(scores) or scores.max() <= 0:
        raise ValueError("Drum onset alignment uncertain")
    return int(offsets[np.argmax(scores)] - 2) * 48


def capture(
    session,
    output,
    bpm=None,
    drums=None,
    *,
    seconds=None,
    position=None,
    cycle_enabled=False,
):
    from Quartz import CGPreflightScreenCaptureAccess

    if not CGPreflightScreenCaptureAccess():
        raise ValueError("Screen & System Audio Recording permission required")
    template = seconds is None
    if template:
        if not 60 <= bpm <= 220:
            raise ValueError("Tempo outside tested capture bounds")
        seconds = 32 * 60 / bpm
    elif not 1 <= seconds <= 1800:
        raise ValueError("Choose 1..1800 seconds")
    rate = 48000
    frames = round(seconds * rate)
    output = Path(output)
    if output.exists():
        raise FileExistsError(output)
    w = session.win
    session.check()
    state = logic.transport_snapshot(w)
    if not template:
        if (
            not position
            or state["cycle"] is not cycle_enabled
            or state["position"] != position
        ):
            raise ValueError(
                "Check current cycle, bar and beat with background_snapshot"
            )
    else:
        if (
            state["cycle"] is not True
            or state["tempo"] != bpm
            or state["time_signature"] != "4/4"
        ):
            raise ValueError("Enable the 8-bar cycle in the 4/4 template")
        cycle = ax.find(w, role_="AXLayoutItem", desc_="cycle region")
        if (
            cycle is None
            or str(ax.attr(cycle, "AXSizeDescription")).strip() != "8 bars"
        ):
            raise ValueError("Expected eight bars")
    apps = target.running()
    if len(apps) != 1:
        raise ValueError("Need one Logic process")
    with tempfile.TemporaryDirectory() as d:
        exe = Path(d) / "audio"
        raw = Path(d) / "stereo.f32"
        raw.touch(mode=0o600)
        subprocess.run(
            [
                "/usr/bin/swiftc",
                "-parse-as-library",
                "-O",
                str(Path(__file__).with_name("SessionAudio.swift")),
                "-o",
                str(exe),
            ],
            check=True,
            timeout=45,
            capture_output=True,
        )
        session.check()
        rewind = logic.bar_control(w, "Go to Left Locator") if template else None
        if rewind is not None:
            ax.press(rewind)
            time.sleep(0.25)
        if template and logic.transport_snapshot(w)["position"] != {
            "bar": 1.0,
            "beat": 1.0,
        }:
            raise ValueError("Set left locator to bar 1")
        session.check()
        proc = subprocess.Popen(
            [str(exe), str(apps[0].pid), str(raw), str(seconds + 2.6)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            with selectors.DefaultSelector() as sel:
                sel.register(proc.stdout, selectors.EVENT_READ)
                if not sel.select(10):
                    raise TimeoutError("Audio capture timed out before playback")
                if proc.stdout.readline().strip() != "READY":
                    raise RuntimeError(proc.communicate(timeout=4)[1][:250])
            time.sleep(0.37)
            session.check()
            if not template:
                current = logic.transport_snapshot(w)
                if (
                    current["cycle"] is not cycle_enabled
                    or current["position"] != state["position"]
                ):
                    raise ValueError("Transport changed")
            play = logic.bar_control(w, "play")
            started = False
            try:
                if not ax.press(play):
                    raise RuntimeError("Play unavailable")
                started = True
                start = time.monotonic()
                time.sleep(0.55)
                while time.monotonic() - start < seconds + 0.38:
                    if (
                        proc.poll() is not None
                        or ax.title(w) != session.title
                        or not ax.value(play)
                    ):
                        raise RuntimeError("Playback interrupted")
                    if ax.attr(session.root, "AXFrontmost") != 0:
                        raise RuntimeError("Logic is in front, aborting")
                    time.sleep(0.15)
            finally:
                if started and ax.title(w) == session.title and ax.value(play):
                    stop = logic.bar_control(w, "Stop")
                    if stop is None or not ax.press(stop):
                        raise RuntimeError("Check Logic transport: stop failed")
                    time.sleep(0.27)
            session.check()
            rewind = logic.bar_control(w, "Go to Left Locator") if template else None
            if rewind is not None:
                ax.press(rewind)
            _, err = proc.communicate(timeout=7)
            if proc.returncode:
                raise RuntimeError(err[:250])
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=5)
        if not template:
            return stream_mix(raw, output, frames, rate)
        samples = np.fromfile(raw, dtype=np.float32).reshape(-1, 2)
    if not np.isfinite(samples).all():
        raise ValueError("Invalid audio")
    offset = aligned_start(samples, bpm, drums) if template else 0
    if offset + frames > len(samples):
        raise ValueError("Missing clean lead-in or incomplete audio")
    audio = samples[offset : offset + frames].copy()
    peak = float(np.max(abs(audio)))
    if peak < 0.002:
        raise ValueError("Logic playback appears silent")
    if peak > 0.92:
        audio *= 0.92 / peak
    window = np.linspace(0, 1, 96)
    audio[:96] *= window[:, None]
    audio[-96:] *= window[::-1, None]
    with sf.SoundFile(
        str(output),
        mode="x",
        samplerate=rate,
        channels=2,
        format="WAV",
        subtype="PCM_24",
    ) as stream:
        stream.write(audio)
    return dict(
        seconds=frames / rate,
        rate=rate,
        lead_in=offset / rate if template else None,
        peak=peak,
    )


def stream_mix(raw, output, minimum, rate):
    # Scan once for the shared gain, then encode without allocating the whole song.
    if raw.stat().st_size % 8 or raw.stat().st_size < minimum * 8:
        raise ValueError("Incomplete stereo capture")
    samples = np.memmap(raw, dtype=np.float32, mode="r").reshape(-1, 2)
    frames = len(samples)
    block = rate * 5
    peak = 0.0
    for start in range(0, frames, block):
        data = samples[start : start + block]
        if not np.isfinite(data).all():
            raise ValueError("Invalid audio")
        peak = max(peak, float(np.max(np.abs(data))))
    if peak < 0.002:
        raise ValueError("Logic playback appears silent")
    with sf.SoundFile(
        str(output),
        mode="x",
        samplerate=rate,
        channels=2,
        format="WAV",
        subtype="PCM_24",
    ) as stream:
        for start in range(0, frames, block):
            data = samples[start : start + block] * min(1, 0.92 / peak)
            indices = np.arange(start, start + len(data))
            data *= np.minimum(1, np.minimum(indices, frames - 1 - indices) / 95)[
                :, None
            ]
            stream.write(data)
    return dict(seconds=frames / rate, rate=rate, lead_in=None, peak=peak)
