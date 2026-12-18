"""The writer adapter owns the v5 write sequence."""
from unittest.mock import patch

from constants import EXPANSIONS_JSON_PATH
from set_writer import V5Writer, writer_for


def test_writer_for_returns_the_v5_adapter():
    assert isinstance(writer_for("a1", "Genetic Apex"), V5Writer)


class TestV5Writer:
    def test_validates_writes_updates_and_validates_the_index(self):
        w = V5Writer("a1", "Genetic Apex")
        cards = [{"id": "a1-001"}]
        with patch("set_writer.validate_schema") as vs, \
             patch("set_writer.pack_artwork", return_value={"a1-mewtwo"}) as pa, \
             patch("set_writer.write_set_file", return_value=2) as wsf, \
             patch("set_writer.update_expansions", return_value=["Mewtwo"]) as ue, \
             patch("set_writer._load_existing_json", return_value=[{"id": "a1"}]) as le:
            added, packs = w.write(cards)
        assert vs.call_count == 2
        pa.assert_called_once_with()
        wsf.assert_called_once_with(cards)
        ue.assert_called_once_with("a1", "Genetic Apex", cards, {"a1-mewtwo"})
        le.assert_called_once_with(EXPANSIONS_JSON_PATH)
        assert (added, packs) == (2, ["Mewtwo"])

    def test_validates_cards_before_writing(self):
        """Schema check runs first so a broken batch never reaches disk."""
        w = V5Writer("a1", "Genetic Apex")
        cards = [{"id": "a1-001"}]
        order = []

        def fake_validate(instance, schema_path=None, label="cards"):
            order.append(("validate", label))

        def fake_write(cards):
            order.append(("write", None))
            return 1

        with patch("set_writer.validate_schema", side_effect=fake_validate), \
             patch("set_writer.write_set_file", side_effect=fake_write), \
             patch("set_writer.update_expansions", return_value=["Mewtwo"]), \
             patch("set_writer._load_existing_json", return_value=[]):
            w.write(cards)
        assert order[0] == ("validate", "cards")
        assert order[-1] == ("validate", "expansions")