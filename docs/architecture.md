# Architecture

Four layers, with dependencies pointing downwards only.

| Layer | Packages | Role |
|---|---|---|
| UI | `ui` | PySide6 windows, pages, overlay and the `kit` of controls |
| Services | `services`, `settings`, `report` | Session engine, event bus, history, updates |
| Adapters | `audio`, `stt`, `matching`, `models`, `slides`, `summary` | Microphone, Whisper, embeddings, files, PowerPoint and Keynote |
| Domain | `domain` | Decks, points, position tracking, analytics. No I/O |

## A session

1. The **audio thread** reads 16 kHz microphone frames. Silero VAD closes a
   phrase after 0.45 s of silence.
2. The **processing thread** transcribes it with faster-whisper, scores it
   against every point with `ScriptMatcher`, and feeds the `Tracker`. Unfinished
   phrases are scored every second too, so long sentences don't lag.
3. The tracker emits events (position, covered, missed, recovered). They reach
   the UI through `EventBus` and `EventBridge`, which hops to the Qt thread.
4. `ui/overlay_model.py`, which has no Qt in it, decides what the overlay shows.
5. On stop, `domain.analytics` builds the report and `services.history` saves it.

Slide changes, hotkeys and buttons join the same queue as speech, so they never
race.

## Decisions

| Choice | Why |
|---|---|
| PySide6 | Translucent, always-on-top, click-through overlay on both systems, with accessibility |
| faster-whisper `base.en`, int8 | 6.4 % word errors at 0.34 s per phrase on an M1; `small.en` was more accurate but took 1.03 s |
| model2vec `potion-base-32M` | Best end-to-end score of the models tried, and no PyTorch |
| Windowed tracker | Small penalties for jumping around and three confidence bands took alert precision from about 8 % to 94 % on six labelled talks |
| Models download on first run | Keeps the installers small |
| Local summaries by default | Private and instant; cloud providers are opt-in and labelled |
| Presenting alerts on key points only | A glance takes in little; rehearsal shows everything |
| Auto-advance never presses keys | A stray key could skip a slide in front of an audience |
| Slide thumbnails drawn from text | Rendering real slides would need PowerPoint or LibreOffice |

Speech figures come from synthesized voices; real rooms will be harder.

## Conventions

- Heavy libraries are imported where they're used, which keeps startup near 1 s.
- Expected errors subclass `ThroughlineError` and carry a `fix` for the user.
- Adapters implement a `Protocol`, and tests use a fake.
- After changing matching or tracking, run `eval/run_eval.py --check`. Update
  `eval/baseline.json` only for a real improvement.
