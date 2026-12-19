# Choosing a data file

The package ships the same 4,709-card dataset in several shapes. All cover the
same cards unless noted; the difference is which fields each record carries and
how much bandwidth the download costs. Every file exists as a readable
`.json` and a compact `.min.json`.

## Which file do I need?

| You are building... | Use | Import | Minified size |
| --- | --- | --- | --- |
| A web app that shows cards and needs images | **core** | `pokemon-tcg-pocket-cards/v5/core` | ~1.18 MB |
| The same, with images served from your own CDN | **core no-image** | `pokemon-tcg-pocket-cards/v5/core/no-image` | ~0.74 MB |
| A battle simulator, damage calculator or deck tool | **gameplay** | `pokemon-tcg-pocket-cards/v5/gameplay` | ~1.98 MB |
| The same, with images served from your own CDN | **gameplay no-image** | `pokemon-tcg-pocket-cards/v5/gameplay/no-image` | ~1.54 MB |
| A collection tracker, set browser or wiki | **collection** | `pokemon-tcg-pocket-cards/v5/collection` | ~3.72 MB |
| The same, with images served from your own CDN | **collection no-image** | `pokemon-tcg-pocket-cards/v5/collection/no-image` | ~2.51 MB |
| The full dataset, images served from your own CDN | **full no-image** | `pokemon-tcg-pocket-cards/v5/no-image` | ~4.69 MB |
| Anything that must not break while you catch up | **full** | `pokemon-tcg-pocket-cards` | ~5.90 MB |

Raw JSON (no npm) works too: swap the import for the matching file under
`data/v5/` on GitHub or a CDN, for example
`https://raw.githubusercontent.com/chase-mew/pokemon-tcg-pocket-cards/refs/heads/main/data/v5/cards.core.min.json`.

## What each payload contains

### gameplay: the combat model (20 fields, deeper records)

Everything a simulator needs: identity (`id`, `name`, `deckBuilderNr`), rules
(`type`, `subtype`, `subtype_2` (dual-type Pokémon only), `stage`, `evolves_from`,
`special_tags`, `ex`, `mega`),
and combat (`health`, `retreat`, `weakness`, `ability`, `attacks`,
`card_text`, `points`). `ability` and `attacks` are nested objects, which is
why this file is larger than core despite omitting `rarity`, `pack` and
images. Rarity still filters the card range (see below). Schema:
[cards.gameplay.schema.json](../data/v5/cards.gameplay.schema.json) ·
[types](../data/v5/cards.gameplay.d.ts). Minified about 1.98 MB with
`image`; the no-image sister below is about 1.54 MB.

### gameplay no-image: gameplay minus `image` (19 fields)

The same combat records with the image URL dropped, for simulators that serve
artwork themselves. Minified about 1.54 MB. Schema:
[cards.gameplay.no-image.schema.json](../data/v5/cards.gameplay.no-image.schema.json) ·
[types](../data/v5/cards.gameplay.no-image.d.ts)

### core: the flat summary (16 fields)

One flat record per card: `id`, `name`, `set_code`, `pack`, `type`, `subtype`,
`subtype_2` (dual-type Pokémon only), `stage`, `rarity`, `special_tags`, `ex`, `mega`, `health`, `points`, `deckBuilderNr`, `image`.
No nested objects, images included, collection metadata absent. The right
default when you want most of the dataset at a fraction of the full size.
Schema: [cards.core.schema.json](../data/v5/cards.core.schema.json) ·
[types](../data/v5/cards.core.d.ts)

### core no-image: core minus `image` (15 fields)

Identical to core with the image URL dropped. Use it when you derive image
paths yourself (per-set image shards, your own storage) and want the smallest
download that still describes every card. Schema:
[cards.core.no-image.schema.json](../data/v5/cards.core.no-image.schema.json) ·
[types](../data/v5/cards.core.no-image.d.ts)

### collection: the tracker's view (all prints, collection fields)

One record per **printed card** (all 4,709, including star rares and Crown
Rare, which the other projections exclude): `id`, `name`, `set_code`,
`set_name`, `pack`, `release_date`, `rarity`, `pack_points`, `art_style`,
`artist`, `flavour_text`, `alternate_versions`, `image`, `image_png`, the
collectable traits `ex`, `mega`, `shiny`, `special_tags`, plus the trading
fields `tradable`, `sharable` and `trade_cost`. It carries no gameplay data:
pair it with gameplay or core when a tool needs both. Minified about
3.72 MB. Schema:
[cards.collection.schema.json](../data/v5/cards.collection.schema.json) ·
[types](../data/v5/cards.collection.d.ts)

Trading fields (derived from rarity):

| Rarity | `tradable` | `sharable` | `trade_cost` |
| --- | :-: | :-: | --- |
| ◊, ◊◊ | true | true | 0 |
| ◊◊◊ | true | true | 1200 |
| ◊◊◊◊ | true | true | 5000 |
| ☆ illustration rare (not shiny) | true | false | 4000 |
| ☆ shiny | true | false | 10000 |
| ☆☆ full art (not shiny) | true | false | 25000 |
| ☆☆ shiny full art | true | false | 30000 |
| ☆☆☆, Crown Rare, Promo, ??? | false | false | null |

### full no-image: the full dataset minus `image` and `image_png` (32 fields)

Identical to full with both image URLs dropped, for consumers who need every
field and every print but serve artwork themselves. Records keep the dense
null-padded shape of the full payload, with the same single exception: `subtype_2` appears only on dual-type Pokémon. Schema:
[cards.no-image.schema.json](../data/v5/cards.no-image.schema.json) ·
[types](../data/v5/cards.no-image.d.ts)

### full: everything the scraper extracts (34 fields)

The complete dataset: collection metadata (`set_name`, `pack`, `release_date`,
`pack_points`, `rarity`, `art_style`, `artist`, `flavour_text`,
`alternate_versions`), the trading fields (`tradable`, `sharable`,
`trade_cost`), images in both formats, and every gameplay field.
Records keep every key with `null` for fields that do not apply; the one exception is `subtype_2`, present only on dual-type Pokémon (for example Mega Greninja ex carries `subtype` "Water", `subtype_2` "Darkness" and the `dual_type` special tag). Licensed
AGPL-3.0-or-later like the rest of version 5. Schema:
[cards.schema.json](../data/v5/cards.schema.json) ·
[types](../data/v5/cards.d.ts)

## Rules the projections follow

**Card range.** core, core no-image and gameplay keep every gameplay rarity
(`◊`, `◊◊`, `◊◊◊`, `◊◊◊◊`, `Promo`) plus any card whose `deckBuilderNr` has no
print at those rarities (3,490 of 4,709 cards). Star rares and the Crown Rare
are otherwise excluded because they share their `deckBuilderNr` with a kept
card and are cosmetic variants of it. The special packs are the exception that
matters: First Partners prints 27 of its cards at `☆` and three anomaly prints
at `???`; 22 of the star prints and all three anomaly prints exist at no other
rarity, so those 25 are kept. The full payload keeps all 4,709.

This filter has one consequence worth stating plainly: the projections are
mostly but not entirely card-complete. 1,219 prints are absent: 592 `☆`, 543
`☆☆`, all 40 `☆☆☆` and all 44 Crown Rare, including 488 `ex` prints. A payload
is therefore the wrong source for set-completion views, collectable checklists
or any tool that must show one row per printed card. A deck tool is unaffected:
every playable card has a record, and each excluded print's deck-legal twin is
present. Use the full payload when print-level completeness matters.

**Sparse records.** Projection records omit any field whose value is null.
Trainer records also omit `ex` and `mega`, and in gameplay they are trimmed
further: a non-Fossil Trainer keeps only `id`, `name`, `set_code`, `type`,
`subtype`, `card_text` and `deckBuilderNr` (Fossils are the exception below).
An absent key means the source value was null or the field was trimmed, and a
few absences carry meaning rather than absence of data: a Fossil omits
`retreat` because it cannot retreat, not because retreat does not apply. One
field runs the other way: `trade_cost` is kept as an explicit `null` on the
prints that cannot be traded, so "not tradable" reads differently from "no
price listed". The schema for each payload is the authoritative field list,
linked from each section below. The full payload keeps every key with nulls.

**Fossil exception.** Fossil trainers (Helix, Dome, Skull, Armor, Plume,
Cover, Jaw, Sail, Claw, Root) play as 40-HP Basic colourless Pokémon, so they
keep `stage`, `health`, `points` and `weakness` (`"none"`) in every
projection. They cannot retreat and have no attacks.

**Types.** Each projection ships a JSON Schema (validated in the test suite)
and a generated `.d.ts` behind a wrapper that also provides a default export.

## Core-only package

`pokemon-tcg-pocket-cards-core` publishes the core payload, its no-image sibling and the expansions index for consumers that want the core projection without the parent dataset. Its exports are `pokemon-tcg-pocket-cards-core`, `pokemon-tcg-pocket-cards-core/no-image` and `pokemon-tcg-pocket-cards-core/expansions`. Per-set shards and every other projection stay in the parent package.

## Entry points at a glance

| Import | Files |
| --- | --- |
| `pokemon-tcg-pocket-cards` | full (v5, follows the latest major) |
| `pokemon-tcg-pocket-cards/v5` | full, pinned to v5 |
| `pokemon-tcg-pocket-cards/v5/core` | core |
| `pokemon-tcg-pocket-cards/core` | alias of `/v5/core` |
| `pokemon-tcg-pocket-cards/v5/core/no-image` | core no-image |
| `pokemon-tcg-pocket-cards/core/no-image` | alias of `/v5/core/no-image` |
| `pokemon-tcg-pocket-cards/v5/gameplay` | gameplay |
| `pokemon-tcg-pocket-cards/gameplay` | alias of `/v5/gameplay` |
| `pokemon-tcg-pocket-cards/v5/gameplay/no-image` | gameplay no-image |
| `pokemon-tcg-pocket-cards/gameplay/no-image` | alias of `/v5/gameplay/no-image` |
| `pokemon-tcg-pocket-cards/v5/collection` | collection |
| `pokemon-tcg-pocket-cards/collection` | alias of `/v5/collection` |
| `pokemon-tcg-pocket-cards/expansions` | expansions index (latest) |
| `pokemon-tcg-pocket-cards/v5/expansions` | expansions index, pinned |

Pinned `./v5/...` entries keep their resolution when the root import moves to a
future major; the unpinned aliases exist for consumers already importing them.

## Per-set shards

Every root payload is also split one file per set, so a client can fetch only
the expansions it needs instead of the whole dataset. Each set directory
`data/v5/<set>/` carries the full `<set>.json` pair plus six per-variant shards,
each in pretty and minified form:

| Variant | Shard files in `data/v5/<set>/` |
| --- | --- |
| core | `<set>.core.json` · `<set>.core.min.json` |
| core no-image | `<set>.core.no-image.json` · `<set>.core.no-image.min.json` |
| gameplay | `<set>.gameplay.json` · `<set>.gameplay.min.json` |
| gameplay no-image | `<set>.gameplay.no-image.json` · `<set>.gameplay.no-image.min.json` |
| collection | `<set>.collection.json` · `<set>.collection.min.json` |
| collection no-image | `<set>.collection.no-image.json` · `<set>.collection.no-image.min.json` |

A shard holds exactly the records its root payload assigns to that set, so the
per-variant shard counts sum to the root total (3,490 across the core and
gameplay families, 4,709 for collection) and a shard record is byte-identical
to the matching record in the root payload.

Every entry in the [expansions index](../data/v5/expansions.json) links its
set's shards with six URL stems, each in `_url` and `_url_min` forms:
`cards_core_url`, `cards_core_no_image_url`, `cards_gameplay_url`,
`cards_gameplay_no_image_url`, `cards_collection_url` and
`cards_collection_no_image_url`. They follow the same `refs/heads/main` pattern
as `cards_url`, for example
`https://raw.githubusercontent.com/PocketDecks/pokemon-tcg-pocket-cards/refs/heads/main/data/v5/a1/a1.gameplay.min.json`.

Shard size scales with the set. Measured minified sizes for the largest and
smallest set (a4b, 379 cards; a1a, 86 cards):

| Variant | a4b (largest) | a1a (smallest) |
| --- | --- | --- |
| core | 119,617 B | 22,265 B |
| core no-image | 74,433 B | 13,561 B |
| gameplay | 197,597 B | 38,413 B |
| gameplay no-image | 152,413 B | 29,709 B |
| collection | 340,783 B | 65,168 B |
| collection no-image | 243,001 B | 42,980 B |

## Field comparison across payloads

| Field group | core | gameplay | collection | full |
| --- | :-: | :-: | :-: | :-: |
| Identity (`id`, `name`, `deckBuilderNr`) | ✅ | ✅ | id, name only | ✅ |
| Set context (`set_code`; full adds `set_name`, `pack`, `release_date`) | set_code only | set_code only | ✅ | ✅ |
| Rules (`type`, `subtype`, `subtype_2`, `stage`, `evolves_from`, `ex`, `mega`, `special_tags`) | partial (no `evolves_from`, `special_tags`) | ✅ | ex, mega, `special_tags` only | ✅ |
| Combat (`health`, `points`, `retreat`, `weakness`) | partial (no `retreat`, `weakness`) | ✅ | ❌ | ✅ |
| Attacks and abilities | ❌ | ✅ nested | ❌ | ✅ nested |
| Rules text (`card_text`) | ❌ | ✅ | ❌ | ✅ |
| Rarity and collection metadata | ❌ | ❌ | ✅ | ✅ |
| Trading fields (`tradable`, `sharable`, `trade_cost`) | ❌ | ❌ | ✅ | ✅ |
| Images | ✅ webp | ✅ webp | ✅ webp + png | ✅ webp + png |
| Flavour text, artist, alternate prints | ❌ | ❌ | ✅ | ✅ |

Every gameplay-rarity card appears in each payload exactly once; the columns
differ only in fields, never in card coverage (the full and collection
payloads add the cosmetic rarities on top)
