# Runbook: raw vlog to unlisted YouTube video

Goal: Aldhen points at raw file(s); a finished video comes out. Cheap parts are scripts, model budget goes to panel intent and design.

## Steps
| # | Step | Who does it | Cost / time |
|---|------|-------------|-------------|
| 1 | Download raw from Drive (link-shared), cache | `yt-edit` stage `transcribe` | free, ~2 min |
| 2 | Transcribe, word timestamps | ElevenLabs Scribe via Monid | ~5 c, <1 min |
| 3 | Auto-cut: drop ums, stutters, dead air; word edges snapped to real silence, ~0.3 s pad | `transcript_edit.py` (deterministic) | free, seconds |
| 4 | Repeat / restatement judgment (which sentence to keep) | Haiku, transcript only, returns edit_pieces list | < 1 c |
| 5 | Panel plan: why each panel exists, what it shows, window on final timeline | Sonnet (the main spend) | ~$1-2 |
| 6 | Automated checks (below), then storyboard artifact: transcript with highlighted panel spans + stills | scripts | free |
| 7 | Aldhen approves or comments on the storyboard | Aldhen | - |
| 8 | One final render, 1080p, no captions | GitHub Actions, parallel chunks | free tier, ~5 min |
| 9 | Tiny preview (480p) in thread; on OK, unlisted upload via Metricool | Claude | free |

Target per video: about $1-3 total, nearly all in step 5. Re-rendering is avoided: iterate on the storyboard, render once.

## Checks that must pass before Aldhen sees anything (bulletproof list)
Cut audit (already in `pipeline.py audit`): no cut inside a word, no doubled word at a join, no sliver under 1 s, air around words >= ~0.3 s, no gap between words > ~0.8 s.
Panel checks (`check_panels.py`, to build):
- Panel windows start and end on a join of `keeps.json` or on a phrase end; hard cut, no fades.
- Never a jump cut and a panel cut within 1 s of each other.
- Camera between two panels holds >= 2 s.
- A camera window never contains a join.
- Panel appears whole: no staggered element animation.
- Diagrams: measure element bounding boxes incl. text, centered on frame, equal spacing, nothing touching.
- Panel intent field present for every panel (why it exists); on revision the whole panel is re-judged.
- No captions anywhere; no translation tags on scripture (Douay-Rheims).
Render checks (already in assemble): frame count per chunk matches, A/V duration match, loudness -14 LUFS, true peak under limit.

## Rules for revisions
Change the storyboard (cheap), not the render. Re-judge the whole panel, not just the edited part.
