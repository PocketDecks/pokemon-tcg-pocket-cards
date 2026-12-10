"""Corrections applied over what the scrape returns.

Limitless prints 60 HP for Promo-A 22, credits Promo-A 108 Phanpy to the wrong
illustrator and misspells the Haunter artist. The printed cards, Bulbapedia and
Serebii agree with the corrected values, so the pipeline carries them in
:data:`constants.SOURCE_FIXES` instead of re-asserting the wrong ones on the
next refresh. These tests pin both sides: the transform applies the table, and
the committed payloads agree with it.
"""
import pytest

import transformer
from constants import ATTACK_FIXES, SOURCE_FIXES
from set_profile import SetProfile
from tests.contract import CARD_KEYS
from tests.test_transformer import raw
from transformer import transform_cards


class _AnyNumber(dict):
    """Deck-builder numbers for every card, so no test needs the datamine."""

    def get(self, key, default=None):
        return 100


@pytest.fixture(autouse=True)
def stub_datamine(monkeypatch):
    monkeypatch.setattr(transformer, "fetch_datamine_lookup",
                        lambda: _AnyNumber())
    return None


@pytest.fixture(scope="module")
def payload():
    """Every committed card, keyed by id."""
    from constants import CARDS_JSON_PATH
    from tests.utils import _load
    return {card["id"]: card for card in _load(CARDS_JSON_PATH)}


class TestTransform:
    def test_the_scraped_value_is_replaced(self):
        card = transform_cards([raw(22, "Jigglypuff", hp=60)],
                               SetProfile.of("P-A"), "Promo-A")[0]
        assert card["id"] == "pa-022"
        assert card["health"] == 50

    def test_a_card_without_a_correction_keeps_the_scraped_value(self):
        card = transform_cards([raw(21, hp=60)], SetProfile.of("P-A"), "Promo-A")[0]
        assert card["health"] == 60

    def test_the_same_number_in_another_set_is_untouched(self):
        card = transform_cards([raw(22, hp=60)], SetProfile.of("A1"), "Genetic Apex")[0]
        assert card["health"] == 60


class TestAttackTransform:
    def test_the_scraped_attack_text_is_replaced(self):
        attacks = {"1": {"cost": "RR", "name": "Bursting Tail", "damage": 70,
                         "effect": "Discard Fire[R] Energy from this Pokémon."},
                   "2": {"cost": None, "name": None, "damage": None, "effect": None}}
        card = transform_cards([raw(22, "Flareon", attacks=attacks)],
                               SetProfile.of("B4"), "Ruler of the Skies")[0]
        assert card["id"] == "b4-022"
        assert card["attacks"]["1"]["effect"] == (
            "Discard a [R] Energy from this Pokémon. Your opponent's Active Pokémon is now Burned.")

    def test_another_card_keeps_its_scraped_attack_text(self):
        attacks = {"1": {"cost": "RR", "name": "Bursting Tail", "damage": 70,
                         "effect": "Discard Fire[R] Energy from this Pokémon."},
                   "2": {"cost": None, "name": None, "damage": None, "effect": None}}
        card = transform_cards([raw(23, "Flareon", attacks=attacks)],
                               SetProfile.of("B4"), "Ruler of the Skies")[0]
        assert card["attacks"]["1"]["effect"] == "Discard Fire[R] Energy from this Pokémon."


class TestAttackTable:
    def test_every_corrected_slot_is_published(self, payload):
        missing = [(card_id, slot) for card_id, slots in ATTACK_FIXES.items()
                   for slot in slots
                   if slot not in (payload.get(card_id, {}).get("attacks") or {})]
        assert not missing, f"ATTACK_FIXES names attacks that are not published: {missing}"

    def test_the_payloads_carry_the_attack_correction(self, payload):
        stale = {}
        for card_id, slots in ATTACK_FIXES.items():
            for slot, fields in slots.items():
                published = (payload[card_id].get("attacks") or {}).get(slot) or {}
                wrong = {name: (published.get(name), value) for name, value in fields.items()
                         if published.get(name) != value}
                if wrong:
                    stale[f"{card_id}.{slot}"] = wrong
        assert not stale, f"payload and ATTACK_FIXES disagree: {stale}"


class TestTable:
    def test_every_corrected_card_is_published(self, payload):
        missing = [card_id for card_id in SOURCE_FIXES if card_id not in payload]
        assert not missing, f"SOURCE_FIXES names cards that are not published: {missing}"

    def test_every_corrected_field_is_a_published_field(self):
        unknown = {field for fix in SOURCE_FIXES.values() for field in fix} - set(CARD_KEYS)
        assert not unknown, f"SOURCE_FIXES names fields the schema does not publish: {unknown}"

    def test_the_payloads_carry_the_correction(self, payload):
        stale = {card_id: {field: (payload[card_id].get(field), value)
                           for field, value in fix.items()
                           if payload[card_id].get(field) != value}
                 for card_id, fix in SOURCE_FIXES.items()}
        stale = {card_id: fields for card_id, fields in stale.items() if fields}
        assert not stale, f"payload and SOURCE_FIXES disagree: {stale}"
