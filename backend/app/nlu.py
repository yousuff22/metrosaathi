"""Rule-based understanding used in demo mode (no Gemini key) and as a fallback.

With Gemini configured, the agent does this work; these helpers keep the app
usable offline and give the tools a reliable place matcher.
"""
from __future__ import annotations

import re

from .data import D, norm

_DEVANAGARI = re.compile(r"[ऀ-ॿ]")
_MR = re.compile(r"(आहे|मला|वरून|जायचे|जायचंय|कसे|कसं|पर्यंत|च्या|साठी|आजी|आजोबा|सकाळी|रात्री|संध्याकाळी|वाजता|ला\s|ला$|ते\s)")
_HI = re.compile(r"(है|मुझे|से\s|जाना|कैसे|तक|के\s|की\s|हमें|पहुँच|पहुंच|बजे|रात\s|सुबह|शाम|चाहिए)")
STEP_FREE = re.compile(r"(wheelchair|elderly|senior|lift|stroller|pram|step.?free|व्हीलचेअर|व्हीलचेयर|ज्येष्ठ|आजी|आजोबा|बुजुर्ग|बुज़ुर्ग|वृद्ध|दादी|नानी)", re.I)


def detect_lang(text: str) -> str:
    if not _DEVANAGARI.search(text):
        return "en"
    return "hi" if len(_HI.findall(text)) > len(_MR.findall(text)) else "mr"


def find_places(text: str) -> tuple[list[dict], str]:
    """Places named in the text, in the order they appear, plus leftover text."""
    t = norm(text)
    taken: list[dict] = []
    for alias, p in D()["aliases"]:
        start = 0
        while True:
            idx = t.find(alias, start)
            if idx < 0:
                break
            end = idx + len(alias)
            start = idx + 1
            if re.match(r"[a-z]", alias):
                before = t[idx - 1] if idx > 0 else ""
                after = t[end] if end < len(t) else ""
                if re.match(r"[a-z0-9]", before or " ") or re.match(r"[a-z0-9]", after or " "):
                    continue
            if any(idx < s["end"] and end > s["start"] for s in taken):
                continue
            taken.append({"p": p, "start": idx, "end": end})
            break
    taken.sort(key=lambda s: s["start"])
    merged: list[dict] = []
    for s in taken:
        if merged and (merged[-1]["p"] is s["p"] or re.fullmatch(r"[\s,.\-]*", t[merged[-1]["end"]:s["start"]])):
            merged[-1]["end"] = s["end"]
            continue
        merged.append(dict(s))
    resid = list(t)
    for s in merged:
        for i in range(s["start"], s["end"]):
            resid[i] = " "
    return [s["p"] for s in merged], "".join(resid)


def parse_time(rest: str) -> dict | None:
    """Find a clock time ("7 pm", "22:40", "रात्री 10 वाजता") and whether it is arrive-by."""
    m = re.search(r"(\d{1,2})[:.](\d{2})", rest)
    if m:
        h, mi = int(m.group(1)), int(m.group(2))
    else:
        m = re.search(r"(\d{1,2})\s*(am|pm|a\.m|p\.m|वाजता|वाजे|बजे|baje|च्या|o'?clock)", rest)
        if not m:
            return None
        h, mi = int(m.group(1)), 0
    if h > 23 or mi > 59:
        return None
    pm = re.search(r"\bpm\b|p\.m|night|tonight|evening|रात्री|रात|संध्याकाळ|सायंकाळ|शाम", rest)
    am = re.search(r"\bam\b|a\.m|morning|सकाळ|सुबह", rest)
    if pm and h < 12:
        h += 12
    elif am and h == 12:
        h = 0
    elif not pm and not am and 1 <= h <= 6:
        h += 12
    by = bool(re.search(r"(before|by\s|reach|आधी|पूर्वी|पहले|तक पहुँच|तक पहुंच)", rest))
    return {"t": h * 60 + mi, "by": by}
