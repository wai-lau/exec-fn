"""mtg.lookup.lookup_card: the card a player means, from a small made-up list."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "api"))
from mtg import lookup  # noqa: E402

# (name, type line), in file order: what lookup_card gives back is judged by the type line.
CARDS = [
    ("Fen Prowler", "Creature — Beast"),
    ("Fen Prowler", "Token Creature — Zombie Beast"),   # the token comes later in the file
    ("Glass Heron", "Token Creature — Bird"),           # ... or earlier
    ("Glass Heron", "Creature — Bird"),
    ("Old Lantern", "Artifact"),
    ("Old Lantern", "Card"),
    ("Spirit", "Token Creature — Spirit"),              # a token with no real card
    ("Mîr-Dûl's Côhort", "Creature — Soldier"),
    ("Hollow Ember", "Instant"),
    ("Bright Ember", "Instant"),
    ("Dying Ember", "Instant"),
    ("Pale Ember", "Instant"),
    ("Last Ember", "Instant"),
    ("Emberling", "Creature — Elemental"),
    ("Ember // Ember", "Card // Card"),
    ("Ember // Ash", "Sorcery // Sorcery"),
]


@pytest.fixture(autouse=True)
def cards(tmp_path, monkeypatch):
    path = tmp_path / "cards.json"
    path.write_text(json.dumps([
        {"name": n, "type_line": t, "oracle_id": str(i), "oracle_text": ""}
        for i, (n, t) in enumerate(CARDS)]))
    monkeypatch.setattr(lookup, "CARDS_PATH", path)
    monkeypatch.setattr(lookup, "RULINGS_PATH", tmp_path / "none.json")
    lookup._load_cards.cache_clear()
    lookup._load_rulings.cache_clear()
    yield
    lookup._load_cards.cache_clear()
    lookup._load_rulings.cache_clear()


@pytest.mark.parametrize("name,type_line", [
    ("Fen Prowler", "Creature — Beast"),
    ("Glass Heron", "Creature — Bird"),
    ("Old Lantern", "Artifact"),
    ("Spirit", "Token Creature — Spirit"),
])
def test_a_real_card_wins_over_a_token_of_the_same_name(name, type_line):
    got = lookup.lookup_card(name)
    assert got["match"] == "exact" and [c["type_line"] for c in got["cards"]] == [type_line]


@pytest.mark.parametrize("typed", [
    "Mir-Dul's Cohort", "mîr-dûl\u2019s côhort", " MIR-DUL`S COHORT "])
def test_accents_apostrophes_and_case_do_not_matter(typed):
    got = lookup.lookup_card(typed)
    assert got["match"] == "exact" and got["cards"][0]["name"] == "Mîr-Dûl's Côhort"


def test_names_that_start_with_the_query_come_first():
    names = [c["name"] for c in lookup.lookup_card("ember")["cards"]]
    assert names[:3] == ["Ember // Ash", "Ember // Ember", "Emberling"] and len(names) == 5


def test_an_unknown_name_is_none():
    assert lookup.lookup_card("Nothing Like It") == {"match": "none", "cards": []}
