import base64

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)

PNG = "data:image/png;base64," + base64.b64encode(
    bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806000000"
                  "1f15c4890000000d49444154789c6360000000000200015e2fa9d80000000049454e44ae426082")).decode()


def test_health():
    assert client.get("/api/health").json()["ok"] is True


def test_ask_full_trip():
    r = client.post("/api/ask", json={"q": "Blue Ridge to Kothrud before 7 pm", "now": "16:00"}).json()
    assert r["status"] == "ok" and r["from"] == "blueridge" and r["to"] == "kothrud"
    assert len(r["options"]) == 5 and r["trace"][0]["fn"] == "find_place"


def test_ask_follow_up_question_then_complete():
    first = client.post("/api/ask", json={"q": "Baner"}).json()
    assert first["status"] == "need_more" and first["pending"] == "baner"
    second = client.post("/api/ask", json={"q": "to Swargate", "pending": "baner", "now": "15:00"}).json()
    assert second["status"] == "ok" and second["to"] == "swargate"


def test_ask_marathi_step_free():
    r = client.post("/api/ask", json={"q": "डेक्कन वरून विद्यापीठ, आजीसाठी व्हीलचेअर", "now": "15:00"}).json()
    assert r["lang"] == "mr" and r["sf"] is True


def test_plan_form_and_unknown_place():
    assert client.post("/api/plan", json={"from_id": "wakad", "to_id": "swargate"}).json()["status"] == "ok"
    assert client.post("/api/plan", json={"from_id": "nowhere", "to_id": "swargate"}).status_code == 404


def test_station_fare_pool_report_insights():
    s = client.get("/api/stations/swargate", params={"now": "18:00"}).json()
    assert "msrtc" in s["connections"] and s["shared_autos_to"]
    assert client.get("/api/fare", params={"km": 3}).json()["metered_auto"] > 0
    p = client.post("/api/pool", json={"dest_id": "kharadi", "women_only": True}).json()
    assert p["each"] < p["full"] and p["women_only"] is True
    rep = client.post("/api/report", json={"station": "civilcourt", "note": "Lift at exit 2 not working", "photo": PNG}).json()
    assert rep["issue"] == "lift" and rep["severity"] == "high" and rep["has_photo"]
    assert "Maha Metro" in rep["send_to"] and "PMRDA (Pune IT City Metro, Line 3)" in rep["send_to"]
    ins = client.get("/api/insights").json()
    assert ins["metrics"]["reports"] >= 1


def test_frontend_is_served():
    r = client.get("/")
    assert r.status_code == 200 and "MetroSaathi" in r.text
