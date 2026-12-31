"""Synthesize the eval talk fixtures to 16 kHz mono WAV with macOS ``say``.

Audio is not committed (it is several MB); run this once on a Mac::

    python3 eval/synthesize_talks.py

For every ``eval/fixtures/talks/<name>.json`` it writes ``eval/audio/<name>.wav``
and ``eval/audio/<name>.timeline.json`` with the start and end time of each
utterance, which the eval harness uses to measure end-of-phrase latency.
Only the standard library is used so it runs without the project venv.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TALKS_DIR = ROOT / "eval/fixtures/talks"
AUDIO_DIR = ROOT / "eval/audio"

SAMPLE_RATE = 16_000
SAMPLE_WIDTH_BYTES = 2
LEAD_IN_S = 1.0
GAP_S = 0.8
SLIDE_CHANGE_GAP_S = 1.6
TAIL_S = 2.0


def _silence(seconds: float) -> bytes:
    return b"\x00" * int(seconds * SAMPLE_RATE) * SAMPLE_WIDTH_BYTES


def _say(text: str, voice: str, rate_wpm: int, workdir: Path) -> bytes:
    out = workdir / "utterance.wav"
    subprocess.run(
        [
            "say",
            "-v",
            voice,
            "-r",
            str(rate_wpm),
            "--file-format=WAVE",
            f"--data-format=LEI16@{SAMPLE_RATE}",
            "-o",
            str(out),
            text,
        ],
        check=True,
    )
    with wave.open(str(out), "rb") as wav:
        if wav.getframerate() != SAMPLE_RATE or wav.getnchannels() != 1:
            raise RuntimeError(f"unexpected format from say for voice {voice!r}")
        return wav.readframes(wav.getnframes())


def synthesize(talk_path: Path) -> Path:
    talk = json.loads(talk_path.read_text(encoding="utf-8"))
    pcm = bytearray(_silence(LEAD_IN_S))
    timeline: list[dict[str, float | int]] = []
    previous_slide = None
    with tempfile.TemporaryDirectory() as tmp:
        for index, utterance in enumerate(talk["utterances"]):
            if previous_slide is not None:
                gap = SLIDE_CHANGE_GAP_S if utterance["slide"] != previous_slide else GAP_S
                pcm += _silence(gap)
            start = len(pcm) / (SAMPLE_RATE * SAMPLE_WIDTH_BYTES)
            pcm += _say(utterance["text"], talk["voice"], talk["rate_wpm"], Path(tmp))
            end = len(pcm) / (SAMPLE_RATE * SAMPLE_WIDTH_BYTES)
            timeline.append({"index": index, "start_s": round(start, 3), "end_s": round(end, 3)})
            previous_slide = utterance["slide"]
    pcm += _silence(TAIL_S)

    AUDIO_DIR.mkdir(parents=True, exist_ok=True)
    wav_path = AUDIO_DIR / f"{talk_path.stem}.wav"
    with wave.open(str(wav_path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(SAMPLE_WIDTH_BYTES)
        wav.setframerate(SAMPLE_RATE)
        wav.writeframes(bytes(pcm))
    timeline_path = AUDIO_DIR / f"{talk_path.stem}.timeline.json"
    timeline_path.write_text(json.dumps(timeline, indent=2) + "\n", encoding="utf-8")
    return wav_path


def main() -> int:
    if shutil.which("say") is None:
        print("This script needs the macOS 'say' command.", file=sys.stderr)
        return 1
    for talk_path in sorted(TALKS_DIR.glob("*.json")):
        print(f"Synthesized {synthesize(talk_path).relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
