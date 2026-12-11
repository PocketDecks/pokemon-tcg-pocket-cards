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

Promo cards carry no release date and the game gives the series no booster, so the expansions entry fills both gaps. The series date comes from `PROMO_SET_RELEASES` in `scripts/constants.py`, which mirrors Bulbapedia. A promo pack shows artwork only when both `images/webp/packs/<id>.webp` and `images/png/packs/<id>.png` exist before the index is rebuilt: the downloader skips any pack whose entry has no artwork, so it cannot fill in the first copy.

## Cross-check the sources

Two scripts compare the shipped payload with Bulbapedia. `audit_text.py` reads Bulbapedia alone, and `audit_sources.py` puts every clash to Limitless and Serebii as well. Only the values audit can attribute a row to a second source, and only its rows open or update the weekly issue. That workflow runs both scripts.

```bash
python3 scripts/audit_sources.py --out audit.json --markdown audit.md
python3 scripts/audit_text.py --out audit_text.json --markdown audit_text.md
```

`audit_sources.py` covers HP, retreat, weakness and attack name, damage and cost. Every clash carries a verdict: `ours` when Serebii backs Bulbapedia against the payload, `bulbapedia` when it backs the payload, `unresolved` when it matches neither or could not be read. `--fail-on-ours` exits non-zero only on `ours`, so a wiki typo that no other source repeats cannot fail a run; a wrong value both Bulbapedia and Serebii carry reads as `ours` and does. The Bulbapedia API raises before a report exists, which fails the run on its own. A Limitless error is recorded beside the row and changes no verdict, since Limitless takes no part in attribution; a Serebii error leaves the field `unresolved`. A successful run therefore does not prove every source answered. The Limitless value is stored beside the other two for inspection and takes no part in the verdict: it can differ from the payload, because `SOURCE_FIXES` overrides a scraped value and keeps the override through the next refresh. `--sets a1,pa` narrows a run while iterating. `--budget` caps the seconds spent on the secondary lookups; when it runs out, the rows still to be checked are recorded with an error and stay `unresolved`, a request already in flight is bounded by the time left, and the throttle between requests stops, so the report is written promptly.

`audit_text.py` covers stage, ability, effect text, illustrator and trainer class. It reads Bulbapedia alone, so its rows carry no second opinion and stay review items rather than findings: Bulbapedia's tabbed illustrator list spans every print on a combined page, and its effect text keeps wiki markup the normaliser flattens differently. Settle an illustrator row by reading the credit band off the shipped PNG.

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
cards are `☆` unless Bulbapedia shows no rarity symbol; those get the `???`
rarity, which marks an anomaly print and carries no trade price. Number the
cards from 1 upward, and give an unnumbered anomaly print the next number in
source order, because the payload contract has no gaps.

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
