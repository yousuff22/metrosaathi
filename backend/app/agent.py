"""MetroSaathi's Gemini agent.

Gemini reads the rider's words (Marathi, Hindi or English), calls our tools for
every fact through function calling, and writes the answer in the rider's
language. Without a Gemini key the same tools run behind a rule-based parser,
so the app still works offline ("demo mode").
"""
from __future__ import annotations

import logging
import os
from typing import Any

from . import engine, nlu
from .data import D, lines_of, place, place_name, search_places, station_name

log = logging.getLogger("metrosaathi.agent")

MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")

SYSTEM_PROMPT = """You are MetroSaathi, a commute helper for Pune, India.
Riders write or speak in Marathi, Hindi or English, often mixing them.

How to work:
1. Find both ends of the trip with find_place. Use the place ids it returns.
   If a place is unknown or only one end is given, ask ONE short follow-up question.
2. Work out the time: "now" is {now}. Pass "arrive_by": true when the rider must
   reach by a time ("before 7 pm", "7 च्या आधी", "7 बजे तक").
   Use step_free true for wheelchairs, elderly riders, prams or lifts{sf_hint}.
3. Call plan_trip once. It returns up to five options with real times and fares.
4. Call crowd_forecast for the first metro station when crowding helps the rider.
5. Answer in the SAME language and script as the rider. Lead with the recommended
   option: when to leave, each leg in order, the total time and fare. Mention the
   two-QR-code change at Civil Court, late-night or last-train warnings, and the
   least crowded coach when they apply. Mention one cheaper or shared option if
   it saves money. Keep it under 90 words. Plain text, no markdown.

Never invent stations, timings or fares: every fact must come from a tool.
"""


class TripSession:
    """Tools Gemini can call for one request. Records a trace for the UI."""

    def __init__(self, now: int, step_free_default: bool):
        self.now = now
        self.sf_default = step_free_default
        self.trace: list[dict] = []
        self.plan: dict | None = None
        self.places_seen: list[str] = []

    def _log(self, fn: str, args: dict, res: Any) -> Any:
        self.trace.append({"fn": fn, "args": args, "res": res})
        return res

    # --- tools -------------------------------------------------------------
    def find_place(self, query: str) -> dict:
        """Find places or metro stations in Pune that match a name, in English, Marathi or Hindi.

        Args:
            query: The place name as the rider said it, for example "Blue Ridge", "कोथरूड" or "SPPU".
        """
        hits = search_places(query)
        for p in hits[:1]:
            if p["id"] not in self.places_seen:
                self.places_seen.append(p["id"])
        res = {"matches": [{"place_id": p["id"], "name": p["en"], "name_marathi": p["dv"],
                            "nearest_station": station_name(p["station"]),
                            "distance_to_station_km": p["km"]} for p in hits]}
        if not hits:
            res["hint"] = "No match. Ask the rider for a nearby area or metro station."
        return self._log("find_place", {"query": query}, res)

    def plan_trip(self, from_place_id: str, to_place_id: str, time: str, arrive_by: bool, step_free: bool) -> dict:
        """Plan door-to-door trips: first mile, metro lines, interchange and last mile.

        Args:
            from_place_id: place_id of the start, from find_place.
            to_place_id: place_id of the destination, from find_place.
            time: Time as HH:MM (24-hour). Use an empty string for now.
            arrive_by: True if the rider must arrive by this time, false to leave at this time.
            step_free: True to avoid long walks and stairs.
        """
        args = {"from_place_id": from_place_id, "to_place_id": to_place_id, "time": time,
                "arrive_by": arrive_by, "step_free": step_free}
        frm, to = place(from_place_id), place(to_place_id)
        if not frm or not to:
            return self._log("plan_trip", args, {"error": "Unknown place_id. Call find_place first."})
        if frm["station"] == to["station"]:
            self.plan = {"status": "same_station", "from": frm, "to": to}
            return self._log("plan_trip", args, {"result": "Both places share the same nearest station; suggest walking or an auto."})
        t = engine.to_min(time) if time else self.now
        sf = bool(step_free or self.sf_default)
        options = engine.make_options(frm, to, t, arrive_by and bool(time), sf)
        self.plan = {"status": "ok", "from": frm, "to": to, "t": t, "by": arrive_by and bool(time), "sf": sf, "options": options}
        res = {"options": [summarise(o) for o in options]}
        return self._log("plan_trip", args, res)

    def crowd_forecast(self, station_id: str, time: str) -> dict:
        """How full each of the 3 coaches of the next train is at a metro station.

        Args:
            station_id: Station id, for example "hinjewadi" or "civilcourt".
            time: Time as HH:MM, or an empty string for now.
        """
        args = {"station_id": station_id, "time": time}
        if station_id not in D()["stations"]:
            return self._log("crowd_forecast", args, {"error": "Unknown station_id."})
        tm = engine.to_min(time) if time else self.now
        res = {}
        for line in lines_of(station_id):
            cl = engine.coach_levels(station_id, line, tm)
            res[line] = {"coaches": [engine.LEVELS[engine.level_of(v)] for v in cl],
                         "least_crowded_coach": cl.index(min(cl)) + 1}
        return self._log("crowd_forecast", args, res)

    def fare_check(self, distance_km: float, time: str) -> dict:
        """Fair prices for a metered auto, a shared auto seat, a pooled cab share and an app cab.

        Args:
            distance_km: Trip distance in kilometres.
            time: Time as HH:MM, or an empty string for now.
        """
        tm = engine.to_min(time) if time else self.now
        return self._log("fare_check", {"distance_km": distance_km, "time": time}, engine.fare_check(distance_km, tm))

    def station_info(self, station_id: str) -> dict:
        """Next trains, facilities, feeder buses, autos and other transport at a metro station.

        Args:
            station_id: Station id, for example "swargate".
        """
        return self._log("station_info", {"station_id": station_id}, station_info(station_id, self.now))

    def tools(self) -> list:
        return [self.find_place, self.plan_trip, self.crowd_forecast, self.fare_check, self.station_info]


def summarise(o: dict) -> dict:
    legs = []
    for it in o["items"]:
        if "leg" not in it:
            continue
        if it["leg"] == "metro":
            legs.append(f"{D()['lines'][it['line']]['name']['en']} Line from {station_name(it['fromStop'])} "
                        f"towards {station_name(it['dir'])}, {it['stops']} stops to {station_name(it['toStop'])}, "
                        f"train in {it['wait']} min")
        else:
            target = station_name(it["toSt"]) + " station" if it.get("toSt") else place(it["toPlace"])["en"]
            legs.append(f"{it['leg']} {it['km']} km to {target}, {it['min']} min, Rs {it['fare']}")
    return {"label": o["label"], "leave": engine.hhmm(o["depart"]), "arrive": engine.hhmm(o["arrive"]),
            "total_min": o["total"], "fare_rs": o["fare"], "legs": legs,
            "warnings": [n["k"] for n in o["notes"]]}


def station_info(sid: str, now: int) -> dict:
    d = D()
    if sid not in d["stations"]:
        return {"error": "Unknown station_id."}
    feeders = [{"to": p["en"], "every_min": p["feeder"], "until": engine.hhmm(p.get("feederUntil", 1350))}
               for p in d["all_places"] if p["station"] == sid and p.get("feeder") and not p["id"].startswith("st_")]
    return {
        "station": station_name(sid), "lines": lines_of(sid),
        "next_trains": [{"line": r["line"], "towards": station_name(r["towards"]), "in_min": r["in_min"]}
                        for r in engine.next_trains(sid, now)],
        "crowd_now": engine.LEVELS[engine.level_of(engine.crowd_at(sid, engine.mod(now) // 60))],
        "facilities": {"lift": True, "ramp": True, "parking": sid in d["parking"], "ebike_dock": sid in d["ebike"]},
        "feeder_buses": feeders,
        "shared_autos_to": d["share_auto"].get(sid, [None])[0],
        "taxi_stand": sid in d["taxi_stands"],
        "connections": d["connect"].get(sid, []),
    }


# --- Gemini client -----------------------------------------------------------

_client = None
_client_error: str | None = None


def client():
    """A google-genai client from GEMINI_API_KEY, or Vertex AI settings; None if neither."""
    global _client, _client_error
    if _client is not None or _client_error is not None:
        return _client
    try:
        from google import genai
        if os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY"):
            _client = genai.Client(api_key=os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY"))
        elif os.getenv("GOOGLE_GENAI_USE_VERTEXAI", "").lower() in ("1", "true", "yes"):
            _client = genai.Client()  # reads GOOGLE_CLOUD_PROJECT and GOOGLE_CLOUD_LOCATION
        else:
            _client_error = "no credentials"
    except Exception as exc:  # pragma: no cover - depends on environment
        _client_error = str(exc)
        log.warning("Gemini client unavailable: %s", exc)
    return _client


def mode() -> str:
    return "gemini" if client() else "demo"


def ask(q: str, now: int, step_free: bool = False, pending: str | None = None) -> dict:
    """Answer a free-text trip request. Returns plans, the reply and the tool trace."""
    lang = nlu.detect_lang(q)
    session = TripSession(now, step_free)
    reply, used = None, "demo"
    if client():
        try:
            reply = _ask_gemini(session, q, pending)
            used = "gemini"
        except Exception as exc:  # fall back so the rider still gets a plan
            log.exception("Gemini call failed, using demo mode: %s", exc)
            session = TripSession(now, step_free)
            used = "demo-fallback"
    if used != "gemini":
        _ask_rules(session, q, pending)
    return _result(session, lang, reply, used, q)


def _ask_gemini(session: TripSession, q: str, pending: str | None) -> str:
    from google.genai import types
    sf_hint = " (the rider has asked for step-free routes by default)" if session.sf_default else ""
    system = SYSTEM_PROMPT.format(now=engine.hhmm(session.now), sf_hint=sf_hint)
    text = q
    if pending and place(pending):
        text = f"(Earlier in this chat the rider named: {place(pending)['en']}, place_id {pending}.)\n{q}"
    config = types.GenerateContentConfig(
        system_instruction=system,
        tools=session.tools(),
        automatic_function_calling=types.AutomaticFunctionCallingConfig(maximum_remote_calls=8),
        temperature=0.2,
    )
    resp = client().models.generate_content(model=MODEL, contents=text, config=config)
    session.trace.append({"fn": "compose_answer", "args": {"model": MODEL}, "res": "Reply written in the rider's language"})
    return (resp.text or "").strip()


def _ask_rules(session: TripSession, q: str, pending: str | None) -> None:
    """Demo mode: the same tool calls, chosen by rules instead of Gemini."""
    places, rest = nlu.find_places(q)
    for p in places:
        session.find_place(p["en"])
    if len(places) == 1 and pending and place(pending) and pending != places[0]["id"]:
        places = [place(pending), places[0]]
    if len(places) < 2:
        return
    pt = nlu.parse_time(rest)
    sf = bool(nlu.STEP_FREE.search(q))
    session.plan_trip(places[0]["id"], places[1]["id"], engine.hhmm(pt["t"]) if pt else "",
                      bool(pt and pt["by"]), sf)
    plan = session.plan or {}
    for o in plan.get("options", [])[:1]:
        metro = next((i for i in o["items"] if i.get("leg") == "metro"), None)
        if metro:
            session.crowd_forecast(metro["fromStop"], engine.hhmm(metro["board"]))
    session.trace.append({"fn": "compose_answer", "args": {"language": nlu.detect_lang(q)}, "res": "Template reply (demo mode)"})


def _result(session: TripSession, lang: str, reply: str | None, used: str, q: str) -> dict:
    plan = session.plan
    base = {"lang": lang, "mode": used, "reply": reply or None, "trace": session.trace, "q": q}
    if not plan:
        pending = session.places_seen[0] if len(session.places_seen) == 1 else None
        return {**base, "status": "need_more", "pending": pending}
    if plan["status"] == "same_station":
        return {**base, "status": "same_station", "from": plan["from"]["id"], "to": plan["to"]["id"]}
    return {**base, "status": "ok", "from": plan["from"]["id"], "to": plan["to"]["id"], "t": plan["t"],
            "by": plan["by"], "sf": plan["sf"], "options": plan["options"]}


def plan_direct(from_id: str, to_id: str, time: str, arrive_by: bool, step_free: bool, now: int) -> dict:
    """Plan from the form (places already chosen); no language model needed."""
    session = TripSession(now, False)
    session.find_place(place(from_id)["en"]) if place(from_id) else None
    session.find_place(place(to_id)["en"]) if place(to_id) else None
    session.plan_trip(from_id, to_id, time, arrive_by, step_free)
    return _result(session, "en", None, "direct", f"{from_id} -> {to_id}")
