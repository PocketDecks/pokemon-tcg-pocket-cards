"""Pins for the First Partners special pack (SP1).

Limitless does not list the set, so its 30 cards are the only ones in the
dataset that no scrape produced. This module records what the addendum decided
so a future refactor cannot quietly change it:

- the set is numbered 1 to 30, the three unnumbered secret Mew taking 28, 29
  and 30 in red, green and blue order
- the 27 numbered cards are ☆ Illustration Arts; the secret Mew are ??? anomaly
  prints with Full Art artwork, and the trade table marks them untradable
- nothing in the set is craftable, because special packs sell no pack points
"""
from constants import SPECIAL_PACK_PREFIXES


def test_the_set_is_complete_and_numbered_from_one(by_set):
    sp1 = by_set["sp1"]
    assert len(sp1) == 30
    numbers = [int(card["id"].rsplit("-", 1)[1]) for card in sp1]
    assert numbers == list(range(1, 31))


def test_every_card_names_the_pack_and_the_release_date(by_set):
    for card in by_set["sp1"]:
        assert card["set_name"] == "First Partners"
        assert card["pack"] == "First Partners"
        assert card["release_date"] == "2026-10-29"


def test_the_pack_is_declared_as_a_special_pack():
    assert "sp1" in SPECIAL_PACK_PREFIXES


def test_nothing_in_the_set_is_craftable(by_set):
    craftable = [card["id"] for card in by_set["sp1"] if card["pack_points"] is not None]
    assert not craftable, f"special-pack cards cannot be crafted: {craftable}"


def test_the_numbered_cards_are_illustration_arts(by_set):
    numbered = [card for card in by_set["sp1"]
                if int(card["id"].rsplit("-", 1)[1]) <= 27]
    assert len(numbered) == 27
    for card in numbered:
        assert (card["rarity"], card["art_style"]) == ("☆", "Illustration Art")


def test_the_three_secret_mew_are_anomaly_prints(by_set):
    secret = [card for card in by_set["sp1"]
              if int(card["id"].rsplit("-", 1)[1]) > 27]
    assert [card["name"] for card in secret] == ["Mew", "Mew", "Mew"]
    for card in secret:
        assert card["rarity"] == "???"
        assert card["art_style"] == "Full Art"
        assert card["tradable"] is False
        assert card["trade_cost"] is None


def test_the_secret_mew_are_prints_of_one_card(by_set):
    secret = [card for card in by_set["sp1"]
              if int(card["id"].rsplit("-", 1)[1]) > 27]
    assert len({card["deckBuilderNr"] for card in secret}) == 1
    for card in secret:
        linked = {alt["id"] for alt in card["alternate_versions"] if alt["set_code"] == "sp1"}
        assert len(linked) == 2


def test_reprints_point_at_their_dual_fusion_print(by_set):
    dual = {card["deckBuilderNr"]: card["id"] for card in by_set["c1"]}
    linked = {}
    for card in by_set["sp1"]:
        for alt in card["alternate_versions"]:
            if alt["set_code"] == "c1":
                linked[card["id"]] = alt["id"]
    assert linked, "no First Partners print references Dual Fusion"
    for sp1_id, c1_number in linked.items():
        sp1_card = next(card for card in by_set["sp1"] if card["id"] == sp1_id)
        assert dual[sp1_card["deckBuilderNr"]] == f"c1-{c1_number:03d}"
