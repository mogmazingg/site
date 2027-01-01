#!/usr/bin/env python3
"""Generate original demo tracks for GOMAZING Music with numpy + lameenc.

Every sound is synthesized in this script (no samples, no third-party music),
so the demo files can be published in the repository freely.

    python -m pip install numpy lameenc mutagen
    python tools/make_demo_tracks.py
Writes music/night-drive.mp3, music/neon-rain.mp3, music/sunset-cruiser.mp3.
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import numpy as np

try:
    import lameenc
    from mutagen.id3 import ID3, ID3NoHeaderError, TALB, TIT2, TPE1
except ImportError as exc:  # pragma: no cover
    print("Установите зависимости: python -m pip install numpy lameenc mutagen", file=sys.stderr)
    raise SystemExit(2) from exc

SR = 44100
ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "music"

NOTE_PC = {
    "C": 0, "C#": 1, "Db": 1, "D": 2, "D#": 3, "Eb": 3, "E": 4, "F": 5,
    "F#": 6, "Gb": 6, "G": 7, "G#": 8, "Ab": 8, "A": 9, "A#": 10, "Bb": 10, "B": 11,
}

_t_cache: dict[int, np.ndarray] = {}


def hz(midi: float) -> float:
    return 440.0 * 2.0 ** ((midi - 69.0) / 12.0)


def tline(n: int) -> np.ndarray:
    if n not in _t_cache:
        _t_cache[n] = np.arange(n, dtype=np.float64) / SR
    return _t_cache[n]


# --------------------------------------------------------------------------
# oscillators (band-limited additive)
# --------------------------------------------------------------------------

def saw(freq: float, n: int, detune: float = 0.0, max_harm: int = 20) -> np.ndarray:
    f = freq * 2.0 ** (detune / 1200.0)
    t = tline(n)
    out = np.zeros(n)
    limit = min(max_harm, max(1, int(SR * 0.45 / f)))
    for k in range(1, limit + 1):
        out += np.sin(2.0 * np.pi * k * f * t) / k
    return out * 0.6


def square(freq: float, n: int, max_harm: int = 15) -> np.ndarray:
    t = tline(n)
    out = np.zeros(n)
    limit = min(max_harm, max(1, int(SR * 0.45 / freq)))
    for k in range(1, limit + 1, 2):
        out += np.sin(2.0 * np.pi * k * freq * t) / k
    return out * (4.0 / math.pi) * 0.8


def tri(freq: float, n: int, max_harm: int = 11) -> np.ndarray:
    t = tline(n)
    out = np.zeros(n)
    limit = min(max_harm, max(1, int(SR * 0.45 / freq)))
    sign = 1.0
    for k in range(1, limit + 1, 2):
        out += sign * np.sin(2.0 * np.pi * k * freq * t) / (k * k)
        sign = -sign
    return out * (8.0 / (math.pi ** 2))


# --------------------------------------------------------------------------
# envelopes and FFT filters
# --------------------------------------------------------------------------

def env_adsr(n: int, attack: float, decay: float, sustain: float, release: float) -> np.ndarray:
    env = np.full(n, float(sustain), dtype=np.float64)
    a = max(1, int(attack * SR))
    a = min(a, n)
    env[:a] = np.linspace(0.0, 1.0, a, endpoint=False)
    if a < n:
        d_end = min(n, a + max(1, int(decay * SR)))
        env[a:d_end] = np.linspace(1.0, sustain, d_end - a, endpoint=False)
    r = min(max(1, int(release * SR)), n)
    env[n - r:] *= np.linspace(1.0, 0.0, r)
    return env


def _fft_gain(freqs: np.ndarray, lowpass: float | None, highpass: float | None, order: int) -> np.ndarray:
    gain = np.ones_like(freqs)
    if lowpass:
        gain *= 1.0 / np.sqrt(1.0 + (freqs / lowpass) ** (2 * order))
    if highpass:
        ratio = np.where(freqs > 0, highpass / np.maximum(freqs, 1e-9), np.inf)
        gain *= 1.0 / np.sqrt(1.0 + ratio ** (2 * order))
    return gain


def lowpass(x: np.ndarray, cutoff: float, order: int = 2) -> np.ndarray:
    n = len(x)
    spectrum = np.fft.rfft(x)
    freqs = np.fft.rfftfreq(n, 1.0 / SR)
    return np.fft.irfft(spectrum * _fft_gain(freqs, cutoff, None, order), n=n)


def highpass(x: np.ndarray, cutoff: float, order: int = 2) -> np.ndarray:
    n = len(x)
    spectrum = np.fft.rfft(x)
    freqs = np.fft.rfftfreq(n, 1.0 / SR)
    return np.fft.irfft(spectrum * _fft_gain(freqs, None, cutoff, order), n=n)


def bandpass(x: np.ndarray, low: float, high: float, order: int = 2) -> np.ndarray:
    n = len(x)
    spectrum = np.fft.rfft(x)
    freqs = np.fft.rfftfreq(n, 1.0 / SR)
    return np.fft.irfft(spectrum * _fft_gain(freqs, high, low, order), n=n)


# --------------------------------------------------------------------------
# mixer / effects
# --------------------------------------------------------------------------

class Mixer:
    def __init__(self, seconds: float):
        self.n = int(round(seconds * SR))
        self.buf = np.zeros((self.n, 2), dtype=np.float64)

    def add(self, at: float, sig: np.ndarray, gain: float = 1.0, pan: float = 0.0) -> None:
        start = int(round(at * SR))
        if start >= self.n or len(sig) == 0:
            return
        if start < 0:
            sig = sig[-start:]
            start = 0
        end = min(self.n, start + len(sig))
        seg = sig[:end - start]
        if seg.ndim == 1:
            angle = (pan + 1.0) * math.pi / 4.0
            self.buf[start:end, 0] += seg * gain * math.cos(angle)
            self.buf[start:end, 1] += seg * gain * math.sin(angle)
        else:
            self.buf[start:end] += seg * gain


def with_delay(buf: np.ndarray, delay_sec: float, feedback: float = 0.36, wet: float = 0.3,
               taps: int = 4) -> np.ndarray:
    out = buf.copy()
    d = int(delay_sec * SR)
    n = len(buf)
    if d <= 0 or d >= n:
        return out
    for i in range(1, taps + 1):
        shift = d * i
        if shift >= n:
            break
        gain = wet * (feedback ** (i - 1))
        out[shift:, 0] += buf[:n - shift, 1] * gain
        out[shift:, 1] += buf[:n - shift, 0] * gain
    return out


def apply_sidechain(buf: np.ndarray, beat_times: list[float], depth: float = 0.3,
                    release: float = 0.12) -> np.ndarray:
    out = buf.copy()
    n = len(out)
    span = int(release * 6 * SR)
    for beat in beat_times:
        start = int(round(beat * SR))
        if start >= n:
            break
        end = min(n, start + span)
        tt = np.arange(end - start) / SR
        out[start:end] *= (1.0 - depth * np.exp(-tt / release))[:, None]
    return out


def finish_mix(mix: np.ndarray, fade_out: float = 2.4, fade_in: float = 0.04,
               target_peak: float = 0.92) -> np.ndarray:
    out = mix.astype(np.float64).copy()
    n = len(out)
    for channel in range(2):
        out[:, channel] = highpass(out[:, channel], 28.0, order=2)
    fi = int(fade_in * SR)
    if fi > 0:
        out[:fi] *= np.linspace(0.0, 1.0, fi)[:, None]
    fo = min(n, int(fade_out * SR))
    if fo > 0:
        out[n - fo:] *= (np.linspace(1.0, 0.0, fo) ** 1.6)[:, None]
    peak = float(np.max(np.abs(out))) or 1.0
    out *= 0.9 / peak
    out = np.tanh(out * 1.12) / math.tanh(1.12)
    peak = float(np.max(np.abs(out))) or 1.0
    out *= target_peak / peak
    return out


# --------------------------------------------------------------------------
# instruments
# --------------------------------------------------------------------------

def make_kick(rng: np.random.Generator) -> np.ndarray:
    n = int(0.34 * SR)
    t = tline(n)
    freq = 45.0 + 120.0 * np.exp(-t * 34.0)
    phase = 2.0 * np.pi * np.cumsum(freq) / SR
    body = np.sin(phase) * np.exp(-t * 9.0)
    click = rng.standard_normal(n) * np.exp(-t * 180.0) * 0.22
    return np.tanh((body + click) * 1.35) * 0.82


def make_snare(rng: np.random.Generator) -> np.ndarray:
    n = int(0.24 * SR)
    t = tline(n)
    noise = bandpass(rng.standard_normal(n), 1100.0, 7800.0, order=2)
    tone = np.sin(2.0 * np.pi * 188.0 * t) * np.exp(-t * 26.0) * 0.5
    tone += np.sin(2.0 * np.pi * 330.0 * t) * np.exp(-t * 40.0) * 0.2
    return (noise * 0.85 * np.exp(-t * 17.0) + tone * 0.8) * 0.55


def make_clap(rng: np.random.Generator) -> np.ndarray:
    n = int(0.22 * SR)
    t = tline(n)
    env = np.zeros(n)
    for delay, level in ((0.0, 0.55), (0.011, 0.6), (0.023, 0.55), (0.036, 0.35)):
        start = int(delay * SR)
        if start < n:
            env[start:] += np.exp(-(t[:n - start]) * 55.0) * level
    noise = bandpass(rng.standard_normal(n), 950.0, 3800.0, order=2)
    return noise * env * 0.5


def make_hat(rng: np.random.Generator, open_: bool = False) -> np.ndarray:
    n = int((0.26 if open_ else 0.065) * SR)
    t = tline(n)
    noise = highpass(rng.standard_normal(n), 6800.0, order=2)
    env = np.exp(-t * (11.0 if open_ else 95.0))
    return noise * env * (0.34 if open_ else 0.45)


def make_crash(rng: np.random.Generator) -> np.ndarray:
    n = int(1.8 * SR)
    t = tline(n)
    noise = highpass(rng.standard_normal(n), 3600.0, order=2)
    return noise * np.exp(-t * 2.4) * 0.32


def make_bass(freq: float, dur: float, gain: float = 1.0) -> np.ndarray:
    n = int(dur * SR)
    if n <= 0:
        return np.zeros(0)
    t = tline(n)
    raw = 0.7 * saw(freq, n, max_harm=14) + 0.35 * square(freq, n, max_harm=9)
    raw += 0.55 * np.sin(2.0 * np.pi * freq * t)
    raw = lowpass(raw, 420.0, order=2)
    env = env_adsr(n, 0.004, 0.09, 0.7, min(0.07, dur * 0.3))
    return raw * env * gain


def make_soft_bass(freq: float, dur: float, gain: float = 1.0) -> np.ndarray:
    n = int(dur * SR)
    if n <= 0:
        return np.zeros(0)
    t = tline(n)
    raw = np.sin(2.0 * np.pi * freq * t) + 0.28 * tri(freq, n, max_harm=7)
    raw = lowpass(raw, 320.0, order=2)
    env = env_adsr(n, 0.02, 0.25, 0.62, min(0.18, dur * 0.4))
    return raw * env * gain


_pad_cache: dict[tuple, np.ndarray] = {}


def make_pad_chord(notes: list[int], dur: float, gain: float = 0.5) -> np.ndarray:
    key = (tuple(notes), round(dur, 4), round(gain, 4))
    if key in _pad_cache:
        return _pad_cache[key]
    n = int(dur * SR)
    buf = np.zeros((n, 2), dtype=np.float64)
    for midi in notes:
        f = hz(midi)
        for detune, pan, level in ((-8.0, -0.75, 0.55), (8.0, 0.75, 0.55), (0.0, 0.0, 0.7)):
            sig = saw(f, n, detune=detune, max_harm=12)
            angle = (pan + 1.0) * math.pi / 4.0
            buf[:, 0] += sig * math.cos(angle) * level
            buf[:, 1] += sig * math.sin(angle) * level
    for channel in range(2):
        buf[:, channel] = lowpass(buf[:, channel], 1600.0, order=2)
    env = env_adsr(n, 0.45, 0.35, 0.85, 0.55)
    buf *= env[:, None] * (gain / max(1, len(notes)))
    _pad_cache[key] = buf
    return buf


def make_ep_chord(notes: list[int], dur: float, gain: float = 0.9) -> np.ndarray:
    n = int(dur * SR)
    t = tline(n)
    buf = np.zeros((n, 2), dtype=np.float64)
    for idx, midi in enumerate(notes):
        f = hz(midi)
        tone = np.zeros(n)
        for k, amp in ((1, 1.0), (2, 0.32), (3, 0.13), (4, 0.055)):
            tone += amp * np.sin(2.0 * np.pi * k * f * t + idx * 0.7)
        trem = 1.0 + 0.07 * np.sin(2.0 * np.pi * (4.6 + 0.22 * idx) * t)
        tone = lowpass(tone, 2400.0, order=1) * trem
        env = env_adsr(n, 0.012, 0.9, 0.35, min(0.5, dur * 0.35))
        pan = -0.35 + 0.7 * (idx / max(1, len(notes) - 1))
        angle = (pan + 1.0) * math.pi / 4.0
        buf[:, 0] += tone * env * math.cos(angle)
        buf[:, 1] += tone * env * math.sin(angle)
    return buf * (gain / max(1, len(notes)))


def make_pluck(midi: int, dur: float, gain: float = 1.0) -> np.ndarray:
    n = int(dur * SR)
    if n <= 0:
        return np.zeros(0)
    t = tline(n)
    f = hz(midi)
    raw = 0.55 * tri(f, n, max_harm=11) + 0.45 * square(f, n, max_harm=9)
    raw = lowpass(raw, 2800.0, order=1)
    env = (1.0 - np.exp(-t * 700.0)) * np.exp(-t * 12.0)
    return raw * env * gain


def make_lead(midi: int, dur: float, gain: float = 1.0) -> np.ndarray:
    n = int(dur * SR)
    if n <= 0:
        return np.zeros(0)
    f = hz(midi)
    raw = 0.55 * saw(f, n, max_harm=14) + 0.3 * saw(f, n, detune=9.0, max_harm=14)
    raw += 0.3 * square(f, n, max_harm=9)
    raw = lowpass(raw, 2300.0, order=1)
    env = env_adsr(n, 0.015, 0.12, 0.72, min(0.18, dur * 0.35))
    return raw * env * gain


def make_bell(midi: int, dur: float, gain: float = 1.0) -> np.ndarray:
    n = int(dur * SR)
    if n <= 0:
        return np.zeros(0)
    t = tline(n)
    f = hz(midi)
    sig = np.sin(2.0 * np.pi * f * t)
    sig += 0.35 * np.sin(2.0 * np.pi * 2.0 * f * t) * np.exp(-t * 6.0)
    sig += 0.15 * np.sin(2.0 * np.pi * 3.0 * f * t) * np.exp(-t * 10.0)
    env = (1.0 - np.exp(-t * 300.0)) * np.exp(-t * 3.2)
    return sig * env * gain


# --------------------------------------------------------------------------
# synthwave songs (Night Drive, Sunset Cruiser)
# --------------------------------------------------------------------------

def render_synthwave(cfg: dict, stats: bool = False) -> np.ndarray:
    bpm = cfg["bpm"]
    beat = 60.0 / bpm
    bar = beat * 4.0
    bars = cfg["bars"]
    total_sec = bars * bar + 2.8
    rng = np.random.default_rng(cfg["seed"])

    drums = Mixer(total_sec)
    bass = Mixer(total_sec)
    pads = Mixer(total_sec)
    arp = Mixer(total_sec)
    lead = Mixer(total_sec)

    kick = make_kick(rng)
    snare = make_snare(rng)
    clap = make_clap(rng)
    hat_closed = make_hat(rng, False)
    hat_open = make_hat(rng, True)
    crash = make_crash(rng)

    progression = cfg["progression"]
    arp_pattern = cfg["arp_pattern"]
    bass_pattern = cfg["bass_pattern"]
    kick_times: list[float] = []

    pad_gain = cfg.get("pad_gain", 0.55)
    arp_gain = cfg.get("arp_gain", 0.34)
    lead_gain = cfg.get("lead_gain", 0.33)
    bass_gain = cfg.get("bass_gain", 0.78)
    arp_shift = cfg.get("arp_shift", 12)
    use_clap_from = cfg.get("clap_from", 12)

    for bar_index in range(bars):
        chord = progression[bar_index % len(progression)]
        bar_start = bar_index * bar

        section = "intro" if bar_index < 4 else "main" if bar_index < 12 else "lead" if bar_index < 16 else "outro"
        # pads
        pads.add(bar_start, make_pad_chord(chord["pad"], bar * 1.15, gain=pad_gain))

        # arpeggio: 16th notes
        if bar_index < bars - 2 or section == "outro":
            for step in range(16):
                t = bar_start + step * (bar / 16.0)
                note = chord["arp"][arp_pattern[step % len(arp_pattern)] % len(chord["arp"])] + arp_shift
                gain = arp_gain * (0.82 if section == "intro" else 1.0)
                pan = -0.35 if step % 2 == 0 else 0.35
                arp.add(t, make_pluck(note, (bar / 16.0) * 0.92, gain=gain), pan=pan)

        # bass: 8th notes
        if section in ("main", "lead"):
            root = chord["bass"]
            for step in range(8):
                note = root + bass_pattern[step % len(bass_pattern)]
                dur = (bar / 8.0) * 0.86
                bass.add(bar_start + step * (bar / 8.0), make_bass(hz(note), dur, gain=bass_gain))

        # drums
        if section in ("main", "lead"):
            for b in range(4):
                t = bar_start + b * beat
                drums.add(t, kick, gain=0.86 if section == "main" else 0.95)
                kick_times.append(t)
        elif section == "intro" and bar_index >= 2:
            for b in (0, 2):
                t = bar_start + b * beat
                drums.add(t, kick, gain=0.55)
        elif section == "outro" and bar_index < bars - 1:
            for b in (0, 2):
                t = bar_start + b * beat
                drums.add(t, kick, gain=0.6)

        if section in ("main", "lead"):
            for b in (1, 3):
                t = bar_start + b * beat
                drums.add(t, snare, gain=0.78)
                if bar_index >= use_clap_from and section == "lead":
                    drums.add(t, clap, gain=0.42)

        # hats
        hat_level = 0.55 if section in ("main", "lead") else 0.34
        for step in range(16):
            t = bar_start + step * (bar / 16.0)
            if step % 2 == 0:
                drums.add(t, hat_closed, gain=hat_level * 0.8, pan=0.25)
            elif section in ("main", "lead") and step % 4 == 3:
                drums.add(t, hat_closed, gain=hat_level * 0.4, pan=-0.2)
        if section in ("main", "lead"):
            for b in (0.5, 1.5, 2.5, 3.5):
                drums.add(bar_start + b * beat, hat_open, gain=0.42, pan=0.15)

        if bar_index in (0, 4, 12, 16) and bar_index < bars:
            drums.add(bar_start, crash, gain=0.62, pan=-0.2 if bar_index % 8 == 0 else 0.2)

    # final chord ring on the last bar
    last_chord = progression[(bars - 1) % len(progression)]
    pads.add((bars - 1) * bar, make_pad_chord(last_chord["pad"], bar * 1.55, gain=pad_gain * 0.9))

    # lead melody
    for bar_index, beat_pos, dur_beats, midi in cfg["melody"]:
        t = bar_index * bar + beat_pos * beat
        lead.add(t, make_lead(midi, dur_beats * beat + 0.12, gain=lead_gain), pan=-0.05)

    arp_buf = with_delay(arp.buf, beat * 0.5, feedback=0.38, wet=0.3)
    lead_buf = with_delay(lead.buf, beat * 0.75, feedback=0.36, wet=0.3)
    pads_buf = apply_sidechain(pads.buf, kick_times, depth=0.32, release=0.11)
    bass_buf = apply_sidechain(bass.buf, kick_times, depth=0.25, release=0.09)

    stems = {
        "drums": drums.buf,
        "bass": bass_buf * 1.0,
        "pads": pads_buf * 1.0,
        "arp": arp_buf,
        "lead": lead_buf,
    }
    if stats:
        print(f"[{cfg['name']}] stem RMS:", {k: round(float(np.sqrt(np.mean(v ** 2))), 4) for k, v in stems.items()})
    mix = drums.buf + bass_buf + pads_buf + arp_buf + lead_buf
    return finish_mix(mix)


def build_night_drive(stats: bool = False) -> np.ndarray:
    return render_synthwave({
        "name": "night-drive",
        "seed": 20260101,
        "bpm": 102,
        "bars": 20,
        "progression": [
            {"bass": 45, "pad": [57, 60, 64, 67], "arp": [69, 72, 76, 79]},  # Am7: A2 / A3 C4 E4 G4
            {"bass": 41, "pad": [53, 57, 60, 64], "arp": [65, 69, 72, 76]},  # Fmaj7
            {"bass": 48, "pad": [55, 60, 64, 71], "arp": [67, 72, 76, 83]},  # Cmaj7 (G3 C4 E4 B4)
            {"bass": 43, "pad": [55, 59, 62, 67], "arp": [67, 71, 74, 79]},  # G: G3 B3 D4 G4
        ],
        "arp_pattern": [0, 1, 2, 3, 2, 1, 2, 3, 0, 1, 2, 3, 2, 1, 2, 3],
        "bass_pattern": [0, 0, 12, 0, 0, 12, 0, 7],
        "arp_shift": 0,
        "pad_gain": 0.55,
        "arp_gain": 0.32,
        "lead_gain": 0.42,
        "bass_gain": 0.34,
        "melody": [
            (12, 0.0, 1.5, 76), (12, 1.5, 0.5, 74), (12, 2.0, 1.0, 72), (12, 3.0, 1.0, 69),
            (13, 0.0, 1.5, 72), (13, 1.5, 0.5, 74), (13, 2.0, 1.5, 76), (13, 3.5, 0.5, 79),
            (14, 0.0, 1.0, 76), (14, 1.0, 1.0, 74), (14, 2.0, 1.0, 72), (14, 3.0, 1.0, 69),
            (15, 0.0, 2.0, 67), (15, 2.0, 1.0, 69), (15, 3.0, 1.0, 72),
            (16, 0.0, 1.5, 81), (16, 1.5, 0.5, 79), (16, 2.0, 1.0, 76), (16, 3.0, 1.0, 79),
            (17, 0.0, 2.0, 81), (17, 2.0, 1.0, 79), (17, 3.0, 1.0, 76),
            (18, 0.0, 1.0, 74), (18, 1.0, 1.0, 76), (18, 2.0, 1.0, 72), (18, 3.0, 1.0, 69),
            (19, 0.0, 3.0, 69),
        ],
    }, stats)


def build_sunset_cruiser(stats: bool = False) -> np.ndarray:
    return render_synthwave({
        "name": "sunset-cruiser",
        "seed": 20260102,
        "bpm": 112,
        "bars": 20,
        "progression": [
            {"bass": 40, "pad": [52, 55, 59, 62], "arp": [64, 67, 71, 74]},  # Em7: E2 / E3 G3 B3 D4
            {"bass": 36, "pad": [48, 52, 55, 59], "arp": [60, 64, 67, 71]},  # Cmaj7
            {"bass": 43, "pad": [55, 59, 62, 66], "arp": [67, 71, 74, 78]},  # Gmaj7
            {"bass": 38, "pad": [50, 54, 57, 62], "arp": [62, 66, 69, 74]},  # D: D3 F#3 A3 D4
        ],
        "arp_pattern": [0, 2, 1, 3, 2, 0, 3, 1, 0, 2, 1, 3, 2, 3, 1, 2],
        "bass_pattern": [0, 0, 12, 0, 7, 0, 12, 7],
        "arp_shift": 0,
        "pad_gain": 0.53,
        "arp_gain": 0.34,
        "lead_gain": 0.43,
        "bass_gain": 0.34,
        "melody": [
            (12, 0.0, 1.0, 71), (12, 1.0, 1.0, 74), (12, 2.0, 1.5, 76), (12, 3.5, 0.5, 74),
            (13, 0.0, 2.0, 71), (13, 2.0, 1.0, 69), (13, 3.0, 1.0, 67),
            (14, 0.0, 1.0, 69), (14, 1.0, 1.0, 71), (14, 2.0, 1.0, 74), (14, 3.0, 1.0, 76),
            (15, 0.0, 1.5, 79), (15, 1.5, 0.5, 76), (15, 2.0, 2.0, 74),
            (16, 0.0, 1.0, 76), (16, 1.0, 1.0, 79), (16, 2.0, 1.5, 81), (16, 3.5, 0.5, 79),
            (17, 0.0, 2.0, 76), (17, 2.0, 1.0, 74), (17, 3.0, 1.0, 71),
            (18, 0.0, 1.0, 69), (18, 1.0, 1.0, 71), (18, 2.0, 1.0, 74), (18, 3.0, 1.0, 76),
            (19, 0.0, 3.0, 76),
        ],
    }, stats)


# --------------------------------------------------------------------------
# lofi song (Neon Rain)
# --------------------------------------------------------------------------

def build_neon_rain(stats: bool = False) -> np.ndarray:
    bpm = 78
    beat = 60.0 / bpm
    bar = beat * 4.0
    bars = 16
    total_sec = bars * bar + 2.8
    rng = np.random.default_rng(20260103)

    drums = Mixer(total_sec)
    bass = Mixer(total_sec)
    keys = Mixer(total_sec)
    pads = Mixer(total_sec)
    lead = Mixer(total_sec)
    texture = Mixer(total_sec)

    kick = make_kick(rng) * 0.8
    snare = make_snare(rng) * 0.65
    hat = make_hat(rng, False)

    progression = [
        {"bass": 38, "ep": [50, 53, 57, 60, 64]},  # Dm9
        {"bass": 46, "ep": [46, 50, 53, 57]},      # Bbmaj7
        {"bass": 41, "ep": [53, 57, 60, 64]},      # Fmaj7
        {"bass": 48, "ep": [48, 52, 55, 62]},      # Cadd9
    ]

    for bar_index in range(bars):
        chord = progression[bar_index % len(progression)]
        bar_start = bar_index * bar
        main = 4 <= bar_index < 14

        keys.add(bar_start, make_ep_chord(chord["ep"], bar * 0.98, gain=1.15))
        pads.add(bar_start, make_pad_chord([n for n in chord["ep"][1:]], bar * 1.12, gain=0.3))

        if main:
            root = chord["bass"]
            for pos, dur_beats, offset in ((0.0, 1.3, 0), (1.5, 0.85, 0), (2.5, 1.1, 7)):
                bass.add(bar_start + pos * beat,
                         make_soft_bass(hz(root + offset), dur_beats * beat, gain=0.9))

            drums.add(bar_start, kick, gain=0.85)
            drums.add(bar_start + 2.5 * beat, kick, gain=0.75)
            if bar_index % 2 == 1:
                drums.add(bar_start + 1.75 * beat, kick, gain=0.55)
            for b in (1, 3):
                drums.add(bar_start + b * beat, snare, gain=0.8)

        # swung 8th-note hats
        hat_gain = 0.42 if main else 0.26
        for step in range(8):
            swing = 0.16 * beat if step % 2 == 1 else 0.0
            t = bar_start + step * (bar / 8.0) + swing
            drums.add(t, hat, gain=hat_gain if step % 2 == 0 else hat_gain * 0.55, pan=0.25)
        for step in (3, 6):
            t = bar_start + step * (bar / 8.0) + 0.1 * beat
            drums.add(t, hat, gain=hat_gain * 0.4, pan=-0.3)

    keys.add((bars - 1) * bar, make_ep_chord(progression[-1]["ep"], bar * 1.6, gain=1.2))

    melody = [
        (4, 0.0, 1.5, 74), (4, 1.5, 1.5, 77), (4, 3.0, 1.0, 79),
        (5, 0.0, 2.0, 81), (5, 2.0, 1.0, 79), (5, 3.0, 1.0, 77),
        (6, 0.0, 1.5, 74), (6, 1.5, 1.5, 72), (6, 3.0, 1.0, 69),
        (7, 0.0, 3.0, 72), (7, 3.0, 1.0, 74),
        (8, 0.0, 1.5, 77), (8, 1.5, 1.5, 79), (8, 3.0, 1.0, 81),
        (9, 0.0, 2.0, 84), (9, 2.0, 1.0, 81), (9, 3.0, 1.0, 79),
        (10, 0.0, 1.5, 77), (10, 1.5, 1.5, 74), (10, 3.0, 1.0, 72),
        (11, 0.0, 3.0, 74),
        (12, 0.0, 2.0, 81), (12, 2.0, 2.0, 79),
        (13, 0.0, 2.0, 77), (13, 2.0, 2.0, 74),
        (14, 0.0, 3.0, 72), (14, 3.0, 1.0, 74),
        (15, 0.0, 4.0, 74),
    ]

    for bar_index, beat_pos, dur_beats, midi in melody:
        lead.add(bar_index * bar + beat_pos * beat,
                 make_bell(midi, dur_beats * beat + 0.4, gain=0.34), pan=0.08)

    # vinyl crackle + hiss
    n_total = texture.n
    crackle = np.zeros(n_total)
    count = int(total_sec * 26)
    positions = rng.integers(0, n_total, size=count)
    crackle[positions] = rng.uniform(-1.0, 1.0, size=count)
    crackle = bandpass(crackle, 1300.0, 5200.0, order=1)
    hiss = bandpass(rng.standard_normal(n_total), 1800.0, 6000.0, order=1) * 0.035
    texture.buf[:, 0] = crackle * 0.55 + hiss
    texture.buf[:, 1] = np.roll(crackle, 13) * 0.5 + np.roll(hiss, 7)

    lead_buf = with_delay(lead.buf, beat * 0.75, feedback=0.4, wet=0.38)
    keys_buf = with_delay(keys.buf, beat * 0.5, feedback=0.2, wet=0.12)
    pads_buf = pads.buf

    stems = {"drums": drums.buf, "bass": bass.buf, "keys": keys_buf, "pads": pads_buf, "lead": lead_buf, "texture": texture.buf}
    if stats:
        print("[neon-rain] stem RMS:", {k: round(float(np.sqrt(np.mean(v ** 2))), 5) for k, v in stems.items()})
    mix = (drums.buf * 1.45 + bass.buf * 0.36 + keys_buf * 0.85 + pads_buf * 0.7 +
           lead_buf * 1.15 + texture.buf * 0.7)
    return finish_mix(mix, fade_out=2.6)


# --------------------------------------------------------------------------
# encoding
# --------------------------------------------------------------------------

def write_mp3(filename: str, mix: np.ndarray, title: str, artist: str = "GOMAZING Demo",
              bitrate: int = 128) -> Path:
    pcm = (np.clip(mix, -1.0, 1.0) * 32767.0).astype("<i2")
    encoder = lameenc.Encoder()
    encoder.set_bit_rate(bitrate)
    encoder.set_in_sample_rate(SR)
    encoder.set_channels(2)
    encoder.set_quality(2)
    data = encoder.encode(pcm.tobytes()) + encoder.flush()
    path = OUT_DIR / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    try:
        tags = ID3(str(path))
    except ID3NoHeaderError:
        tags = ID3()
    tags.add(TIT2(encoding=3, text=title))
    tags.add(TPE1(encoding=3, text=artist))
    tags.add(TALB(encoding=3, text="GOMAZING Music Demo"))
    tags.save(str(path))
    print(f"{filename}: {len(data) / 1024.0:.0f} KB, {len(mix) / SR:.1f} s")
    return path


def main() -> int:
    stats = "--stats" in sys.argv
    jobs = [
        ("night-drive.mp3", build_night_drive, "Night Drive"),
        ("neon-rain.mp3", build_neon_rain, "Neon Rain"),
        ("sunset-cruiser.mp3", build_sunset_cruiser, "Sunset Cruiser"),
    ]
    for filename, builder, title in jobs:
        mix = builder(stats)
        write_mp3(filename, mix, title)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
