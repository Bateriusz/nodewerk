#!/usr/bin/env python3
"""Measure signal/cue landmarks of the pinned mixed reference; no audio output."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import subprocess


SHA256 = "cb4e8d108d9c4722140bb9edf5efe7c5d3c6936798c114feb463e348d2aba8d7"
SIZE = 5476351
TEMPO = 140
BOUNDARIES = (0, 32, 48, 64, 96, 128, 160, 192, 224, 240, 256, 272, 288, 304, 312,
              328, 344, 360, 376, 392, 408, 424, 440, 456, 472, 488, 500, 504)


def scan(path: Path):
    # These are optional reference-analysis tools, not runtime/export dependencies.
    import numpy as np
    from scipy import signal

    with path.open("rb") as stream:
        data = stream.read(SIZE + 1)
    if len(data) != SIZE or hashlib.sha256(data).hexdigest() != SHA256:
        raise ValueError("not the pinned edited 'sopho' reference recording")
    rate = 22050
    raw = subprocess.check_output(
        ["ffmpeg", "-v", "error", "-f", "ogg", "-protocol_whitelist", "pipe", "-i", "pipe:0",
         "-f", "f32le", "-ac", "2", "-ar", str(rate), "pipe:1"],
        input=data, timeout=60,
    )
    pcm = np.frombuffer(raw, dtype="<f4").reshape(-1, 2)
    if np.any(~np.isfinite(pcm)):
        raise ValueError("nonfinite reference decode")
    hop = 111
    hz, time, spectrum = signal.stft(pcm.mean(axis=1), fs=rate, window="hann",
                                     nperseg=1024, noverlap=1024-hop)
    edge = (30, 140, 600, 2800, 11025)
    power = abs(spectrum)**2
    bands = np.column_stack([np.sum(power[(hz > lo) & (hz <= hi)], axis=0)
                             for lo, hi in zip(edge, edge[1:])])
    scaled = np.log1p(bands / np.maximum(np.median(bands, axis=0), 1e-10))
    flux = np.maximum(scaled[1:] - scaled[:-1], 0)
    beat = 60 / TEMPO
    phases = np.arange(0, beat, .002)
    landmarks = []
    for lo, hi, series in zip(edge, edge[1:], flux.T):
        centered = series - series.mean()
        n = len(series)
        corr = signal.correlate(centered, centered, method="fft")[n-1:]
        peaks = (i for i in signal.find_peaks(corr)[0] if rate/hop*60/175 < i < rate/hop*60/100)
        values = sorted(((float(corr[i]/corr[0]), rate/hop*60/i) for i in peaks), reverse=True)[:3]
        onset = [np.mean(np.interp(np.arange(32, 470)*beat+p, time[1:], series)) for p in phases]
        landmarks.append({"band_hz": [lo, hi], "bpm_and_correlation": [[round(bpm, 2), round(r, 4)]
                                                                        for r, bpm in values],
                          "nominal_beat_phase_s": float(phases[np.argmax(onset)])})
    measurements = []
    for start, end in zip(BOUNDARIES, BOUNDARIES[1:]):
        left, right = round(start*beat*rate), round(end*beat*rate)
        wave = pcm[left:right]
        rms = np.mean(np.sqrt(np.mean(wave**2, axis=0)))
        measurements.append({"start_beat":start, "end_beat":end, "stereo_rms_dbfs":round(20*np.log10(rms).item(), 1)})
    return {"reference_sha256": SHA256, "analysis_rate_hz": rate, "fft_size": 1024, "hop_samples": hop,
            "nominal_bpm": TEMPO, "decoded_samples": len(pcm), "bands": landmarks, "sections": measurements}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("edited_ogg", type=Path)
    args = parser.parse_args()
    print(json.dumps(scan(args.edited_ogg), indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
