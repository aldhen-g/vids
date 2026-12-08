# yt-editor

Phone-driven YouTube editing on GitHub Actions. Order of work: **cut -> audio -> (you approve the cut) -> graphics/captions/color**.

- `selftest` runs on every push on a synthetic 90 s clip (about 1 minute). Nothing reaches a real video unless it passes.
- `yt-edit` stage `transcribe`: downloads the raw video from Drive (cached), transcribes with faster-whisper.
- `yt-edit` stage `render`: `plan` -> `audio` + N parallel `video` chunks -> `assemble` (join, checks, release).
- The cut list `jobs/<job>/keeps.json` is the single source of truth.
