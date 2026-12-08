#!/usr/bin/env python3
"""Compare what the cut was MEANT to say (edit_script.txt) with what the finished audio actually says (read-back transcript).
Usage: compare.py <edit_script.txt> <readback transcript.txt> [out.txt]   -- never fails the build, it reports."""
import difflib, re, sys
def norm(s):
    s = " " + " ".join(re.sub(r"[^a-z0-9' ]", " ", s.lower()).split()) + " "
    for a, b in [(" vatican 2 ", " vatican ii "), (" vatican two ", " vatican ii "), (" vatican too ", " vatican ii "), (" novice ordo ", " novus ordo "),
                 (" novice order ", " novus ordo "), (" this ordo ", " novus ordo "), (" the fifth ", " v "), (" the sixth ", " vi "), (" the 14th ", " xiv "),
                 (" holy faith ", " holy face "), (" tlm ", " tlm ")]:
        s = s.replace(a, b)
    return s.split()
want = norm(open(sys.argv[1]).read())
got_lines = [re.sub(r"^\[[^\]]*\]\s*", "", l) for l in open(sys.argv[2])]
got = norm(" ".join(got_lines))
sm = difflib.SequenceMatcher(None, want, got, autojunk=False)
lines, errs = [], 0
for tag, a0, a1, b0, b1 in sm.get_opcodes():
    if tag == "equal": continue
    errs += max(a1 - a0, b1 - b0)
    ctx = " ".join(want[max(a0 - 4, 0):a0])
    lines.append(f"{tag:8s} after '...{ctx}'  meant: '{' '.join(want[a0:a1])}'  heard: '{' '.join(got[b0:b1])}'")
rate = errs / max(len(want), 1)
head = f"read-back vs intended: {len(want)} words intended, {errs} differ ({rate:.1%}). Small differences are often just the transcriber mishearing; look at each one."
out = head + "\n" + "\n".join(lines) + "\n"
print(out)
if len(sys.argv) > 3: open(sys.argv[3], "w").write(out)
