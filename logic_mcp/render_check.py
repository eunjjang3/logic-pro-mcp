"""Offline MIDI timing and audio checks. Pitch ranks are diagnostics, not transcription."""

import math
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy.signal import resample_poly

from .midi_file import load


def verify_render(midi_path: str, wav_path: str) -> dict:
    """Compare a Logic bounce with MIDI duration and onset pitch ranks. Require stereo 48 kHz WAV PCM24, audible and untruncated. Pitch ranks are diagnostic only."""
    from .leveling import analyse

    _, midi = load(midi_path)
    path = Path(wav_path).expanduser().resolve(strict=True)
    info = sf.info(path)
    at = 0
    notes = []
    for msg in midi:
        at += msg.time
        if msg.type == "note_on" and msg.velocity:
            notes.append((at, msg.note))
    if not notes or not 0 < info.duration <= 1800:
        raise ValueError("Need MIDI notes and audio up to 30 minutes")
    result = {
        "file": str(path),
        "seconds": info.duration,
        "midi_seconds": at,
        "tail_seconds": info.duration - at,
        "notes": len(notes),
        "rate": info.samplerate,
        "channels": info.channels,
        "subtype": info.subtype,
    }
    if (
        info.format not in ("WAV", "WAVEX")
        or info.channels != 2
        or info.samplerate != 48000
        or info.subtype != "PCM_24"
        or info.duration < at - 0.05
    ):
        return {
            "state": "failed",
            "reason": "Unexpected WAV format or truncated duration",
            **result,
        }
    peaks = []
    with sf.SoundFile(path) as stream:
        for chunk in stream.blocks(blocksize=48000, dtype="float32"):
            for start in range(0, len(chunk), 480):
                peaks.append(float(np.abs(chunk[start : start + 480]).max()))
    quiet = np.array(peaks) < 0.001
    edges = np.diff(np.r_[0, quiet, 0])
    gaps = [
        (int(a) / 100, int(b) / 100)
        for a, b in zip(np.flatnonzero(edges == 1), np.flatnonzero(edges == -1))
        if b - a >= 50
    ]
    result["silence"] = gaps[:50]
    if quiet.all():
        return {"state": "failed", "reason": "Silent audio", **result}
    stats = analyse([str(path)], max_seconds=600)[0]
    result["levels"] = {
        k: v if v is not None and math.isfinite(v) else None
        for k, v in stats.items()
        if k in ("lufs", "true_peak_db", "rms_db", "peak_db")
    }
    result["warnings"] = []
    peak = result["levels"].get("true_peak_db")
    if peak is not None and peak >= 0:
        result["warnings"].append(
            "True peak reaches or exceeds 0 dBTP. Check clipping and metronome."
        )
    if any(start < at - 0.5 for start, _ in gaps):
        result["warnings"].append(
            "Long silence inside the MIDI timeline. Check intentional rests."
        )
    lo = min(p for _, p in notes)
    hi = max(p for _, p in notes)
    freq = 440 * 2 ** ((np.arange(lo, hi + 1) - 69) / 12)
    harmonics = np.arange(1, 8)
    bins = np.rint(freq[:, None] * harmonics * 8192 / 8000).astype(int)
    rank = []
    with sf.SoundFile(path) as stream:
        for start, note in notes[:: max(1, math.ceil(len(notes) / 2500))]:
            if start + 0.195 > info.duration or freq[-1] >= 4000 or hi == lo:
                continue
            stream.seek(round((start + 0.055) * 48000))
            y = resample_poly(stream.read(6720), 1, 6, axis=0)
            if not len(y):
                continue
            mag = np.linalg.norm(
                np.fft.rfft(y * np.hanning(len(y))[:, None], 8192, axis=0), axis=1
            )
            score = (
                np.where(bins < len(mag), mag[np.minimum(bins, len(mag) - 1)], 0)
                / np.sqrt(harmonics)
            ).sum(axis=1)
            if score.max() > 1e-6:
                rank.append(1 + int(np.sum(score > score[note - lo])))
    result["pitch"] = {
        "tested": len(rank),
        "first": rank.count(1),
        "top_three": sum(i <= 3 for i in rank),
        "range": [lo, hi],
    }
    return {"state": "confirmed", **result}
