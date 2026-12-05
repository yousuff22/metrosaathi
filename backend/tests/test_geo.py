"""Address trips and map data (no network: geocoding is mocked)."""
import pytest
from fastapi.testclient import TestClient

from app import geo
from app.main import app

client = TestClient(app)
VIMAN = {"label": "Phoenix Marketcity, Viman Nagar", "lat": 18.5621, "lng": 73.9167}
AUNDH = {"label": "Aundh DP Road", "lat": 18.5590, "lng": 73.8070}


def test_every_station_has_coordinates_inside_pune():
    from app.data import D
    for sid in D()["stations"]:
        lat, lng = geo.coords(sid)
        assert geo.inside_pune(lat, lng), sid


def test_custom_place_picks_nearest_station():
    p = geo.custom_place(**VIMAN)
    assert p["station"] in ("ramwadi", "kalyaninagar") and p["custom"] and p["km"] >= 0.2


def test_custom_place_rejects_far_away_addresses():
    with pytest.raises(ValueError):
        geo.custom_place("Mumbai", 19.07, 72.87)


def test_plan_from_two_addresses_returns_map_and_places():
    r = client.post("/api/plan", json={"from_geo": VIMAN, "to_geo": AUNDH, "now": "10:00"})
    assert r.status_code == 200
    d = r.json()
    assert d["status"] == "ok" and len(d["places"]) == 2
    m = d["options"][0]["map"]
    assert m["start"]["name"] == VIMAN["label"] and any(s["kind"] == "metro" for s in m["segs"])
    assert any(s["role"] == "board" for s in m["stops"])


def test_plan_rejects_address_outside_pune():
    r = client.post("/api/plan", json={"from_geo": {"label": "Mumbai", "lat": 19.07, "lng": 72.87}, "to_geo": AUNDH})
    assert r.status_code == 422


def test_known_place_ids_still_work_and_get_a_map():
    r = client.post("/api/plan", json={"from_id": "blueridge", "to_id": "kothrud", "now": "17:00"})
    assert r.status_code == 200 and r.json()["options"][0]["map"]["stops"]


def test_geocode_endpoint_uses_the_search(monkeypatch):
    monkeypatch.setattr(geo, "geocode", lambda q, limit=5: [{**VIMAN, "full": "x"}])
    assert client.get("/api/geocode", params={"q": "phoenix"}).json()["results"][0]["label"] == VIMAN["label"]
