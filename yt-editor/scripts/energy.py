#!/usr/bin/env python3
"""Loudness of the raw video's audio every 10 ms (dB, float16) -> energy.npy. Used to put cuts in real silence, not on Whisper's guesses.
Usage: energy.py <video> <out.npy>"""
import subprocess, sys
import numpy as np
raw = subprocess.run(["ffmpeg", "-v", "error", "-i", sys.argv[1], "-vn", "-ac", "1", "-ar", "16000", "-f", "f32le", "-"],
                     capture_output=True, check=True).stdout
a = np.frombuffer(raw, dtype=np.float32)
hop, win = 160, 400
n = max((len(a) - win) // hop + 1, 0)
idx = np.arange(win)[None, :] + hop * np.arange(n)[:, None]
rms = np.sqrt((a[idx] ** 2).mean(axis=1) + 1e-12)
db = (20 * np.log10(rms)).astype(np.float16)
np.save(sys.argv[2], db)
print(f"{n} frames ({n/100:.0f}s), median {np.median(db):.1f} dB, 10th pct {np.percentile(db,10):.1f} dB, 90th pct {np.percentile(db,90):.1f} dB")
