# Copyright (C) 2024 Chase Manning <chase@manning.dev>
# Copyright (C) 2026 Leonid Dalin <infoLeonid@protonmail.com> & Chase Manning <chase@manning.dev>
#
# Original code by Chase Manning is released under the MIT License.
# Modifications and additions for version 5 onwards are released under
# the GNU Affero General Public License v3.0 (AGPL-3.0-or-later).
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published
# by the Free Software Foundation, either version 3 of the License, or
# any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with this program. If not, see <https://www.gnu.org/licenses/>.
r"""Persist card data to JSON files on disk.

Writes both per-set files and an aggregated master file. Merges
new cards into existing records, syncs alternate version references
in both directions, and maintains the expansions index.
"""

import os
import re
from constants import (CARDS_JSON_PATH, EXPANSIONS_JSON_PATH, GITHUB_BASE_URL,
                       PNG_PACKS_DIR, PROMO_PREFIXES, PROMO_SET_RELEASES,
                       V4_JSON_PATH, V5_CARDS_URL_BASE, V5_DIR, WEBP_PACKS_DIR)
from utils import (set_code_to_prefix, slugify, _load_existing_json,
                   minified_path, write_json_pair)

import projections




def _set_sort_key(set_code):
    r"""_set_sort_key(set_code) -> tuple

    Split a set code into ``(letters, number, suffix)`` so codes sort
    naturally. A plain string sort puts ``b10`` between ``b1`` and
    ``b1a``; this puts it after ``b1a``, which is release order.

    Args:
        set_code (str): a lowercase set prefix such as ``"b1a"`` or ``"pa"``

    Returns:
        tuple: ``(str, int, str)`` sort key
    """
    match = re.match(r"([a-z]+)(\d*)([a-z]*)", set_code)
    if not match:
        return (set_code, 0, "")
    return (match.group(1), int(match.group(2) or 0), match.group(3))


def _card_number(card):
    r"""_card_number(card) -> int

    Card number as an integer, so cards sort 9, 10, 11 rather than
    10, 11, 9.

    Args:
        card (dict): a card with an ``id`` like ``"a1-001"``

    Returns:
        int: the numeric part of the card ID
    """
    return int(card["id"].rsplit("-", 1)[1])




def read_all_v5_cards():
    r"""read_all_v5_cards() -> list of dict

    Read every card from every set stored under ``V5_DIR``. Each
    subdirectory of ``V5_DIR`` is named after a set prefix (e.g.
    ``a1``, ``pa``). The JSON file inside has the same name as the
    directory (e.g. ``a1/a1.json``). Cards from all sets are collected
    into a single flat list.

    Directories are walked in sorted order. Filesystem order varies by
    platform, and the published payloads are built from this list, so an
    unsorted walk would rewrite every payload on a machine whose
    directory order differs from the one that last wrote them.

    Returns:
        list of dict: all cards across all sets. Each dict is the
        card in v5 format as written by :func:`write_set_file` or
        :func:`compile_v5_database`.
    """
    cards = []
    for item in sorted(os.listdir(V5_DIR)):
        set_dir = os.path.join(V5_DIR, item)
        if os.path.isdir(set_dir):
            cards.extend(_load_existing_json(os.path.join(set_dir, f"{item}.json")))
    return cards


def sync_alternate_versions(all_cards):
    r"""sync_alternate_versions(all_cards)

    Make alternate version references bidirectional. When card A
    lists card B in its ``alternate_versions`` array, card B should
    also list card A. This function groups all cards connected through
    alternate version references using a union-find (disjoint set)
    data structure, then replaces each card's ``alternate_versions``
    list with all other cards in its group.

    The grouping works as follows: for each card, the card's ID is
    unioned with the ID of every alternate version it references.
    After all unions are done, cards sharing a root are in the same
    group. Each group with two or more members gets its
    ``alternate_versions`` lists rewritten to include every other
    member, sorted by set code then card number.

    .. note::

        This function mutates the card dicts in ``all_cards`` in
        place. It modifies the ``alternate_versions`` key on each
        card that belongs to a multi-card group.

    .. note::

        Alternate version IDs that do not correspond to any card in
        ``all_cards`` (for example, cards from a set not yet scraped)
        are included in the union-find but are skipped when building
        the final alternate versions lists. They still influence
        grouping: if card A references card B, and card B is not in
        the list, card A still ends up in a group of size 1 and gets
        an empty alternate versions list.

    Args:
        all_cards (list of dict): all cards across all sets. Each
            card must have an ``id`` key (str, e.g. ``"a1-001"``) and
            an ``alternate_versions`` key (list of dict, where each
            dict has ``set_code`` and ``id`` keys).
    """
    parent = {}

    def find(i):
        if parent.setdefault(i, i) == i:
            return i
        parent[i] = find(parent[i])
        return parent[i]

    for c in all_cards:
        for alt in c.get("alternate_versions", []):
            parent[find(c["id"])] = find(f"{alt['set_code']}-{str(alt['id']).zfill(3)}")

    groups = {}
    for node in parent:
        groups.setdefault(find(node), set()).add(node)

    lookup = {c["id"]: c for c in all_cards}
    for group in groups.values():
        alts = sorted([{"set_code": lookup[i]["set_code"], "set_name": lookup[i]["set_name"],
                        "id": int(lookup[i]["id"].split("-")[1]), "rarity": lookup[i]["rarity"] or "Promo"} for i in
                       group if
                       i in lookup], key=lambda x: (x["set_code"], x["id"]))
        for i in group:
            if i in lookup:
                lookup[i]["alternate_versions"] = [a for a in alts if f"{a['set_code']}-{str(a['id']).zfill(3)}" != i]


def _merge(existing, new_cards):
    r"""_merge(existing, new_cards) -> (list, int)

    Merge ``new_cards`` over ``existing`` by ID, preserving the order of
    existing entries and appending genuinely new ones. Returns the merged
    list and the count of IDs that were not already present.
    """
    merged = {c["id"]: c for c in existing}
    added = len([c for c in new_cards if c["id"] not in merged])
    for c in new_cards:
        merged[c["id"]] = c
    return list(merged.values()), added


def write_set_file(new_cards):
    r"""write_set_file(new_cards) -> int

    Merge ``new_cards`` into the per-set v5 file at
    ``V5_DIR/{prefix}/{prefix}.json``, sorted by card number, and write the
    minified sibling alongside it.

    Args:
        new_cards (list of dict): v5 cards for a single set. Must be
            non-empty; the set prefix is read from ``new_cards[0]["set_code"]``.

    Returns:
        int: how many of ``new_cards`` were not already on disk

    Raises:
        IndexError: if ``new_cards`` is empty
    """
    prefix = new_cards[0]["set_code"]
    set_dir = os.path.join(V5_DIR, prefix)
    os.makedirs(set_dir, exist_ok=True)
    set_json_path = os.path.join(set_dir, f"{prefix}.json")

    merged, added = _merge(_load_existing_json(set_json_path), new_cards)
    merged.sort(key=_card_number)
    write_json_pair(merged, set_json_path)
    return added


def append_to_v4(new_cards):
    r"""append_to_v4(new_cards) -> int

    Merge ``new_cards`` into the single legacy v4 file at ``V4_JSON_PATH``
    and write the minified sibling. Existing cards keep their positions;
    new ones are appended.

    Args:
        new_cards (list of dict): cards already in v4 format, as produced
            by :func:`transformer.downgrade_to_v4`

    Returns:
        int: how many of ``new_cards`` were not already on disk
    """
    os.makedirs(os.path.dirname(V4_JSON_PATH), exist_ok=True)
    existing = _load_existing_json(V4_JSON_PATH) or _load_existing_json(minified_path(V4_JSON_PATH))
    merged, added = _merge(existing, new_cards)
    write_json_pair(merged, V4_JSON_PATH)
    return added


def compile_v5_database():
    r"""compile_v5_database()

    Rebuild the v5 card database from the per-set files on disk.
    Reads all cards, syncs alternate version references, regroups by
    set, saves each set's file, builds the expansions index in
    memory, and writes a master ``cards.json`` containing every card
    sorted by set code then card ID.

    Call this after all sets are scraped and updated, to get the
    final consistent database.

    The steps are:

    1. Read all cards from all set directories under ``V5_DIR``.
    2. Call :func:`sync_alternate_versions` to make alternate version
       references bidirectional.
    3. Group cards by ``set_code``.
    4. For each set, sort by numeric card number, save to
       ``V5_DIR/{prefix}/{prefix}.json``, and build its expansion
       entry with :func:`build_expansion_entry`.
    5. Write the whole expansions index in one call, once every set
       has been processed.
    6. Sort all cards by natural set order then card number and save
       to ``V5_DIR/cards.json``.
    """
    os.makedirs(V5_DIR, exist_ok=True)
    artwork = pack_artwork()
    all_cards = read_all_v5_cards()
    sync_alternate_versions(all_cards)

    set_groups = {}
    for c in all_cards:
        set_groups.setdefault(c["set_code"], []).append(c)

    expansions = _load_existing_json(EXPANSIONS_JSON_PATH)
    by_id = {e["id"]: e for e in expansions}

    for prefix, cards in set_groups.items():
        cards.sort(key=_card_number)
        write_json_pair(cards, os.path.join(V5_DIR, prefix, f"{prefix}.json"))
        if cards:
            entry = build_expansion_entry(prefix, cards[0]["set_name"], cards, artwork)
            if prefix in by_id:
                by_id[prefix].update(entry)
            else:
                expansions.append(entry)
                by_id[prefix] = entry

    write_json_pair(expansions, EXPANSIONS_JSON_PATH)

    all_cards.sort(key=lambda c: (_set_sort_key(c["set_code"]), _card_number(c)))
    write_json_pair(all_cards, CARDS_JSON_PATH)

    projections.compile_projections(all_cards, V5_DIR)


def pack_names(directory, suffix):
    """The pack ids a pack folder holds, or an error naming the folder it lacks."""
    try:
        return {name[:-len(suffix)] for name in os.listdir(directory) if name.endswith(suffix)}
    except FileNotFoundError:
        raise FileNotFoundError(f"pack artwork folder is missing: {directory}") from None


def pack_artwork():
    """Pack ids that have artwork in both the webp and the png pack folders."""
    shared = pack_names(WEBP_PACKS_DIR, ".webp") & pack_names(PNG_PACKS_DIR, ".png")
    if not shared:
        raise RuntimeError("no pack artwork matches both folders: "
                           f"{WEBP_PACKS_DIR} and {PNG_PACKS_DIR}")
    return shared


def build_expansion_entry(prefix, expansion_name, cards, artwork=None):
    r"""build_expansion_entry(prefix, expansion_name, cards, artwork=None) -> dict

    Build one expansion index entry. It writes nothing, so the caller
    decides when the index hits disk; the only read is the pack-artwork
    lookup when the caller does not supply one.

    Packs come from the distinct ``pack`` values, excluding the
    ``"Shared(...)"`` marker and the expansion name itself, neither of
    which names a real pack. A set with no named packs gets a single
    generic ``"Booster"``. Promo sets date themselves from
    ``PROMO_SET_RELEASES`` and show pack artwork only where a file exists,
    since the game gives promo cards neither.

    Args:
        prefix (str): lowercase set prefix (e.g. ``"a1"``, ``"pa"``)
        expansion_name (str): human-readable name
        cards (list of dict): every card in the set
        artwork (set of str): pack ids with a webp and a png on disk

    Returns:
        dict: ``id``, ``name``, ``release_date``, ``total_cards``,
        ``cards_url``, ``cards_url_min``, ``packs``
    """
    is_promo = prefix in PROMO_PREFIXES
    artwork = pack_artwork() if artwork is None else artwork

    def pack_entry(pack_id, name):
        painted = not is_promo or pack_id in artwork
        return {
            "id": pack_id,
            "name": name,
            "image": f"{GITHUB_BASE_URL}/webp/packs/{pack_id}.webp" if painted else None,
            "image_png": f"{GITHUB_BASE_URL}/png/packs/{pack_id}.png" if painted else None,
        }

    unique_packs = sorted({c["pack"] for c in cards
                           if not c["pack"].startswith("Shared(") and c["pack"] != expansion_name})
    packs = ([pack_entry(f"{prefix}-booster", "Booster")] if not unique_packs
             else [pack_entry(f"{prefix}-{slugify(name)}", name) for name in unique_packs])

    dates = [c["release_date"] for c in cards if c.get("release_date")]
    entry = {
        "id": prefix,
        "name": expansion_name,
        "release_date": min(dates) if dates else PROMO_SET_RELEASES.get(prefix),
        "total_cards": len(cards),
        "cards_url": f"{V5_CARDS_URL_BASE}/{prefix}/{prefix}.json",
        "cards_url_min": f"{V5_CARDS_URL_BASE}/{prefix}/{prefix}.min.json",
    }
    for variant, url_stem, _path, _builder in projections.SHARD_VARIANTS:
        entry[f"{url_stem}_url"] = f"{V5_CARDS_URL_BASE}/{prefix}/{prefix}.{variant}.json"
        entry[f"{url_stem}_url_min"] = (
            f"{V5_CARDS_URL_BASE}/{prefix}/{prefix}.{variant}.min.json")
    entry["packs"] = packs
    return entry


def update_expansions(set_code, expansion_name, cards, artwork=None):
    r"""update_expansions(set_code, expansion_name, cards, artwork=None) -> list of dict

    Build or update the entry for a set in the expansions index file
    at ``EXPANSIONS_JSON_PATH``. Creates the entry if it does not
    exist, then fills in the name, release date, total card count,
    pack list, and URLs to the set's JSON files on GitHub.

    A convenience wrapper for single-set updates: it reads the whole
    index, builds one entry with :func:`build_expansion_entry`, and
    writes the whole index back. :func:`compile_v5_database` updates
    every set in one pass instead, so it batches the writes itself
    rather than calling this per set.

    Args:
        set_code (str): the set code (e.g. ``"A1"``, ``"P-A"``)
        expansion_name (str): human-readable expansion name
            (e.g. ``"Genetic Apex"``)
        cards (list of dict): all cards in the set. Each card must
            have ``pack``, ``release_date``, and ``set_code`` keys.
        artwork (set of str, optional): pack ids with a webp and a png on
            disk. Looked up when the caller does not supply one.

    Returns:
        list of dict: the pack objects for this expansion. Each dict
        has ``id``, ``name``, ``image``, and ``image_png`` keys. The
        image URLs point to the GitHub raw content CDN.
    """
    prefix = set_code_to_prefix(set_code)
    expansions = _load_existing_json(EXPANSIONS_JSON_PATH)
    entry = build_expansion_entry(prefix, expansion_name, cards, artwork)

    existing = next((e for e in expansions if e["id"] == prefix), None)
    if existing:
        existing.update(entry)
    else:
        expansions.append(entry)

    write_json_pair(expansions, EXPANSIONS_JSON_PATH)
    return entry["packs"]