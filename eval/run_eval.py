"""Run the matching evaluation and optionally gate on the committed baseline.

Usage::

    uv run python eval/run_eval.py                 # print the scores
    uv run python eval/run_eval.py --check         # fail if any score regressed
    uv run python eval/run_eval.py --update-baseline
    uv run python eval/run_eval.py --verbose       # list every mistake

Scores are reported for two scenarios: with slide sync (the slide on screen
is known) and without it (the tracker infers the slide from speech).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from harness import load_deck, load_talks, run_talk, summarize
from throughline.domain.tracker import TrackerConfig
from throughline.matching.embedder import Model2VecEmbedder
from throughline.models.registry import DEFAULT_EMBEDDING_MODEL

BASELINE = Path(__file__).resolve().parent / "baseline.json"
TOLERANCE = 1e-9
LOWER_IS_BETTER = {"transient_alerts"}


def evaluate(model_id: str, verbose: bool) -> dict[str, dict[str, float]]:
    embedder = Model2VecEmbedder(model_id)
    config = TrackerConfig()
    report: dict[str, dict[str, float]] = {}
    for scenario, sync in (("slide_sync", True), ("no_sync", False)):
        results = []
        for talk in load_talks():
            result = run_talk(talk, load_deck(talk.deck), embedder, config, slide_sync=sync)
            results.append(result)
            if verbose:
                print(f"\n[{scenario}] {talk.name}")
                for error in result.errors:
                    print(f"  - {error}")
                print(f"  alerts={sorted(result.alerts)} truth={sorted(result.alertable_truth)}")
        report[scenario] = summarize(results).as_dict()
    return report


def regressions(
    report: dict[str, dict[str, float]], baseline: dict[str, dict[str, float]]
) -> list[str]:
    found = []
    for scenario, metrics in baseline.items():
        for metric, old in metrics.items():
            new = report[scenario][metric]
            worse = new > old + TOLERANCE if metric in LOWER_IS_BETTER else new < old - TOLERANCE
            if worse:
                found.append(f"{scenario}.{metric}: {old} -> {new}")
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--model", default=DEFAULT_EMBEDDING_MODEL)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--update-baseline", action="store_true")
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()

    report = evaluate(args.model, args.verbose)
    print(json.dumps({"model": args.model, **report}, indent=2))
    if args.update_baseline:
        BASELINE.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(f"Baseline written to {BASELINE.name}")
    if args.check:
        found = regressions(report, json.loads(BASELINE.read_text(encoding="utf-8")))
        if found:
            print("Regressions:\n  " + "\n  ".join(found), file=sys.stderr)
            return 1
        print("No regressions against baseline.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
