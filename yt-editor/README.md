# yt-editor

Phone-driven YouTube editing. Claude writes the plan and the keep list; GitHub Actions does the heavy work.

1. Raw video goes in Google Drive with "anyone with the link" sharing.
2. `yt-edit` workflow, stage `transcribe`: downloads it, transcribes with faster-whisper, commits `jobs/<job>/transcript.txt` and `words.json`.
3. Claude writes `jobs/<job>/keeps.json` (what to keep, from the transcript).
4. Stage `render`: cuts with 100 ms audio crossfades, SDR 1080p, -14 LUFS, static captions; publishes the `.mov`, `.srt` and a contact sheet as a GitHub release.
