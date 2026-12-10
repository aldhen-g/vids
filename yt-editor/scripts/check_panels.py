#!/usr/bin/env python3
"""Check jobs/<job>/panels.json against keeps.json before anything is rendered or shown.
Usage: check_panels.py <job>      exit 1 on any ERROR.
panels.json: [{"src": "...", "why": "reason this panel exists", "windows": [[start, end], ...]}]  (times on the FINAL timeline)
Rules (Aldhen's): hard cuts on joins or phrase ends; camera shots between panels hold >= 2 s; no camera window contains a join;
a panel cut within 1 s of a join but not on it is a stacked cut; every panel states why it exists; no captions."""
import json, os, re, sys
job = sys.argv[1]
keeps = json.load(open(os.path.join(job, "keeps.json")))
if keeps.get("captions"): print("ERROR captions are on (Aldhen wants none)")
ks = keeps["keeps"]
joins, t = [], 0.0
for a, b in ks[:-1]:
    t += b - a; joins.append(t)
total = sum(b - a for a, b in ks)
# phrase ends on the final timeline: last word of each sentence in words.json, mapped through the keeps
words = json.load(open(os.path.join(job, "words.json")))
def to_final(x):
    acc = 0.0
    for a, b in ks:
        if a <= x <= b: return acc + x - a
        acc += b - a
ends = [f for w in words if re.search(r"[.?!]$", w["w"]) and (f := to_final(w["e"])) is not None]
panels = json.load(open(os.path.join(job, "panels.json")))
errs, warns = [], []
near = lambda x, pts, tol: any(abs(x - p) <= tol for p in pts)
wins = []
for i, p in enumerate(panels):
    name = p.get("src", f"panel {i}")
    if not str(p.get("why", "")).strip(): errs.append(f"{name}: no 'why' (every panel needs a reason to exist)")
    for a, b in p["windows"]:
        if b - a < 2.0: errs.append(f"{name}: window {a:.1f}-{b:.1f} shorter than 2 s")
        if b > total + 0.05: errs.append(f"{name}: window ends after the video ({total:.1f}s)")
        wins.append((a, b, name))
wins.sort()
for k, (a, b, name) in enumerate(wins):
    if k and a < wins[k-1][1] - 0.01: errs.append(f"{name}: overlaps {wins[k-1][2]} at {a:.1f}s")
    for edge, x in (("start", a), ("end", b)):
        if x <= 0.01 or x >= total - 0.05: continue
        if near(x, joins, 0.05): continue
        if near(x, ends, 0.15): 
            if near(x, joins, 1.0): errs.append(f"{name}: {edge} {x:.1f}s sits on a phrase end but within 1 s of a join (stacked cuts)")
            continue
        errs.append(f"{name}: {edge} {x:.2f}s is not on a join or phrase end")
for k in range(1, len(wins)):                 # camera gaps
    g0, g1 = wins[k-1][1], wins[k][0]
    if g1 - g0 > 0.05:
        if g1 - g0 < 2.0: errs.append(f"camera shot {g0:.1f}-{g1:.1f}s is under 2 s")
        if any(g0 + 0.05 < j < g1 - 0.05 for j in joins): errs.append(f"camera shot {g0:.1f}-{g1:.1f}s contains a join (jump cut on camera)")
if wins and wins[0][0] > 0.05 and wins[0][0] < 2.0: errs.append(f"first camera shot {wins[0][0]:.1f}s is under 2 s")
for e in errs: print("ERROR", e)
print(f"{len(panels)} panels, {len(wins)} windows, {len(joins)} joins, {len(ends)} phrase ends: {'FAIL' if errs else 'OK'}")
sys.exit(1 if errs else 0)
