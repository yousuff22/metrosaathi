"""Storage for rider reports, pools and usage counts.

Uses Firestore when USE_FIRESTORE=true (on Cloud Run with a service account),
otherwise keeps everything in memory so the app runs anywhere.
"""
from __future__ import annotations

import logging
import os
import threading
import time
from collections import Counter

log = logging.getLogger("metrosaathi.store")


class MemoryStore:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.reports: list[dict] = []
        self.counts: Counter = Counter()

    def add_report(self, report: dict) -> None:
        with self._lock:
            self.reports.insert(0, report)
            del self.reports[500:]

    def recent_reports(self, limit: int = 50) -> list[dict]:
        with self._lock:
            return list(self.reports[:limit])

    def bump(self, key: str, by: int = 1) -> None:
        with self._lock:
            self.counts[key] += by

    def metrics(self) -> dict:
        with self._lock:
            return dict(self.counts)


class FirestoreStore(MemoryStore):
    def __init__(self) -> None:
        super().__init__()
        from google.cloud import firestore  # imported only when enabled
        self.db = firestore.Client()
        self._inc = firestore.Increment

    def add_report(self, report: dict) -> None:
        self.db.collection("reports").document(report["id"]).set({**report, "created": time.time()})

    def recent_reports(self, limit: int = 50) -> list[dict]:
        q = self.db.collection("reports").order_by("created", direction="DESCENDING").limit(limit)
        return [d.to_dict() for d in q.stream()]

    def bump(self, key: str, by: int = 1) -> None:
        self.db.collection("metrics").document("totals").set({key: self._inc(by)}, merge=True)

    def metrics(self) -> dict:
        doc = self.db.collection("metrics").document("totals").get()
        return doc.to_dict() or {}


def _make() -> MemoryStore:
    if os.getenv("USE_FIRESTORE", "").lower() in ("1", "true", "yes"):
        try:
            return FirestoreStore()
        except Exception as exc:  # pragma: no cover - depends on environment
            log.warning("Firestore unavailable, using memory: %s", exc)
    return MemoryStore()


store = _make()
