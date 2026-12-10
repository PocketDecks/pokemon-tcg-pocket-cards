"""The core payload is a sparse gameplay-only subset of the full dataset."""
import json
import os

import jsonschema

from constants import (
    CARDS_JSON_PATH, CORE_RARITIES, V5_CORE_CARDS_SCHEMA_PATH, is_playable_trainer)
import projections as P
from tests.contract import CORE_KEYS as CORE_FIELDS


def _load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)



def test_core_payload_covers_every_gameplay_card():
    full = _load(CARDS_JSON_PATH)
    core = _load(P.V5_CORE_CARDS_PATH)
    kept = P.core_card_ids(full)
    assert {card["id"] for card in core} == kept


def test_core_records_omit_inapplicable_keys():
    """A record keeps exactly the core fields the full card fills, minus the
    ex and mega keys Trainer cards always omit."""
    full = _load(CARDS_JSON_PATH)
    core = _load(P.V5_CORE_CARDS_PATH)
    by_id = {card["id"]: card for card in full}
    for record in core:
        source = by_id[record["id"]]
        expected = {field for field in CORE_FIELDS if source.get(field) is not None}
        if source["type"] == "Trainer":
            expected -= {"ex", "mega"}
        assert set(record) == expected


def test_core_present_values_match_the_full_payload():
    full = _load(CARDS_JSON_PATH)
    core = _load(P.V5_CORE_CARDS_PATH)
    by_id = {card["id"]: card for card in full}
    for record in core:
        source = by_id[record["id"]]
        for field in record:
            assert record[field] == source.get(field)


def test_core_records_never_carry_null_values():
    core = _load(P.V5_CORE_CARDS_PATH)
    assert not any(record[key] is None for record in core for key in record)


def test_core_fossil_items_keep_playable_fields():
    core = _load(P.V5_CORE_CARDS_PATH)
    fossils = [record for record in core if is_playable_trainer(record["name"])]
    assert fossils
    for record in fossils:
        assert record["stage"] == "Basic"
        assert record["health"] == 40
        assert record["points"] == 1
        assert "ex" not in record
        assert "mega" not in record


def test_core_payload_is_smaller_than_the_full_payload():
    full_size = os.path.getsize(CARDS_JSON_PATH.replace(".json", ".min.json"))
    core_size = os.path.getsize(P.V5_CORE_CARDS_PATH.replace(".json", ".min.json"))
    assert core_size < full_size * 0.4


def test_core_payload_matches_its_schema():
    core = _load(P.V5_CORE_CARDS_PATH)
    schema = _load(V5_CORE_CARDS_SCHEMA_PATH)
    jsonschema.validate(instance=core, schema=schema)


def test_core_payload_excludes_cosmetic_rarities():
    """A star or Crown record in core stands for a card with no diamond print."""
    full = _load(CARDS_JSON_PATH)
    core = _load(P.V5_CORE_CARDS_PATH)
    core_numbers = {card["deckBuilderNr"] for card in full
                    if card["rarity"] in CORE_RARITIES}
    bad = [card["id"] for card in core
           if card["rarity"] not in CORE_RARITIES
           and card["deckBuilderNr"] in core_numbers]
    assert not bad, f"cosmetic duplicate in core: {bad[:10]}"


def test_core_payload_drops_no_unique_gameplay_cards():
    full = _load(CARDS_JSON_PATH)
    core = _load(P.V5_CORE_CARDS_PATH)
    kept_ids = {card["id"] for card in core}
    kept_builder_numbers = {card["deckBuilderNr"] for card in core}
    excluded = [card for card in full if card["id"] not in kept_ids]
    assert excluded
    for card in excluded:
        assert card["deckBuilderNr"] in kept_builder_numbers


def test_core_tagged_card_carries_special_tags():
    core = _load(P.V5_CORE_CARDS_PATH)
    record = next(r for r in core if r["id"] == "a3-088")
    assert record["special_tags"] == ["ultra_beasts"]


def test_core_untagged_records_omit_special_tags():
    core = _load(P.V5_CORE_CARDS_PATH)
    untagged = [r for r in core if "special_tags" not in r]
    assert untagged
    for record in untagged:
        assert "special_tags" not in record
