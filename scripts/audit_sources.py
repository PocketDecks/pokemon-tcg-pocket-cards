#!/usr/bin/env python3
"""Cross-check the shipped card values against Bulbapedia, Limitless and Serebii.

Phase 1 compares every Pokémon card in ``data/v5/cards.json`` with its Bulbapedia
card page: HP, retreat cost, weakness, and each attack's name, damage and energy
cost. Phase 2 fetches Limitless, our own scrape target, and phase 3 fetches
Serebii, so each clash ends up with a verdict: ``ours`` when Serebii backs
Bulbapedia against us, ``bulbapedia`` when it backs us, and ``unresolved`` when
it matches neither or could not be read. The Limitless value is recorded beside
the others for inspection and never receives a verdict of its own.

Usage:
    python scripts/audit_sources.py [--sets a1,pa] [--out audit.json]
                                    [--markdown audit.md] [--fail-on-ours]
"""
import argparse
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

from bs4 import BeautifulSoup

from utils import serebii_slug

API = "https://bulbapedia.bulbagarden.net/w/api.php"
LIMITLESS = "https://pocket.limitlesstcg.com/cards/{set}/{num}"
SEREBII = "https://www.serebii.net/tcgpocket/{slug}/{num:03d}.shtml"
UA = "pokemon-tcg-pocket-cards/1.0 (dataset audit)"
LETTER = {
    "Grass": "G", "Fire": "R", "Water": "W", "Lightning": "L", "Psychic": "P",
    "Fighting": "F", "Darkness": "D", "Metal": "M", "Dragon": "N", "Colorless": "C",
}
ICON = {name.lower(): letter for name, letter in LETTER.items()}
APOSTROPHES = str.maketrans({"’": "'", "‘": "'", "´": "'"})
BATCH = 50
ATTACK_FIELDS = ("name", "damage", "cost")


DEADLINE = None


def remaining():
    """Seconds left in the run's diagnostic budget, or None when unbounded."""
    return None if DEADLINE is None else DEADLINE - time.monotonic()


def get(url, retries=3):
    """Fetch a URL as text, retrying a few times before giving up."""
    for attempt in range(retries):
        left = remaining()
        if left is not None and left <= 0:
            raise TimeoutError("diagnostic budget spent")
        try:
            request = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(request, timeout=60 if left is None else min(60, left)) as response:
                return response.read().decode("utf-8", "replace")
        except Exception:
            if attempt == retries - 1:
                raise
            left = remaining()
            wait = 2 * (attempt + 1)
            if left is not None and left <= wait:
                raise TimeoutError("diagnostic budget spent")
            time.sleep(wait)
    raise RuntimeError(f"no response from {url}")


def throttle(deadline, seconds=0.4):
    """Wait between live requests, but not once the budget is spent."""
    if time.monotonic() < deadline:
        time.sleep(seconds)


def api(params):
    """Call the Bulbapedia API with the shared JSON and maxlag parameters."""
    query = dict(params, format="json", formatversion="2", maxlag="5")
    return json.loads(get(API + "?" + urllib.parse.urlencode(query)))


def template_blocks(text, name):
    """Return every complete ``{{name ...}}`` block, nested braces included."""
    blocks = []
    for match in re.finditer(r"\{\{" + re.escape(name), text):
        depth, index = 0, match.start()
        while index < len(text) - 1:
            pair = text[index:index + 2]
            if pair in ("{{", "}}"):
                depth += 1 if pair == "{{" else -1
                if depth == 0:
                    blocks.append(text[match.start():index + 2])
                    break
                index += 2
            else:
                index += 1
    return blocks


def simple_params(block):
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


def clean_name(text):
    """Normalise apostrophes and strip wiki emphasis from a card or attack name."""
    return text.translate(APOSTROPHES).replace("''", "").strip()


COST_TOKEN = re.compile(r"\{\{repeat\|(.*?)\|(\d+)\}\}|\{\{e\|([^}|]+)")


FREE_COSTS = {"none", "free", "no cost"}
UNREADABLE = "?"


def letter_for(name):
    """The single-letter symbol for an energy name, in any case.

    Bulbapedia writes a free attack as ``{{e|None}}``, so that spelling is an
    empty cost rather than an unreadable one.
    """
    name = name.strip()
    if name.lower() in FREE_COSTS:
        return ""
    return LETTER.get(name) or ICON.get(name.lower(), UNREADABLE)


def energy_cost(cost_text):
    """Expand a Bulbapedia cost field into energy letters, in printed order.

    A repeated cost is written ``{{repeat|{{e|Colorless}}|4}}``, which a plain
    ``{{e|...}}`` scan reads as one symbol, so the repeat is expanded first.
    """
    letters = []
    for match in COST_TOKEN.finditer(cost_text):
        if match.group(3):
            letters.append(letter_for(match.group(3)))
            continue
        unit = [letter_for(name)
                for name in re.findall(r"\{\{e\|([^}|]+)", match.group(1))]
        letters.extend(unit * int(match.group(2)))
    return "".join(letters)


def bulbapedia_stats(text):
    """Read HP, weakness, retreat and attacks from a Bulbapedia card page."""
    stats = {"hp": None, "weakness": None, "retreat": None, "attacks": []}
    infobox = template_blocks(text, "TCG Card Infobox/Pokémon/Pocket")
    if infobox:
        fields = simple_params(infobox[0])
        if fields.get("hp", "").isdigit():
            stats["hp"] = int(fields["hp"])
        stats["weakness"] = (fields.get("weakness") or "").strip()
        retreat = fields.get("retreat cost", "")
        if retreat.isdigit():
            stats["retreat"] = int(retreat)
    for block in template_blocks(text, "Cardtext/Attack/Pocket"):
        fields = simple_params(block)
        damage = re.sub(r"[^0-9]", "", fields.get("damage", ""))
        stats["attacks"].append({
            "name": clean_name(fields.get("name", "")),
            "damage": int(damage) if damage else None,
            "cost": energy_cost(fields.get("cost", "")),
        })
    return stats


def limitless_code(set_code):
    """Map a repo set code (``pa``) to the code Limitless uses (``P-A``)."""
    if set_code.startswith("p"):
        return f"P-{set_code[1:].upper()}"
    return set_code.upper()


def limitless_stats(set_code, number):
    """Read HP, weakness, retreat and attacks from a Limitless card page."""
    soup = BeautifulSoup(get(LIMITLESS.format(set=limitless_code(set_code), num=number)), "html.parser")
    stats = {"hp": None, "weakness": None, "retreat": None, "attacks": []}
    title = soup.find("p", class_="card-text-title")
    if title is None:
        raise LookupError(f"Limitless has no card page for {set_code} {number}")
    if title:
        hp = re.search(r"-\s*(\d+)\s*HP", " ".join(title.get_text(" ").split()))
        stats["hp"] = int(hp.group(1)) if hp else None
    wrr = soup.find("p", class_="card-text-wrr")
    if wrr:
        text = wrr.get_text(" ")
        weak = re.search(r"Weakness:\s*([A-Za-z]+)", text)
        retreat = re.search(r"Retreat:\s*(\d+)", text)
        stats["weakness"] = weak.group(1) if weak else None
        stats["retreat"] = int(retreat.group(1)) if retreat else None
    for attack in soup.find_all("div", class_="card-text-attack"):
        info = attack.find("p", class_="card-text-attack-info")
        if not info:
            continue
        cost = "".join(span.get_text(strip=True) for span in info.find_all("span", class_="ptcg-symbol"))
        clone = BeautifulSoup(str(info), "html.parser")
        for span in clone.find_all("span", class_="ptcg-symbol"):
            span.decompose()
        text = " ".join(clone.get_text(" ").split())
        damage = re.search(r"(\d+)\s*[+\-×x]?\s*$", text)
        name = re.sub(r"\s*\d+\s*[+\-×x]?\s*$", "", text).strip()
        stats["attacks"].append({
            "name": clean_name(name),
            "damage": int(damage.group(1)) if damage else None,
            "cost": cost,
        })
    if not stats["attacks"]:
        raise LookupError(f"Limitless listed no attack for {set_code} {number}")
    return stats


def serebii_url(set_name, number):
    """The Serebii card URL, keeping the apostrophe and hyphen the site keeps."""
    return SEREBII.format(slug=urllib.parse.quote(serebii_slug(set_name)), num=number)


def serebii_cell(soup, label):
    """The value cell that follows a labelled cell in the card's stat table."""
    heading = soup.find("b", string=label)
    if not heading:
        return None
    cell = heading.find_parent("td")
    return cell.find_next_sibling("td") if cell else None


def serebii_weakness(soup):
    """Read the weakness icon, keeping an empty cell distinct from a missing one."""
    cell = serebii_cell(soup, "Weakness")
    if cell is None:
        return None
    icon = cell.find("img", src=re.compile(r"/tcgpocket/image/"))
    if not icon:
        return ""
    kind = re.search(r"/tcgpocket/image/(\w+)\.png", icon["src"])
    return kind.group(1).capitalize() if kind else None


def serebii_retreat(soup):
    """Count the colourless icons in the retreat cell."""
    cell = serebii_cell(soup, "Retreat Cost")
    if cell is None:
        return None
    return len(cell.find_all("img", src=re.compile(r"colorless\.png")))


def serebii_stats(set_name, number):
    """Read HP, weakness, retreat and attacks from a Serebii card page."""
    soup = BeautifulSoup(get(serebii_url(set_name, number)), "html.parser")
    stats = {"hp": None, "weakness": None, "retreat": None, "attacks": []}
    text = soup.get_text(" ")
    hp = re.search(r"(\d+)\s*HP", text)
    stats["hp"] = int(hp.group(1)) if hp else None
    stats["weakness"] = serebii_weakness(soup)
    stats["retreat"] = serebii_retreat(soup)
    for row in soup.find_all("tr"):
        if row.find("tr"):
            continue
        link = row.find("a", href=re.compile(r"/tcgpocket/dex/moves/"))
        if not link:
            continue
        cells = row.find_all("td", recursive=False)
        letters = []
        for icon in cells[0].find_all("img", src=re.compile(r"/card/image/")) if cells else []:
            if "empty.png" in icon["src"]:
                continue
            kind = re.search(r"/card/image/(\w+)\.png", icon["src"])
            letters.append(ICON.get(kind.group(1).lower(), UNREADABLE) if kind else UNREADABLE)
        damage = None
        if cells:
            last = cells[-1].find("b")
            digits = re.sub(r"[^0-9]", "", last.get_text()) if last else ""
            damage = int(digits) if digits else ""
        stats["attacks"].append({
            "name": clean_name(link.get_text(" ", strip=True)),
            "damage": damage,
            "cost": "".join(letters),
        })
    if stats["hp"] is None or not stats["attacks"]:
        raise LookupError(f"Serebii has no card page for {set_name} {number}")
    return stats


def payload_view(card):
    """Project one payload card into the five fields the audit compares."""
    attacks = []
    for slot in ("1", "2"):
        attack = (card.get("attacks") or {}).get(slot) or {}
        if attack.get("name"):
            attacks.append({
                "name": clean_name(attack["name"]),
                "damage": attack.get("damage"),
                "cost": attack.get("cost") or "",
            })
    return {
        "hp": card.get("health"),
        "weakness": card.get("weakness"),
        "retreat": card.get("retreat"),
        "attacks": attacks,
    }


def norm(value):
    """Fold the spellings both wikis use for "no weakness" into one empty value."""
    text = str(value).lower()
    return {"none": "", "": "", "null": ""}.get(text, text)


def norm_cost(cost):
    """Treat a free attack's ``0`` the same as Bulbapedia's empty cost field."""
    text = "" if cost in (None, "") else str(cost)
    return "" if set(text) <= {"0"} else "".join(sorted(text.upper()))


def norm_damage(damage):
    """Treat an attack with no damage as the empty cell both sites leave."""
    return "" if damage in (None, "") else damage


def attack_diffs(index, mine, other):
    """The fields that differ for one attack, numbered by its payload slot."""
    out = []
    if mine["name"].lower() != other["name"].lower():
        out.append([f"attack{index}.name", mine["name"], other["name"]])
    if norm_damage(mine["damage"]) != norm_damage(other["damage"]):
        out.append([f"attack{index}.damage", mine["damage"], other["damage"]])
    if norm_cost(mine["cost"]) != norm_cost(other["cost"]):
        out.append([f"attack{index}.cost", mine["cost"], other["cost"]])
    return out


def named_attack_diffs(ours, theirs):
    """Compare the attacks that keep a one-to-one name match when counts differ."""
    mine = [attack["name"].lower() for attack in ours["attacks"]]
    other = [attack["name"].lower() for attack in theirs["attacks"]]
    if len(set(mine)) != len(mine) or len(set(other)) != len(other):
        return []
    by_name = {attack["name"].lower(): attack for attack in theirs["attacks"]}
    out = []
    for index, attack in enumerate(ours["attacks"], 1):
        match = by_name.get(attack["name"].lower())
        if match:
            out.extend(attack_diffs(index, attack, match))
    return out


def paired_attacks(ours, theirs):
    """Pair our attacks with the source's by name, whatever order it printed.

    ``None`` means the names are duplicated or do not line up, so the caller
    falls back to the printed order.
    """
    mine = [attack["name"].lower() for attack in ours["attacks"]]
    other = [attack["name"].lower() for attack in theirs["attacks"]]
    if len(set(mine)) != len(mine) or len(set(other)) != len(other):
        return None
    by_name = {attack["name"].lower(): attack for attack in theirs["attacks"]}
    pairs = []
    for index, attack in enumerate(ours["attacks"], 1):
        match = by_name.get(attack["name"].lower())
        if match is None:
            return None
        pairs.append((index, attack, match))
    return pairs


def diff(ours, theirs):
    """List the fields where our payload and a source disagree."""
    out = []
    if theirs["hp"] is not None and ours["hp"] != theirs["hp"]:
        out.append(["hp", ours["hp"], theirs["hp"]])
    if theirs["retreat"] is not None and ours["retreat"] != theirs["retreat"]:
        out.append(["retreat", ours["retreat"], theirs["retreat"]])
    if theirs["weakness"] is not None and norm(ours["weakness"]) != norm(theirs["weakness"]):
        out.append(["weakness", ours["weakness"], theirs["weakness"]])
    if len(ours["attacks"]) != len(theirs["attacks"]):
        out.append(["attacks", len(ours["attacks"]), len(theirs["attacks"])])
        return out + named_attack_diffs(ours, theirs)
    pairs = paired_attacks(ours, theirs)
    if pairs is None:
        pairs = [(index, mine, other)
                 for index, (mine, other) in enumerate(zip(ours["attacks"], theirs["attacks"]), 1)]
    for index, mine, other in pairs:
        out.extend(attack_diffs(index, mine, other))
    return out


def votes(field, ours, wiki, limitless, serebii, singleton=False):
    """Collect the source values for one disputed field, skipping absent ones.

    ``singleton`` says every source lists exactly one attack, which is the one
    case where a name dispute can be voted on: the name itself is the value.
    """
    parts = field.split(".")
    sources = {"ours": ours, "bulbapedia": wiki, "limitless": limitless, "serebii": serebii}
    slot, attribute, name = None, None, None
    if len(parts) == 2 and parts[0].startswith("attack"):
        slot, attribute = int(parts[0].replace("attack", "")) - 1, parts[1]
        mine = ours.get("attacks") or []
        name = mine[slot]["name"] if slot < len(mine) else None
    out = {}
    for source, view in sources.items():
        if not view or "error" in view:
            continue
        if field == "attacks":
            out[source] = len(view.get("attacks") or [])
            continue
        if slot is None:
            value = view.get(parts[0])
            if value is not None:
                out[source] = value
            continue
        attacks = view.get("attacks") or []
        if attribute == "name" and singleton and len(attacks) == 1:
            out[source] = attacks[0]["name"]
            continue
        match = next((a for a in attacks if name and a["name"].lower() == name.lower()), None)
        out[source] = match.get(attribute) if match else None
    return out


def verdicts(ours, wiki, limitless, serebii):
    """Attribute each clash to whichever source the third-party value backs."""
    out = {}
    listed = [len(view.get("attacks") or []) for view in (ours, wiki, serebii)
              if view and "error" not in view]
    singleton = len(listed) == 3 and all(count == 1 for count in listed)
    for field, mine, theirs in diff(ours, wiki):
        seen = votes(field, ours, wiki, limitless, serebii, singleton)
        serebii_value = seen.get("serebii")
        if serebii_value is None:
            out[field] = "unresolved"
            continue
        if UNREADABLE in (mine, theirs, serebii_value):
            out[field] = "unresolved"
            continue
        fold = (norm_cost if field.endswith("cost")
                else norm_damage if field.endswith("damage") else norm)
        if fold(serebii_value) == fold(theirs):
            out[field] = "ours"
        elif fold(serebii_value) == fold(mine):
            out[field] = "bulbapedia"
        else:
            out[field] = "unresolved"
    return out


def lookup(deadline, fetch):
    """Fetch one diagnostic view unless the run's time budget is spent."""
    if time.monotonic() > deadline:
        return {"error": "diagnostic budget spent"}
    try:
        return fetch()
    except Exception as error:
        return {"error": str(error)}


def row_verdict(fields):
    """Roll field verdicts into one verdict for the row."""
    values = set(fields.values())
    if "ours" in values:
        return "ours"
    if values == {"bulbapedia"}:
        return "bulbapedia"
    return "unresolved"


def fetch_pages(titles):
    """Fetch Bulbapedia wikitext for every title, following redirects."""
    pages, names = {}, list(titles)
    for start in range(0, len(names), BATCH):
        chunk = names[start:start + BATCH]
        response = api({"action": "query", "prop": "revisions", "rvprop": "content",
                        "rvslots": "main", "redirects": "1", "titles": "|".join(chunk)})
        if "error" in response:
            error = response["error"]
            raise RuntimeError(f"bulbapedia: {error.get('code', '')} {error.get('info', '')}".strip())
        query = response.get("query", {})
        for page in query.get("pages", []):
            if page.get("missing"):
                continue
            pages[page["title"]] = page["revisions"][0]["slots"]["main"]["content"]
        for redirect in query.get("redirects", []):
            pages[redirect["from"]] = pages.get(redirect["to"])
        for normal in query.get("normalized", []):
            pages[normal["from"]] = pages.get(normal["to"])
        print(f"bulbapedia {min(start + BATCH, len(names))}/{len(names)}", file=sys.stderr)
        time.sleep(0.3)
    return pages


def markdown(report):
    """Render the report as the body of a scheduled audit issue."""
    counts = report["counts"]
    states = report.get("checks") or {}
    off = [name for name in ("limitless", "serebii") if states.get(name) == "off"]
    short = [name for name in ("limitless", "serebii") if states.get(name) == "budget"]
    lines = [f"Compared {report['compared']} cards against Bulbapedia."]
    if not off and not short:
        lines.append("Every clash was then put to Limitless and Serebii.")
    else:
        if off:
            lines.append(f"Switched off for this run: {', '.join(off)}.")
        if short:
            lines.append(f"The budget ran out before every {', '.join(short)} lookup.")
    lines.extend([
        "",
        f"- our payload is wrong: {counts['ours']}",
        f"- Bulbapedia is wrong: {counts['bulbapedia']}",
        f"- unresolved: {counts['unresolved']}",
        f"- no article: {len(report['missing'])}",
    ])
    rows = [row for row in report["mismatches"] if row["verdict"] == "ours"]
    listed = []
    for row in rows:
        backed = [entry for entry in row["fields"]
                  if row.get("field_verdicts", {}).get(entry[0]) == "ours"]
        if backed:
            listed.append((row, backed))
    if listed:
        lines.extend(["", "## Rows where a second source backs Bulbapedia", ""])
        for row, backed in listed:
            fields = ", ".join(f"`{field}` {mine!r} to {theirs!r}"
                               for field, mine, theirs in backed)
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
    parser.add_argument("--sets", default="", help="comma-separated set codes, e.g. a1,pa")
    parser.add_argument("--out", default="audit.json")
    parser.add_argument("--markdown", default="")
    parser.add_argument("--no-limitless", action="store_true")
    parser.add_argument("--no-serebii", action="store_true")
    parser.add_argument("--fail-on-ours", action="store_true",
                        help="exit 1 when a row is attributed to our payload")
    parser.add_argument("--budget", type=int, default=900,
                        help="seconds to spend on secondary-source lookups")
    args = parser.parse_args()

    cards = json.loads(Path(args.data).read_text(encoding="utf-8"))
    wanted = {code.strip() for code in args.sets.split(",") if code.strip()}
    cards = [card for card in select(cards, wanted) if card["type"] != "Trainer"]

    titles = {}
    for card in cards:
        number = int(card["id"].split("-")[1])
        titles[f"{card['name']} ({card['set_name']} {number})"] = card
    pages = fetch_pages(titles)

    report = {"compared": 0, "missing": [], "mismatches": []}
    for title, card in titles.items():
        content = pages.get(title)
        if not content:
            report["missing"].append({"id": card["id"], "title": title})
            continue
        report["compared"] += 1
        ours = payload_view(card)
        theirs = bulbapedia_stats(content)
        found = diff(ours, theirs)
        if found:
            report["mismatches"].append({
                "id": card["id"], "title": title, "fields": found,
                "ours": ours, "bulbapedia": theirs,
                "limitless": None, "serebii": None, "verdict": "unresolved",
                "field_verdicts": {},
            })

    deadline = time.monotonic() + args.budget
    global DEADLINE
    DEADLINE = deadline
    for row in report["mismatches"]:
        card = next(c for c in cards if c["id"] == row["id"])
        number = int(card["id"].split("-")[1])
        if not args.no_limitless:
            row["limitless"] = lookup(deadline, lambda: limitless_stats(card["set_code"], number))
            throttle(deadline)
        if not args.no_serebii:
            row["serebii"] = lookup(deadline, lambda: serebii_stats(card["set_name"], number))
            throttle(deadline)
        row["field_verdicts"] = verdicts(row["ours"], row["bulbapedia"],
                                         row["limitless"], row["serebii"])
        row["verdict"] = row_verdict(row["field_verdicts"])

    report["checks"] = {
        name: ("off" if flag else
               "budget" if any(isinstance(row.get(name), dict)
                               and row[name].get("error") == "diagnostic budget spent"
                               for row in report["mismatches"]) else "ran")
        for name, flag in (("limitless", args.no_limitless), ("serebii", args.no_serebii))
    }
    report["counts"] = {
        name: sum(1 for row in report["mismatches"] if row["verdict"] == name)
        for name in ("ours", "bulbapedia", "unresolved")
    }
    Path(args.out).write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    if args.markdown:
        Path(args.markdown).write_text(markdown(report), encoding="utf-8")
    print(json.dumps({"compared": report["compared"], "missing": len(report["missing"]),
                      "mismatches": len(report["mismatches"]), **report["counts"]}, indent=1))
    if args.fail_on_ours and report["counts"]["ours"]:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
