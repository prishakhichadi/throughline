<img src="site/images/mark.svg" width="72" height="72" alt="">

# Throughline

A desktop co-pilot for presenters. It listens while you talk, follows your
script even when you paraphrase, and keeps your next point on screen, along
with anything you skipped. Afterwards you get a report on coverage, pace and
filler words.

Speech is transcribed on your computer. Audio is never saved or uploaded.

![The overlay during a rehearsal](site/images/overlay-rehearsal.png)

## Install

Download the latest version for **macOS 14.4+ (Apple silicon)** or
**Windows 10/11** from [Releases](https://github.com/prishakhichadi/throughline/releases/latest).
The apps aren't code-signed yet, so [your computer will warn you the first time](docs/install.md).

Then open a deck (PowerPoint, PDF, Word, Markdown or text), star the points you
must not skip, and press **Start**.

## Develop

Needs Python 3.10+ and [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run throughline                       # run the app
./scripts/check.sh                       # format, lint, types, tests
uv run python eval/run_eval.py --check   # matching accuracy gate
```

- [Architecture](docs/architecture.md): how it works and why
- [Installing and signing builds](docs/install.md)
- [Privacy policy](PRIVACY.md)

[MIT licence](LICENSE)
