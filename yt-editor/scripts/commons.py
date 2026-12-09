#!/usr/bin/env python3
"""Search Wikimedia Commons and save the top N free-licence photos with licence/author notes.
Usage: commons.py <outdir> "<query>" [n]  (several queries: repeat with ';' between)"""
import json, os, sys, urllib.parse, urllib.request, re
out = sys.argv[1]; os.makedirs(out, exist_ok=True)
H = {"User-Agent": "vids-storyboard/1.0 (private project; contact via GitHub)"}
def get(u):
    return urllib.request.urlopen(urllib.request.Request(u, headers=H), timeout=60).read()
meta = []
for qi, q in enumerate(sys.argv[2].split(";")):
    n = int(sys.argv[3]) if len(sys.argv) > 3 else 4
    if q.startswith("page:"):      # images used on an English Wikipedia page
        u = ("https://en.wikipedia.org/w/api.php?action=query&generator=images&gimlimit=%d&titles=%s"
             "&prop=imageinfo&iiprop=url|extmetadata|size|mime&iiurlwidth=1280&format=json") % (n * 4, urllib.parse.quote(q[5:]))
    elif q.startswith("cat:"):     # files in a Commons category
        u = ("https://commons.wikimedia.org/w/api.php?action=query&generator=categorymembers&gcmtype=file&gcmlimit=%d&gcmtitle=%s"
             "&prop=imageinfo&iiprop=url|extmetadata|size|mime&iiurlwidth=1280&format=json") % (n * 4, urllib.parse.quote(q[4:]))
    else:
        u = ("https://commons.wikimedia.org/w/api.php?action=query&generator=search&gsrnamespace=6&gsrlimit=%d&gsrsearch=%s"
             "&prop=imageinfo&iiprop=url|extmetadata|size|mime&iiurlwidth=1280&format=json") % (n * 3, urllib.parse.quote(q + " filetype:bitmap"))
    d = json.loads(get(u)).get("query", {}).get("pages", {})
    got = 0
    for p in sorted(d.values(), key=lambda p: p.get("index", 0)):
        ii = p["imageinfo"][0]; em = ii.get("extmetadata", {})
        lic = em.get("LicenseShortName", {}).get("value", "")
        if not re.search(r"public domain|pd|cc0|cc[- ]by", lic, re.I): continue
        if ii.get("width", 0) < 900 or "jpeg" not in ii.get("mime", "") and "png" not in ii.get("mime", ""): continue
        fn = f"q{qi}_{got}.jpg"
        try: open(os.path.join(out, fn), "wb").write(get(ii["thumburl"]))
        except Exception as e: print("fail", e); continue
        meta.append({"file": fn, "query": q, "title": p["title"], "license": lic, "author": re.sub("<[^>]+>", "", em.get("Artist", {}).get("value", "")),
                     "page": ii["descriptionurl"]})
        got += 1
        if got >= n: break
json.dump(meta, open(os.path.join(out, "meta.json"), "w"), indent=1)
print(len(meta), "images")
