#!/usr/bin/env python3
"""Transcribe a video once with word timestamps.
Usage: transcribe.py <video> <outdir> [initial_prompt]
Writes words.json (word,start,end,prob), segments.json, transcript.txt (timestamped lines)."""
import json, os, subprocess, sys, time
from faster_whisper import WhisperModel

video, outdir = sys.argv[1], sys.argv[2]
prompt = sys.argv[3] if len(sys.argv) > 3 else None
model_name = os.environ.get("WHISPER_MODEL", "large-v3-turbo")
os.makedirs(outdir, exist_ok=True)
import numpy as np
# Light denoise copy for transcription only; cutting uses the original audio.
# Decoded with ffmpeg into memory (avoids PyAV version issues).
raw = subprocess.run(["ffmpeg", "-v", "error", "-i", video, "-vn", "-ac", "1", "-ar", "16000",
                      "-af", "highpass=f=80,afftdn=nf=-25", "-f", "f32le", "-"], capture_output=True, check=True).stdout
audio = np.frombuffer(raw, dtype=np.float32).copy()
t0 = time.time()
model = WhisperModel(model_name, device="cpu", compute_type="int8", cpu_threads=os.cpu_count())
segs, info = model.transcribe(audio, language="en", word_timestamps=True, vad_filter=True,
                              vad_parameters={"min_silence_duration_ms": 500, "threshold": 0.45},
                              beam_size=5, condition_on_previous_text=False, initial_prompt=prompt)
words, segments, lines = [], [], []
for s in segs:
    segments.append({"start": round(s.start, 3), "end": round(s.end, 3), "text": s.text.strip()})
    lines.append(f"[{s.start:7.2f}-{s.end:7.2f}] {s.text.strip()}")
    for w in s.words or []:
        words.append({"w": w.word.strip(), "s": round(w.start, 3), "e": round(w.end, 3), "p": round(w.probability, 3)})
    print(lines[-1], flush=True)
json.dump(words, open(os.path.join(outdir, "words.json"), "w"))
json.dump(segments, open(os.path.join(outdir, "segments.json"), "w"), indent=0)
open(os.path.join(outdir, "transcript.txt"), "w").write("\n".join(lines) + "\n")
print(f"done: {len(words)} words, {info.duration:.1f}s audio, {time.time()-t0:.0f}s", flush=True)
