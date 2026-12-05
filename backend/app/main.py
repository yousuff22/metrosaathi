"""MetroSaathi API and web server.

Run locally:  uvicorn app.main:app --reload  (from the backend folder)
Open:         http://localhost:8000
"""
from __future__ import annotations

import logging
import os
from collections import Counter
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import agent, engine, geo, reports
from .data import D, place, station_name
from .store import store

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
log = logging.getLogger("metrosaathi")

app = FastAPI(title="MetroSaathi", version="1.0.0",
              description="Door-to-door Pune Metro trips in Marathi, Hindi and English, powered by Gemini.")
app.add_middleware(CORSMiddleware, allow_origins=os.getenv("CORS_ORIGINS", "*").split(","),
                   allow_methods=["*"], allow_headers=["*"])

IST = ZoneInfo("Asia/Kolkata")


def now_min(value: str | None) -> int:
    """The rider's clock (HH:MM) if sent, else the current time in Pune."""
    if value:
        try:
            return engine.to_min(value)
        except ValueError:
            pass
    n = datetime.now(IST)
    return n.hour * 60 + n.minute


class AskIn(BaseModel):
    q: str = Field(..., min_length=1, max_length=500)
    now: str | None = None
    step_free: bool = False
    pending: str | None = None


class GeoPoint(BaseModel):
    label: str = Field(..., max_length=120)
    lat: float
    lng: float


class PlanIn(BaseModel):
    from_id: str | None = None
    to_id: str | None = None
    from_geo: GeoPoint | None = None   # any address, instead of a known place id
    to_geo: GeoPoint | None = None
    time: str = ""
    arrive_by: bool = False
    step_free: bool = False
    now: str | None = None


class ReportIn(BaseModel):
    station: str
    issue: str | None = None
    note: str = Field("", max_length=1000)
    photo: str | None = Field(None, description="Image as a data URL")
    now: str | None = None


class PoolIn(BaseModel):
    dest_id: str
    time: str | None = None
    women_only: bool = False


@app.get("/api/health")
def health() -> dict:
    return {"ok": True, "mode": agent.mode(), "model": agent.MODEL if agent.mode() == "gemini" else None}


@app.post("/api/ask")
def ask(body: AskIn) -> dict:
    """Free-text trip request in any of the three languages."""
    res = agent.ask(body.q, now_min(body.now), body.step_free, body.pending)
    store.bump("trips" if res["status"] == "ok" else "questions")
    store.bump("lang_" + res["lang"])
    if res["status"] == "ok":
        if res["options"][0].get("late"):
            store.bump("late")
        if res["sf"]:
            store.bump("step_free")
    return res


@app.post("/api/plan")
def plan(body: PlanIn) -> dict:
    """Plan between two known places (used by the From/To form)."""
    def pick(pid: str | None, g: GeoPoint | None) -> dict:
        if g:
            try:
                return geo.custom_place(g.label, g.lat, g.lng)
            except ValueError as exc:
                raise HTTPException(422, str(exc))
        if pid and place(pid):
            return place(pid)
        raise HTTPException(404, "Unknown place id")
    frm, to = pick(body.from_id, body.from_geo), pick(body.to_id, body.to_geo)
    res = agent.plan_direct(frm, to, body.time, body.arrive_by, body.step_free, now_min(body.now))
    store.bump("trips")
    return res


@app.get("/api/guide/{sid}")
def station_guide(sid: str) -> dict:
    """Floors, walkway and bus stop for stations with several buildings or levels (Civil Court)."""
    g = geo.guide(sid)
    if not g:
        raise HTTPException(404, "No guide for this station")
    return {"id": sid, "name": station_name(sid), **g}


@app.get("/api/geocode")
def geocode(q: str = Query(..., min_length=3, max_length=120)) -> dict:
    """Address suggestions in Pune (OpenStreetMap)."""
    return {"results": geo.geocode(q)}


@app.get("/api/reverse")
def reverse(lat: float = Query(..., ge=-90, le=90), lng: float = Query(..., ge=-180, le=180)) -> dict:
    """Name a GPS point (the rider's current location). 422 if it is outside the Pune area."""
    if not geo.inside_pune(lat, lng):
        raise HTTPException(422, "Your location is outside the Pune area MetroSaathi covers.")
    found = geo.reverse(lat, lng) or {"label": "My current location", "full": "", "lat": round(lat, 5), "lng": round(lng, 5)}
    return {"place": found}


@app.get("/api/nearby")
def nearby(pts: str, radius: int = 450) -> dict:
    """Bus stops and auto stands near "lat,lng;lat,lng" points (OpenStreetMap, best effort)."""
    try:
        points = [tuple(float(v) for v in p.split(",")) for p in pts.split(";") if p][:5]
        assert points and all(len(p) == 2 for p in points)
    except Exception:
        raise HTTPException(422, "pts must look like 18.52,73.85;18.55,73.90")
    return geo.nearby(points, min(max(radius, 200), 800))


@app.get("/api/stations/{sid}")
def station(sid: str, now: str | None = None) -> dict:
    info = agent.station_info(sid, now_min(now))
    if "error" in info:
        raise HTTPException(404, info["error"])
    return info


@app.get("/api/fare")
def fare(km: float, time: str | None = None) -> dict:
    if not 0 < km <= 60:
        raise HTTPException(422, "km must be between 0 and 60")
    return engine.fare_check(km, now_min(time))


@app.post("/api/report")
def report(body: ReportIn) -> dict:
    if body.station not in D()["stations"]:
        raise HTTPException(404, "Unknown station")
    res = reports.analyse(body.station, body.issue, body.note, body.photo, now_min(body.now))
    store.add_report({k: res[k] for k in ("id", "station", "issue", "severity", "language", "send_to", "status")})
    store.bump("reports")
    return res


@app.post("/api/pool")
def pool(body: PoolIn) -> dict:
    """Match riders sharing an auto or cab from the destination's nearest station (simulated)."""
    p = place(body.dest_id)
    if not p:
        raise HTTPException(404, "Unknown place id")
    t = now_min(body.time) + (0 if body.time else 5)
    full = engine.auto_fare(max(p["km"], 1), t)
    each = engine.pool_each(full)
    store.bump("pools")
    store.bump("pool_saved", full - each)
    return {"station": p["station"], "station_name": station_name(p["station"]), "pickup_time": engine.hhmm(t),
            "riders": 2, "seats": 3, "women_only": body.women_only, "full": full, "each": each, "saved": full - each,
            "trace": [{"fn": "match_riders", "args": {"station": station_name(p["station"]), "destination": p["en"],
                       "time": engine.hhmm(t), "women_only": body.women_only}, "res": {"matched": 2, "seats_filled": "3/3"}},
                      {"fn": "split_fare", "args": {"fare": full, "riders": 3}, "res": {"each": each, "saved": full - each}}]}


@app.get("/api/insights")
def insights() -> dict:
    recent = store.recent_reports(200)
    hot = Counter((r["station"], r["issue"]) for r in recent)
    metrics = store.metrics()
    hotspots = [{"station": s, "issue": i, "count": n} for (s, i), n in hot.most_common(10)]
    return {"metrics": metrics, "hotspots": hotspots, "mode": agent.mode(),
            "ai_summary": agent.insights_summary(metrics, hotspots)}


FRONTEND = Path(os.getenv("FRONTEND_DIR", Path(__file__).resolve().parents[2] / "frontend"))
if FRONTEND.is_dir():
    app.mount("/", StaticFiles(directory=FRONTEND, html=True), name="frontend")
