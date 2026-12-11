"""The text audit's parsers and comparisons.

Bulbapedia writes its illustrator field with spaces around the equals sign on
some pages and without on others, and a trainer's class reads ``Pokémon Tool``
where the payload says ``Tool``. Both were reported as findings until the
parsers learned them, so both are pinned here.
"""
import pytest

import audit_text as audit


class TestFetchPages:
    def test_an_api_error_stops_the_batch(self, monkeypatch):
        monkeypatch.setattr(audit, "api", lambda params: {
            "error": {"code": "maxlag", "info": "Waiting for a database server"}})
        with pytest.raises(RuntimeError, match="maxlag"):
            audit.fetch_pages({"Bulbasaur (Genetic Apex 1)": {}})


class TestSelect:
    CARDS = [{"set_code": "a1"}, {"set_code": "pa"}]

    def test_a_known_code_keeps_its_cards(self):
        assert audit.select(self.CARDS, {"pa"}) == [{"set_code": "pa"}]

    def test_an_unknown_code_stops_the_run(self):
        with pytest.raises(SystemExit, match="typo"):
            audit.select(self.CARDS, {"a1", "typo"})


class TestIllustrators:
    def test_a_tight_field_is_read(self):
        assert audit.illustrators("|illustrator=Asako Ito|") == {"Asako Ito"}

    def test_a_spaced_field_is_read(self):
        assert audit.illustrators("| illustrator = Akira Komayama\n") == {"Akira Komayama"}

    def test_a_blank_field_does_not_capture_the_template_close(self):
        assert audit.illustrators("|illustrator =\n}}") == set()

    def test_every_print_tab_contributes_a_name(self):
        page = """|illustrator = PLANETA Yamashita
| tab caption = Ultra Rare
|illustrator = toriyufu
"""
        assert audit.illustrators(page) == {"PLANETA Yamashita", "toriyufu"}


class TestPlain:
    def test_energy_templates_become_bracketed_letters(self):
        assert audit.plain("Heal 50 from your {{e|Grass}} Pokémon.") == "Heal 50 from your [G] Pokémon."

    def test_a_lower_case_energy_name_reads_the_same(self):
        assert audit.plain("Attach 2 {{e|lightning}} Energy") == "Attach 2 [L] Energy"

    def test_a_spaced_payload_letter_matches_the_template_form(self):
        assert audit.plain("[ G ] Pokémon") == audit.plain("{{e|Grass}} Pokémon")

    def test_a_link_keeps_its_label(self):
        assert audit.plain("Discard a [[Energy (TCG)|Energy]] card") == "Discard a Energy card"

    def test_a_tcg_id_template_keeps_its_last_parameter(self):
        text = "Put your {{TCG ID|Mew (TCG Pocket)|Mew ex|Mew '''''<big>ex</big>'''''}} into your hand."
        assert audit.plain(text) == "Put your Mew ex into your hand."

    def test_a_tcg_id_collector_number_does_not_replace_the_name(self):
        text = "If this Pokémon has {{TCG ID|Mega Rising|Lucky Mittens|220}} attached, flip 4 coins."
        assert audit.plain(text) == "If this Pokémon has Lucky Mittens attached, flip 4 coins."

    def test_a_minus_sign_reads_as_a_hyphen(self):
        assert (audit.plain("This Pokémon takes −10 damage from attacks.")
                == audit.plain("This Pokémon takes -10 damage from attacks."))

    def test_a_no_break_entity_is_dropped(self):
        assert audit.plain("it takes -&NoBreak;20 damage") == "it takes -20 damage"

    def test_a_tcg_icon_is_dropped(self):
        assert audit.plain("Lapras{{TCG Icon|ex}}") == "Lapras"

    def test_a_disambiguation_link_keeps_its_label(self):
        text = "Put your {{DL|Mew (TCG Pocket)|Mew ex|Mew '''''<big>ex</big>'''''}} into your hand."
        assert audit.plain(text) == "Put your Mew ex into your hand."

    def test_a_category_link_keeps_its_label(self):
        text = "used {{cat|TCG Pocket cards with Sweets Relay|Sweets Relay}} during your last turn"
        assert audit.plain(text) == "used Sweets Relay during your last turn"


class TestBlocks:
    def test_a_longer_template_name_is_not_a_prefix_match(self):
        assert audit.blocks("{{Cardtext/AbilityHeader|type=Fighting}}", "Cardtext/Ability") == []

    def test_the_plain_and_pocket_forms_are_both_found(self):
        page = "{{Cardtext/Ability|name=Shell Armor}}{{Cardtext/Ability/Pocket|name=Other}}"
        assert len(audit.blocks(page, "Cardtext/Ability")) == 2


class TestReport:
    def test_an_article_without_a_card_template_is_not_counted_as_checked(self):
        card = {"id": "a1-100", "type": "Trainer", "subtype": "Item", "card_text": None}
        recognised, issues = audit.compare_card(card, "| illustrator = Asako Ito\n")
        assert recognised is False
        assert issues == [["artist", "", ["Asako Ito"]]]

    def test_the_summary_names_the_unread_articles(self):
        report = {"compared": 12, "rows": [], "unparsed": [{"id": "a1-100"}]}
        assert "1 articles carried no card template" in audit.markdown(report)


class TestTrainer:
    PAGE = """{{TCGTrainerText
| class = Supporter
| effect = Heal 50 damage from 1 of your {{e|Grass}} Pokémon.
}}"""

    def test_a_pipe_inside_a_link_stays_in_the_effect(self):
        page = """{{Cardtext/Attack/Pocket
| name = Sweets Relay
| effect = If 1 of your Pokémon used [[:Category:TCG Pocket cards with Sweets Relay|Sweets Relay]] this turn.
}}"""
        block = audit.blocks(page, "Cardtext/Attack/Pocket")[0]
        assert audit.params(block)["effect"].endswith("this turn.")

    def test_the_class_and_effect_are_read(self):
        wiki = audit.parse_trainer(self.PAGE)
        assert wiki["class"] == "Supporter"
        assert wiki["effect"] == "Heal 50 damage from 1 of your [G] Pokémon."

    def test_a_tool_subtype_is_not_a_mismatch(self):
        card = {"id": "a1-100", "type": "Trainer", "subtype": "Tool", "card_text": "Attach to a Pokémon."}
        for name in ("Tool", "Pokémon Tool"):
            assert audit.check_trainer(card, {"class": name, "effect": "Attach to a Pokémon."}) == []

    def test_a_wrong_class_is_reported(self):
        card = {"id": "a1-100", "type": "Trainer", "subtype": "Item", "card_text": None}
        assert audit.check_trainer(card, {"class": "Supporter", "effect": ""}) == [[
            "subtype", "Item", "Supporter"]]

    def test_a_class_the_payload_lacks_is_reported(self):
        card = {"id": "a1-100", "type": "Trainer", "subtype": "", "card_text": None}
        assert audit.check_trainer(card, {"class": "Supporter", "effect": ""}) == [[
            "subtype", "", "Supporter"]]

    def test_a_blank_credit_on_a_trainer_page_is_reported(self):
        card = {"id": "a1-100", "type": "Trainer", "subtype": "Item", "artist": "Ken Sugimori",
                "card_text": None}
        page = "{{TCGTrainerText\n| class = Item\n| effect =\n| illustrator =\n}}"
        assert audit.check_trainer(card, audit.parse_trainer(page)) == [["artist", "Ken Sugimori", ""]]

    def test_a_class_the_page_leaves_blank_is_reported(self):
        card = {"id": "a1-100", "type": "Trainer", "subtype": "Item", "card_text": None}
        page = """{{TCGTrainerText
| class =
| effect =
}}"""
        assert audit.check_trainer(card, audit.parse_trainer(page)) == [["subtype", "Item", ""]]

    def test_text_only_the_source_has_is_a_finding(self):
        card = {"id": "a1-100", "type": "Trainer", "subtype": "Item", "card_text": None}
        assert audit.check_trainer(card, {"class": "Item", "effect": "Draw a card."}) == [
            ["text", "", "Draw a card."]]

    def test_text_only_the_payload_has_is_a_finding(self):
        card = {"id": "a1-100", "type": "Trainer", "subtype": "Item", "card_text": "Draw a card."}
        page = """{{TCGTrainerText
| class = Item
| effect =
}}"""
        assert audit.check_trainer(card, audit.parse_trainer(page)) == [["text", "Draw a card.", ""]]

    def test_a_trainer_credit_is_checked_too(self):
        card = {"id": "a1-216", "type": "Trainer", "subtype": "Item", "card_text": None,
                "artist": "Ken Sugimori"}
        page = "| illustrator = Toyste Beach\n"
        assert audit.check_trainer(card, audit.parse_trainer(page)) == [
            ["artist", "Ken Sugimori", ["Toyste Beach"]]]


class TestBraces:
    def test_a_run_of_closing_braces_does_not_overlap(self):
        block = "{{Cardtext/Attack/Pocket|name=Lick|cost={{repeat|{{e|Colorless}}|4}}}}"
        assert audit.params(block)["cost"] == "{{repeat|{{e|Colorless}}|4}}"

    def test_a_nested_block_is_found_by_its_full_extent(self):
        text = "{{Cardtext/Attack/Pocket|name=Lick|effect={{cat|Volkner|Volkner}}}}\nfooter"
        assert audit.blocks(text, "Cardtext/Attack")[0].endswith("}}}}")


class TestPokemon:
    CARD = {"id": "a1-121", "type": "Pokémon", "stage": "Basic", "artist": "Nisota Niso",
            "ability": {"name": None}, "attacks": {"1": {"effect": None}, "2": {"effect": None}}}

    def test_a_changed_number_is_a_finding(self):
        card = dict(self.CARD, attacks={"1": {"effect": "Heal 90 damage from this Pokémon."},
                                        "2": {"effect": None}})
        page = """{{Cardtext/Attack/Pocket
| name = Giant Bloom
| effect = Heal 30 damage from this Pokémon.
}}"""
        assert audit.check_pokemon(card, audit.parse_pokemon(page)) == [
            ["effect1", "Heal 90 damage from this Pokémon.", "Heal 30 damage from this Pokémon."]]

    def test_a_dropped_negation_is_a_finding(self):
        card = dict(self.CARD, attacks={"1": {"effect": "The Defending Pokémon can retreat."},
                                        "2": {"effect": None}})
        page = """{{Cardtext/Attack/Pocket
| name = Corner
| effect = The Defending Pokémon can't retreat.
}}"""
        issues = audit.check_pokemon(card, audit.parse_pokemon(page))
        assert ["effect1", "The Defending Pokémon can retreat.",
                "The Defending Pokémon can't retreat."] in issues

    def test_a_changed_energy_symbol_is_a_finding(self):
        card = dict(self.CARD, attacks={"1": {"effect": "Discard a [R] Energy from this Pokémon."},
                                        "2": {"effect": None}})
        page = """{{Cardtext/Attack/Pocket
| name = Toasty Toss
| effect = Discard a {{e|Water}} Energy from this Pokémon.
}}"""
        assert audit.check_pokemon(card, audit.parse_pokemon(page)) == [
            ["effect1", "Discard a [R] Energy from this Pokémon.",
             "Discard a [W] Energy from this Pokémon."]]

    def test_a_moved_negation_is_a_finding(self):
        ours = ("This Pokémon can retreat during your next turn. "
                "Your opponent's Active Pokémon cannot retreat during their next turn.")
        theirs = ("This Pokémon cannot retreat during your next turn. "
                  "Your opponent's Active Pokémon can retreat during their next turn.")
        card = dict(self.CARD, attacks={"1": {"effect": ours}, "2": {"effect": None}})
        page = ("{{Cardtext/Attack/Pocket\n| name = Shackle\n| effect = "
                + theirs + "\n}}")
        assert audit.check_pokemon(card, audit.parse_pokemon(page)) == [["effect1", ours, theirs]]

    def test_a_negation_that_moves_between_but_clauses_is_a_finding(self):
        ours = ("This Pokémon can retreat, but your opponent's Active Pokémon cannot "
                "retreat during their next turn.")
        theirs = ("This Pokémon cannot retreat, but your opponent's Active Pokémon can "
                  "retreat during their next turn.")
        card = dict(self.CARD, attacks={"1": {"effect": ours}, "2": {"effect": None}})
        page = ("{{Cardtext/Attack/Pocket\n| name = Shackle\n| effect = "
                + theirs + "\n}}")
        assert audit.check_pokemon(card, audit.parse_pokemon(page)) == [["effect1", ours, theirs]]

    def test_a_changed_sign_is_a_finding(self):
        card = dict(self.CARD, attacks={
            "1": {"effect": "This attack does +20 damage for each Energy attached to this Pokémon."},
            "2": {"effect": None}})
        page = """{{Cardtext/Attack/Pocket
| name = Power Up
| effect = This attack does -20 damage for each Energy attached to this Pokémon.
}}"""
        assert audit.check_pokemon(card, audit.parse_pokemon(page)) == [
            ["effect1", "This attack does +20 damage for each Energy attached to this Pokémon.",
             "This attack does -20 damage for each Energy attached to this Pokémon."]]

    def test_a_number_and_an_article_are_the_same_count(self):
        card = dict(self.CARD, attacks={"1": {"effect": "Draw 1 card."}, "2": {"effect": None}})
        page = """{{Cardtext/Attack/Pocket
| name = Draw
| effect = Draw a card.
}}"""
        assert audit.check_pokemon(card, audit.parse_pokemon(page)) == []

    def test_one_and_a_number_are_the_same_count(self):
        card = dict(self.CARD, attacks={"1": {"effect": "Switch with 1 of your Benched Pokémon."},
                                        "2": {"effect": None}})
        page = """{{Cardtext/Attack/Pocket
| name = Switch
| effect = Switch with one of your Benched Pokémon.
}}"""
        assert audit.check_pokemon(card, audit.parse_pokemon(page)) == []

    def test_an_ability_effect_that_changed_is_a_finding(self):
        card = dict(self.CARD, ability={"name": "Powder Heal",
                                        "effect": "Heal 90 damage from this Pokémon."})
        page = """{{Cardtext/Ability/Pocket
| name = Powder Heal
| effect = Heal 20 damage from this Pokémon.
}}"""
        issues = audit.check_pokemon(card, audit.parse_pokemon(page))
        assert ["ability.effect", "Heal 90 damage from this Pokémon.",
                "Heal 20 damage from this Pokémon."] in issues

    def test_a_matching_ability_effect_is_not_a_finding(self):
        card = dict(self.CARD, ability={"name": "Powder Heal",
                                        "effect": "Heal 20 damage from this Pokémon."})
        page = """{{Cardtext/Ability/Pocket
| name = Powder Heal
| effect = Heal 20 damage from this Pokémon.
}}"""
        assert audit.check_pokemon(card, audit.parse_pokemon(page)) == []

    def test_an_ability_block_without_the_pocket_suffix_is_read(self):
        card = dict(self.CARD, ability={"name": "Shell Armor",
                                        "effect": "This Pokémon takes −10 damage from attacks."})
        page = """{{Cardtext/Ability
|name=Shell Armor
|effect=This Pokémon takes –10 damage from attacks.
}}"""
        assert audit.check_pokemon(card, audit.parse_pokemon(page)) == []

    def test_an_ability_only_the_payload_has_is_a_finding(self):
        card = dict(self.CARD, ability={"name": "Powder Heal", "effect": None})
        page = "{{TCG Card Infobox/Pokémon/Pocket\n| evo stage = Basic\n}}"
        assert audit.check_pokemon(card, audit.parse_pokemon(page)) == [["ability", "Powder Heal", ""]]

    def test_an_ability_effect_only_the_payload_has_is_a_finding(self):
        card = dict(self.CARD, ability={"name": "Powder Heal",
                                        "effect": "Heal 20 damage from this Pokémon."})
        page = """{{TCG Card Infobox/Pokémon/Pocket
| evo stage = Basic
}}
{{Cardtext/Ability
|name=Powder Heal
|effect=
}}"""
        assert audit.check_pokemon(card, audit.parse_pokemon(page)) == [
            ["ability.effect", "Heal 20 damage from this Pokémon.", ""]]

    def test_an_unrecognised_page_reports_no_ability_change(self):
        card = dict(self.CARD, ability={"name": "Powder Heal", "effect": None})
        assert audit.check_pokemon(card, audit.parse_pokemon("plain wikitext")) == []

    def test_a_matching_artist_is_not_a_finding(self):
        page = "| illustrator = Nisota Niso\n"
        assert audit.check_pokemon(self.CARD, audit.parse_pokemon(page)) == []

    def test_a_credit_the_page_leaves_blank_is_reported(self):
        card = dict(self.CARD, artist="Nisota Niso")
        page = "{{TCG Card Infobox/Pokémon/Pocket\n| illustrator =\n}}"
        assert audit.check_pokemon(card, audit.parse_pokemon(page)) == [["artist", "Nisota Niso", ""]]

    def test_an_unavailable_credit_is_not_reported(self):
        card = dict(self.CARD, artist="Nisota Niso")
        page = "{{TCG Card Infobox/Pokémon/Pocket\n}}"
        assert audit.check_pokemon(card, audit.parse_pokemon(page)) == []

    def test_a_missing_credit_is_a_finding_when_the_page_has_one(self):
        card = dict(self.CARD, artist="")
        page = "| illustrator = Nisota Niso\n"
        assert audit.check_pokemon(card, audit.parse_pokemon(page)) == [
            ["artist", "", ["Nisota Niso"]]]

    def test_an_unused_slot_does_not_disable_name_matching(self):
        card = dict(self.CARD, attacks={"1": {"name": "Mega Drain",
                                              "effect": "Heal 30 damage from this Pokémon."},
                                        "2": {"effect": None}})
        page = """{{Cardtext/Attack/Pocket
| name = Pound
}}
{{Cardtext/Attack/Pocket
| name = Mega Drain
| effect = Heal 30 damage from this Pokémon.
}}"""
        assert audit.check_pokemon(card, audit.parse_pokemon(page)) == []

    def test_a_changed_effect_on_a_named_attack_is_reported(self):
        card = dict(self.CARD, attacks={"1": {"name": "Razor Leaf", "effect": None},
                                        "2": {"name": "Giant Bloom",
                                              "effect": "Heal 30 damage from this Pokémon."}})
        page = """{{Cardtext/Attack/Pocket
| name = Giant Bloom
| effect = Heal 90 damage from this Pokémon.
}}"""
        assert audit.check_pokemon(card, audit.parse_pokemon(page)) == [
            ["effect2", "Heal 30 damage from this Pokémon.", "Heal 90 damage from this Pokémon."]]

    def test_an_effect_is_compared_on_the_attack_of_the_same_name(self):
        card = dict(self.CARD, attacks={"1": {"name": "Razor Leaf", "effect": None},
                                        "2": {"name": "Giant Bloom",
                                              "effect": "Heal 30 damage from this Pokémon."}})
        page = """{{Cardtext/Attack/Pocket
| name = Giant Bloom
| effect = Heal 30 damage from this Pokémon.
}}"""
        assert audit.check_pokemon(card, audit.parse_pokemon(page)) == []

    def test_an_effect_only_the_source_has_is_a_finding(self):
        card = dict(self.CARD, attacks={"1": {"effect": None}, "2": {"effect": None}})
        page = """{{Cardtext/Attack/Pocket
| name = Giant Bloom
| effect = Heal 30 damage from this Pokémon.
}}"""
        assert audit.check_pokemon(card, audit.parse_pokemon(page)) == [
            ["effect1", "", "Heal 30 damage from this Pokémon."]]

    def test_an_ability_only_the_source_has_is_a_finding(self):
        page = """{{Cardtext/Ability/Pocket
| name = Powder Heal
}}"""
        assert audit.check_pokemon(self.CARD, audit.parse_pokemon(page)) == [
            ["ability", "", "Powder Heal"]]

    def test_an_artist_missing_from_every_print_tab_is_a_finding(self):
        page = "| illustrator = Asako Ito\n"
        assert audit.check_pokemon(self.CARD, audit.parse_pokemon(page)) == [["artist", "Nisota Niso", ["Asako Ito"]]]

    def test_a_wrong_stage_is_reported(self):
        page = "{{TCG Card Infobox/Pokémon/Pocket\n| evo stage = Stage 1\n}}"
        assert audit.check_pokemon(self.CARD, audit.parse_pokemon(page))[0] == ["stage", "Basic", "Stage 1"]

    def test_a_stage_only_the_page_has_is_reported(self):
        card = dict(self.CARD, stage="")
        page = "{{TCG Card Infobox/Pokémon/Pocket\n| evo stage = Stage 1\n}}"
        assert audit.check_pokemon(card, audit.parse_pokemon(page))[0] == ["stage", "", "Stage 1"]

    def test_a_stage_the_page_leaves_blank_is_reported(self):
        card = dict(self.CARD, stage="Stage 1")
        page = "{{TCG Card Infobox/Pokémon/Pocket\n| evo stage =\n}}"
        assert audit.check_pokemon(card, audit.parse_pokemon(page))[0] == ["stage", "Stage 1", ""]
