#!/usr/bin/env python3
"""Build keeps.json from the transcript, at word level.

Usage: transcript_edit.py <job>   (reads jobs/<job>/edit_pieces.txt and words.json)

edit_pieces.txt: one kept piece per line, in the order they should play:
    <first words> ... <last words> @<approx word index in words.json>
(or a single phrase, no '...', for a short piece). Matching is on normalised words, nearest to the word-index hint.
Inside every piece: fillers (um, uh) are dropped and immediate repeats of small words ("the the the") collapse.
Writes keeps.json and edit_script.txt (the exact words the cut will say) for reading before any render."""
import json, os, re, sys
job = sys.argv[1]
w = json.load(open(os.path.join(job, "words.json")))
ALIAS = {"novice": "novus", "ii": "2", "two": "2", "too": "2", "vatican2": "vatican", "forebearers": "forebears", "2nd": "2"}
def norm(s):
    t = re.sub(r"[^a-z0-9']", "", s.lower())
    return ALIAS.get(t, t)
toks = [norm(x["w"]) for x in w]
FILLERS = {"um", "uh", "umm", "uhh"}
SMALL = {"the", "a", "i", "it", "we", "he", "and", "of", "to", "in", "that", "this", "is", "into", "they", "my", "so", "if", "was", "are", "as", "on", "for", "now", "how", "it's", "i'm", "i've", "what", "there's", "can", "but", "just"}

# Cleaned view: fillers and small-word stutters removed, so phrases match what the cut will actually say.
cidx = [i for i in range(len(toks)) if toks[i] not in FILLERS]
cidx = [i for k, i in enumerate(cidx) if not (k + 1 < len(cidx) and toks[i] == toks[cidx[k + 1]] and toks[i] in SMALL)]
ctok = [toks[i] for i in cidx]

MISSES = []
def find(phrase, hint, after=None):
    p = [norm(t) for t in phrase.split() if norm(t)]
    best = None
    for k in range(len(ctok) - len(p) + 1):
        if ctok[k:k + len(p)] == p and (after is None or cidx[k] >= after):
            d = abs(cidx[k] - hint)
            if best is None or d < best[0]: best = (d, k)
    if best is None:
        MISSES.append(f"NOT FOUND: {phrase!r} near {hint}"); return 0, len(p)
    return best[1], len(p)      # position in the cleaned list

pieces = []
for ln in open(os.path.join(job, "edit_pieces.txt")):
    ln = ln.split("#")[0].strip()
    if not ln: continue
    body, hint = ln.rsplit("@", 1); hint = float(hint)
    if "..." in body:
        a, b = [x.strip() for x in body.split("...")]
        k0, na = find(a, hint)
        pb = [norm(t) for t in b.split() if norm(t)]
        k1 = None
        for k in range(k0, len(ctok) - len(pb) + 1):
            if ctok[k:k + len(pb)] == pb: k1 = k + len(pb) - 1; break
        if k1 is None: MISSES.append(f"END NOT FOUND after start: {b!r}"); k1 = k0
    else:
        k0, n = find(body, hint); k1 = k0 + n - 1
    pieces.append((cidx[k0], cidx[k1]))
    if MISSES and not MISSES[-1].startswith("L"): MISSES[-1] = "L" + str(len(pieces)) + " " + MISSES[-1]

# collect kept word indices per piece, dropping fillers and small-word stutters
runs = []        # list of lists of word indices, one per contiguous kept stretch
for i0, i1 in pieces:
    idx = [i for i in range(i0, i1 + 1) if toks[i] not in FILLERS]
    idx = [i for k, i in enumerate(idx) if not (k + 1 < len(idx) and toks[i] == toks[idx[k + 1]] and toks[i] in SMALL)]
    runs.append(idx)


# ---- edges placed in real silence (energy.npy: dB every 10 ms), not on Whisper's timestamps, which drift in noisy audio
E = None
_ep = os.path.join(job, "energy.npy")
if os.path.exists(_ep):
    import numpy as np
    E = np.load(_ep).astype("float32")
    k3 = np.ones(3) / 3; E = np.convolve(E, k3, mode="same")

def quiet_mask(t0, t1):
    """True where the sound is close to the local noise floor (street noise changes, so the floor is local)."""
    a, b = int(max(t0, 0) * 100), int(min(t1, len(E) / 100) * 100)
    seg = E[a:b]
    lo, hi = max(a - 150, 0), min(b + 150, len(E))
    floor = np.percentile(E[lo:hi], 12)
    return seg < floor + 7.0, a

def refine_end(i):
    """Earliest real silence (>= 80 ms) at or after the end of the last kept word; includes the word's full tail."""
    wi = w[i]; nxt = w[i + 1]["s"] if i + 1 < len(w) else wi["e"] + 1
    t_lo = max(wi["s"] + 0.12, wi["e"] - 0.10)
    t_hi = max(wi["e"] + 0.25, min(wi["e"] + 0.7, nxt + 0.12))
    if E is not None:
        q, a0 = quiet_mask(t_lo, t_hi + 0.1)
        run = 0
        for k in range(len(q)):
            run = run + 1 if q[k] else 0
            if run >= 8: return (a0 + k - 7) / 100 + 0.03      # start of the quiet stretch + a hair of silence
    return wi["e"] + 0.12

def refine_start(j):
    """Latest real silence (>= 80 ms) before the first kept word; excludes the previous (dropped) word."""
    wj = w[j]; pe = w[j - 1]["e"] if j > 0 else 0.0
    t_hi = wj["s"] + 0.05; t_lo = max(pe - 0.15, wj["s"] - 0.6, 0.0)
    if E is not None and t_hi > t_lo:
        q, a0 = quiet_mask(t_lo, t_hi)
        run = 0
        for k in range(len(q) - 1, -1, -1):
            run = run + 1 if q[k] else 0
            if run >= 8: return (a0 + k + 7) / 100 - 0.02      # end of the quiet stretch, just before speech begins
    return max(wj["s"] - 0.06, 0.0)

def seg_times(idx):
    """Contiguous kept words -> keep ranges. Edges next to removed material sit in real silence; pauses inside a run are shortened to ~0.4 s."""
    runs_, cur = [], [idx[0]]
    for i in idx[1:]:
        if i == cur[-1] + 1: cur.append(i)
        else: runs_.append(cur); cur = [i]
    runs_.append(cur)
    out = []
    for r in runs_:
        a = refine_start(r[0]); piece = [[a, None]]
        for k, i in enumerate(r):
            e_i = refine_end(i) if i == r[-1] else None
            if k + 1 < len(r):
                gap = w[r[k + 1]]["s"] - w[i]["e"]
                if gap > 0.45:                           # real pause inside the sentence: keep 0.2 s each side
                    piece[-1][1] = w[i]["e"] + 0.2; piece.append([w[r[k + 1]]["s"] - 0.2, None])
            else:
                piece[-1][1] = e_i
        out += [(x, y) for x, y in piece]
    return tighten([list(p) for p in out])

def tighten(rs, minq=0.80, pad=0.32):
    """Cut dead air in each range using the energy map (not Whisper's word times): any silence >= minq s is shrunk to pad s,
    including silence stuck to the start or end of the range."""
    if E is None: return rs
    res = []
    for a, b in rs:
        q, a0 = quiet_mask(a, b)
        cur, end, k, n = a, b, 0, len(q)
        while k < n:
            if q[k]:
                j = k
                while j < n and q[j]: j += 1
                t0, t1 = (a0 + k) / 100, (a0 + j) / 100
                if t1 - t0 >= minq:
                    if t0 <= a + 0.02: cur = max(cur, t1 - pad)              # leading dead air
                    elif t1 >= b - 0.02: end = min(end, t0 + pad)             # trailing dead air
                    elif t0 > cur + 0.1: res.append([cur, t0 + pad]); cur = t1 - pad
                k = j
            else: k += 1
        if end - cur > 0.15: res.append([cur, end])
    return res

if MISSES: sys.exit("\n".join(MISSES))
keeps = []
for idx in runs: keeps += seg_times(idx)
# merge keeps that touch or overlap, drop slivers
m = []
for a, b in sorted(keeps, key=lambda x: x[0]):
    if m and a <= m[-1][1] + 0.02: m[-1][1] = max(m[-1][1], b)
    else: m.append([a, b])
m = [[round(max(a, 0), 3), round(b, 3)] for a, b in m if b - a >= 0.15]
# keep original play order (pieces are in play order; sorting above is only for merging overlaps)
order = [[round(max(a, 0), 3), round(b, 3)] for idx in runs for a, b in seg_times(idx) if b - a >= 0.15]
# merge touching neighbours in play order
final = []
for a, b in order:
    if final and final[-1][0] <= a < final[-1][1] + 0.02:      # touching or padded into the previous piece: one continuous run
        final[-1][1] = max(final[-1][1], b)
    else: final.append([a, b])
json.dump({"keeps": final, "captions": False}, open(os.path.join(job, "keeps.json"), "w"))
text = []
for idx in runs: text.append(" ".join(w[i]["w"] for i in idx))
open(os.path.join(job, "edit_script.txt"), "w").write("\n".join(text) + "\n")
tot = sum(b - a for a, b in final)
print(f"{len(pieces)} pieces -> {len(final)} keep ranges, {tot:.1f}s ({int(tot//60)}:{int(tot%60):02d})")
