"""Static transit data for MetroSaathi.

Loads `data/metro.json` (stations, lines, places, last-mile facts) and builds
look-up helpers. All values are simplified demo data, not official figures.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

DATA_FILE = Path(__file__).resolve().parent.parent / "data" / "metro.json"

_DEVANAGARI_DIGITS = "०१२३४५६७८९"


def norm(text: str) -> str:
    """Lower-case text and turn Devanagari digits into ASCII digits."""
    out = []
    for ch in str(text):
        i = _DEVANAGARI_DIGITS.find(ch)
        out.append(str(i) if i >= 0 else ch)
    return "".join(out).lower()


@lru_cache(maxsize=1)
def load() -> dict:
    raw = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    stations = raw["stations"]
    places = list(raw["places"])
    # Every station is also a place riders can name directly.
    for sid, names in stations.items():
        places.append({
            "id": f"st_{sid}", "en": names["en"], "dv": names["mr"],
            "aliases": [names["en"].lower(), names["mr"]],
            "station": sid, "km": 0.2,
        })
    aliases = []
    for p in places:
        for a in p["aliases"]:
            aliases.append((norm(a), p))
    aliases.sort(key=lambda x: -len(x[0]))
    raw["all_places"] = places
    raw["place_by_id"] = {p["id"]: p for p in places}
    raw["aliases"] = aliases
    raw["line_keys"] = ["purple", "aqua", "pink"]
    return raw


def D() -> dict:
    return load()


def place(pid: str) -> dict | None:
    return D()["place_by_id"].get(pid)


def station_name(sid: str, lang: str = "en") -> str:
    s = D()["stations"][sid]
    return s["en"] if lang == "en" else s["mr"]


def place_name(p: dict, lang: str = "en") -> str:
    return p["en"] if lang == "en" else p["dv"]


def lines_of(sid: str) -> list[str]:
    return [k for k in D()["line_keys"] if sid in D()["lines"][k]["st"]]


def pickable() -> list[dict]:
    return [p for p in D()["all_places"] if not p["id"].startswith("st_")]


def feeders_at(sid: str) -> list[dict]:
    return [p for p in pickable() if p["station"] == sid and p.get("feeder")]


def search_places(query: str, limit: int = 5) -> list[dict]:
    """Places whose names or aliases appear in, or contain, the query."""
    q = norm(query).strip()
    if not q:
        return []
    hits, seen = [], set()
    for alias, p in D()["aliases"]:
        if p["id"] in seen:
            continue
        if alias == q or alias in q or (len(q) >= 3 and q in alias):
            if re.match(r"[a-z]", alias) and alias in q and alias != q:
                # Require whole words for latin aliases found inside the query.
                if not re.search(r"(?<![a-z0-9])" + re.escape(alias) + r"(?![a-z0-9])", q):
                    continue
            hits.append(p)
            seen.add(p["id"])
        if len(hits) >= limit:
            break
    return hits


def guide(sid: str) -> dict | None:
    """Floors, walkway and bus stop for stations with several buildings or levels."""
    return D().get("guides", {}).get(sid)


def site_for(sid: str, line: str) -> dict | None:
    """The building of a guided station that serves this line."""
    g = guide(sid)
    return next((x for x in g["sites"] if line in x["lines"]), None) if g else None


def walk_minutes(sid: str, from_line: str, to_line: str) -> int:
    """Extra minutes to walk between two buildings of one station when changing lines."""
    g = guide(sid)
    a, b = site_for(sid, from_line), site_for(sid, to_line)
    if not g or not a or not b or a["id"] == b["id"] or not g.get("walkway"):
        return 0
    return int(g["walkway"].get("min", 0))
