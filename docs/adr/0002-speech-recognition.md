# 0002. faster-whisper base.en with Silero VAD streaming

- Status: Accepted
- Date: 2026-12-10

## Context

Speech must stay on the device, run on CPU, and update the overlay in under
**1.5 s** from the end of a phrase. The prototype re-transcribed a rolling
window every second; measured speech→overlay latency averaged **2.3 s** with a
worst case of **4.4 s**, and it used ~757 MB RSS.

## Benchmark

Six synthesized talks (macOS `say`, see `scripts/synthesize_talks.py`),
transcribed per phrase, M1 CPU, int8.

| Model | WER clean | WER @ 10 dB SNR | p50 latency / phrase | Download |
|---|---|---|---|---|
| tiny.en | 7.1 % | 15.3 % | 0.19 s | 75 MB |
| **base.en** | **6.4 %** | **11.5 %** | **0.34 s** | **145 MB** |
| small.en | 5.2 % | 8.2 % | 1.03 s | 485 MB |
| distil-small.en | 5.6 % | – | 0.92 s | ~330 MB |
| Moonshine tiny | 4.7 % | 17.9 % | 0.10 s | – |
| Moonshine base | 5.7 % | 12.5 % | 0.16 s | – |

End-to-end (`eval/run_audio_eval.py`, real models, audio played in real time,
talk `pitch_nervous_nonnative`):

| Condition | Alert precision | Alert recall | Coverage recall | WER | Latency p50 / p95 / max |
|---|---|---|---|---|---|
| Clean, real time, hotwords | 0.89 | 1.00 | 0.94 | 7.4 % | **0.86 / 1.00 / 1.09 s** |
| 10 dB SNR, hotwords | 0.84 | 1.00 | 0.93 | 12.4 % | – |
| 10 dB SNR, no hotwords | 0.80 | 1.00 | 0.93 | 13.1 % | – |

## Decision

- **faster-whisper `base.en`, int8, CPU** as the default; `tiny.en` (slow
  machines), `small.en` (accuracy) and multilingual `base`/`small` are
  selectable in Settings.
- **Silero VAD v6** (the ONNX file bundled with faster-whisper, no extra
  download) runs frame by frame with persistent state. An endpointer closes a
  phrase after 0.45 s of silence, so each phrase is transcribed exactly once
  instead of re-transcribing a rolling window.
- Words from the deck are passed to Whisper as **hotwords** (capped at
  220 characters); they reduce WER under noise and improve alert precision.
- Moonshine was rejected despite good clean numbers: it pulls in librosa and
  numba, is English-only, and degrades more in noise.

## Consequences

- Worst measured latency 1.09 s, inside the 1.5 s budget.
- Not measured: Windows CPUs, low-end Intel laptops, real microphones and
  rooms. `tiny.en` is the fallback if a machine misses budget.
