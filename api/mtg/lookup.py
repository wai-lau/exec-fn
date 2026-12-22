import json
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

MTG_DATA_DIR = Path("/app/mtg/data")

RULES_PATH = MTG_DATA_DIR / "mtg_rules.txt"
CARDS_PATH = MTG_DATA_DIR / "oracle-cards-slim.json"
RULINGS_PATH = MTG_DATA_DIR / "rulings-slim.json"

_RULE_NUM_RE = re.compile(r"^(\d{3})(\.\d+[a-z]?)?$")


def _card_summary(card: dict) -> dict:
    if "card_faces" in card and not card.get("oracle_text"):
        faces = card["card_faces"]
        oracle_text = " // ".join(f.get("oracle_text", "") for f in faces)
        type_line = " // ".join(f.get("type_line", "") for f in faces)
        mana_cost = " // ".join(f.get("mana_cost", "") for f in faces)
        power = faces[0].get("power")
        toughness = faces[0].get("toughness")
    else:
        oracle_text = card.get("oracle_text", "")
        type_line = card.get("type_line", "")
        mana_cost = card.get("mana_cost", "")
        power = card.get("power")
        toughness = card.get("toughness")

    out = {
        "name": card["name"],
        "oracle_id": card["oracle_id"],
        "mana_cost": mana_cost,
        "type_line": type_line,
        "oracle_text": oracle_text,
        "keywords": card.get("keywords", []),
    }
    if power is not None:
        out["power"] = power
        out["toughness"] = toughness
    return out


def _key(name: str) -> str:
    """How a card name is compared, for the index and the query alike: no case, no accents, a
    straight apostrophe. "Lim-Dul's Cohort" typed plainly has to find "Lim-Dûl's Cohort"."""
    plain = "".join(c for c in unicodedata.normalize("NFKD", name) if not unicodedata.combining(c))
    return re.sub("[\u2018\u2019\u02bc`]", "'", plain).lower().strip()


def _is_real(card: dict) -> bool:
    """False for the data's tokens and its art or helper cards (typed just `Card`), which often
    share a name with the card a player means."""
    first = _card_summary(card)["type_line"].split()[:1]
    return first not in (["Token"], ["Card"])


@lru_cache(maxsize=1)
def _load_cards() -> tuple[dict, dict]:
    if not CARDS_PATH.exists():
        return {}, {}
    cards = json.loads(CARDS_PATH.read_text())
    by_name = {}
    by_oracle = {}
    for card in cards:
        key = _key(card["name"])
        if key not in by_name or _is_real(card) or not _is_real(by_name[key]):
            by_name[key] = card
        by_oracle[card["oracle_id"]] = card
    return by_name, by_oracle


@lru_cache(maxsize=1)
def _load_rulings() -> dict:
    if not RULINGS_PATH.exists():
        return {}
    rulings = json.loads(RULINGS_PATH.read_text())
    by_oracle: dict[str, list[str]] = {}
    for r in rulings:
        oid = r["oracle_id"]
        by_oracle.setdefault(oid, []).append(r["comment"])
    return by_oracle


def _attach_rulings(summaries: list[dict]) -> list[dict]:
    """Fold each card's official rulings into its summary so a single lookup_card
    pulls ALL of a card's info — the model never has to remember the separate
    lookup_rulings round-trip (the omission that let it answer from oracle text
    alone and miss the deciding ruling). Summaries are fresh dicts from
    _card_summary, so this never mutates the cached raw card."""
    by_oracle = _load_rulings()
    for s in summaries:
        rulings = by_oracle.get(s["oracle_id"], [])
        s["rulings"] = rulings
        s["rulings_count"] = len(rulings)
    return summaries


def lookup_card(name: str) -> dict:
    by_name, _ = _load_cards()
    if not by_name:
        return {"error": "Cards file not found at /app/data/oracle-cards-slim.json"}

    key = _key(name)

    # Exact match
    if key in by_name:
        return {"match": "exact", "cards": _attach_rulings([_card_summary(by_name[key])])}

    # Substring match. Only five are returned, so the likeliest go first: a two-part card asked
    # for by its front name, then names that start with the query, real cards before tokens.
    hits = [k for k in by_name if key in k]
    hits.sort(key=lambda k: (not k.startswith(key + " // "), not k.startswith(key),
                             not _is_real(by_name[k])))
    matches = [by_name[k] for k in hits]
    if matches:
        return {"match": "partial", "cards": _attach_rulings([_card_summary(c) for c in matches[:5]])}

    return {"match": "none", "cards": []}


def lookup_rulings(oracle_id: str) -> dict:
    by_oracle = _load_rulings()
    if not by_oracle:
        return {"error": "Rulings file not found at /app/data/rulings-slim.json"}
    comments = by_oracle.get(oracle_id.strip(), [])
    return {"oracle_id": oracle_id, "rulings": comments, "count": len(comments)}


def _stem(word: str) -> str:
    """Strip a common suffix so a query word matches the rule's root form."""
    for suf in ("ing", "ed", "es", "s"):
        if word.endswith(suf) and len(word) - len(suf) >= 3:
            return word[: -len(suf)]
    return word


def _keyword_rules(lines: list[str], query: str) -> list[str]:
    """Rule lines ranked by how many distinct (stemmed) query keywords each holds,
    best first. Never requires all keywords in one line — that AND returned 0 for
    over-specified queries. Stems let "targeted"/"countered" match "target"/"counter"."""
    stems = [_stem(k) for k in query.lower().split()]
    rule_line = re.compile(r"^\d{3}\.")
    scored = []
    for line in lines:
        if not rule_line.match(line):
            continue
        low = line.lower()
        hits = sum(1 for s in stems if s in low)
        if hits:
            scored.append((hits, line))
    scored.sort(key=lambda t: t[0], reverse=True)
    return [line for _, line in scored]


@lru_cache(maxsize=1)
def _load_rule_lines() -> tuple[str, ...]:
    if not RULES_PATH.exists():
        return ()
    return tuple(RULES_PATH.read_text(errors="ignore").splitlines())


def lookup_rule(query: str) -> dict:
    query = query.strip()
    lines = _load_rule_lines()
    if not lines:
        return {"error": "Rules file not found. Copy the original rules txt to /app/mtg/data/mtg_rules.txt"}

    m = _RULE_NUM_RE.match(query)
    if m:
        section, sub = m.group(1), m.group(2)
        if sub is None:
            # section: every rule + subrule under it ("113." -> "113.7.", "113.7a ...")
            prefix = section + "."
            results = [line for line in lines if line.startswith(prefix)]
        elif re.search(r"[a-z]$", sub):
            # lettered subrule "113.7a": the CR line is "113.7a <text>" (letter then a
            # space, NO trailing dot), so anchor the number and require a non-alnum
            # boundary. (The old "startswith(query + '.')" expected a dot and never matched.)
            pat = re.compile(r"^" + re.escape(query) + r"(?![a-z0-9])")
            results = [line for line in lines if pat.match(line)]
        else:
            # numbered rule "113.7": the rule itself ("113.7. ...") plus its lettered
            # subrules ("113.7a ...", "113.7b ..."), but not "113.70"/"113.71".
            pat = re.compile(r"^" + re.escape(query) + r"(\.|[a-z])")
            results = [line for line in lines if pat.match(line)]
        return {"query": query, "rules": results[:60], "count": len(results)}

    results = _keyword_rules(lines, query)
    return {"query": query, "rules": results[:30], "count": len(results)}
