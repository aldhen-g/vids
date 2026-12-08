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
norm = lambda s: re.sub(r"[^a-z0-9']", "", s.lower())
toks = [norm(x["w"]) for x in w]
FILLERS = {"um", "uh", "umm", "uhh"}
SMALL = {"the", "a", "i", "it", "we", "he", "and", "of", "to", "in", "that", "this", "is", "into", "they", "my", "so", "if", "was", "are", "as", "on", "for", "now", "how", "it's", "i'm", "i've", "what", "there's", "can", "but", "just"}

# Cleaned view: fillers and small-word stutters removed, so phrases match what the cut will actually say.
cidx = [i for i in range(len(toks)) if toks[i] not in FILLERS]
cidx = [i for k, i in enumerate(cidx) if not (k + 1 < len(cidx) and toks[i] == toks[cidx[k + 1]] and toks[i] in SMALL)]
ctok = [toks[i] for i in cidx]

def find(phrase, hint, after=None):
    p = [norm(t) for t in phrase.split() if norm(t)]
    best = None
    for k in range(len(ctok) - len(p) + 1):
        if ctok[k:k + len(p)] == p and (after is None or cidx[k] >= after):
            d = abs(cidx[k] - hint)
            if best is None or d < best[0]: best = (d, k)
    if best is None: sys.exit(f"NOT FOUND: {phrase!r} near {hint}")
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
        if k1 is None: sys.exit(f"END NOT FOUND after start: {b!r}")
    else:
        k0, n = find(body, hint); k1 = k0 + n - 1
    pieces.append((cidx[k0], cidx[k1]))

# collect kept word indices per piece, dropping fillers and small-word stutters
runs = []        # list of lists of word indices, one per contiguous kept stretch
for i0, i1 in pieces:
    idx = [i for i in range(i0, i1 + 1) if toks[i] not in FILLERS]
    idx = [i for k, i in enumerate(idx) if not (k + 1 < len(idx) and toks[i] == toks[idx[k + 1]] and toks[i] in SMALL)]
    runs.append(idx)

def seg_times(idx):
    """Merge a piece into keep ranges; trim long gaps to ~0.4 s; pad edges without bleeding into dropped neighbours."""
    out, cur = [], None
    for k, i in enumerate(idx):
        s, e = w[i]["s"], min(w[i]["e"], w[i]["s"] + 0.8)
        pre = (s - w[i - 1]["e"]) if i > 0 else 0.3
        post = (w[i + 1]["s"] - e) if i + 1 < len(w) else 0.3
        # Whisper tends to end words early and start them about right: small lead-in, generous tail (a clipped last syllable is worse than a sliver of the next word)
        pin = max(0.0, min(0.05, pre * 0.6)); pout = max(0.10, min(0.22, post * 0.8))
        a, b = s - pin, e + pout
        if cur and i == idx[k - 1] + 1 and w[i]["s"] - w[idx[k - 1]]["e"] <= 0.45:
            cur[1] = b
        elif cur and i == idx[k - 1] + 1:               # a real pause inside the piece: shorten it
            out.append(cur); cur = [a, b]
        else:
            if cur: out.append(cur)
            cur = [a, b]
    if cur: out.append(cur)
    return out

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
json.dump({"keeps": final, "captions": True}, open(os.path.join(job, "keeps.json"), "w"))
text = []
for idx in runs: text.append(" ".join(w[i]["w"] for i in idx))
open(os.path.join(job, "edit_script.txt"), "w").write("\n".join(text) + "\n")
tot = sum(b - a for a, b in final)
print(f"{len(pieces)} pieces -> {len(final)} keep ranges, {tot:.1f}s ({int(tot//60)}:{int(tot%60):02d})")
