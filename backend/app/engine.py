"""Door-to-door trip engine.

Plans first mile, metro legs, interchange and last mile for Pune Metro trips.
Times are minutes after midnight. Plans use the same JSON shape the frontend
renders, with places referenced by id.
"""
from __future__ import annotations

import math

from .data import walk_minutes, D, lines_of

PEAK = ((480, 660), (1050, 1200))


def mod(t: float) -> int:
    return int(t) % 1440


def hhmm(t: float) -> str:
    m = mod(t)
    return f"{m // 60:02d}:{m % 60:02d}"


def to_min(value: str | None) -> int | None:
    if not value:
        return None
    h, m = value.split(":")[:2]
    return int(h) * 60 + int(m)


def is_peak(tm: int) -> bool:
    return any(a <= tm < b for a, b in PEAK)


def is_night(tm: int) -> bool:
    """Night tariff window for autos: midnight to 5 am."""
    return tm < 300


def headway(line: str, tm: int) -> int:
    if line == "pink":
        return 6 if is_peak(tm) else 12
    return 7 if is_peak(tm) else 10


def fare_maha(n: int) -> int:
    if n <= 0:
        return 0
    for limit, fare in ((2, 10), (6, 20), (10, 25), (15, 30)):
        if n <= limit:
            return fare
    return 35


def fare_pink(n: int) -> int:
    if n <= 0:
        return 0
    for limit, fare in ((2, 15), (5, 25), (8, 30)):
        if n <= limit:
            return fare
    return 40


def auto_fare(km: float, tm: float) -> int:
    base = 26 if km <= 1.5 else 26 + (km - 1.5) * 17
    return round(base * (1.25 if is_night(mod(tm)) else 1))


def pool_each(full: int) -> int:
    return max(12, round(full * 1.1 / 3))


def _seg(line: str, a: str, b: str) -> dict:
    s = D()["lines"][line]["st"]
    i, j = s.index(a), s.index(b)
    return {"line": line, "from": a, "to": b, "stops": abs(j - i), "dir": s[-1] if j > i else s[0]}


def metro_route(a: str, b: str) -> list[dict]:
    """Metro segments between two stations; all lines meet at Civil Court."""
    if a == b:
        return []
    lines = D()["lines"]
    for k in D()["line_keys"]:
        if a in lines[k]["st"] and b in lines[k]["st"]:
            return [_seg(k, a, b)]
    return [_seg(lines_of(a)[0], a, "civilcourt"), _seg(lines_of(b)[0], "civilcourt", b)]


def last_mile(place: dict, t: float, sf: bool, policy: str) -> dict:
    km, tm = place["km"], mod(t)
    late = tm >= 1350 or tm < 330
    walk = {"mode": "walk", "min": max(2, round(km / 4.5 * 60)), "fare": 0}
    opts = [walk]
    feeder = ebike = pool = share = None
    running = False
    if place.get("feeder"):
        running = 390 <= tm <= place.get("feederUntil", 1350)
        if running:
            feeder = {"mode": "feeder", "min": round(place["feeder"] / 2 + km / 15 * 60) + 1,
                      "fare": 10 if km < 3 else 15, "freq": place["feeder"]}
            opts.append(feeder)
    if place.get("ebike") and not late:
        em = round(km / 12 * 60) + 3
        ebike = {"mode": "ebike", "min": em, "fare": round(1.5 * em)}
        opts.append(ebike)
    if place["station"] in D()["share_auto"] and km > 0.8 and 420 <= tm <= 1290:
        share = {"mode": "shareauto", "min": round(km / 14 * 60) + 6, "fare": 15 if km <= 2 else 20}
        opts.append(share)
    auto = {"mode": "auto", "min": round(km / 18 * 60) + (8 if late else 4), "fare": auto_fare(km, tm)}
    opts.append(auto)
    if km > 0.8:
        pool = {"mode": "pool", "min": auto["min"] + 4, "fare": pool_each(auto["fare"]), "full": auto["fare"]}
        opts.append(pool)

    if policy == "cheap":
        if km <= 1.5 and not sf and not late:
            chosen = walk
        elif feeder and not sf:
            chosen = feeder
        elif share and not sf:
            chosen = share
        elif pool:
            chosen = pool
        elif late or sf:
            chosen = auto
        else:
            chosen = walk if km <= 2.5 else auto
    elif policy == "fast":
        chosen = walk if km <= 0.5 else (ebike if ebike and not sf else auto)
    elif policy == "pool":
        chosen = walk if (km <= 0.8 and not sf) else (pool or auto)
    else:
        if km <= 0.8 and not (sf and km > 0.4):
            chosen = walk
        elif late or sf:
            chosen = auto
        elif feeder:
            chosen = feeder
        elif ebike:
            chosen = ebike
        elif km <= 1.3:
            chosen = walk
        else:
            chosen = auto
    return {
        "chosen": chosen,
        "alts": [o for o in opts if o is not chosen],
        "late": late and km > 0.8,
        "feederOff": bool(place.get("feeder")) and not running and not late,
    }


def _leg(choice: dict, km: float, t: int, **extra) -> dict:
    leg = {"leg": choice["mode"], "km": km, "min": choice["min"], "fare": choice["fare"],
           "full": choice.get("full"), "freq": choice.get("freq"), "t": t}
    leg.update(extra)
    return leg


def build(frm: dict, to: dict, t0: int, sf: bool, policy: str) -> dict:
    lines = D()["lines"]
    route = metro_route(frm["station"], to["station"])
    items, notes = [], []
    t, fare, peak, missed, maha_stops, pink_stops = t0, 0, False, None, 0, 0
    items.append({"n": "place", "p": frm["id"], "t": t})
    a = last_mile(frm, t, sf, policy)
    items.append(_leg(a["chosen"], frm["km"], t, toSt=frm["station"], alts=a["alts"]))
    if a["feederOff"]:
        notes.append({"k": "feederOff"})
    t += a["chosen"]["min"]
    fare += a["chosen"]["fare"]
    items.append({"n": "station", "st": frm["station"], "t": t})
    for i, r in enumerate(route):
        L = lines[r["line"]]
        wait = round(headway(r["line"], mod(t)) / 2)
        board = t + wait
        bm = mod(board)
        if bm > L["last"] or bm < L["first"]:
            missed = missed or {"line": r["line"], "last": L["last"]}
        elif L["last"] - bm <= 25:
            notes.append({"k": "lastSoon", "line": r["line"], "time": L["last"]})
        peak = peak or is_peak(bm)
        ride = round(r["stops"] * 2.2)
        items.append({"leg": "metro", "line": r["line"], "stops": r["stops"], "dir": r["dir"],
                      "toStop": r["to"], "fromStop": r["from"], "min": wait + ride,
                      "wait": wait, "board": board, "t": t})
        t = board + ride
        if L["op"] == "pmrda":
            pink_stops += r["stops"]
        else:
            maha_stops += r["stops"]
        if i < len(route) - 1:
            items.append({"n": "change", "st": r["to"], "t": t,
                          "twoOp": lines[route[i + 1]["line"]]["op"] != L["op"]})
            t += 5 + walk_minutes(r["to"], r["line"], route[i + 1]["line"])
        else:
            items.append({"n": "station", "st": r["to"], "t": t})
    fare += fare_maha(maha_stops) + fare_pink(pink_stops)
    b = last_mile(to, t, sf, policy)
    items.append(_leg(b["chosen"], to["km"], t, toPlace=to["id"], alts=b["alts"]))
    if b["feederOff"] and not a["feederOff"]:
        notes.append({"k": "feederOff"})
    t += b["chosen"]["min"]
    fare += b["chosen"]["fare"]
    items.append({"n": "place", "p": to["id"], "t": t})

    ops = {lines[r["line"]]["op"] for r in route}
    if len(ops) > 1:
        notes.insert(0, {"k": "twoQR"})
    late = a["late"] or b["late"] or mod(t0) >= 1350
    if late:
        notes.append({"k": "late"})
    if peak:
        notes.append({"k": "peak"})
    if sf:
        notes.append({"k": "stepFree"})
    modes = {a["chosen"]["mode"], b["chosen"]["mode"]}
    if "pool" in modes:
        notes.append({"k": "pool"})
    if "shareauto" in modes:
        notes.append({"k": "share"})
    for p in (frm, to):
        if p.get("note"):
            notes.append({"k": "place_" + p["note"]})

    if missed:
        stops = sum(r["stops"] for r in route)
        km = round((stops * 1.1 + frm["km"] + to["km"]) * 10) / 10
        cf = round((50 + km * 20) * (1.25 if is_night(mod(t0)) else 1))
        cm = round(km / 25 * 60) + 8
        return {
            "items": [{"n": "place", "p": frm["id"], "t": t0},
                      {"leg": "cab", "km": km, "min": cm, "fare": cf, "toPlace": to["id"], "alts": [], "t": t0},
                      {"n": "place", "p": to["id"], "t": t0 + cm}],
            "notes": [{"k": "missed", "line": missed["line"], "last": missed["last"], "km": km, "fare": cf}],
            "total": cm, "fare": cf, "depart": t0, "arrive": t0 + cm, "route": route,
            "missed": missed, "late": mod(t0) >= 1320, "policy": policy,
            "first": a["chosen"]["mode"], "lastLeg": b["chosen"]["mode"],
        }
    return {"items": items, "notes": notes, "total": t - t0, "fare": fare, "depart": t0, "arrive": t,
            "route": route, "missed": None, "late": late, "policy": policy,
            "first": a["chosen"]["mode"], "lastLeg": b["chosen"]["mode"],
            "firstOptions": [a["chosen"]] + a["alts"], "lastOptions": [b["chosen"]] + b["alts"]}


def make_plan(frm: dict, to: dict, t: int, by: bool, sf: bool, policy: str) -> dict:
    p = build(frm, to, t, sf, policy)
    if by:
        for _ in range(2):
            p = build(frm, to, t - p["total"] - 5, sf, policy)
        p["target"] = t
    return p


def _sig(p: dict) -> str:
    return "-".join(i["leg"] for i in p["items"] if "leg" in i)


def build_bus(frm: dict, to: dict, t0: int) -> dict | None:
    """A PMPML city-bus-only alternative, when buses are running."""
    tm = mod(t0)
    if tm < 330 or tm > 1350:
        return None
    stops = sum(r["stops"] for r in metro_route(frm["station"], to["station"]))
    km = round((stops * 1.15 + frm["km"] + to["km"]) * 10) / 10
    ride = round(km / (12 if is_peak(tm) else 17) * 60)
    total = 5 + 8 + ride
    fare = 10 if km <= 5 else 15 if km <= 10 else 20 if km <= 15 else 25 if km <= 20 else 30
    notes = [{"k": "busOnly"}] + ([{"k": "late"}] if tm >= 1290 else [])
    return {"items": [{"n": "place", "p": frm["id"], "t": t0},
                      {"leg": "bus", "km": km, "min": total, "fare": fare, "toPlace": to["id"], "alts": [], "t": t0},
                      {"n": "place", "p": to["id"], "t": t0 + total}],
            "notes": notes, "total": total, "fare": fare, "depart": t0, "arrive": t0 + total,
            "route": [], "missed": None, "late": tm >= 1350, "policy": "bus", "busOnly": True}


def make_options(frm: dict, to: dict, t: int, by: bool, sf: bool) -> list[dict]:
    """Up to five labelled plans: best, cheap, fast, shared ride, bus only."""
    best = make_plan(frm, to, t, by, sf, "best")
    best["label"] = "optBest"
    out = [best]
    cheap = make_plan(frm, to, t, by, sf, "cheap")
    if _sig(cheap) != _sig(best) and cheap["fare"] < best["fare"]:
        cheap["label"] = "optCheap"
        out.append(cheap)
    fast = make_plan(frm, to, t, by, sf, "fast")
    if all(_sig(x) != _sig(fast) for x in out) and fast["total"] < best["total"]:
        fast["label"] = "optFast"
        out.append(fast)
    pool = make_plan(frm, to, t, by, sf, "pool")
    if not pool["missed"] and "pool" in _sig(pool) and all(_sig(x) != _sig(pool) for x in out):
        pool["label"] = "optPool"
        out.append(pool)
    if not sf:
        bus = build_bus(frm, to, t)
        if bus and by:
            for _ in range(3):
                nb = build_bus(frm, to, t - bus["total"] - 5)
                if not nb:
                    break
                bus = nb
            bus["target"] = t
        if bus:
            bus["label"] = "optBus"
            out.append(bus)
    return out


# --- Crowding (demo model from gate counts and rider reports) ---------------

_HOURLY = [0.25, 0.45, 0.85, 1, 0.8, 0.55, 0.45, 0.45, 0.5, 0.45, 0.45, 0.55, 0.8, 1, 0.9, 0.6, 0.4, 0.25]
LEVELS = ["Seats free", "Standing", "Packed"]


def crowd_at(sid: str, hour: int) -> float:
    base = _HOURLY[max(0, min(17, hour - 6))]
    return min(1.0, base * D()["busy"].get(sid, 0.85))


def level_of(v: float) -> int:
    return 2 if v >= 0.8 else 1 if v >= 0.5 else 0


def coach_levels(sid: str, line: str, tm: int) -> list[float]:
    base = crowd_at(sid, mod(tm) // 60)
    weights = (1.12, 0.95, 0.7)
    shift = max(0, D()["lines"][line]["st"].index(sid)) % 3
    return [min(1.0, base * weights[(i + shift) % 3]) for i in range(3)]


def next_trains(sid: str, now: int) -> list[dict]:
    lines = D()["lines"]
    out = []
    for k in lines_of(sid):
        L = lines[k]
        i = L["st"].index(sid)
        for end, ok in ((L["st"][-1], i < len(L["st"]) - 1), (L["st"][0], i > 0)):
            if not ok:
                continue
            offset = ((len(L["st"]) - 1 - i) if end == L["st"][0] else i) * 2
            t, times, guard = L["first"] + offset, [], 0
            while len(times) < 2 and guard < 400:
                guard += 1
                if now < t <= L["last"] + offset:
                    times.append(t - now)
                if t > L["last"] + offset:
                    break
                t += headway(k, mod(t))
            out.append({"line": k, "towards": end, "in_min": times, "first": L["first"] + offset})
    return out


def fare_check(km: float, tm: int) -> dict:
    auto = auto_fare(km, tm)
    night = is_night(mod(tm))
    seat = None if km > 8 or night else (15 if km <= 2 else 20 if km <= 5 else 25)
    return {"metered_auto": auto, "shared_auto_seat": seat, "pooled_cab_share": pool_each(auto),
            "app_cab_estimate": round((55 + km * 17) * (1.25 if night else 1)),
            "note": "Demo estimates, not the official RTO tariff."}


def ceil_div(a: int, b: int) -> int:
    return math.ceil(a / b)
