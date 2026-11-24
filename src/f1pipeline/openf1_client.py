"""Client HTTP robuste pour l'API OpenF1 (https://openf1.org/docs/#api-endpoints).

Fonctionnalités :
- session `requests` réutilisée (keep-alive) ;
- filtres OpenF1 (`session_key=9472`, `lap_number>=10`, `date_start>2024-03-02T15:00`...) ;
- timeouts, retries avec backoff exponentiel (erreurs réseau, 429, 5xx) ;
- rate-limiting double fenêtre (par seconde ET par minute, limites publiques OpenF1) ;
- réponse 404 "No results found." traitée comme une liste vide ;
- mode mock (données synthétiques) pour tester sans réseau.
"""
from __future__ import annotations

import logging
import threading
import time
from collections import deque
from typing import Any, Iterable
from urllib.parse import quote

import pandas as pd
import requests

from .config import Settings, get_settings

logger = logging.getLogger(__name__)

# Endpoints OpenF1 utilisés par le projet
ENDPOINTS = (
    "meetings",
    "sessions",
    "drivers",
    "laps",
    "stints",
    "pit",
    "weather",
    "position",
    "race_control",
    "session_result",
)


class OpenF1Error(RuntimeError):
    """Erreur définitive renvoyée par l'API (après retries)."""


class RateLimiter:
    """Limiteur à fenêtres glissantes : N appels/seconde et M appels/minute."""

    def __init__(self, per_second: float, per_minute: float):
        self.per_second = max(per_second, 0.1)
        self.per_minute = max(per_minute, 1)
        self._calls: deque[float] = deque()
        self._lock = threading.Lock()

    def wait(self) -> None:
        with self._lock:
            while True:
                now = time.monotonic()
                while self._calls and now - self._calls[0] > 60:
                    self._calls.popleft()
                last_second = sum(1 for t in self._calls if now - t < 1)
                if len(self._calls) >= self.per_minute:
                    sleep_for = 60 - (now - self._calls[0]) + 0.05
                elif last_second >= self.per_second:
                    nth = self._calls[-max(1, int(self.per_second))]
                    sleep_for = 1 - (now - nth) + 0.05
                else:
                    self._calls.append(now)
                    return
                logger.debug("Rate limit local : pause %.2fs", sleep_for)
                time.sleep(max(sleep_for, 0.05))


def _format_filters(filters: dict[str, Any] | None) -> str:
    """Construit la query string OpenF1.

    Les clés peuvent contenir un opérateur de comparaison, ex. :
    ``{"session_key": 9472, "lap_number>=": 10, "date_start>": "2024-03-02T15:00:00"}``
    -> ``session_key=9472&lap_number>=10&date_start>2024-03-02T15:00:00``
    """
    if not filters:
        return ""
    parts = []
    for key, value in filters.items():
        if value is None:
            continue
        key = key.strip()
        if key.endswith((">=", "<=")):
            name, op = key[:-2], key[-2:]
        elif key.endswith((">", "<")):
            name, op = key[:-1], key[-1]
        else:
            name, op = key, "="
        values = value if isinstance(value, (list, tuple)) else [value]
        for v in values:  # répéter le paramètre = filtre OR côté OpenF1
            parts.append(f"{name}{op}{quote(str(v), safe=':-.')}")
    return "&".join(parts)


class OpenF1Client:
    def __init__(self, settings: Settings | None = None, use_mock: bool | None = None):
        self.settings = settings or get_settings()
        self.base_url = self.settings.openf1_base_url.rstrip("/")
        self.limiter = RateLimiter(self.settings.openf1_rate_per_second, self.settings.openf1_rate_per_minute)
        self.session = requests.Session()
        self.session.headers.update({"Accept": "application/json", "User-Agent": "openf1-data-pipeline/1.0"})
        mode = self.settings.openf1_use_mock
        self.use_mock = (mode == "true") if use_mock is None else use_mock
        self.mock_fallback = mode == "fallback"
        self._mock = None
        self.request_count = 0

    # ------------------------------------------------------------------ core
    def get(self, endpoint: str, filters: dict[str, Any] | None = None) -> list[dict]:
        """Appelle `GET /v1/{endpoint}?{filters}` et renvoie une liste de dicts JSON."""
        if self.use_mock:
            return self._mock_source().get(endpoint, filters)

        query = _format_filters(filters)
        url = f"{self.base_url}/{endpoint}" + (f"?{query}" if query else "")
        last_error: Exception | None = None

        for attempt in range(1, self.settings.openf1_max_retries + 1):
            self.limiter.wait()
            try:
                self.request_count += 1
                resp = self.session.get(url, timeout=self.settings.openf1_timeout)
            except (requests.ConnectionError, requests.Timeout) as exc:
                last_error = exc
                delay = min(2 ** attempt, 30)
                logger.warning("Erreur réseau sur %s (%s) - retry %d dans %ss", url, exc, attempt, delay)
                time.sleep(delay)
                continue

            if resp.status_code == 200:
                data = resp.json()
                return data if isinstance(data, list) else [data]
            if resp.status_code == 404:  # OpenF1 : {"detail": "No results found."}
                return []
            if resp.status_code == 429 or resp.status_code >= 500:
                retry_after = resp.headers.get("Retry-After")
                delay = float(retry_after) if retry_after and retry_after.isdigit() else min(2 ** attempt, 60)
                logger.warning("HTTP %s sur %s - retry %d dans %.0fs", resp.status_code, url, attempt, delay)
                last_error = OpenF1Error(f"HTTP {resp.status_code}: {resp.text[:200]}")
                time.sleep(delay)
                continue
            raise OpenF1Error(f"HTTP {resp.status_code} sur {url}: {resp.text[:300]}")

        # Toutes les tentatives ont échoué
        if self.mock_fallback and isinstance(last_error, (requests.ConnectionError, requests.Timeout)):
            logger.error("API OpenF1 injoignable -> bascule en mode MOCK (données synthétiques).")
            self.use_mock = True
            return self._mock_source().get(endpoint, filters)
        raise OpenF1Error(f"Échec après {self.settings.openf1_max_retries} tentatives : {url} ({last_error})")

    def get_df(self, endpoint: str, filters: dict[str, Any] | None = None) -> pd.DataFrame:
        return pd.DataFrame(self.get(endpoint, filters))

    def is_reachable(self) -> bool:
        if self.use_mock:
            return False
        try:
            r = self.session.get(f"{self.base_url}/sessions?session_key=latest", timeout=10)
            return r.status_code in (200, 404)
        except requests.RequestException:
            return False

    # ------------------------------------------------------------- helpers
    def find_sessions(
        self,
        years: Iterable[int],
        session_name: str = "Race",
        countries: Iterable[str] | None = None,
        max_sessions: int | None = None,
    ) -> pd.DataFrame:
        """Liste les sessions (ex. toutes les courses 2024 en Espagne et au Royaume-Uni)."""
        frames = [self.get_df("sessions", {"year": y, "session_name": session_name}) for y in years]
        sessions = pd.concat([f for f in frames if not f.empty], ignore_index=True) if frames else pd.DataFrame()
        if sessions.empty:
            return sessions
        if countries:
            wanted = {c.lower() for c in countries}
            sessions = sessions[sessions["country_name"].str.lower().isin(wanted)]
        if "is_cancelled" in sessions:
            sessions = sessions[~sessions["is_cancelled"].fillna(False).astype(bool)]
        sessions = sessions.sort_values("date_start")
        if max_sessions:
            sessions = sessions.head(max_sessions)
        return sessions.reset_index(drop=True)

    def _mock_source(self):
        if self._mock is None:
            from .mock_data import MockOpenF1

            self._mock = MockOpenF1()
        return self._mock
