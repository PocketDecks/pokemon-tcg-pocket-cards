# How-to guides

## Add a new expansion

When a new set is released on Limitless TCG, pass the set code to the expansion script.

```bash
python3 scripts/add_expansion.py b4a
```

## Update promo sets

Promo sets add cards over time. Running the command for a promo set re-scrapes the entire set from card 1. Existing entries are overwritten in place, so there is no duplication.

```bash
python3 scripts/add_expansion.py pb
```

## Scrape a chronological range of sets

If you are building the database from scratch or need to backfill multiple sets, use the arrow syntax (`->`). The script resolves the timeline and scrapes every set in chronological order.

```bash
python3 scripts/add_expansion.py 'a1->b4'
```

## Add a special pack

Special packs (`sp1`, `sp2`, ...) are not listed on Limitless TCG, so
`add_expansion.py` cannot build them. Each one gets its own directory
(`data/v5/sp1/`) and its own images (`images/webp/cards/sp1/`), the same as a
regular set, and is never folded into an A, B or C set or into the promos.

Build the set file by hand from two sources:

- the [Bulbapedia](https://bulbapedia.bulbagarden.net/wiki/) card pages, for
  stats, attacks, artists, flavour text and the card renders
- the [Flibustier datamine](https://github.com/flibustier/pokemon-tcg-pocket-database)
  `cards.extra.json`, which has the in-game health, typing, weakness and retreat
  for every card, and the deck-builder number in the image filename

Cross-check health and attack damage against
[Serebii](https://www.serebii.net/tcgpocket/) before committing: neither wiki is
free of transcription errors, and Serebii disagreed with the printed card on
two Promo-A cards that Limitless got right.

Special packs sell no pack points, so every card keeps `pack_points` null. The
cards are `☆` unless Bulbapedia shows no rarity symbol, in which case the
rarity is `???`, which marks an anomaly print: the game lists it as "???" and it
cannot be traded. Number the cards from 1 upward; an unnumbered anomaly print
takes the next number in source order, because the payload contract has no gaps.

Then regenerate the payloads:

```bash
python3 -c "import sys; sys.path.insert(0, 'scripts'); import database; database.compile_v5_database()"
```

## Output data for legacy schemas

If your application still relies on the flat v4 schema, you can force the scraper to output v4-formatted data. Add the `--mode v4` flag to format the output for the legacy schema.
```bash
python3 scripts/add_expansion.py b4 --mode v4
```

V4 output is merged into `data/v4/cards.json` and `data/v4/cards.min.json`. The minified file is the one published to npm.

Version 5.4.0 was the final v4 update with card changes; version 5.5.0 re-scraped Promo-B for currency and confirmed it byte-identical. Version 4 is a frozen legacy export and receives no further card or schema updates.
