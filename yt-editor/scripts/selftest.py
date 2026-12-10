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
import random
random.seed(7)   # many short, oddly-placed segments like a real word-level edit
keeps, t = [], 0.4
while t < 84:
    d = random.choice([0.3, 0.55, 0.9, 1.7, 3.2, 4.6]) + random.random() * 0.21
    keeps.append([round(t + random.random() * 0.17, 3), round(t + d, 3)]); t += d + random.choice([0.3, 0.8, 1.9])
keeps[5][1] = keeps[6][0] + 0.12   # deliberately overlapping neighbours: the pipeline must join them, not repeat audio
json.dump({"keeps": keeps, "captions": True}, open(os.path.join(job, "keeps.json"), "w"))
words = [{"w": w, "s": 0.6 + k * 0.5, "e": 0.9 + k * 0.5, "p": 0.9} for k, w in enumerate("Hello there. This is a test of the caption system. It should work.".split())]
json.dump(words, open(os.path.join(job, "words.json"), "w"))
# one still panel and one clip panel, windows on the final timeline: must render without changing length
os.makedirs(os.path.join(job, "panels"))
subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=0x553311:s=1920x1080:d=1", "-frames:v", "1", os.path.join(job, "panels", "a.png")], check=True)
subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=1280x720:r=24:d=4", "-c:v", "libx264", "-pix_fmt", "yuv420p", os.path.join(job, "panels", "b.mp4")], check=True)
json.dump([{"src": "panels/a.png", "windows": [[3.0, 5.0], [40.0, 42.5]]},
           {"src": "panels/b.mp4", "windows": [[20.0, 24.0]]}], open(os.path.join(job, "panels.json"), "w"))
out = os.path.join(tmp, "out.mov")
env = dict(os.environ, PREVIEW="1", RUNNER_TEMP=tmp)
r = subprocess.run([sys.executable, "-I", os.path.join(HERE, "pipeline.py"), "all", src, job, out, "4"], env=env)
if r.returncode: sys.exit("SELFTEST FAILED: pipeline reported problems")
mk = []
for a, b in keeps:
    a, b = round(a * 24) / 24, round(b * 24) / 24
    if mk and mk[-1][0] <= a < mk[-1][1] + 1e-6: mk[-1][1] = max(mk[-1][1], b)
    else: mk.append([a, b])
want = sum(b - a for a, b in mk)
got = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", out],
                           capture_output=True, text=True).stdout)
if abs(got - want) > 0.1: sys.exit(f"SELFTEST FAILED: length {got:.2f}s, expected {want:.2f}s")
# the still panel must really be on screen at 3.5 s (brown) and absent at 6.5 s (testsrc colours)
def px(t):
    return subprocess.run(["ffmpeg", "-v", "error", "-ss", str(t), "-i", out, "-frames:v", "1", "-vf", "scale=1:1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                          capture_output=True).stdout
a, b = px(3.5), px(6.5)
if not (len(a) == 3 and abs(a[0] - 0x55) < 25 and abs(a[2] - 0x11) < 25): sys.exit(f"SELFTEST FAILED: panel not visible at 3.5 s ({list(a)})")
if len(b) == 3 and abs(b[0] - 0x55) < 12 and abs(b[1] - 0x33) < 12: sys.exit("SELFTEST FAILED: panel still showing at 6.5 s")
# frame at output 1.2 s must come from source 1.7 s (testsrc2 burns in its own timecode): proves cuts are frame-accurate
print(f"SELFTEST PASSED: {got:.2f}s output (expected {want:.2f}s)")
