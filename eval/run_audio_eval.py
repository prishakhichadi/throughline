"""End-to-end evaluation on synthesized talk audio with the real models.

Plays each ``eval/audio/<talk>.wav`` (see ``eval/synthesize_talks.py``)
through the full engine: Silero VAD → endpointer → faster-whisper → matcher →
tracker. Slide changes are injected at the labelled times, as a slide-sync
source would. Reports alert precision/recall, coverage, word error rate and,
with ``--realtime``, end-of-phrase → position-update latency.

``--run-on`` joins the utterances with short gaps, as people actually talk, so
phrases only close at the 10 s cap, and turns on partial transcripts as the app
does. With ``--realtime`` it reports the pick-up delay the presenter sees: from
the end of a sentence to the overlay showing that sentence's point.

    uv run python eval/run_audio_eval.py --realtime
    uv run python eval/run_audio_eval.py --realtime --run-on
    uv run python eval/run_audio_eval.py --speech-model small.en --noise-snr 10
"""

from __future__ import annotations

import argparse
import functools
import json
import re
import sys
import time
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))

from harness import ROOT, load_deck, load_talks
from throughline.audio.capture import ArraySource
from throughline.audio.vad import SileroVad
from throughline.domain.events import (
    Event,
    PointMissed,
    PointRecovered,
    PositionChanged,
    TranscriptUpdate,
)
from throughline.domain.events import SlideChangeSource as Source
from throughline.domain.model import Importance
from throughline.matching.embedder import Model2VecEmbedder
from throughline.matching.matcher import ScriptMatcher
from throughline.models.registry import DEFAULT_EMBEDDING_MODEL, embedding_model, speech_model
from throughline.models.store import ModelStore
from throughline.services.engine import EngineConfig, SessionEngine
from throughline.services.event_bus import EventBus
from throughline.services.factory import deck_hotwords
from throughline.stt.recognizer import FasterWhisperRecognizer, RecognizerOptions

AUDIO_DIR = ROOT / "eval/audio"
HF_CACHE = Path.home() / ".cache/huggingface/hub"
_RANK = {Importance.LOW: 0, Importance.NORMAL: 1, Importance.KEY: 2}


RUN_ON_GAP_S = 0.2
"""Breath between sentences in run-on speech: shorter than the closing silence."""


def read_wav(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as wav:
        pcm = np.frombuffer(wav.readframes(wav.getnframes()), dtype=np.int16)
    return pcm.astype(np.float32) / 32768.0


def add_noise(audio: np.ndarray, snr_db: float, seed: int = 0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    noise = np.cumsum(rng.standard_normal(len(audio))) * 0.02
    noise = (
        noise
        - np.convolve(noise, np.ones(400) / 400, mode="same")
        + rng.standard_normal(len(audio))
    )
    voiced = audio[np.abs(audio) > 1e-4]
    scale = np.sqrt(np.mean(voiced**2) / np.mean(noise**2) / 10 ** (snr_db / 10))
    return (audio + scale * noise).astype(np.float32)


class ScheduledSource(ArraySource):
    """Fires slide changes when playback reaches each labelled utterance."""

    def __init__(self, audio: np.ndarray, schedule: list[tuple[float, int]], realtime: bool):
        super().__init__(audio, realtime=realtime)
        self._schedule = sorted(schedule)
        self.engine: SessionEngine | None = None
        self._played = 0

    @property
    def played_s(self) -> float:
        return self._played / 16_000

    def read_frame(self, timeout: float) -> np.ndarray | None:
        frame = super().read_frame(timeout)
        if frame is not None:
            self._played += len(frame)
            now = self._played / 16_000
            while self._schedule and self._schedule[0][0] <= now and self.engine:
                _, slide = self._schedule.pop(0)
                self.engine.set_slide(slide, Source.MANUAL)
        return frame


def _stamp(stamped: list[tuple[float, Event]], source: ScheduledSource, event: Event) -> None:
    stamped.append((source.played_s, event))


def run_on(audio: np.ndarray, timeline: list[dict[str, float]], gap_s: float):
    """Cut the pauses between utterances down to ``gap_s`` (shorter than the
    endpointer's closing silence), returning the new audio and timeline."""
    rate = 16_000
    pieces = [np.zeros(int(1.0 * rate), dtype=np.float32)]
    out: list[dict[str, float]] = []
    cursor = 1.0
    for entry in timeline:
        chunk = audio[int(entry["start_s"] * rate) : int(entry["end_s"] * rate)]
        out.append({"start_s": cursor, "end_s": cursor + len(chunk) / rate})
        cursor += len(chunk) / rate + gap_s
        pieces += [chunk, np.zeros(int(gap_s * rate), dtype=np.float32)]
    pieces.append(np.zeros(2 * rate, dtype=np.float32))
    return np.concatenate(pieces), out


def pickup_delays(
    stamped: list[tuple[float, Event]], timeline: list[dict[str, float]], utterances
) -> list[float | None]:
    """Seconds from each sentence's end until the overlay shows its point."""
    delays: list[float | None] = []
    for entry, utterance in zip(timeline, utterances, strict=True):
        if not utterance.covers:
            continue
        shown = [
            at
            for at, event in stamped
            if isinstance(event, PositionChanged)
            and event.point_id in utterance.covers
            and at >= entry["start_s"]
        ]
        delays.append(shown[0] - entry["end_s"] if shown else None)
    return delays


def normalize(text: str) -> list[str]:
    return re.sub(r"[^a-z0-9' ]", " ", text.lower().replace("-", " ")).split()


def word_error_rate(reference: str, hypothesis: str) -> float:
    ref, hyp = normalize(reference), normalize(hypothesis)
    previous = list(range(len(hyp) + 1))
    for i, r in enumerate(ref, 1):
        current = [i] + [0] * len(hyp)
        for j, h in enumerate(hyp, 1):
            current[j] = min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (r != h))
        previous = current
    return previous[-1] / max(len(ref), 1)


def run(args: argparse.Namespace) -> dict[str, object]:
    store = ModelStore(HF_CACHE)
    speech_dir = store.ensure(speech_model(args.speech_model))
    embed_dir = store.ensure(embedding_model(DEFAULT_EMBEDDING_MODEL))
    embedder = Model2VecEmbedder(str(embed_dir))
    totals = {"alerts": 0, "true_alerts": 0, "truth": 0, "covered": 0, "said": 0}
    latencies: list[float] = []
    wers: list[float] = []
    transient = 0
    pickups: list[float | None] = []
    for talk in load_talks(args.talks or None):
        wav = AUDIO_DIR / f"{talk.name}.wav"
        if not wav.exists():
            print(f"skip {talk.name}: run eval/synthesize_talks.py first", file=sys.stderr)
            continue
        timeline = json.loads((AUDIO_DIR / f"{talk.name}.timeline.json").read_text())
        audio = read_wav(wav)
        if args.run_on:
            audio, timeline = run_on(audio, timeline, RUN_ON_GAP_S)
        if args.noise_snr:
            audio = add_noise(audio, args.noise_snr)
        deck = load_deck(talk.deck)
        hotwords = deck_hotwords(deck) if args.hotwords else ()
        recognizer = FasterWhisperRecognizer(speech_dir, RecognizerOptions(hotwords=hotwords))
        recognizer.load()
        recognizer.warm_up()
        schedule = [
            (entry["start_s"] - 0.3, u.slide)
            for entry, u in zip(timeline, talk.utterances, strict=True)
        ]
        source = ScheduledSource(audio, schedule, realtime=args.realtime)
        bus = EventBus()
        events: list[Event] = []
        stamped: list[tuple[float, Event]] = []
        bus.subscribe(events.append)
        # Stamp events with how much audio had played: that is "now" for the speaker.
        bus.subscribe(functools.partial(_stamp, stamped, source))
        engine = SessionEngine(
            deck,
            bus=bus,
            source=source,
            vad=SileroVad(),
            recognizer=recognizer,
            matcher=ScriptMatcher(deck, embedder),
            config=EngineConfig(transcribe_partials=args.run_on or args.partials),
        )
        source.engine = engine
        engine.start()
        while not source.exhausted:
            time.sleep(0.05)
        log = engine.stop(timeout=120)
        latencies += engine.latencies
        pickups += pickup_delays(stamped, timeline, talk.utterances)

        missed = set(log.missed) - log.covered
        truth = {p for p in talk.expected_missed if _RANK[deck.point(p).tier] >= 1}
        said = {c for u in talk.utterances for c in u.covers}
        totals["alerts"] += len(missed)
        totals["true_alerts"] += len(missed & truth)
        totals["truth"] += len(truth)
        totals["covered"] += len(log.covered & said)
        totals["said"] += len(said)
        recovered = {e.point_id for e in events if isinstance(e, PointRecovered)}
        transient += len({e.point_id for e in events if isinstance(e, PointMissed)} & recovered)
        hypothesis = " ".join(
            e.text for e in events if isinstance(e, TranscriptUpdate) and e.is_final
        )
        wers.append(word_error_rate(" ".join(u.text for u in talk.utterances), hypothesis))
        if args.verbose:
            print(f"\n{talk.name}: alerts={sorted(missed)} truth={sorted(truth)}")
            print(f"  transcript: {hypothesis[:300]}…")

    def ratio(a: int, b: int) -> float:
        return round(a / b, 4) if b else 1.0

    result: dict[str, object] = {
        "speech_model": args.speech_model,
        "noise_snr_db": args.noise_snr,
        "hotwords": args.hotwords,
        "alert_precision": ratio(totals["true_alerts"], totals["alerts"]),
        "alert_recall": ratio(totals["true_alerts"], totals["truth"]),
        "coverage_recall": ratio(totals["covered"], totals["said"]),
        "transient_alerts": transient,
        "word_error_rate": round(float(np.mean(wers)), 4) if wers else None,
    }
    if args.realtime and latencies:
        result["latency_p50_s"] = round(float(np.percentile(latencies, 50)), 3)
        result["latency_p95_s"] = round(float(np.percentile(latencies, 95)), 3)
        result["latency_max_s"] = round(float(np.max(latencies)), 3)
    if args.realtime and pickups:
        seen = [d for d in pickups if d is not None]
        result["pickup_p50_s"] = round(float(np.percentile(seen, 50)), 3) if seen else None
        result["pickup_p95_s"] = round(float(np.percentile(seen, 95)), 3) if seen else None
        result["picked_up"] = ratio(len(seen), len(pickups))
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--speech-model", default="base.en")
    parser.add_argument("--realtime", action="store_true")
    parser.add_argument("--noise-snr", type=float, default=0.0)
    parser.add_argument("--no-hotwords", dest="hotwords", action="store_false")
    parser.add_argument("--run-on", action="store_true")
    parser.add_argument("--partials", action="store_true", help="track unfinished phrases")
    parser.add_argument("--talks", nargs="*")
    parser.add_argument("--verbose", action="store_true")
    print(json.dumps(run(parser.parse_args()), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
