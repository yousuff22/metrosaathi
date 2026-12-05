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


def test_reverse_names_a_gps_point(monkeypatch):
    monkeypatch.setattr(geo, "reverse", lambda la, ln: {"label": "Viman Nagar", "full": "", "lat": la, "lng": ln})
    r = client.get("/api/reverse", params={"lat": 18.5621, "lng": 73.9167})
    assert r.status_code == 200 and r.json()["place"]["label"] == "Viman Nagar"


def test_reverse_rejects_a_point_outside_pune():
    assert client.get("/api/reverse", params={"lat": 19.07, "lng": 72.87}).status_code == 422


def test_district_court_map_has_both_buildings_walkway_and_guide():
    r = client.post("/api/plan", json={"from_id": "blueridge", "to_id": "kothrud", "now": "17:00"})
    m = r.json()["options"][0]["map"]
    cc = [s for s in m["stops"] if s["id"] == "civilcourt"]
    assert {s["site"] for s in cc} == {"main", "pink"}
    assert any(s["kind"] == "walkway" and s["min"] == 5 for s in m["segs"])
    pink_end = next(s for s in m["segs"] if s["kind"] == "metro" and s["line"] == "pink")["pts"][-1]
    assert pink_end == [18.52838, 73.856]          # the Pink Line platform, not the main station
    assert [g["id"] for g in m["guides"]] == ["civilcourt"]


def test_guide_endpoint_has_floors_walkway_and_bus_stop():
    g = client.get("/api/guide/civilcourt").json()
    levels = {f["level"] for s in g["sites"] for f in s["floors"]}
    assert levels == {"-1", "1", "2"} and g["walkway"]["min"] == 5 and g["bus_stops"][0]["lat"] == 18.52694
    assert client.get("/api/guide/baner").status_code == 404


def test_station_info_includes_layout_for_guided_stations():
    assert "station_layout" in client.get("/api/stations/ramwadi").json()
    assert "station_layout" not in client.get("/api/stations/baner").json()
