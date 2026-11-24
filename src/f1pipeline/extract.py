"""Étape 1 - Extraction OpenF1 -> tables brutes `raw_*` (BigQuery ou local).

Deux modes, conformément à une architecture Lambda simplifiée :

* **batch layer** : historique complet d'une liste de sessions (ex. GP 2023+).
  Idempotent : les sessions déjà présentes dans `raw_laps` sont ignorées.
* **speed layer (micro-batch)** : interrogation périodique de la session la plus
  récente (`session_key=latest`) en ne demandant que les nouveaux
  enregistrements grâce à un *watermark* (max(date) déjà chargé).

Choix de modélisation de la zone brute : toutes les colonnes métier sont
stockées en STRING (fidélité à la source, aucun échec de chargement lié aux
types mixtes ou aux colonnes vides). Le typage est fait à l'étape 2 (SQL).
Chaque ligne reçoit des métadonnées d'ingestion `_ingested_at`, `_batch_id`,
`_ingest_mode`, `_source_endpoint`.
"""
from __future__ import annotations

import json
import logging
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable

import pandas as pd

from .config import Settings, get_settings
from .openf1_client import OpenF1Client
from .storage import Warehouse, get_warehouse

logger = logging.getLogger(__name__)

# Endpoints extraits pour chaque session (car_data / location exclus : ~1M lignes/session)
SESSION_ENDPOINTS = ("drivers", "laps", "stints", "pit", "weather", "position", "race_control", "session_result")

# Colonne servant de watermark pour le speed layer (None = rechargement complet, dédoublonné en aval)
WATERMARKS = {
    "laps": "date_start",
    "pit": "date",
    "weather": "date",
    "position": "date",
    "race_control": "date",
    "stints": None,
    "drivers": None,
    "session_result": None,
}

# Colonnes tableaux renvoyées par /laps : volumineuses et non utilisées -> sérialisées en JSON
_DROP_COLUMNS = {"segments_sector_1", "segments_sector_2", "segments_sector_3"}


# ------------------------------------------------------------------ helpers
def _to_str(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float) and value != value:  # NaN
        return None
    if isinstance(value, (list, dict)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def records_to_raw_df(records: list[dict], endpoint: str, mode: str, batch_id: str,
                      keep_arrays: bool = False) -> pd.DataFrame:
    """Normalise une réponse OpenF1 en DataFrame "zone brute" (STRING + métadonnées)."""
    if not records:
        return pd.DataFrame()
    rows = []
    for rec in records:
        row = {k: _to_str(v) for k, v in rec.items() if keep_arrays or k not in _DROP_COLUMNS}
        rows.append(row)
    df = pd.DataFrame(rows)
    df = df.astype("string")  # force le type STRING même pour une colonne entièrement nulle
    df["_ingested_at"] = pd.Timestamp.now(tz="UTC")
    df["_batch_id"] = batch_id
    df["_ingest_mode"] = mode
    df["_source_endpoint"] = endpoint
    df[["_batch_id", "_ingest_mode", "_source_endpoint"]] = df[
        ["_batch_id", "_ingest_mode", "_source_endpoint"]].astype("string")
    return df


def _new_batch_id(mode: str) -> str:
    return f"{mode}_{datetime.now(timezone.utc):%Y%m%dT%H%M%S}_{uuid.uuid4().hex[:6]}"


def _load(wh: Warehouse, df: pd.DataFrame, endpoint: str) -> int:
    clustering = ["session_key"] if "session_key" in df.columns else None
    return wh.load_df(df, f"raw_{endpoint}", mode="append", clustering_fields=clustering)


def already_loaded_sessions(wh: Warehouse) -> set[str]:
    if not wh.table_exists("raw_laps"):
        return set()
    return {str(v) for v in wh.distinct_values("raw_laps", "session_key")}


# ------------------------------------------------------------------ batch
def extract_batch(
    client: OpenF1Client | None = None,
    wh: Warehouse | None = None,
    settings: Settings | None = None,
    session_keys: Iterable[int] | None = None,
    endpoints: Iterable[str] = SESSION_ENDPOINTS,
    skip_existing: bool = True,
) -> dict[str, int]:
    """Extraction historique : sessions -> pilotes, tours, relais, stands, météo..."""
    settings = settings or get_settings()
    client = client or OpenF1Client(settings)
    wh = wh or get_warehouse(settings)
    batch_id = _new_batch_id("batch")
    stats: dict[str, int] = {}

    # 1) Sessions ciblées
    if session_keys:
        sessions = pd.concat([client.get_df("sessions", {"session_key": k}) for k in session_keys], ignore_index=True)
    else:
        sessions = client.find_sessions(settings.years, settings.session_name,
                                        settings.countries, settings.max_sessions)
    if sessions.empty:
        logger.warning("Aucune session trouvée pour le périmètre demandé.")
        return stats
    logger.info("Sessions ciblées : %s", sessions[["session_key", "country_name", "circuit_short_name", "year"]]
                .to_dict("records"))

    done = already_loaded_sessions(wh) if skip_existing else set()
    todo = [int(k) for k in sessions["session_key"] if str(k) not in done]
    if not todo:
        logger.info("Toutes les sessions sont déjà chargées (skip_existing=True).")
        return stats
    stats["raw_sessions"] = _load(
        wh, records_to_raw_df(sessions[sessions["session_key"].isin(todo)].to_dict("records"),
                              "sessions", "batch", batch_id), "sessions")

    # 2) Meetings (1 appel par année)
    meetings = [m for y in sorted(sessions["year"].unique()) for m in client.get("meetings", {"year": int(y)})]
    stats["raw_meetings"] = _load(wh, records_to_raw_df(meetings, "meetings", "batch", batch_id), "meetings")

    # 3) Endpoints par session : on accumule puis un seul chargement par table
    for endpoint in endpoints:
        records: list[dict] = []
        for sk in todo:
            rows = client.get(endpoint, {"session_key": sk})
            logger.info("  %-15s session %s : %d lignes", endpoint, sk, len(rows))
            records.extend(rows)
        stats[f"raw_{endpoint}"] = _load(wh, records_to_raw_df(records, endpoint, "batch", batch_id), endpoint)

    logger.info("Batch %s terminé (%d requêtes API) : %s", batch_id, client.request_count, stats)
    return stats


# ------------------------------------------------------------------ speed
def extract_speed(
    client: OpenF1Client | None = None,
    wh: Warehouse | None = None,
    settings: Settings | None = None,
    session_key: int | str = "latest",
    iterations: int = 3,
    interval_s: int = 60,
    overlap_minutes: int = 3,
    endpoints: Iterable[str] = ("laps", "pit", "stints", "weather", "position", "race_control"),
) -> list[dict[str, int]]:
    """Micro-batch incrémental sur une session (par défaut la plus récente).

    `overlap_minutes` relit une petite fenêtre avant le watermark pour récupérer
    les tours encore incomplets lors du passage précédent (lap_duration renseigné
    après coup). Les doublons ainsi créés sont éliminés à l'étape 2
    (QUALIFY ROW_NUMBER() ... ORDER BY _ingested_at DESC).
    """
    settings = settings or get_settings()
    client = client or OpenF1Client(settings)
    wh = wh or get_warehouse(settings)

    session = client.get("sessions", {"session_key": session_key})
    if not session:
        raise RuntimeError(f"Session introuvable : {session_key}")
    sk = int(session[0]["session_key"])
    logger.info("Speed layer sur la session %s (%s %s)", sk, session[0].get("country_name"),
                session[0].get("session_name"))

    history: list[dict[str, int]] = []
    for it in range(1, iterations + 1):
        batch_id = _new_batch_id("speed")
        stats: dict[str, int] = {}
        if it == 1:  # métadonnées de session + pilotes au premier tour de boucle
            stats["raw_sessions"] = _load(wh, records_to_raw_df(session, "sessions", "speed", batch_id), "sessions")
            stats["raw_drivers"] = _load(wh, records_to_raw_df(client.get("drivers", {"session_key": sk}),
                                                               "drivers", "speed", batch_id), "drivers")
        for endpoint in endpoints:
            filters: dict[str, Any] = {"session_key": sk}
            wm_col = WATERMARKS.get(endpoint)
            if wm_col:
                wm = wh.max_value(f"raw_{endpoint}", wm_col, where={"session_key": str(sk)})
                if wm:
                    since = pd.Timestamp(wm) - timedelta(minutes=overlap_minutes)
                    filters[f"{wm_col}>="] = since.isoformat()
            rows = client.get(endpoint, filters)
            stats[f"raw_{endpoint}"] = _load(wh, records_to_raw_df(rows, endpoint, "speed", batch_id), endpoint)
        logger.info("Micro-batch %d/%d (%s) : %s", it, iterations, batch_id, stats)
        history.append(stats)
        if it < iterations:
            time.sleep(interval_s)
    return history
