"""Tests hors-ligne du pipeline (données mock + entrepôt local), exécutables sans GCP :

    pytest -q
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from f1pipeline.config import SQL_DIR, Settings  # noqa: E402
from f1pipeline.extract import extract_batch, extract_speed, records_to_raw_df  # noqa: E402
from f1pipeline.openf1_client import OpenF1Client, _format_filters  # noqa: E402
from f1pipeline.storage import LocalWarehouse  # noqa: E402
from f1pipeline.transform import SQL_STEPS, run_transform  # noqa: E402


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("pipeline")
    settings = Settings()
    settings.openf1_use_mock = "true"
    settings.storage_backend = "local"
    settings.countries = []
    settings.local_warehouse_dir = tmp / "wh"
    settings.output_dir = tmp / "out"
    client = OpenF1Client(settings, use_mock=True)
    wh = LocalWarehouse(settings)
    extract_batch(client=client, wh=wh, settings=settings)
    run_transform(wh=wh, settings=settings)
    return settings, client, wh


def test_format_filters_operators():
    q = _format_filters({"session_key": 9472, "lap_number>=": 10, "date_start>": "2024-03-02T15:00:00+00:00"})
    assert q == "session_key=9472&lap_number>=10&date_start>2024-03-02T15:00:00%2B00:00"


def test_raw_df_is_all_string_with_metadata():
    df = records_to_raw_df([{"a": 1, "b": None, "c": True, "d": [1, None]}], "laps", "batch", "b1")
    assert df.loc[0, "a"] == "1" and df.loc[0, "c"] == "true" and pd.isna(df.loc[0, "b"])
    assert {"_ingested_at", "_batch_id", "_ingest_mode", "_source_endpoint"} <= set(df.columns)


def test_batch_is_idempotent(env):
    settings, client, wh = env
    assert extract_batch(client=client, wh=wh, settings=settings) == {}  # sessions déjà chargées


def test_clean_laps_deduplicated_and_flagged(env):
    _, _, wh = env
    laps = wh.read_table("clean_laps")
    raw = wh.read_table("raw_laps")
    assert len(raw) > len(laps)  # le mock injecte des doublons
    assert not laps.duplicated(["session_key", "driver_number", "lap_number"]).any()
    clean = laps[laps["is_clean_lap"]]
    assert not clean["is_pit_out_lap"].any() and not clean["is_pit_in_lap"].any()
    assert (clean["lap_number"] > 1).all()
    assert clean["lap_time_ratio"].between(0.9, 1.07).all()
    assert laps["compound"].notna().mean() > 0.99
    assert laps["track_temperature"].notna().mean() > 0.95  # as-of join météo


def test_stints_and_ml_tables(env):
    _, _, wh = env
    stints = wh.read_table("clean_stints")
    assert (stints["stint_length"] == stints["lap_end"] - stints["lap_start"] + 1).all()
    deg = stints.groupby("compound")["deg_s_per_lap"].mean()
    assert deg["SOFT"] > deg["HARD"]  # le mock dégrade plus vite les tendres
    assert len(wh.read_table("ml_lap_features")) > 500
    assert len(wh.read_table("ml_stint_features")) >= 10


def test_speed_layer_uses_watermark(env):
    settings, client, wh = env
    history = extract_speed(client=client, wh=wh, settings=settings, iterations=2, interval_s=0)
    # 2e micro-batch : seule la fenêtre de recouvrement est relue, pas toute la session
    assert history[1]["raw_laps"] < 100


def test_sql_files_use_dataset_placeholder():
    for name in SQL_STEPS:
        sql = (SQL_DIR / name).read_text(encoding="utf-8")
        assert "{{dataset}}" in sql and "CREATE OR REPLACE TABLE" in sql


def test_ml_end_to_end(env):
    from f1pipeline.ml import run_ml

    settings, _, wh = env
    metrics = run_ml(wh=wh, settings=settings)
    assert set(metrics["regression"]["models"]) == {"Régression linéaire", "Random Forest", "Gradient Boosting"}
    best = metrics["regression"]["best_model"]
    assert metrics["regression"]["models"][best]["MAE_s"] < metrics["regression"]["baseline_MAE_s (moyenne)"]
    assert metrics["clustering"]["kmeans"]["best_k"] >= 2
    assert (settings.figures_dir / "ml_05_clustering_kmeans_acp.png").exists()
