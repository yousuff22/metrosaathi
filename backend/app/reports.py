"""Rider problem reports.

Gemini reads the photo and the note (any language), returns a structured
report, and writes the complaint in English and Marathi. Rules take over when
Gemini is not configured.
"""
from __future__ import annotations

import base64
import logging
import re
import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from . import agent, engine, nlu
from .data import lines_of, station_name

log = logging.getLogger("metrosaathi.reports")

ISSUES = ["noauto", "refusal", "lift", "unsafe", "footpath", "crowd", "ticket", "other"]
ISSUE_EN = {"noauto": "No auto or feeder", "refusal": "Auto refused or overcharged",
            "lift": "Lift or escalator not working", "unsafe": "Dark or unsafe path",
            "footpath": "Blocked footpath", "crowd": "Overcrowding", "ticket": "Ticket or QR problem",
            "other": "Other problem"}
_ISSUE_RULES = [
    ("lift", r"(lift|elevator|escalator|लिफ्ट|एस्केलेटर)"),
    ("unsafe", r"(dark|unsafe|light|scary|अंधार|असुरक्षित|अंधेरा)"),
    ("refusal", r"(refus|overcharg|meter|नकार|जास्त भाडे|मना|ज़्यादा किराया)"),
    ("noauto", r"(auto|rickshaw|feeder|bus|cab|रिक्षा|ऑटो|फीडर|बस)"),
    ("footpath", r"(footpath|pavement|sidewalk|पदपथ|फुटपाथ)"),
    ("crowd", r"(crowd|rush|गर्दी|भीड़)"),
    ("ticket", r"(ticket|qr|तिकीट|टिकट)"),
]


class ReportAnalysis(BaseModel):
    issue_type: Literal["noauto", "refusal", "lift", "unsafe", "footpath", "crowd", "ticket", "other"]
    severity: Literal["high", "medium", "low"]
    language: Literal["en", "mr", "hi"]
    complaint_en: str
    complaint_mr: str


def authority(station: str, issue: str) -> list[str]:
    if issue == "refusal":
        return ["Pune RTO (auto and cab complaints)", "Pune Traffic Police"]
    ops = {"maha" if l != "pink" else "pmrda" for l in lines_of(station)}
    out = []
    if "maha" in ops:
        out.append("Maha Metro")
    if "pmrda" in ops:
        out.append("PMRDA (Pune IT City Metro, Line 3)")
    if issue == "noauto":
        out.append("PMPML (feeder buses)")
    if issue in ("footpath", "unsafe") and "pmrda" not in ops:
        out.append("Pune Municipal Corporation")
    return out


def _rules(station: str, issue: str | None, note: str, has_photo: bool, now: int) -> ReportAnalysis:
    if not issue:
        issue = next((k for k, rx in _ISSUE_RULES if re.search(rx, note, re.I)), "other")
    late = now >= 1350 or now < 300
    if issue in ("lift", "unsafe"):
        sev = "high"
    elif issue in ("noauto", "refusal"):
        sev = "high" if late or re.search(r"(10:30|10\.30|night|रात्री|रात)", note, re.I) else "medium"
    else:
        sev = "low" if issue == "other" else "medium"
    date = datetime.now().strftime("%d/%m/%Y")
    st_en, st_mr = station_name(station), station_name(station, "mr")
    en = (f"Subject: {ISSUE_EN[issue]} at {st_en} metro station\n\nA rider reported this problem at {st_en} on {date} "
          f"at about {engine.hhmm(now)}. " + (f"Their note: “{note}” " if note else "") +
          ("A photo is attached. " if has_photo else "") + f"Priority: {sev}. Please check and tell riders when it's fixed.")
    mr = (f"विषय: {st_mr} मेट्रो स्थानकावर समस्या\n\n{date} रोजी सुमारे {engine.hhmm(now)} वाजता एका प्रवाशाने {st_mr} "
          "स्थानकावर ही समस्या कळवली. " + (f"प्रवाशाचे शब्द: “{note}” " if note else "") +
          ("फोटो जोडला आहे. " if has_photo else "") + "कृपया तपासणी करून समस्या सुटल्यावर प्रवाशांना कळवावे.")
    return ReportAnalysis(issue_type=issue, severity=sev, language=nlu.detect_lang(note) if note else "en",
                          complaint_en=en, complaint_mr=mr)


def _gemini(station: str, issue: str | None, note: str, photo: tuple[bytes, str] | None, now: int,
            model: str = agent.MODEL) -> ReportAnalysis:
    from google.genai import types
    prompt = (
        "You sort rider problem reports for Pune Metro.\n"
        f"Station: {station_name(station)}. Time: {engine.hhmm(now)}.\n"
        f"Issue the rider picked: {issue or 'none'}. Rider's note (any language): {note or '(none)'}\n"
        "Look at the photo if there is one. Choose issue_type, severity (high for safety, lifts, "
        "or no transport late at night), the language of the note, and write a short, polite, factual "
        "complaint to the operator in English (complaint_en) and in Marathi (complaint_mr), each starting "
        "with a subject line. Do not invent details that are not in the note or photo."
    )
    parts: list = [prompt]
    if photo:
        parts.append(types.Part.from_bytes(data=photo[0], mime_type=photo[1]))
    resp = agent.client().models.generate_content(
        model=model, contents=parts,
        config=types.GenerateContentConfig(response_mime_type="application/json",
                                           response_schema=ReportAnalysis, temperature=0.2))
    return resp.parsed if isinstance(resp.parsed, ReportAnalysis) else ReportAnalysis.model_validate_json(resp.text)


def decode_photo(data_url: str | None) -> tuple[bytes, str] | None:
    if not data_url:
        return None
    m = re.match(r"data:(image/[\w.+-]+);base64,(.*)", data_url, re.S)
    if not m:
        return None
    return base64.b64decode(m.group(2)), m.group(1)


def analyse(station: str, issue: str | None, note: str, photo_data_url: str | None, now: int) -> dict:
    note = (note or "").strip()
    issue = issue if issue in ISSUES else None
    photo = decode_photo(photo_data_url)
    used = "demo"
    result = None
    if agent.client():
        for model in agent.models():
            try:
                result = _gemini(station, issue, note, photo, now, model)
                used = "gemini"
                break
            except Exception as exc:
                log.warning("Gemini report analysis failed on %s: %s", model, exc)
                used = "demo-fallback"
    if result is None:
        result = _rules(station, issue, note, bool(photo), now)
    rid = "rpt_" + uuid.uuid4().hex[:8]
    to = authority(station, result.issue_type)
    trace = [
        {"fn": "analyze_report", "args": {"photo": "image attached" if photo else None, "voice_or_text": note or None, "picked": issue},
         "res": {"issue_type": result.issue_type, "severity": result.severity, "language": result.language}},
        {"fn": "route_to_authority", "args": {"station": station_name(station), "issue_type": result.issue_type}, "res": {"send_to": to}},
        {"fn": "draft_complaint", "args": {"languages": ["en", "mr"]}, "res": "2 drafts ready"},
        {"fn": "save_report", "args": {"station": station_name(station), "severity": result.severity}, "res": {"id": rid}},
    ]
    return {"id": rid, "station": station, "issue": result.issue_type, "severity": result.severity,
            "language": result.language, "send_to": to, "drafts": {"en": result.complaint_en, "mr": result.complaint_mr},
            "mode": used, "trace": trace, "status": "sent", "has_photo": bool(photo)}
