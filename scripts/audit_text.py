#!/usr/bin/env python3
"""Second-pass audit: stage, ability, effect text, illustrator and trainer subtype.

Companion to ``audit_sources.py``, which covers HP, retreat, weakness and attack
values. Every row here is a review item rather than a finding: Bulbapedia's
tabbed illustrator list covers every print on a combined page, and its effect
text keeps wiki markup the normaliser can flatten differently.

Usage:
    python scripts/audit_text.py [--data data/v5/cards.json] [--out audit_text.json]
                                 [--markdown audit_text.md]
"""
import argparse
import html
import json
import re
import sys
import time
import unicodedata
import urllib.parse
import urllib.request
from difflib import SequenceMatcher
from pathlib import Path

API = "https://bulbapedia.bulbagarden.net/w/api.php"
UA = "pokemon-tcg-pocket-cards/1.0 (dataset audit)"
BATCH = 50
ENERGY = {"Grass": "G", "Fire": "R", "Water": "W", "Lightning": "L", "Psychic": "P",
          "Fighting": "F", "Darkness": "D", "Metal": "M", "Dragon": "N", "Colorless": "C"}
ENERGY_LOWER = {name.lower(): letter for name, letter in ENERGY.items()}
SUBTYPES = {"Tool": "Tool", "Pokémon Tool": "Tool"}


def canonical_subtype(name):
    """Fold the two names Bulbapedia and the payload use for a Tool card."""
    return SUBTYPES.get((name or "").strip(), (name or "").strip())


def get(url):
    """Fetch a URL as text."""
    request = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(request, timeout=90) as response:
        return response.read().decode("utf-8", "replace")


def api(params):
    """Call the Bulbapedia API with the shared JSON and maxlag parameters."""
    query = dict(params, format="json", formatversion="2", maxlag="5")
    return json.loads(get(API + "?" + urllib.parse.urlencode(query)), strict=False)


def blocks(text, name):
    """Return every complete ``{{name ...}}`` block, nested braces included.

    A name that is a prefix of a longer template is ignored, so
    ``Cardtext/Ability`` finds both the plain block and ``/Pocket`` without
    swallowing ``Cardtext/AbilityHeader``.
    """
    out = []
    for match in re.finditer(r"\{\{" + re.escape(name), text):
        following = text[match.end():match.end() + 1]
        if following.isalnum() or following == "_":
            continue
        depth, index = 0, match.start()
        while index < len(text) - 1:
            pair = text[index:index + 2]
            if pair in ("{{", "}}"):
                depth += 1 if pair == "{{" else -1
                if depth == 0:
                    out.append(text[match.start():index + 2])
                    break
                index += 2
            else:
                index += 1
    return out


def params(block):
    """Split a template block into its top-level ``|key=value`` fields.

    A pipe inside ``{{...}}`` or inside a ``[[...]]`` link belongs to the value,
    not to the template, so both are skipped when splitting.
    """
    body = block[2:-2]
    fields, brace, link, chunk = {}, 0, 0, []
    index = 0
    while index < len(body):
        pair = body[index:index + 2]
        if pair in ("{{", "}}", "[[", "]]"):
            if pair == "{{":
                brace += 1
            elif pair == "}}":
                brace -= 1
            elif pair == "[[":
                link += 1
            else:
                link -= 1
            chunk.append(pair)
            index += 2
            continue
        char = body[index]
        if char == "|" and brace == 0 and link == 0:
            part = "".join(chunk)
            chunk = []
            if "=" in part:
                key, _, value = part.partition("=")
                fields[key.strip()] = value.strip()
        else:
            chunk.append(char)
        index += 1
    part = "".join(chunk)
    if "=" in part:
        key, _, value = part.partition("=")
        fields[key.strip()] = value.strip()
    return fields


def tcg_label(block):
    """The visible label of a ``{{TCG ...}}`` or ``{{DL ...}}`` template.

    ``{{TCG ID|set|name|number}}`` renders the card name and uses the number
    only to build the link target, so the name is the label there.
    """
    head, *parts = block[2:-2].split("|")
    parts = [part.strip() for part in parts]
    if len(parts) >= 3 and head.strip().upper() == "TCG ID":
        label = parts[1]
    else:
        label = parts[-1] if parts else ""
    label = re.sub(r"</?big>", "", label)
    return re.sub(r"'{2,}", "", label).strip()


def plain(text):
    """Flatten wikitext to comparable prose, keeping energy costs bracketed."""
    text = re.sub(r"\{\{TCG Icon[^{}]*\}\}", "", text)
    text = re.sub(r"\{\{(?:TCG|DL|cat|ct)[^{}]*\}\}", lambda m: tcg_label(m.group(0)), text)
    text = re.sub(r"\{\{e\|([^}|]+)\}\}",
                  lambda m: "[" + (ENERGY.get(m.group(1).strip())
                                   or ENERGY_LOWER.get(m.group(1).strip().lower())
                                   or m.group(1).strip()) + "]", text)
    text = re.sub(r"\{\{([^{}|]+)\|([^{}]*)\}\}", r"\2", text)
    text = re.sub(r"\{\{([^{}]*)\}\}", r"\1", text)
    text = re.sub(r"\[\[:?[^\]|]*\|([^\]]*)\]\]", r"\1", text)
    text = re.sub(r"\[\[:?([^\]]*)\]\]", r"\1", text)
    text = re.sub(r"</?big>", "", text)
    text = html.unescape(text).replace("\u2060", "").replace("\u200b", "")
    text = text.replace("''", "").replace("<br>", " ").replace("<br/>", " ")
    text = text.replace("–", "-").replace("—", "-").replace("−", "-")
    text = text.replace("’", "'").replace("‘", "'")
    text = unicodedata.normalize("NFKC", text)
    text = re.sub(r"\[\s*([A-Z])\s*\]", r"[\1]", text)
    return " ".join(text.split()).strip()


ILLUSTRATOR_FIELD = re.compile(r"\|\s*illustrator\s*=")


def credit_blank(text):
    """True when a template states an illustrator field but leaves it empty."""
    for match in ILLUSTRATOR_FIELD.finditer(text):
        line = text[match.end():].split("\n", 1)[0].strip()
        if not line or line.startswith("}}") or line.startswith("|"):
            return True
    return False


def illustrators(text):
    """Every illustrator named on the page, including one per print tab.

    Bulbapedia writes the field as ``|illustrator=Name`` or ``| illustrator = Name``.
    """
    found = set()
    for value in re.findall(r"\|\s*illustrator\s*=[ \t]*([^\n|]+)", text):
        name = plain(value)
        if name:
            found.add(name)
    return found


def parse_pokemon(text):
    """Read stage, ability name and effect, attack effects and illustrators."""
    info_box = blocks(text, "TCG Card Infobox/Pokémon/Pocket")
    info = params(info_box[0]) if info_box else {}
    out = {"stage": info.get("evo stage") or None, "stage_known": "evo stage" in info,
           "ability": None, "ability_effect": None,
           "attacks": [], "illustrators": illustrators(text), "credit_blank": credit_blank(text),
           "recognised": bool(info_box)}
    for block in blocks(text, "Cardtext/Ability"):
        fields = params(block)
        out["ability"] = plain(fields.get("name", "")) or None
        out["ability_effect"] = plain(fields.get("effect", "")) or None
    for block in blocks(text, "Cardtext/Attack"):
        fields = params(block)
        out["attacks"].append({"name": plain(fields.get("name", "")),
                               "effect": plain(fields.get("effect", ""))})
    return out


def parse_trainer(text):
    """Read the card class, effect text and illustrators from a trainer page."""
    found = blocks(text, "TCGTrainerText")
    fields = params(found[0]) if found else {}
    return {"class": (fields.get("class") or "").strip() or None,
            "class_known": "class" in fields,
            "effect": plain(fields.get("effect", "")),
            "recognised": bool(found),
            "illustrators": illustrators(text), "credit_blank": credit_blank(text)}


def artist_issue(card, wiki):
    """The review row for a credit the page does not list, or a missing one."""
    artist = plain(card.get("artist") or "")
    listed = wiki.get("illustrators") or set()
    if not listed:
        if wiki.get("credit_blank") and artist:
            return ["artist", artist, ""]
        return None
    if not artist:
        return ["artist", "", sorted(listed)]
    if artist.lower() not in {name.lower() for name in listed}:
        return ["artist", artist, sorted(listed)]
    return None


NUMBERS = re.compile(r"[+-]?\d+")
ENERGY_TOKEN = re.compile(r"\[[A-Z]\]")
ARTICLES = re.compile(r"\b(?:a|an|one)\b", re.I)
NEGATION = re.compile(r"\b(?:can't|cannot|can not|don't|doesn't|isn't|aren't|won't|no|not)\b", re.I)
SENTENCE = re.compile(r"(?<=[.!?;])\s+|,\s+but\s+")


def numbers(text):
    """The numbers in a text, keeping a sign and reading ``a``, ``an`` and ``one`` as one."""
    return NUMBERS.findall(ARTICLES.sub("1", text))


def energy_tokens(text):
    """The energy symbols in a text, in printed order."""
    return ENERGY_TOKEN.findall(text)


def clauses_negated(text):
    """Whether each sentence in a text carries a negation."""
    return [bool(NEGATION.search(sentence)) for sentence in SENTENCE.split(text)]


def differs(mine, theirs, threshold):
    """True when two texts disagree, including a changed number, energy or negation."""
    if numbers(mine) != numbers(theirs):
        return True
    if energy_tokens(mine) != energy_tokens(theirs):
        return True
    mine_negated, theirs_negated = clauses_negated(mine), clauses_negated(theirs)
    if len(mine_negated) == len(theirs_negated) and mine_negated != theirs_negated:
        return True
    if len(NEGATION.findall(mine)) != len(NEGATION.findall(theirs)):
        return True
    return SequenceMatcher(None, mine.lower(), theirs.lower()).ratio() < threshold


BLANK_ATTACK = {"name": "", "effect": ""}


def paired_effects(mine, theirs):
    """Pair each payload attack with the page's attack of the same name.

    An unused payload slot is left out of the decision, so a card with one
    named attack still pairs by name. An attack the page does not carry is
    left unpaired rather than compared with whatever sits in that position,
    and names that are missing or repeated fall back to the printed order.
    """
    names = [attack["name"].lower() for attack in theirs]
    if not any(attack["name"] for attack in mine) or len(set(names)) != len(names):
        return [(index, attack, theirs[index - 1] if index <= len(theirs) else BLANK_ATTACK)
                for index, attack in enumerate(mine, 1)]
    by_name = {attack["name"].lower(): attack for attack in theirs}
    pairs = []
    for index, attack in enumerate(mine, 1):
        if not attack["name"]:
            continue
        match = by_name.get(attack["name"].lower())
        if match is None:
            unnamed = theirs[index - 1] if index <= len(theirs) else None
            if unnamed is None or unnamed["name"]:
                continue
            match = unnamed
        pairs.append((index, attack, match))
    return pairs


def check_pokemon(card, wiki):
    """Compare one Pokémon card with its parsed page and list the review rows."""
    issues = []
    mine_stage = (card.get("stage") or "").strip()
    their_stage = plain(wiki["stage"] or "")
    if wiki.get("stage_known") and their_stage.lower() != mine_stage.lower():
        issues.append(["stage", mine_stage, their_stage])
    ability = card.get("ability") or {}
    mine = plain(ability.get("name") or "")
    if wiki["ability"] and (not mine or differs(mine, wiki["ability"], 0.85)):
        issues.append(["ability", mine, wiki["ability"]])
    elif mine and wiki["recognised"] and not wiki["ability"]:
        issues.append(["ability", mine, ""])
    mine_effect = plain(ability.get("effect") or "")
    if wiki["ability_effect"] and (not mine_effect
                                   or differs(mine_effect, wiki["ability_effect"], 0.9)):
        issues.append(["ability.effect", mine_effect, wiki["ability_effect"]])
    elif mine_effect and wiki["ability"] and not wiki["ability_effect"]:
        issues.append(["ability.effect", mine_effect, ""])
    mine_effects = [{"slot": slot,
                     "name": plain(((card.get("attacks") or {}).get(slot) or {}).get("name") or ""),
                     "effect": plain(((card.get("attacks") or {}).get(slot) or {}).get("effect") or "")}
                    for slot in ("1", "2")]
    for index, mine_attack, their_attack in paired_effects(mine_effects, wiki["attacks"]):
        mine_effect, their_effect = mine_attack["effect"], their_attack["effect"]
        if not mine_effect and not their_effect:
            continue
        if not mine_effect or not their_effect or differs(mine_effect, their_effect, 0.9):
            issues.append([f"effect{index}", mine_effect, their_effect])
    artist = artist_issue(card, wiki)
    if artist:
        issues.append(artist)
    return issues


def check_trainer(card, wiki):
    """Compare one trainer card with its parsed page and list the review rows."""
    issues = []
    mine = (card.get("subtype") or "").strip()
    theirs = wiki["class"] or ""
    if wiki.get("class_known", True) and canonical_subtype(mine).lower() != canonical_subtype(theirs).lower():
        issues.append(["subtype", mine, theirs])
    effect = plain(card.get("card_text") or "")
    if wiki["effect"] and (not effect or differs(effect, wiki["effect"], 0.9)):
        issues.append(["text", effect, wiki["effect"]])
    elif effect and wiki.get("recognised") and not wiki["effect"]:
        issues.append(["text", effect, ""])
    artist = artist_issue(card, wiki)
    if artist:
        issues.append(artist)
    return issues


def fetch_pages(titles):
    """Fetch Bulbapedia wikitext for every title, following redirects."""
    pages, names = {}, list(titles)
    for start in range(0, len(names), BATCH):
        chunk = names[start:start + BATCH]
        data = api({"action": "query", "prop": "revisions", "rvprop": "content",
                    "rvslots": "main", "redirects": "1", "titles": "|".join(chunk)})
        if "error" in data:
            error = data["error"]
            raise RuntimeError(f"bulbapedia: {error.get('code', '')} {error.get('info', '')}".strip())
        query = data["query"]
        for page in query.get("pages", []):
            if "missing" in page:
                continue
            pages[page["title"]] = page["revisions"][0]["slots"]["main"]["content"]
        for redirect in query.get("redirects", []):
            pages[redirect["from"]] = pages.get(redirect["to"])
        for normal in query.get("normalized", []):
            pages[normal["from"]] = pages.get(normal["to"])
        print(f"  {min(start + BATCH, len(names))}/{len(names)}", file=sys.stderr)
        time.sleep(0.3)
    return pages


def compare_card(card, text):
    """Whether the page carries a card template, and the review rows for it."""
    trainer = card["type"] == "Trainer"
    wiki = parse_trainer(text) if trainer else parse_pokemon(text)
    issues = check_trainer(card, wiki) if trainer else check_pokemon(card, wiki)
    return bool(wiki.get("recognised")), issues


def markdown(report):
    """Render the review rows as the body of a scheduled audit issue."""
    looked = f"Checked {report['compared']} cards; {len(report['rows'])} need a look."
    if report.get("unparsed"):
        looked += f" {len(report['unparsed'])} articles carried no card template."
    lines = [looked, ""]
    for row in report["rows"]:
        fields = ", ".join(f"`{field}` {mine!r} to {theirs!r}" for field, mine, theirs in row["issues"])
        title = row["title"].replace(" ", "_")
        lines.append(f"- {row['id']}: [{row['title']}](https://bulbapedia.bulbagarden.net/wiki/{title}): {fields}")
    return "\n".join(lines) + "\n"


def select(cards, wanted):
    """The cards whose set was asked for, refusing a set code no card carries."""
    unknown = sorted(wanted - {card["set_code"] for card in cards})
    if unknown:
        raise SystemExit(f"unknown set code: {', '.join(unknown)}")
    return [card for card in cards if not wanted or card["set_code"] in wanted]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", default="data/v5/cards.json")
    parser.add_argument("--sets", default="")
    parser.add_argument("--out", default="audit_text.json")
    parser.add_argument("--markdown", default="")
    args = parser.parse_args()

    cards = json.loads(Path(args.data).read_text(encoding="utf-8"))
    wanted = {code.strip() for code in args.sets.split(",") if code.strip()}
    cards = select(cards, wanted)
    titles = {}
    for card in cards:
        number = int(card["id"].split("-")[1])
        titles[f"{card['name']} ({card['set_name']} {number})"] = card
    pages = fetch_pages(titles)

    report = {"compared": 0, "unparsed": [], "missing": [], "rows": []}
    for title, card in titles.items():
        text = pages.get(title)
        if not text:
            report["missing"].append({"id": card["id"], "title": title})
            continue
        recognised, issues = compare_card(card, text)
        if recognised:
            report["compared"] += 1
        else:
            report["unparsed"].append({"id": card["id"], "title": title})
        if issues:
            report["rows"].append({"id": card["id"], "title": title, "issues": issues})

    Path(args.out).write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    if args.markdown:
        Path(args.markdown).write_text(markdown(report), encoding="utf-8")
    print(json.dumps({"compared": report["compared"], "missing": len(report["missing"]),
                      "rows": len(report["rows"])}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
