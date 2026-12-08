#!/usr/bin/env python3
"""Render an edit from a keep list.
Usage: render.py <video> <jobdir> <out.mov>
jobdir has keeps.json {"keeps": [[start,end],...], "captions": true} and words.json.
Hard video cuts, ~100 ms audio crossfades (A/V stays in sync), SDR 1080p,
-14 LUFS with limiter, static white captions with black outline."""
import json, os, re, subprocess, sys
video, job, out = sys.argv[1], sys.argv[2], sys.argv[3]
cfg = json.load(open(os.path.join(job, "keeps.json")))
keeps = [(float(a), float(b)) for a, b in cfg["keeps"]]
X = 0.05  # half crossfade
PREVIEW = os.environ.get("PREVIEW") == "1"
H = 720 if PREVIEW else 1080
work = os.path.join(os.environ.get("RUNNER_TEMP", "/tmp"), "work_" + os.path.basename(job.rstrip("/"))); os.makedirs(work, exist_ok=True)

def probe(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                        "stream=color_transfer,width,height:format=duration", "-of", "json", path],
                       capture_output=True, text=True, check=True)
    return json.loads(r.stdout)
info = probe(video); st = info["streams"][0]
dur = float(info["format"]["duration"])
hdr = st.get("color_transfer") in ("arib-std-b67", "smpte2084")
print("source", st, "dur", dur, "hdr", hdr, flush=True)

# 1. Cut. Boundaries snap to source frames. Video: one select pass (low memory).
# Audio: each segment padded by X and crossfaded 2X, so join k lands exactly on video join k.
r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=r_frame_rate",
                    "-of", "default=nw=1:nk=1", video], capture_output=True, text=True, check=True).stdout.split()[0].strip(",")
num, den = (r.split("/") + ["1"])[:2]; fps = float(num) / float(den)
keeps = [(round(s * fps) / fps, round(e * fps) / fps) for s, e in keeps]
keeps = [(s, e) for s, e in keeps if e - s > 0.1]
n = len(keeps)
wav = os.path.join(work, "audio.wav")
subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", video, "-vn", "-c:a", "pcm_s16le", "-ar", "48000", wav], check=True)
tonemap = ("zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,tonemap=hable:desat=0,"
           "zscale=t=bt709:m=bt709:r=tv,") if hdr else ""
scale = f"scale='if(gt(iw,ih),-2,{H})':'if(gt(iw,ih),{H},-2)':flags=lanczos,"
sel = "+".join(f"gte(t,{s - 0.5/fps:.4f})*lt(t,{e - 0.5/fps:.4f})" for s, e in keeps)
g = [f"[0:v]select='{sel}',setpts=N/({fps:.6f}*TB),{scale}{tonemap}format=yuv420p[vout]"]
inputs = ["-i", video]
for i, (s, e) in enumerate(keeps):
    a0 = s - X if i > 0 else s; a1 = min(e + X, dur) if i < n - 1 else e
    inputs += ["-ss", f"{max(a0,0):.4f}", "-t", f"{a1-max(a0,0):.4f}", "-i", wav]
prev = "1:a"
for i in range(1, n):
    lab = "aout" if i == n - 1 else f"ax{i}"
    g.append(f"[{prev}][{i+1}:a]acrossfade=d={2*X}:c1=tri:c2=tri[{lab}]"); prev = lab
if n == 1: g.append("[1:a]anull[aout]")
open(os.path.join(work, "graph.txt"), "w").write(";\n".join(g))
cut = os.path.join(work, "cut.mkv")
subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-stats"] + inputs +
               ["-filter_complex_script", os.path.join(work, "graph.txt"), "-map", "[vout]", "-map", "[aout]",
                "-fps_mode", "passthrough", "-c:v", "libx264", "-preset", "veryfast", "-crf", "16",
                "-c:a", "pcm_s16le", "-ar", "48000", cut], check=True)

# 2. Captions: remap words into edit time, group into short static phrases.
def remap(t):
    acc = 0.0
    for s, e in keeps:
        if s <= t <= e: return acc + (t - s)
        acc += e - s
    return None
words = json.load(open(os.path.join(job, "words.json")))
ew = []
for w in words:
    s, e = remap(w["s"]), remap(w["e"])
    if s is not None and e is not None and e > s: ew.append((s, e, w["w"]))
groups, cur = [], []
for s, e, t in ew:
    if cur and (len(" ".join(x[2] for x in cur + [(s, e, t)])) > 34 or s - cur[-1][1] > 0.6 or len(cur) >= 7):
        groups.append(cur); cur = []
    cur.append((s, e, t))
    if re.search(r"[.?!]$", t): groups.append(cur); cur = []
if cur: groups.append(cur)
def ts(x):
    h = int(x // 3600); m = int(x % 3600 // 60); s = x % 60
    return f"{h}:{m:02d}:{s:05.2f}"
srt, ass = [], []
for k, gr in enumerate(groups):
    s = gr[0][0]; e = max(gr[-1][1] + 0.15, s + 0.6)
    if k + 1 < len(groups): e = min(e, groups[k + 1][0][0])
    txt = " ".join(x[2] for x in gr)
    ass.append(f"Dialogue: 0,{ts(s)},{ts(e)},Cap,,0,0,0,,{txt}")
    srt.append(f"{k+1}\n{ts(s).replace('.',',')}0 --> {ts(e).replace('.',',')}0\n{txt}\n")
open(out.rsplit(".", 1)[0] + ".srt", "w").write("\n".join(srt))
assf = os.path.join(work, "caps.ass")
open(assf, "w").write("""[Script Info]
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,Inter,60,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,4,0,2,80,80,90,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
""" + "\n".join(ass) + "\n")

# 3. Loudness: measure, then gain to -14 LUFS with a limiter.
r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", cut, "-vn", "-af", "ebur128=peak=true", "-f", "null", "-"],
                   capture_output=True, text=True).stderr
I = float(re.findall(r"I:\s+(-?[\d.]+) LUFS", r)[-1]); gain = -14.0 - I + 0.3
print(f"measured {I} LUFS, gain {gain:.2f} dB", flush=True)
vf = f"subtitles={assf}" if cfg.get("captions", True) else "null"
subprocess.run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-stats", "-i", cut, "-vf", vf,
                "-af", f"volume={gain:.2f}dB,alimiter=limit=0.84:attack=3:release=40:level=0",
                "-c:v", "libx264", "-preset", "veryfast" if PREVIEW else "medium", "-crf", "26" if PREVIEW else "20", "-pix_fmt", "yuv420p",
                "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
                "-c:a", "aac", "-b:a", "256k", "-ar", "48000", "-movflags", "+faststart", out], check=True)

# 4. Checks.
r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", out, "-vf", "blackdetect=d=0.5:pix_th=0.08",
                    "-af", "ebur128=peak=true", "-f", "null", "-"], capture_output=True, text=True).stderr
I2 = re.findall(r"I:\s+(-?[\d.]+) LUFS", r)[-1]; TP = re.findall(r"Peak:\s+(-?[\d.]+) dBFS", r)[-1]
blacks = re.findall(r"black_start:([\d.]+)", r)
odur = float(probe(out)["format"]["duration"])
report = f"length {odur:.1f}s (source {dur:.1f}s, {len(keeps)} segments) | loudness {I2} LUFS, true peak {TP} dBFS | black frames: {blacks or 'none'}"
print(report, flush=True)
open(os.path.join(job, "report.txt"), "w").write(report + "\n")
