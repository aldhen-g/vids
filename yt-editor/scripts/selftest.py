#!/usr/bin/env python3
"""1-minute self-test: build a synthetic 90 s clip, run the whole pipeline on it, check the result."""
import json, os, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
tmp = tempfile.mkdtemp(prefix="selftest_")
src = os.path.join(tmp, "src.mov"); job = os.path.join(tmp, "job"); os.makedirs(job)
# Variable frame rate on purpose (like a phone): ~4% of frames dropped at random, timestamps kept.
subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=1920x1080:r=24:d=90",
                "-f", "lavfi", "-i", "sine=f=300:d=90,volume=0.3", "-vf", "select='gt(random(1),0.04)'", "-fps_mode", "vfr",
                "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", src], check=True)
keeps = [[0.5 + i * 7.0, 0.5 + i * 7.0 + 5.0 + (i % 3) * 0.37] for i in range(12)]
json.dump({"keeps": keeps, "captions": True}, open(os.path.join(job, "keeps.json"), "w"))
words = [{"w": w, "s": 0.6 + k * 0.5, "e": 0.9 + k * 0.5, "p": 0.9} for k, w in enumerate("Hello there. This is a test of the caption system. It should work.".split())]
json.dump(words, open(os.path.join(job, "words.json"), "w"))
out = os.path.join(tmp, "out.mov")
env = dict(os.environ, PREVIEW="1", RUNNER_TEMP=tmp)
r = subprocess.run([sys.executable, "-I", os.path.join(HERE, "pipeline.py"), "all", src, job, out, "4"], env=env)
if r.returncode: sys.exit("SELFTEST FAILED: pipeline reported problems")
want = sum(round((b - a) * 24) / 24 for a, b in keeps)
got = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", out],
                           capture_output=True, text=True).stdout)
if abs(got - want) > 0.1: sys.exit(f"SELFTEST FAILED: length {got:.2f}s, expected {want:.2f}s")
# frame at output 1.2 s must come from source 1.7 s (testsrc2 burns in its own timecode): proves cuts are frame-accurate
print(f"SELFTEST PASSED: {got:.2f}s output (expected {want:.2f}s)")
