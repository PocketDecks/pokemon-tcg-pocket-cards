"""The source audit's parsers and verdicts.

The audit only earns a CI failure when a second source backs Bulbapedia against
our payload, so the vote logic is pinned here alongside the two parser traps
that produced false positives before: a repeated energy cost, and a free attack
that Limitless renders as a ``0`` symbol.
"""
import time

import pytest

import audit_sources as audit

PAGE = """{{TCG Card Infobox/Pokémon/Pocket
| hp = 50
| weakness = Darkness
| retreat cost = 2
| illustrator = Nisota Niso
}}
{{Cardtext/Attack/Pocket
| cost = {{e|Psychic}}
| name = Lick
| damage = 20
}}
"""
WIKI = {"hp": 50, "weakness": "Darkness", "retreat": 2,
        "attacks": [{"name": "Lick", "damage": 20, "cost": "P"}]}


def view(hp=50, weakness="Darkness", retreat=2, attacks=None):
    attacks = attacks if attacks is not None else {"1": {"name": "Lick", "damage": 20, "cost": "P"}}
    return audit.payload_view({"health": hp, "weakness": weakness, "retreat": retreat, "attacks": attacks})


class TestEnergyCost:
    def test_a_repeated_cost_expands_to_every_symbol(self):
        assert audit.energy_cost("{{repeat|{{e|Colorless}}|4}}") == "CCCC"

    def test_plain_costs_are_read_in_order(self):
        assert audit.energy_cost("{{e|Fire}}{{e|Colorless}}") == "RC"

    def test_a_repeat_and_a_plain_cost_add_up(self):
        assert audit.energy_cost("{{e|Fighting}}{{repeat|{{e|Colorless}}|2}}") == "FCC"

    def test_an_empty_cost_is_empty(self):
        assert audit.energy_cost("") == ""

    def test_a_lower_case_energy_name_in_a_cost_is_read(self):
        assert audit.energy_cost("{{e|lightning}}") == "L"

    def test_the_wiki_spells_a_free_cost_none(self):
        assert audit.energy_cost("{{e|None}}") == ""
        ours = view(attacks={"1": {"name": "Flail", "damage": 30, "cost": "0"}})
        theirs = dict(WIKI, attacks=[{"name": "Flail", "damage": 30, "cost": ""}])
        assert audit.diff(ours, theirs) == []

    def test_an_unknown_energy_name_is_not_read_as_a_free_attack(self):
        assert audit.energy_cost("{{e|Mystery}}") == "?"
        ours = view(attacks={"1": {"name": "Lick", "damage": 20, "cost": "0"}})
        theirs = dict(WIKI, attacks=[{"name": "Lick", "damage": 20, "cost": "?"}])
        assert audit.diff(ours, theirs) == [["attack1.cost", "0", "?"]]


class TestBulbapedia:
    def test_infobox_values_are_read(self):
        stats = audit.bulbapedia_stats(PAGE)
        assert (stats["hp"], stats["weakness"], stats["retreat"]) == (50, "Darkness", 2)

    def test_an_attack_is_read(self):
        assert audit.bulbapedia_stats(PAGE)["attacks"] == WIKI["attacks"]

    def test_a_page_without_an_hp_field_reports_none(self):
        stats = audit.bulbapedia_stats("{{TCG Card Infobox/Pokémon/Pocket\n| hp =\n}}")
        assert stats["hp"] is None


class TestDiff:
    def test_a_weakness_the_page_does_not_supply_is_not_a_clash(self):
        assert audit.diff(view(weakness="Grass"), dict(WIKI, weakness=None)) == []

    def test_a_confirmed_empty_weakness_matches(self):
        assert audit.diff(view(weakness="none"), dict(WIKI, weakness="")) == []

    def test_an_unread_hp_is_not_a_clash(self):
        assert audit.diff(view(hp=70), dict(WIKI, hp=None)) == []

    def test_an_unread_retreat_is_not_a_clash(self):
        assert audit.diff(view(retreat=1), dict(WIKI, retreat=None)) == []

    def test_a_zero_retreat_is_still_compared(self):
        assert audit.diff(view(retreat=0), dict(WIKI, retreat=2)) == [["retreat", 0, 2]]

    def test_an_empty_weakness_field_is_a_confirmed_none(self):
        page = """{{TCG Card Infobox/Pokémon/Pocket
| hp = 50
| weakness =
}}"""
        assert audit.bulbapedia_stats(page)["weakness"] == ""

    def test_a_free_attack_matches_an_empty_wiki_cost(self):
        ours = view(attacks={"1": {"name": "Flail", "damage": 30, "cost": "0"}})
        theirs = dict(WIKI, attacks=[{"name": "Flail", "damage": 30, "cost": ""}])
        assert audit.diff(ours, theirs) == []

    def test_no_weakness_matches_an_empty_wiki_field(self):
        assert audit.diff(view(weakness=""), dict(WIKI, weakness=None)) == []

    def test_no_damage_matches_a_blank_damage_cell(self):
        ours = view(attacks={"1": {"name": "Lick", "damage": None, "cost": "P"}})
        theirs = dict(WIKI, attacks=[{"name": "Lick", "damage": "", "cost": "P"}])
        assert audit.diff(ours, theirs) == []

    def test_a_damage_value_the_blank_cell_contradicts_is_ours(self):
        ours = view(attacks={"1": {"name": "Lick", "damage": 20, "cost": "P"}})
        theirs = dict(WIKI, attacks=[{"name": "Lick", "damage": None, "cost": "P"}])
        serebii = dict(WIKI, attacks=[{"name": "Lick", "damage": "", "cost": "P"}])
        assert audit.verdicts(ours, theirs, serebii, serebii) == {"attack1.damage": "ours"}

    def test_a_wrong_hp_is_reported(self):
        assert audit.diff(view(hp=60), WIKI) == [["hp", 60, 50]]

    def test_a_wrong_attack_cost_is_reported(self):
        ours = view(attacks={"1": {"name": "Lick", "damage": 20, "cost": "D"}})
        assert audit.diff(ours, WIKI) == [["attack1.cost", "D", "P"]]


class TestBraces:
    def test_a_run_of_closing_braces_does_not_overlap(self):
        block = "{{Cardtext/Attack/Pocket|name=Lick|cost={{repeat|{{e|Colorless}}|4}}}}"
        assert audit.simple_params(block)["cost"] == "{{repeat|{{e|Colorless}}|4}}"

    def test_a_nested_block_is_found_by_its_full_extent(self):
        text = "{{Cardtext/Attack/Pocket|name=Lick|effect={{cat|Volkner|Volkner}}}}\nfooter"
        assert audit.template_blocks(text, "Cardtext/Attack")[0].endswith("}}}}")


class TestThrottle:
    def test_a_live_budget_still_waits(self, monkeypatch):
        slept = []
        monkeypatch.setattr(audit.time, "sleep", slept.append)
        audit.throttle(time.monotonic() + 60)
        assert slept == [0.4]

    def test_a_spent_budget_does_not_wait(self, monkeypatch):
        slept = []
        monkeypatch.setattr(audit.time, "sleep", slept.append)
        audit.throttle(time.monotonic() - 1)
        assert slept == []


class TestUnreadPage:
    def test_a_limitless_page_without_a_card_raises(self, monkeypatch):
        monkeypatch.setattr(audit, "get", lambda *args, **kwargs: "<html><p>Maintenance</p></html>")
        with pytest.raises(LookupError, match="pa 1"):
            audit.limitless_stats("pa", 1)

    def test_a_serebii_page_without_a_card_raises(self, monkeypatch):
        monkeypatch.setattr(audit, "get", lambda *args, **kwargs: "<html><body>Maintenance</body></html>")
        with pytest.raises(LookupError, match="Promo-A 1"):
            audit.serebii_stats("Promo-A", 1)

    def test_an_unread_page_is_not_read_as_zero_attacks(self):
        assert audit.verdicts(view(hp=70), WIKI, {"error": "no page"}, {"error": "no page"}) == {
            "hp": "unresolved"}


class TestVerdicts:
    def test_a_second_source_backing_bulbapedia_makes_it_ours(self):
        fields = audit.verdicts(view(hp=60), WIKI, view(hp=60), view(hp=50))
        assert fields == {"hp": "ours"}
        assert audit.row_verdict(fields) == "ours"

    def test_a_second_source_backing_us_makes_it_bulbapedia(self):
        assert audit.verdicts(view(hp=40), WIKI, view(hp=40), view(hp=40)) == {"hp": "bulbapedia"}

    def test_no_second_source_leaves_the_row_unresolved(self):
        fields = audit.verdicts(view(hp=60), WIKI, view(hp=60), None)
        assert fields == {"hp": "unresolved"}
        assert audit.row_verdict(fields) == "unresolved"

    def test_a_third_value_leaves_the_field_unresolved(self):
        assert audit.verdicts(view(hp=60), WIKI, view(hp=60), view(hp=70)) == {"hp": "unresolved"}

    def test_the_second_attack_slot_is_voted_on_its_own_damage(self):
        ours = view(attacks={"1": {"name": "Lick", "damage": 20, "cost": "P"},
                             "2": {"name": "Bite", "damage": 40, "cost": "C"}})
        theirs = dict(WIKI, attacks=[{"name": "Lick", "damage": 20, "cost": "P"},
                                     {"name": "Bite", "damage": 50, "cost": "C"}])
        serebii = dict(WIKI, attacks=[{"name": "Lick", "damage": 10, "cost": "P"},
                                      {"name": "Bite", "damage": 50, "cost": "C"}])
        assert audit.verdicts(ours, theirs, ours, serebii) == {"attack2.damage": "ours"}

    def test_an_attack_count_clash_is_voted_on_the_counts(self):
        ours = view(attacks={"1": {"name": "Lick", "damage": 20, "cost": "P"}})
        theirs = dict(WIKI, attacks=[{"name": "Lick", "damage": 20, "cost": "P"},
                                     {"name": "Bite", "damage": 40, "cost": "C"}])
        assert audit.verdicts(ours, theirs, theirs, theirs) == {"attacks": "ours"}

    def test_a_source_that_failed_to_load_takes_no_part(self):
        ours = view(attacks={"1": {"name": "Lick", "damage": 20, "cost": "P"}})
        theirs = dict(WIKI, attacks=[{"name": "Lick", "damage": 20, "cost": "P"},
                                     {"name": "Bite", "damage": 40, "cost": "C"}])
        assert audit.verdicts(ours, theirs, ours, {"error": "timeout"}) == {"attacks": "unresolved"}

    def test_a_matched_attack_is_still_compared_after_a_count_clash(self):
        ours = view(attacks={"1": {"name": "Lick", "damage": 10, "cost": "P"}})
        theirs = dict(WIKI, attacks=[{"name": "Lick", "damage": 20, "cost": "P"},
                                     {"name": "Bite", "damage": 40, "cost": "C"}])
        fields = audit.verdicts(ours, theirs, theirs, theirs)
        assert fields == {"attacks": "ours", "attack1.damage": "ours"}

    def test_an_attack_only_we_carry_is_not_paired_by_position(self):
        ours = view(attacks={"1": {"name": "Bite", "damage": 40, "cost": "C"}})
        theirs = dict(WIKI, attacks=[{"name": "Lick", "damage": 20, "cost": "P"},
                                     {"name": "Bite", "damage": 40, "cost": "C"}])
        assert audit.named_attack_diffs(ours, theirs) == []

    def test_a_cost_clash_is_voted_on_its_letters(self):
        ours = view(attacks={"1": {"name": "Lick", "damage": 20, "cost": "P"}})
        theirs = dict(WIKI, attacks=[{"name": "Lick", "damage": 20, "cost": "PP"}])
        assert audit.verdicts(ours, theirs, ours, ours) == {"attack1.cost": "bulbapedia"}

    def test_attacks_printed_in_reverse_order_are_paired_by_name(self):
        ours = view(attacks={"1": {"name": "Razor Leaf", "damage": 60, "cost": "GC"},
                             "2": {"name": "Giant Bloom", "damage": 100, "cost": "GGC"}})
        theirs = dict(WIKI, attacks=[{"name": "Giant Bloom", "damage": 100, "cost": "GGC"},
                                     {"name": "Razor Leaf", "damage": 60, "cost": "GC"}])
        assert audit.diff(ours, theirs) == []

    def test_a_single_attack_name_is_corroborated(self):
        ours = view(attacks={"1": {"name": "Lick", "damage": 20, "cost": "P"}})
        theirs = dict(WIKI, attacks=[{"name": "Bite", "damage": 20, "cost": "P"}])
        assert audit.verdicts(ours, theirs, ours, theirs) == {"attack1.name": "ours"}

    def test_two_attack_names_in_dispute_stay_unresolved(self):
        ours = view(attacks={"1": {"name": "Lick", "damage": 20, "cost": "P"},
                             "2": {"name": "Growl", "damage": None, "cost": "C"}})
        theirs = dict(WIKI, attacks=[{"name": "Bite", "damage": 20, "cost": "P"},
                                     {"name": "Howl", "damage": None, "cost": "C"}])
        assert audit.verdicts(ours, theirs, ours, theirs) == {
            "attack1.name": "unresolved", "attack2.name": "unresolved"}

    def test_one_source_listing_a_single_attack_cannot_vote_on_two_disputes(self):
        ours = view(attacks={"1": {"name": "Lick", "damage": 20, "cost": "P"},
                             "2": {"name": "Growl", "damage": None, "cost": "C"}})
        theirs = dict(WIKI, attacks=[{"name": "Bite", "damage": 20, "cost": "P"},
                                     {"name": "Howl", "damage": None, "cost": "C"}])
        serebii = dict(WIKI, attacks=[{"name": "Bite", "damage": 20, "cost": "P"}])
        assert audit.verdicts(ours, theirs, ours, serebii) == {
            "attack1.name": "unresolved", "attack2.name": "unresolved"}

    def test_an_unreadable_cost_never_corroborates(self):
        ours = view(attacks={"1": {"name": "Lick", "damage": 20, "cost": "P"}})
        theirs = dict(WIKI, attacks=[{"name": "Lick", "damage": 20, "cost": "?"}])
        serebii = dict(WIKI, attacks=[{"name": "Lick", "damage": 20, "cost": "?"}])
        assert audit.verdicts(ours, theirs, ours, serebii) == {"attack1.cost": "unresolved"}

    def test_a_different_attack_never_corroborates_a_value(self):
        ours = view(attacks={"1": {"name": "Razor Leaf", "damage": 60, "cost": "GC"}})
        theirs = dict(WIKI, attacks=[{"name": "Razor Leaf", "damage": 100, "cost": "GC"}])
        serebii = dict(WIKI, attacks=[{"name": "Giant Bloom", "damage": 100, "cost": "GGC"}])
        assert audit.verdicts(ours, theirs, ours, serebii) == {"attack1.damage": "unresolved"}


class TestSerebii:
    PAGE = """<table>
<tr><td class="main"><b>70 HP &nbsp;</b></td></tr>
<tr><td colspan="4"><table>
<tr><td><img src="/card/image/fighting.png"></td>
<td><span class="main"><a href="/tcgpocket/dex/moves/flail.shtml"><b>Flail</b></a></span><br>
Take a <img src="/card/image/fire.png"> energy from your zone</td>
<td class="main"><b>30</b></td></tr>
</table></td></tr>
<tr><td><b>Weakness</b></td><td><img src="/tcgpocket/image/grass.png">20</td>
<td><b>Retreat Cost</b></td>
<td><img src="/tcgpocket/image/colorless.png"></td></tr>
</table>"""

    def test_values_and_attacks_are_read(self, monkeypatch):
        monkeypatch.setattr(audit, "get", lambda url: self.PAGE)
        stats = audit.serebii_stats("Promo-A", 108)
        assert (stats["hp"], stats["weakness"], stats["retreat"]) == (70, "Grass", 1)
        assert stats["attacks"] == [{"name": "Flail", "damage": 30, "cost": "F"}]

    def test_an_effect_icon_is_not_part_of_the_cost(self, monkeypatch):
        monkeypatch.setattr(audit, "get", lambda url: self.PAGE)
        assert audit.serebii_stats("Promo-A", 108)["attacks"][0]["cost"] == "F"

    def test_an_apostrophe_survives_in_the_set_path(self):
        assert audit.serebii_url("Team Rocket's Ambition", 1) == (
            "https://www.serebii.net/tcgpocket/teamrocket%27sambition/001.shtml")

    def test_a_promo_set_keeps_its_hyphen(self):
        assert audit.serebii_url("Promo-A", 22).endswith("/promo-a/022.shtml")

    def test_a_free_attack_reads_as_an_empty_cost(self, monkeypatch):
        page = """<table>
<tr><td class="main"><b>30 HP</b></td></tr>
<tr><td><img src="/card/image/empty.png" alt="None" /></td>
<td><a href="/tcgpocket/dex/moves/toastytoss.shtml"><b>Toasty Toss</b></a><br>
Take a <img src="/card/image/fire.png"> energy</td>
<td class="main"><b></b></td></tr>
<tr><td><b>Weakness</b></td><td></td>
<td><b>Retreat Cost</b></td><td></td></tr>
</table>"""
        monkeypatch.setattr(audit, "get", lambda url: page)
        stats = audit.serebii_stats("Wisdom of Sea and Sky", 32)
        assert stats["attacks"] == [{"name": "Toasty Toss", "damage": "", "cost": ""}]
        assert (stats["weakness"], stats["retreat"]) == ("", 0)


class TestLimitless:
    PAGE = """<p class="card-text-title">Phanpy - 70 HP</p>
<p class="card-text-wrr">Weakness: Grass Retreat: 2</p>
<div class="card-text-attack"><p class="card-text-attack-info">
<span class="ptcg-symbol">F</span> Flail 30</p></div>"""

    def test_values_and_attacks_are_read(self, monkeypatch):
        monkeypatch.setattr(audit, "get", lambda url: self.PAGE)
        stats = audit.limitless_stats("pa", 108)
        assert (stats["hp"], stats["weakness"], stats["retreat"]) == (70, "Grass", 2)
        assert stats["attacks"] == [{"name": "Flail", "damage": 30, "cost": "F"}]

    def test_a_promo_set_keeps_its_limitless_code(self):
        assert audit.limitless_code("pa") == "P-A"
        assert audit.limitless_code("b3b") == "B3B"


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

    def test_no_code_keeps_every_card(self):
        assert audit.select(self.CARDS, set()) == self.CARDS

    def test_an_unknown_code_stops_the_run(self):
        with pytest.raises(SystemExit, match="typo"):
            audit.select(self.CARDS, {"a1", "typo"})


class TestDeadline:
    def test_a_request_is_not_made_once_the_budget_is_gone(self, monkeypatch):
        monkeypatch.setattr(audit, "DEADLINE", time.monotonic() - 1)
        with pytest.raises(TimeoutError, match="budget"):
            audit.get("http://example.invalid/")

    def test_a_retry_is_not_waited_out_past_the_budget(self, monkeypatch):
        def boom(*args, **kwargs):
            raise OSError("refused")
        monkeypatch.setattr(audit.urllib.request, "urlopen", boom)
        monkeypatch.setattr(audit, "DEADLINE", time.monotonic() + 1)
        with pytest.raises(TimeoutError, match="budget"):
            audit.get("http://example.invalid/")


class TestLookup:
    def test_a_lookup_inside_the_budget_is_returned(self):
        assert audit.lookup(time.monotonic() + 60, lambda: {"hp": 50}) == {"hp": 50}

    def test_a_lookup_after_the_budget_never_runs(self):
        called = []
        view = audit.lookup(time.monotonic() - 1, lambda: called.append(1))
        assert view == {"error": "diagnostic budget spent"}
        assert called == []

    def test_a_failing_lookup_is_recorded(self):
        def boom():
            raise RuntimeError("timeout")
        assert audit.lookup(time.monotonic() + 60, boom) == {"error": "timeout"}


class TestMarkdown:
    def test_a_switched_off_source_is_not_claimed(self):
        report = {"compared": 2, "missing": [], "counts": {"ours": 0, "bulbapedia": 0, "unresolved": 0},
                  "checks": {"limitless": "ran", "serebii": "off"}, "mismatches": []}
        body = audit.markdown(report)
        assert "Switched off for this run: serebii." in body
        assert "Every clash was then put to Limitless and Serebii." not in body

    def test_a_spent_budget_is_named(self):
        report = {"compared": 2, "missing": [], "counts": {"ours": 0, "bulbapedia": 0, "unresolved": 0},
                  "checks": {"limitless": "budget", "serebii": "ran"}, "mismatches": []}
        assert "The budget ran out before every limitless lookup." in audit.markdown(report)

    def test_the_header_names_which_sources_the_count_covers(self):
        report = {"compared": 2, "missing": [], "counts": {"ours": 0, "bulbapedia": 0, "unresolved": 0},
                  "mismatches": []}
        body = audit.markdown(report)
        assert "Compared 2 cards against Bulbapedia." in body
        assert "Every clash was then put to Limitless and Serebii." in body

    def test_only_rows_attributed_to_us_are_listed(self):
        report = {"compared": 2, "missing": [], "counts": {"ours": 1, "bulbapedia": 1, "unresolved": 0},
                  "mismatches": [
                      {"id": "pa-022", "title": "Jigglypuff (Promo-A 22)", "verdict": "ours",
                       "fields": [["hp", 60, 50]], "field_verdicts": {"hp": "ours"}},
                      {"id": "a1-001", "title": "Bulbasaur (Genetic Apex 1)", "verdict": "bulbapedia",
                       "fields": [["hp", 70, 60]], "field_verdicts": {"hp": "bulbapedia"}}]}
        body = audit.markdown(report)
        assert "pa-022" in body and "a1-001" not in body
        assert "- our payload is wrong: 1" in body

    def test_a_field_the_second_source_does_not_back_is_left_out(self):
        report = {"compared": 1, "missing": [], "counts": {"ours": 1, "bulbapedia": 0, "unresolved": 0},
                  "mismatches": [
                      {"id": "pa-022", "title": "Jigglypuff (Promo-A 22)", "verdict": "ours",
                       "fields": [["hp", 60, 50], ["retreat", 1, 2]],
                       "field_verdicts": {"hp": "ours", "retreat": "bulbapedia"}}]}
        body = audit.markdown(report)
        assert "`hp`" in body and "`retreat`" not in body
