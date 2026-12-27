from dataclasses import replace
from pathlib import Path

import pytest

from throughline.domain.deck_builder import build_deck
from throughline.domain.model import Deck, Slide
from throughline.services.stars import StarStore


@pytest.fixture
def deck() -> Deck:
    return build_deck(
        [
            Slide(0, "Intro", (), "Cities are hotter than the countryside. Trees cool streets."),
            Slide(1, "Costs", (), "One tree costs three hundred dollars. It pays back twice."),
        ],
        title="Trees",
    )


def _starred(deck: Deck) -> list[str]:
    return [p.text for p in deck.points if p.must_say]


def test_stars_survive_a_restart_and_an_edited_deck(deck, tmp_path: Path) -> None:
    """Stars lived only in memory, so quitting before a talk lost them."""
    path = tmp_path / "stars.json"
    deck = Deck(deck.title, deck.slides, deck.points, "/talks/trees.pptx")
    point = deck.points[2]
    StarStore(path).remember(deck.with_must_say([point.id]))
    assert _starred(StarStore(path).restore(deck)) == [point.text]
    assert point.text not in path.read_text(encoding="utf-8")  # no script text on disk

    renumbered = tuple(replace(p, id=f"new-{p.id}") for p in deck.points)
    edited = Deck(deck.title, deck.slides, renumbered, deck.source_path)
    assert _starred(StarStore(path).restore(edited)) == [point.text]

    other = Deck(deck.title, deck.slides, deck.points, "/talks/other.pptx")
    assert _starred(StarStore(path).restore(other)) == []

    StarStore(path).remember(deck.with_must_say([point.id], must_say=False))
    assert _starred(StarStore(path).restore(deck)) == []


def test_a_damaged_star_file_is_ignored(deck, tmp_path: Path) -> None:
    path = tmp_path / "stars.json"
    deck = Deck(deck.title, deck.slides, deck.points, "/talks/trees.pptx")
    for content in ("not json", "[]", '{"x": 3}'):
        path.write_text(content, encoding="utf-8")
        assert _starred(StarStore(path).restore(deck)) == []
