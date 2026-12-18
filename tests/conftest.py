import os
import pytest


from constants import CARDS_JSON_PATH, EXPANSIONS_JSON_PATH
from tests.utils import _load

@pytest.fixture(scope="session")
def cards():
    return _load(CARDS_JSON_PATH)


@pytest.fixture(scope="session")
def expansions():
    return _load(EXPANSIONS_JSON_PATH)


@pytest.fixture(scope="session")
def by_set(cards):
    """{set: [cards in file order]}"""
    grouped = {}
    for card in cards:
        grouped.setdefault(card["set_code"], []).append(card)
    return grouped