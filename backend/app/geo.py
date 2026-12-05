"""Maps and addresses: turn any Pune address into a place the planner can use.

- Address search uses OpenStreetMap Nominatim (free, no key), limited to Pune.
- Real bus stops and auto/taxi stands near a trip come from OpenStreetMap's
  Overpass API. It is best effort: if it is busy the map still shows metro
  stops and the transport facts we hold for each station.
- Station coordinates in data/metro.json are approximate.
"""
from __future__ import annotations

import logging
import math
import re
import threading
import time
from typing import Any

import httpx

from .data import D, guide, lines_of, site_for, station_name

log = logging.getLogger("metrosaathi.geo")

UA = {"User-Agent": "MetroSaathi/1.0"}
NOMINATIM = "https://nominatim.openstreetmap.org/search"
OVERPASS = ["https://overpass.openstreetmap.fr/api/interpreter", "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
            "https://overpass-api.de/api/interpreter"]
# Pune and PCMC area (left, top, right, bottom). Results are kept inside it.
VIEWBOX = (73.62, 18.70, 74.02, 18.40)
MAX_STATION_KM = 12.0           # farther than this from any station is out of coverage
ROAD_FACTOR = 1.3               # straight line to road distance

_cache: dict[str, tuple[float, Any]] = {}
_lock = threading.Lock()
_last_call = [0.0]


def _cached(key: str, ttl: float):
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    return None


def _store(key: str, value: Any) -> Any:
    if len(_cache) > 800:
        _cache.clear()
    _cache[key] = (time.time(), value)
    return value


def haversine(a: tuple[float, float], b: tuple[float, float]) -> float:
    (la1, lo1), (la2, lo2) = a, b
    p1, p2 = math.radians(la1), math.radians(la2)
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lo2 - lo1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


def coords(sid: str) -> tuple[float, float]:
    s = D()["stations"][sid]
    return s["lat"], s["lng"]


def nearest_station(lat: float, lng: float) -> tuple[str, float]:
    best = min(D()["stations"], key=lambda sid: haversine((lat, lng), coords(sid)))
    return best, haversine((lat, lng), coords(best))


def inside_pune(lat: float, lng: float) -> bool:
    return VIEWBOX[0] <= lng <= VIEWBOX[2] and VIEWBOX[3] <= lat <= VIEWBOX[1]


# --- addresses ---------------------------------------------------------------

def _short(item: dict) -> str:
    """A readable label: the name plus its area, without the long country tail."""
    addr = item.get("address", {})
    head = item.get("name") or addr.get("road") or item.get("display_name", "").split(",")[0]
    areas = [addr.get(k, "") for k in ("suburb", "neighbourhood", "quarter", "village", "city_district")]
    area = next((a for a in areas if a and not re.match(r"ward\b", a, re.I)), "")
    parts = [p for p in (head, area) if p]
    label = ", ".join(dict.fromkeys(parts)) or item.get("display_name", "")
    return label[:90]


def geocode(query: str, limit: int = 5) -> list[dict]:
    """Addresses in Pune that match the text. Returns [{label, full, lat, lng}]."""
    q = re.sub(r"\s+", " ", query or "").strip()
    if len(q) < 3:
        return []
    key = "g:" + q.lower()
    hit = _cached(key, 3600)
    if hit is not None:
        return hit
    with _lock:  # Nominatim allows one request per second
        wait = 1.05 - (time.time() - _last_call[0])
        if wait > 0:
            time.sleep(wait)
        try:
            r = httpx.get(NOMINATIM, headers=UA, timeout=8, params={
                "q": q if "pune" in q.lower() else q + ", Pune", "format": "jsonv2", "limit": limit * 2,
                "addressdetails": 1, "countrycodes": "in", "accept-language": "en",
                "viewbox": f"{VIEWBOX[0]},{VIEWBOX[1]},{VIEWBOX[2]},{VIEWBOX[3]}", "bounded": 1})
            r.raise_for_status()
            data = r.json()
        except Exception as exc:
            log.warning("Address search failed: %s", exc)
            return []
        finally:
            _last_call[0] = time.time()
    out, seen = [], set()
    for it in data:
        lat, lng = float(it["lat"]), float(it["lon"])
        label = _short(it)
        if not inside_pune(lat, lng) or label in seen:
            continue
        seen.add(label)
        out.append({"label": label, "full": it.get("display_name", label), "lat": round(lat, 5), "lng": round(lng, 5)})
        if len(out) >= limit:
            break
    return _store(key, out)


def reverse(lat: float, lng: float) -> dict | None:
    """A readable label for a GPS point, e.g. the rider's current location."""
    key = f"r:{lat:.4f},{lng:.4f}"
    hit = _cached(key, 3600)
    if hit is not None:
        return hit
    with _lock:
        wait = 1.05 - (time.time() - _last_call[0])
        if wait > 0:
            time.sleep(wait)
        try:
            r = httpx.get(NOMINATIM.replace("/search", "/reverse"), headers=UA, timeout=8, params={
                "lat": lat, "lon": lng, "format": "jsonv2", "zoom": 17, "addressdetails": 1, "accept-language": "en"})
            r.raise_for_status()
            item = r.json()
        except Exception as exc:
            log.warning("Reverse lookup failed: %s", exc)
            return None
        finally:
            _last_call[0] = time.time()
    if "error" in item:
        return None
    return _store(key, {"label": _short(item), "full": item.get("display_name", ""), "lat": round(lat, 5), "lng": round(lng, 5)})


def custom_place(label: str, lat: float, lng: float) -> dict:
    """A place for any address: nearest station and the distance to it."""
    if not inside_pune(lat, lng):
        raise ValueError("That address is outside the Pune area MetroSaathi covers.")
    sid, km = nearest_station(lat, lng)
    if km > MAX_STATION_KM:
        raise ValueError(f"That address is {km:.0f} km from the nearest metro station.")
    label = (label or "Selected place").strip()[:90]
    return {"id": f"geo:{lat:.5f},{lng:.5f}", "en": label, "dv": label, "aliases": [], "station": sid,
            "km": max(0.2, round(km * ROAD_FACTOR, 1)), "lat": lat, "lng": lng, "custom": True}


# --- map for one trip option -------------------------------------------------

_LEG_NAME = {"walk": "Walk", "feeder": "PMPML feeder bus", "shareauto": "Shared auto", "auto": "Auto",
             "pool": "Pooled cab", "cab": "Cab", "ebike": "E-bike", "bus": "PMPML bus"}


def station_facts(sid: str) -> list[str]:
    d = D()
    facts = []
    if sid in d["taxi_stands"]:
        facts.append("taxi")
    sa = d["share_auto"].get(sid)
    if sa:
        facts.append(f"share:{sa[0]}")
    for c in d["connect"].get(sid, []):
        facts.append("hub:" + c)
    return facts


def guide_summary(sid: str) -> dict | None:
    """The guide as short English facts for Gemini (floors, walkway, tips, bus stop)."""
    g = guide(sid)
    if not g:
        return None
    return {
        "buildings": [{"name": x["name"]["en"], "lines": x["lines"],
                       "floors": [f"Level {f['level']}: {f['text']['en']}" for f in x["floors"]]} for x in g["sites"]],
        **({"walkway": g["walkway"]["text"]["en"]} if g.get("walkway") else {}),
        "how_to_change": [t["en"] for t in g.get("tips", [])],
        "bus_stops": [b["name"]["en"] for b in g.get("bus_stops", [])],
        "notes": [n["text"]["en"] for n in g.get("notes", [])],
    }


def site_coords(sid: str, line: str | None) -> tuple[float, float]:
    """Where a line's platform really is: its own building at stations with several (District Court)."""
    site = site_for(sid, line) if line else None
    return (site["lat"], site["lng"]) if site else coords(sid)


def option_map(option: dict, frm: dict, to: dict) -> dict:
    """Points and lines to draw for one option: walk/ride legs, every metro stop, walkways and station guides."""
    d = D()
    start = (frm["lat"], frm["lng"]) if frm.get("lat") else coords(frm["station"])
    end = (to["lat"], to["lng"]) if to.get("lat") else coords(to["station"])
    segs: list[dict] = []
    stops: dict[str, dict] = {}
    guided: dict[str, dict] = {}   # station id -> guide, for stations where the rider boards, leaves or changes

    def add_stop(sid: str, role: str, line: str) -> None:
        site = site_for(sid, line)
        key = f"{sid}:{site['id']}" if site else sid
        lat, lng = site_coords(sid, line)
        s = stops.setdefault(key, {"id": sid, "name": station_name(sid), "lat": lat, "lng": lng,
                                   "lines": site["lines"] if site else lines_of(sid), "role": "pass",
                                   "facts": station_facts(sid), **({"site": site["id"]} if site else {})})
        if role in ("board", "alight", "change"):
            s["role"] = role if s["role"] in ("pass", role) else "change"
            if guide(sid):
                guided[sid] = guide(sid)

    legs = [i for i in option["items"] if "leg" in i]
    first = next((i for i in legs if i.get("toSt")), None)
    last = next((i for i in reversed(legs) if i.get("toPlace")), None)
    route = option.get("route") or []

    if option.get("busOnly") or (not route and not first):
        segs.append({"kind": "bus", "name": "PMPML bus", "pts": [list(start), list(end)]})
        return {"start": {"lat": start[0], "lng": start[1], "name": frm["en"]},
                "end": {"lat": end[0], "lng": end[1], "name": to["en"]}, "segs": segs, "stops": [], "guides": []}

    first_st = site_coords(frm["station"], route[0]["line"] if route else None)
    if first:
        segs.append({"kind": first["leg"], "name": _LEG_NAME.get(first["leg"], first["leg"]), "km": first["km"],
                     "min": first["min"], "pts": [list(start), list(first_st)]})
    for i, r in enumerate(route):
        line_st = d["lines"][r["line"]]["st"]
        a, b = line_st.index(r["from"]), line_st.index(r["to"])
        ids = line_st[a:b + 1] if a <= b else line_st[b:a + 1][::-1]
        for k, sid in enumerate(ids):
            role = "board" if k == 0 and i == 0 else "alight" if k == len(ids) - 1 and i == len(route) - 1 \
                else "change" if k in (0, len(ids) - 1) else "pass"
            add_stop(sid, role, r["line"])
        pts = [list(site_coords(s, r["line"])) for s in ids]
        if i and segs and segs[-1]["kind"] == "metro":     # changing line: walk between buildings if they differ
            prev_end, here = segs[-1]["pts"][-1], pts[0]
            sid = r["from"]
            g = guide(sid)
            if g and g.get("walkway") and haversine(tuple(prev_end), tuple(here)) > 0.03:
                path = [list(p) for p in g["walkway"]["path"]]
                if haversine(tuple(path[0]), tuple(prev_end)) > haversine(tuple(path[-1]), tuple(prev_end)):
                    path.reverse()
                segs.append({"kind": "walkway", "name": "Covered walkway between the stations", "min": g["walkway"].get("min"),
                             "pts": path})
        segs.append({"kind": "metro", "line": r["line"], "name": f"{d['lines'][r['line']]['name']['en']} Line", "pts": pts})
    if last:
        last_st = site_coords(route[-1]["to"], route[-1]["line"]) if route else first_st
        segs.append({"kind": last["leg"], "name": _LEG_NAME.get(last["leg"], last["leg"]), "km": last["km"],
                     "min": last["min"], "pts": [list(last_st), list(end)]})
    return {"start": {"lat": start[0], "lng": start[1], "name": frm["en"]},
            "end": {"lat": end[0], "lng": end[1], "name": to["en"]},
            "segs": segs, "stops": list(stops.values()),
            "guides": [{"id": sid, **g} for sid, g in guided.items()]}


# --- bus stops and auto stands from OpenStreetMap ----------------------------

def nearby(points: list[tuple[float, float]], radius: int = 450) -> dict:
    """Bus stops and auto/taxi stands within `radius` metres of each point (best effort)."""
    pts = [(round(la, 3), round(lo, 3)) for la, lo in points][:5]
    key = "n:" + repr(sorted(pts)) + str(radius)
    hit = _cached(key, 6 * 3600)
    if hit is not None:
        return hit
    around = "".join(
        f'node["highway"="bus_stop"](around:{radius},{la},{lo});'
        f'node["amenity"="taxi"](around:{radius + 150},{la},{lo});'
        f'node["amenity"="bus_station"](around:{radius + 150},{la},{lo});' for la, lo in pts)
    query = f"[out:json][timeout:15];({around});out 60;"
    for url in OVERPASS:
        try:
            r = httpx.post(url, data={"data": query}, headers=UA, timeout=16)
            if r.status_code != 200 or not r.headers.get("content-type", "").startswith("application/json"):
                continue
            items = []
            for el in r.json().get("elements", []):
                t = el.get("tags", {})
                kind = "bus" if t.get("highway") == "bus_stop" or t.get("amenity") == "bus_station" else "auto"
                items.append({"kind": kind, "name": t.get("name") or ("Bus stop" if kind == "bus" else "Auto / taxi stand"),
                              "lat": el["lat"], "lng": el["lon"]})
            return _store(key, {"ok": True, "items": items[:80]})
        except Exception as exc:
            log.warning("Overpass %s failed: %s", url, exc)
    return {"ok": False, "items": []}  # not cached, so the next trip tries again
