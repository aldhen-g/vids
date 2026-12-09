#!/usr/bin/env python3
"""Edit pipeline, split into stages so they can run in parallel.

  plan      <job> <nchunks> <outdir> [--fps F --dur D]   keeps.json + words.json -> plan.json, per-chunk captions, .srt
  audio     <video> <outdir>                             crossfaded audio, -14 LUFS, limiter -> audio.m4a
  video     <video> <outdir> <chunk>                     one chunk of picture (cuts + burned captions) -> chunk_N.mp4
  assemble  <outdir> <out.mov>                           join chunks + audio, run checks -> out.mov, report.txt
  all       <video> <job> <out.mov> [nchunks]            run everything locally (chunks in parallel)

Env: PREVIEW=1 -> 720p fast encode. Hard video cuts, 100 ms audio crossfades, static white captions."""
import json, os, re, subprocess, sys, shutil
from concurrent.futures import ThreadPoolExecutor

X = 0.05                                   # half of the audio crossfade
PREVIEW = os.environ.get("PREVIEW") == "1"
H = 480 if PREVIEW else 1080   # preview = very small phone-friendly file

def run(cmd, **kw):
    return subprocess.run(cmd, check=True, **kw)

def ff(*args):
    run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-nostats", *args])

def probe(video):
    j = json.loads(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
        "stream=r_frame_rate,avg_frame_rate,width,height:format=duration", "-of", "json", video],
        capture_output=True, text=True, check=True).stdout)
    n, d = j["streams"][0]["r_frame_rate"].split("/")
    return float(n) / float(d), float(j["format"]["duration"])

def ts(x):
    return f"{int(x//3600)}:{int(x%3600//60):02d}:{x%60:05.2f}"

# ---------------------------------------------------------------- plan
PHRASES = [  # normalised words -> display text (Whisper mishears these; this is the vocabulary of this channel)
    (("pre", "vatican", "2"), "pre-Vatican II"), (("pre", "vatican", "ii"), "pre-Vatican II"), (("pre", "vatican", "too"), "pre-Vatican II"),
    (("vatican", "ii"), "Vatican II"), (("vatican", "2"), "Vatican II"), (("vatican", "two"), "Vatican II"), (("vatican", "too"), "Vatican II"),
    (("novice", "ordo"), "Novus Ordo"), (("novice", "order"), "Novus Ordo"), (("novus", "ordo"), "Novus Ordo"), (("vetus", "ordo"), "Vetus Ordo"),
    (("traditional", "latin", "mass"), "Traditional Latin Mass"), (("latin", "mass"), "Latin Mass"), (("sunday", "mass"), "Sunday Mass"),
    (("holy", "faith"), "Holy Face"), (("holy", "face"), "Holy Face"), (("pope", "leo", "the", "14th"), "Pope Leo XIV"),
    (("pius", "the", "fifth"), "Pius V"), (("paul", "the", "sixth"), "Paul VI"), (("paul", "vi"), "Paul VI"), (("imago", "dei"), "Imago Dei"),
    (("tlm",), "TLM"), (("veronica",), "Veronica"), (("tridentine",), "Tridentine"), (("catholicism",), "Catholicism"),
    (("catholic",), "Catholic"), (("god",), "God"), (("jesus",), "Jesus"), (("christ",), "Christ"), (("christic",), "Christic"),
    (("bible",), "Bible"), (("i",), "I"), (("i'm",), "I'm"), (("i've",), "I've"), (("i'll",), "I'll"), (("i'd",), "I'd"),
]
_n = lambda t: re.sub(r"[^a-z0-9']", "", t.lower())

def fix_words(ew):
    out, i = [], 0
    while i < len(ew):
        for pat, disp in sorted(PHRASES, key=lambda x: -len(x[0])):
            L = len(pat)
            if i + L <= len(ew) and tuple(_n(ew[i + k][2]) for k in range(L)) == pat:
                tail = re.search(r"[.,?!]+$", ew[i + L - 1][2]); txt = disp + (tail.group(0) if tail else "")
                out.append((ew[i][0], ew[i + L - 1][1], txt)); i += L; break
        else:
            out.append(ew[i]); i += 1
    return out

def captions(keeps, words):
    def remap(t):
        if keeps is None: return t          # words already on the final timeline (transcribed from the finished cut)
        acc = 0.0
        for s, e in keeps:
            if s <= t <= e: return acc + (t - s)
            acc += e - s
    ew = []
    for w in words:
        s, e = remap(w["s"]), remap(w["e"])
        if s is not None and e is not None and e > s: ew.append((s, e, w["w"]))
    ew = fix_words(ew)
    groups, cur = [], []
    for s, e, t in ew:
        if cur and (len(" ".join(x[2] for x in cur + [(s, e, t)])) > 34 or s - cur[-1][1] > 0.6 or len(cur) >= 7):
            groups.append(cur); cur = []
        cur.append((s, e, t))
        if re.search(r"[.?!]$", t): groups.append(cur); cur = []
    if cur: groups.append(cur)
    out, prev_end = [], True
    for k, gr in enumerate(groups):
        s = gr[0][0]; e = max(gr[-1][1] + 0.15, s + 0.6)
        if k + 1 < len(groups): e = min(e, groups[k + 1][0][0])
        txt = " ".join(x[2] for x in gr)
        if prev_end: txt = txt[:1].upper() + txt[1:]
        prev_end = bool(re.search(r"[.?!]$", txt))
        out.append((s, e, txt))
    return out

ASS_HEAD = """[Script Info]
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080
WrapStyle: 0

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,Inter,60,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,-1,0,0,0,100,100,0,0,1,4,0,2,80,80,90,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""

srt_t = lambda x: ts(x).replace(".", ",") + "0"
ass_t = lambda x: ts(x)

def cmd_plan(job, nchunks, outdir, fps=None, dur=None):
    os.makedirs(outdir, exist_ok=True)
    cfg = json.load(open(os.path.join(job, "keeps.json")))
    words = json.load(open(os.path.join(job, "words.json")))
    if fps is None:
        pj = json.load(open(os.path.join(job, "probe.json")))
        n, d = pj["streams"][0]["r_frame_rate"].split("/"); fps = float(n) / float(d)
        dur = float(pj["format"]["duration"])
    keeps = [(round(float(a) * fps) / fps, round(float(b) * fps) / fps) for a, b in cfg["keeps"]]
    keeps = [(s, e) for s, e in keeps if e - s > 0.1]
    merged = []                                  # overlapping neighbours would repeat audio and lose frames: join them
    for s, e in keeps:
        if merged and merged[-1][0] <= s < merged[-1][1] + 1e-6: merged[-1] = (merged[-1][0], max(merged[-1][1], e))
        else: merged.append((s, e))
    keeps = merged
    total = sum(e - s for s, e in keeps)
    nchunks = max(1, min(nchunks, len(keeps)))
    chunks, i0, acc = [], 0, 0.0
    for c in range(nchunks):
        target = total * (c + 1) / nchunks
        i1 = i0
        while i1 < len(keeps) and (c == nchunks - 1 or acc + (keeps[i1][1] - keeps[i1][0]) / 2 < target):
            acc += keeps[i1][1] - keeps[i1][0]; i1 += 1
        if i1 == i0 and i0 < len(keeps): acc += keeps[i0][1] - keeps[i0][0]; i1 = i0 + 1
        if i1 > i0:
            chunks.append({"id": len(chunks), "i0": i0, "i1": i1,
                           "out_start": sum(e - s for s, e in keeps[:i0]),
                           "out_dur": sum(e - s for s, e in keeps[i0:i1])})
        i0 = i1
    pj = os.path.join(job, "panels.json")
    panels = json.load(open(pj)) if os.path.exists(pj) else []
    plan = {"fps": fps, "dur": dur, "keeps": keeps, "chunks": chunks, "total": total, "captions": cfg.get("captions", True),
            "panels": panels, "job": job}
    json.dump(plan, open(os.path.join(outdir, "plan.json"), "w"))
    audit(keeps, words, outdir)
    caps = captions(keeps, words) if plan["captions"] else []
    with open(os.path.join(outdir, "captions.srt"), "w") as f:
        for k, (s, e, t) in enumerate(caps):
            f.write(f"{k+1}\n{ts(s).replace('.', ',')}0 --> {ts(e).replace('.', ',')}0\n{t}\n\n")
    for ch in chunks:
        a, b = ch["out_start"], ch["out_start"] + ch["out_dur"]
        ev = [f"Dialogue: 0,{ts(max(s,a)-a)},{ts(min(e,b)-a)},Cap,,0,0,0,,{t}" for s, e, t in caps if e > a and s < b]
        open(os.path.join(outdir, f"chunk_{ch['id']}.ass"), "w").write(ASS_HEAD + "\n".join(ev) + "\n")
    print(f"plan: {len(keeps)} segments, {total:.1f}s, {len(chunks)} chunks, {len(caps)} captions", flush=True)

# ---------------------------------------------------------------- audit (instant, no speech recognition needed)
def audit(keeps, words, outdir):
    """Check the cut list against the word timings: cut inside a word, doubled word across a join, slivers, pause lengths."""
    norm = lambda t: re.sub(r"[^a-z0-9']", "", t.lower())
    notes, tails, heads = [], [], []
    for i, (s, e) in enumerate(keeps):
        for w in words:
            if w["s"] + 0.08 < s < w["e"] - 0.08: notes.append(f"CUT INSIDE WORD at {ts(s)}: start of piece {i} cuts '{w['w']}'")
            if w["s"] + 0.08 < e < w["e"] - 0.08: notes.append(f"CUT INSIDE WORD at {ts(e)}: end of piece {i} cuts '{w['w']}'")
        if e - s < 1.0: notes.append(f"sliver {e-s:.2f}s at {ts(s)} (piece {i})")
        inside = [w for w in words if w["s"] >= s - 0.02 and w["e"] <= e + 0.02]
        if inside:
            tails.append(e - inside[-1]["e"]); heads.append(inside[0]["s"] - s)
            if i + 1 < len(keeps):
                nxt = [w for w in words if w["s"] >= keeps[i+1][0] - 0.02 and w["e"] <= keeps[i+1][1] + 0.02]
                if nxt and norm(nxt[0]["w"]) == norm(inside[-1]["w"]) and norm(nxt[0]["w"]):
                    notes.append(f"DOUBLED WORD '{inside[-1]['w']}' across join at {ts(e)}")
    st = lambda a: f"min {min(a):.2f}s avg {sum(a)/len(a):.2f}s" if a else "n/a"
    head = f"audit: {len(keeps)} pieces; air after last word {st(tails)}; air before first word {st(heads)}; {len(notes)} warnings"
    open(os.path.join(outdir, "audit.txt"), "w").write(head + "\n" + "\n".join(notes) + "\n")
    print(head, flush=True)
    for n in notes[:25]: print("  " + n, flush=True)

# ---------------------------------------------------------------- audio
def cmd_audio(video, outdir):
    plan = json.load(open(os.path.join(outdir, "plan.json"))); keeps = plan["keeps"]; dur = plan["dur"]; n = len(keeps)
    wav = os.path.join(outdir, "src.wav")
    ff("-i", video, "-vn", "-c:a", "pcm_s16le", "-ar", "48000", wav)
    inputs, g = [], []
    for i, (s, e) in enumerate(keeps):
        a0 = s - X if i > 0 else s; a1 = min(e + X, dur) if i < n - 1 else e
        a0 = max(a0, 0); inputs += ["-ss", f"{a0:.4f}", "-t", f"{a1-a0:.4f}", "-i", wav]
    prev = "0:a"
    for i in range(1, n):
        lab = "aout" if i == n - 1 else f"ax{i}"
        g.append(f"[{prev}][{i}:a]acrossfade=d={2*X}:c1=tri:c2=tri[{lab}]"); prev = lab
    if n == 1: g.append("[0:a]anull[aout]")
    gf = os.path.join(outdir, "audio_graph.txt"); open(gf, "w").write(";\n".join(g))
    prog = os.path.join(outdir, "prog.wav")
    ff(*inputs, "-filter_complex_script", gf, "-map", "[aout]", "-c:a", "pcm_s16le", prog)
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", prog, "-af", "ebur128=peak=true", "-f", "null", "-"],
                       capture_output=True, text=True).stderr
    I = float(re.findall(r"I:\s+(-?[\d.]+) LUFS", r)[-1]); gain = -14.0 - I + 0.3
    ff("-i", prog, "-af", f"volume={gain:.2f}dB,alimiter=limit={0.55 if PREVIEW else 0.84}:attack=3:release=40:level=0",
       "-c:a", "aac", "-b:a", "56k" if PREVIEW else "256k", *(["-ac", "1"] if PREVIEW else []), "-ar", "48000", os.path.join(outdir, "audio.m4a"))
    os.remove(wav); os.remove(prog)
    print(f"audio: measured {I} LUFS, gain {gain:.2f} dB", flush=True)

# ---------------------------------------------------------------- video chunk
def cmd_video(video, outdir, cid):
    plan = json.load(open(os.path.join(outdir, "plan.json"))); fps = plan["fps"]
    ch = plan["chunks"][int(cid)]; keeps = plan["keeps"][ch["i0"]:ch["i1"]]
    seek = max(keeps[0][0] - 1.0, 0.0); span = keeps[-1][1] - seek + 0.5
    half = 0.5 / fps
    sel = "+".join(f"gte(t,{s-seek-half:.4f})*lt(t,{e-seek-half:.4f})" for s, e in keeps)
    scale = f"scale='if(gt(iw,ih),-2,{H})':'if(gt(iw,ih),{H},-2)':flags=lanczos"
    ass = os.path.join(outdir, f"chunk_{cid}.ass")
    # fps first: phone video is variable frame rate; this makes it constant so frame count = time * fps (no drift)
    vf = f"fps={fps:.6f}:round=near,select='{sel}',setpts=N/({fps:.6f}*TB),{scale},format=yuv420p"
    # captions are NOT burned here: they are built from the transcript of the finished cut and burned in assemble
    # Panels: full-frame images/clips swapped in on hard cuts, windows given on the FINAL timeline (jobs/<job>/panels.json).
    a_out, b_out = ch["out_start"], ch["out_start"] + ch["out_dur"]
    pin, graph, last, k = [], [f"[0:v]{vf}[b0]"], "b0", 1
    for pn in plan.get("panels", []):
        wins = [(max(a, a_out) - a_out, min(b, b_out) - a_out) for a, b in pn["windows"] if b > a_out and a < b_out]
        if not wins: continue
        src = os.path.join(plan["job"], pn["src"]); first = min(a for a, b in wins)
        if src.lower().endswith((".png", ".jpg", ".jpeg")):
            pin += ["-loop", "1", "-framerate", f"{fps:.6f}", "-t", f"{b_out-a_out+0.5:.3f}", "-i", src]; shift = 0
        else:
            pin += ["-i", src]; shift = pn.get("start", min(a for a, b in pn["windows"])) - a_out   # clip starts at its first window
        en = "+".join(f"between(t,{a:.4f},{b:.4f})" for a, b in wins)
        graph.append(f"[{k}:v]scale=-2:{H}:flags=lanczos,format=yuv420p,setpts=PTS+({shift:.4f})/TB[q{k}]")
        graph.append(f"[{last}][q{k}]overlay=0:0:enable='{en}':eof_action=pass[b{k}]"); last = f"b{k}"; k += 1
    graph.append(f"[{last}]null[v]")
    gf = os.path.join(outdir, f"vgraph_{cid}.txt"); open(gf, "w").write(";\n".join(graph))
    out = os.path.join(outdir, f"chunk_{cid}.mp4")
    ff("-ss", f"{seek:.4f}", "-t", f"{span:.4f}", "-i", video, *pin, "-filter_complex_script", gf, "-map", "[v]", "-an",
       "-fps_mode", "passthrough", "-c:v", "libx264", "-preset", "veryfast" if PREVIEW else "faster",
       "-crf", "34" if PREVIEW else "19", *(["-maxrate", "300k", "-bufsize", "600k"] if PREVIEW else []), "-pix_fmt", "yuv420p", "-g", "48", "-bf", "2",
       "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", out)
    n = int(subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-select_streams", "v:0", "-show_entries",
                            "stream=nb_read_frames", "-of", "default=nw=1:nk=1", out], capture_output=True, text=True).stdout.split()[0])
    want = sum(round((e - s) * fps) for s, e in keeps)
    print(f"chunk {cid}: {n} frames (expected {want})", flush=True)
    json.dump({"frames": n, "expected": want}, open(os.path.join(outdir, f"chunk_{cid}.json"), "w"))

# ---------------------------------------------------------------- assemble + checks
def dur_of(path):
    return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", path],
                                capture_output=True, text=True, check=True).stdout)

def cmd_assemble(outdir, out):
    plan = json.load(open(os.path.join(outdir, "plan.json")))
    lst = os.path.join(outdir, "list.txt")
    open(lst, "w").write("".join(f"file '{os.path.abspath(os.path.join(outdir, f'chunk_{c['id']}.mp4'))}'\n" for c in plan["chunks"]))
    ff("-f", "concat", "-safe", "0", "-i", lst, "-i", os.path.join(outdir, "audio.m4a"), "-map", "0:v", "-map", "1:a",
       "-c", "copy", "-movflags", "+faststart", out)
    vw = os.path.join(outdir, "words.json")
    if os.path.exists(vw):                                   # always write an .srt from the transcript of the finished cut
        caps = captions(None, json.load(open(vw)))
        with open(os.path.join(outdir, "captions.srt"), "w") as f:
            for n, (a, b, t) in enumerate(caps, 1): f.write(f"{n}\n{srt_t(a)} --> {srt_t(b)}\n{t}\n\n")
    if plan["captions"] and os.path.exists(vw):               # burn only if asked for
        ev = [f"Dialogue: 0,{ass_t(a)},{ass_t(b)},Cap,,0,0,0,,{t.replace(chr(10), ' ')}" for a, b, t in caps]
        assf = os.path.join(outdir, "final.ass")
        open(assf, "w").write(ASS_HEAD + "\n".join(ev) + "\n")
        tmp = out + ".nocap.mov"; os.replace(out, tmp)
        ff("-i", tmp, "-vf", f"subtitles={assf}", "-c:v", "libx264", "-preset", "veryfast" if PREVIEW else "medium",
           "-crf", "34" if PREVIEW else "19", *(["-maxrate", "300k", "-bufsize", "600k"] if PREVIEW else []),
           "-pix_fmt", "yuv420p", "-c:a", "copy", "-movflags", "+faststart", out)
        os.remove(tmp)
    shutil.copy(os.path.join(outdir, "captions.srt"), out.rsplit(".", 1)[0] + ".srt")
    vd = float(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=duration",
                               "-of", "default=nw=1:nk=1", out], capture_output=True, text=True).stdout.split()[0])
    ad = float(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=duration",
                               "-of", "default=nw=1:nk=1", out], capture_output=True, text=True).stdout.split()[0])
    r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", out, "-vf", "scale=-2:360,blackdetect=d=0.5:pix_th=0.08",
                        "-af", "ebur128=peak=true", "-f", "null", "-"], capture_output=True, text=True).stderr
    I = re.findall(r"I:\s+(-?[\d.]+) LUFS", r)[-1]; TP = re.findall(r"Peak:\s+(-?[\d.]+) dBFS", r)[-1]
    blacks = re.findall(r"black_start:([\d.]+)", r)
    frames = sum(json.load(open(os.path.join(outdir, f"chunk_{c['id']}.json")))["frames"] for c in plan["chunks"])
    want = sum(json.load(open(os.path.join(outdir, f"chunk_{c['id']}.json")))["expected"] for c in plan["chunks"])
    problems = []
    if abs(vd - ad) > 0.1: problems.append(f"A/V length differs by {vd-ad:+.2f}s")
    if abs(frames - want) > 2: problems.append(f"frame count {frames} vs expected {want}")
    if blacks: problems.append(f"black frames at {blacks}")
    if not (-17.0 if PREVIEW else -15.5) < float(I) < -12.5: problems.append(f"loudness {I} LUFS")
    rep = (f"length {dur_of(out):.1f}s from {plan['dur']:.1f}s source, {len(plan['keeps'])} segments, {len(plan['chunks'])} chunks | "
           f"loudness {I} LUFS, true peak {TP} dBFS | A/V length diff {vd-ad:+.3f}s | frames {frames}/{want} | "
           f"black frames: {blacks or 'none'} | {'PROBLEMS: ' + '; '.join(problems) if problems else 'all checks passed'}")
    ap = os.path.join(outdir, "audit.txt")
    if os.path.exists(ap): rep += "\n" + open(ap).read().strip()
    print(rep, flush=True); open(os.path.join(outdir, "report.txt"), "w").write(rep + "\n")
    if problems: sys.exit(3)

# ---------------------------------------------------------------- local driver
def cmd_all(video, job, out, nchunks=4):
    outdir = os.path.join(os.environ.get("RUNNER_TEMP", "/tmp"), "pipe_" + os.path.basename(job.rstrip("/")))
    shutil.rmtree(outdir, ignore_errors=True)
    fps, dur = probe(video)
    cmd_plan(job, nchunks, outdir, fps, dur)
    plan = json.load(open(os.path.join(outdir, "plan.json")))
    with ThreadPoolExecutor(len(plan["chunks"]) + 1) as ex:
        fs = [ex.submit(cmd_audio, video, outdir)] + [ex.submit(cmd_video, video, outdir, c["id"]) for c in plan["chunks"]]
        for f in fs: f.result()
    cmd_assemble(outdir, out)

if __name__ == "__main__":
    a = sys.argv[1:]
    if a[0] == "plan":
        kw = {}
        if "--fps" in a: kw = {"fps": float(a[a.index("--fps") + 1]), "dur": float(a[a.index("--dur") + 1])}
        cmd_plan(a[1], int(a[2]), a[3], **kw)
    elif a[0] == "audio": cmd_audio(a[1], a[2])
    elif a[0] == "video": cmd_video(a[1], a[2], a[3])
    elif a[0] == "assemble": cmd_assemble(a[1], a[2])
    elif a[0] == "all": cmd_all(a[1], a[2], a[3], int(a[4]) if len(a) > 4 else 4)
    else: sys.exit(__doc__)
