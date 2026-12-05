"""Runs the real Gemini function-calling loop against a fake Gemini server.

The SDK sends each turn to `request`; we answer with scripted function calls,
so this checks that Gemini's calls reach our tools and the plan comes back.
"""
import json

import pytest
from google import genai
from google.genai._api_client import SdkHttpResponse

from app import agent


def _turn(parts):
    return SdkHttpResponse(headers={}, body=json.dumps({
        "candidates": [{"content": {"role": "model", "parts": parts}, "finishReason": "STOP"}]}))


def _call(name, args):
    return {"functionCall": {"name": name, "args": args}}


@pytest.fixture
def fake_gemini(monkeypatch):
    script = [
        _turn([_call("find_place", {"query": "Blue Ridge"}), _call("find_place", {"query": "Kothrud"})]),
        _turn([_call("plan_trip", {"from_place_id": "blueridge", "to_place_id": "kothrud",
                                   "time": "19:00", "arrive_by": True, "step_free": False})]),
        _turn([_call("crowd_forecast", {"station_id": "hinjewadi", "time": "17:53"})]),
        _turn([{"text": "संध्याकाळी 5:31 ला निघा: फीडर बसने हिंजवडी स्थानक, पिंक लाईन, सिव्हिल कोर्टला दुसरा QR, ॲक्वा लाईनने वनाज, मग फीडर. 84 मिनिटे, ₹75."}]),
    ]
    sent = []
    client = genai.Client(api_key="test-key")

    def fake_request(http_method, path, request_dict, http_options=None):
        sent.append(request_dict)
        return script.pop(0)

    monkeypatch.setattr(client._api_client, "request", fake_request)
    monkeypatch.setattr(agent, "_client", client)
    monkeypatch.setattr(agent, "_client_error", None)
    return sent


def test_gemini_calls_tools_and_returns_plan(fake_gemini):
    res = agent.ask("मला ब्लू रिज वरून कोथरूडला संध्याकाळी 7 च्या आधी जायचं आहे", now=16 * 60)
    assert res["mode"] == "gemini"
    assert res["lang"] == "mr"
    assert res["status"] == "ok"
    assert [t["fn"] for t in res["trace"]] == ["find_place", "find_place", "plan_trip", "crowd_forecast", "compose_answer"]
    best = res["options"][0]
    assert best["label"] == "optBest" and best["total"] == 89 and best["fare"] == 75
    assert res["reply"].startswith("संध्याकाळी")
    # Gemini was given our tools and the system prompt.
    first = fake_gemini[0]
    names = {d["name"] for t in first["tools"] for d in t["functionDeclarations"]}
    assert {"find_place", "plan_trip", "crowd_forecast", "fare_check", "station_info"} <= names
    assert "MetroSaathi" in json.dumps(first["systemInstruction"], ensure_ascii=False)


def test_falls_back_to_demo_when_gemini_fails(monkeypatch):
    client = genai.Client(api_key="test-key")

    def boom(*a, **k):
        raise RuntimeError("network down")

    monkeypatch.setattr(client._api_client, "request", boom)
    monkeypatch.setattr(agent, "_client", client)
    monkeypatch.setattr(agent, "_client_error", None)
    res = agent.ask("Wakad to Swargate at 6 pm", now=600)
    assert res["mode"] == "demo-fallback"
    assert res["status"] == "ok"
