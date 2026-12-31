<img src="docs/images/mark.svg" width="72" height="72" alt="">

# Throughline

**You'll never lose your place or forget a key point again.**

[Website](https://prishakhichadi.github.io/throughline/) ·
[Download for Mac](https://github.com/prishakhichadi/throughline/releases/latest/download/Throughline-macOS-arm64.dmg) ·
[Download for Windows](https://github.com/prishakhichadi/throughline/releases/latest/download/Throughline-Windows-Setup.exe) ·
[All releases](https://github.com/prishakhichadi/throughline/releases)

Throughline is a desktop co-pilot for presenters. It listens while you
talk, follows you through your speaker notes or script even when you
paraphrase, and quietly shows what you're on, what's next, and anything you
skipped. Afterwards it gives you a report on coverage, pace and filler words.

Your voice is transcribed **on your computer**. Nothing is uploaded unless you
turn on a cloud summary provider yourself.

![The overlay in rehearsal mode, with a recovery summary for skipped points](docs/images/overlay-rehearsal.png)

<!-- TODO(owner): replace with a short screen-recording GIF of a real rehearsal. -->

| | |
|---|---|
| ![Your presentations, with scores from past rehearsals](docs/images/home.png) | ![The script, slide by slide, with must-say stars](docs/images/review.png) |
| ![The report after a rehearsal: coverage, pace, fillers and progress](docs/images/report.png) | ![The command palette, opened with Cmd/Ctrl+K](docs/images/palette.png) |

## Quick start

1. **Download** Throughline for
   [Mac](https://github.com/prishakhichadi/throughline/releases/latest/download/Throughline-macOS-arm64.dmg) (Apple silicon) or
   [Windows](https://github.com/prishakhichadi/throughline/releases/latest/download/Throughline-Windows-Setup.exe) (10 and 11, 64-bit), or run
   from source (below). Builds are not code-signed yet, so your computer will
   warn you the first time; [here's how to open it](docs/install-unsigned.md).
2. **Set up** in about two minutes: allow the microphone, download the speech
   models (~275 MB, once), and read four lines so Throughline tunes to your voice.
3. **Open your deck** (PowerPoint, PDF, Word, Markdown or a text script), tick
   the points you must not skip, and press **Start**. Present as usual.

```bash
# From source (Python 3.10+ and uv)
git clone https://github.com/prishakhichadi/throughline
cd throughline
uv sync
uv run throughline
```

## What it does

- **Follows paraphrase.** Matching is by meaning, not exact words, using
  speaker notes, script sentences and slide bullets.
- **Calm overlay.** The current point is large enough to read from a metre
  away; the next point sits underneath; skipped points become a small amber
  "2 to revisit" count. No red, no flashing. Reduced-motion settings are respected.
- **Ghost presenter.** Skip a key section and a short recovery card shows what
  you left out, built locally from your own notes (or by Ollama, OpenAI or
  Anthropic if you opt in).
- **Rehearsal and Live modes.** Rehearsal shows everything plus a live
  transcript; Live shows only key and must-say points.
- **Stays in step with your slides.** Reads the slide number from PowerPoint
  and Keynote, follows arrow and clicker keys, and has global hotkeys.
- **Reports.** A headline score, coverage per slide (click one to open it),
  missed points with a jump to their slide, a pace chart, filler words and
  long pauses, with progress across rehearsals. Export to Markdown or PDF.
- **Keyboard first.** Cmd/Ctrl+K opens a command palette for everything;
  shortcut hints are shown on buttons. Light and dark themes follow your system.

## Privacy

| Data | Where it goes |
|---|---|
| Microphone audio | Processed in memory on your computer; never saved or uploaded |
| Transcripts, scripts, reports | Stay on your computer (history can be turned off) |
| Recovery summaries | Local by default. With a cloud provider on, only the skipped points' text is sent to that provider, and the app shows **"Cloud summary on"** |
| API keys | Stored in your OS keychain |
| Update check | Asks GitHub for the latest version number (can be turned off) |
| Usage statistics / crash reports | Off by default; see [PRIVACY.md](PRIVACY.md) |

## Support

| | Windows 10/11 | macOS 14.4+ (Apple silicon) | Linux |
|---|---|---|---|
| App and overlay | ✅ CI-tested; installer installed and run in CI | ✅ CI-tested, used on Apple Silicon | Best effort (X11; Wayland limits overlay placement) |
| PowerPoint slide sync | Implemented (COM)* | Implemented (AppleScript)* | — |
| Keynote slide sync | — | Implemented (AppleScript)* | — |
| Arrow/clicker key following, global hotkeys | Implemented* | Implemented* (needs Accessibility permission) | X11 only |
| Import | .pptx .pdf .docx .md .txt | same | same |

\* Covered by unit tests, not yet verified against the real apps and devices.
Reports welcome.

CPU only, with no GPU needed. Tested on an Apple M1 with 8 GB RAM, where the
end-to-end delay from the end of a phrase to the overlay update was **0.86 s
median and 1.09 s worst case**.

## FAQ

**Does it work if I don't read my script word for word?**
Yes, that's the point. Paraphrase is matched by meaning; ad-libs are ignored.

**What if my deck has no speaker notes?**
Paste a script on the review screen, or Throughline will follow your slide text.

**Will the audience see the overlay?**
Only if you share the screen it is on. Put it on your presenter screen or laptop.

**Which languages?**
English by default. Choose a multilingual speech model in Settings for others.

**Keynote files (.key)?**
Export to PDF or PowerPoint first. Throughline still syncs with Keynote while you present.

**It says the build is from an unidentified developer.**
Releases are not code-signed yet. See [docs/install-unsigned.md](docs/install-unsigned.md).

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) and [ARCHITECTURE.md](ARCHITECTURE.md).
Bug reports and ideas: [open an issue](https://github.com/prishakhichadi/throughline/issues/new/choose).

## Licence

[MIT](LICENSE)
