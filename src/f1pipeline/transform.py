"""Étape 2 - Traitement : raw_* -> clean_* -> ml_* (nettoyage, jointures, indicateurs).

* Backend **BigQuery** (cible) : exécution séquentielle des scripts SQL de
  `src/f1pipeline/sql/` (01 -> 08). Les résultats sont réinsérés dans BigQuery
  sous forme de tables propres (`clean_*`) et de tables de features (`ml_*`).
* Backend **local** (fallback) : même logique réimplémentée en pandas, mêmes
  noms de tables et de colonnes, écrite en Parquet. Permet de tester sans GCP.
"""
from __future__ import annotations

import logging

import numpy as np
import pandas as pd

from .config import Settings, get_settings
from .storage import Warehouse, get_warehouse

logger = logging.getLogger(__name__)

SQL_STEPS = [
    "01_clean_sessions.sql",
    "02_clean_drivers.sql",
    "03_clean_pit.sql",
    "04_clean_weather.sql",
    "05_clean_laps.sql",
    "06_clean_stints.sql",
    "07_clean_driver_summary.sql",
    "08_ml_features.sql",
]

OUTPUT_TABLES = [
    "clean_sessions", "clean_drivers", "clean_pit", "clean_weather", "clean_laps",
    "clean_stints", "clean_driver_summary", "ml_lap_features", "ml_stint_features",
]

# Tables brutes pouvant être absentes (endpoint vide / bêta) : créées vides si besoin
_OPTIONAL_RAW_COLUMNS = {
    "raw_pit": ["session_key", "driver_number", "lap_number", "date", "pit_duration", "stop_duration"],
    "raw_weather": ["session_key", "date", "air_temperature", "track_temperature", "humidity",
                    "pressure", "rainfall", "wind_speed", "wind_direction"],
    "raw_position": ["session_key", "driver_number", "date", "position"],
    "raw_session_result": ["session_key", "driver_number", "position", "points"],
}


def run_transform(wh: Warehouse | None = None, settings: Settings | None = None) -> dict[str, int]:
    settings = settings or get_settings()
    wh = wh or get_warehouse(settings)
    if wh.kind == "bigquery":
        return transform_bigquery(wh)
    return transform_local(wh)


# =================================================================== BigQuery
def _ensure_optional_raw_tables(wh) -> None:
    for table, cols in _OPTIONAL_RAW_COLUMNS.items():
        if not wh.table_exists(table):
            ddl_cols = ", ".join(f"{c} STRING" for c in cols)
            wh.execute(f"CREATE TABLE IF NOT EXISTS `{wh.fq(table)}` ({ddl_cols}, _ingested_at TIMESTAMP)")
            logger.warning("Table %s absente : créée vide pour ne pas bloquer le pipeline.", table)


def transform_bigquery(wh) -> dict[str, int]:
    _ensure_optional_raw_tables(wh)
    for sql_file in SQL_STEPS:
        wh.run_sql_file(sql_file)
    counts = {t: wh.client.get_table(wh.fq(t)).num_rows for t in OUTPUT_TABLES}
    logger.info("Tables BigQuery produites : %s", counts)
    return counts


# =================================================================== pandas
def _num(s: pd.Series) -> pd.Series:
    return pd.to_numeric(s, errors="coerce")


def _int(s: pd.Series) -> pd.Series:
    return _num(s).astype("Int64")


def _ts(s: pd.Series) -> pd.Series:
    return pd.to_datetime(s, utc=True, errors="coerce", format="ISO8601")


def _bool(s: pd.Series) -> pd.Series:
    return s.astype("string").str.lower().map({"true": True, "false": False}).fillna(False).astype(bool)


def _latest(df: pd.DataFrame, keys: list[str]) -> pd.DataFrame:
    """Équivalent pandas de QUALIFY ROW_NUMBER() OVER (PARTITION BY keys ORDER BY _ingested_at DESC) = 1."""
    return (df.sort_values("_ingested_at", ascending=False, kind="stable")
              .drop_duplicates(subset=keys, keep="first")
              .reset_index(drop=True))


def _read(wh: Warehouse, table: str) -> pd.DataFrame:
    if wh.table_exists(table):
        return wh.read_table(table)
    cols = _OPTIONAL_RAW_COLUMNS.get(table, ["session_key"]) + ["_ingested_at"]
    logger.warning("Table %s absente : traitée comme vide.", table)
    return pd.DataFrame({c: pd.Series(dtype="string") for c in cols})


def clean_sessions(raw: pd.DataFrame) -> pd.DataFrame:
    df = raw.assign(session_key=_int(raw["session_key"]))
    df = _latest(df[df["session_key"].notna()], ["session_key"])
    out = pd.DataFrame({
        "session_key": df["session_key"],
        "meeting_key": _int(df["meeting_key"]),
        "session_name": df["session_name"],
        "session_type": df.get("session_type"),
        "year": _int(df["year"]),
        "country_name": df["country_name"],
        "country_code": df.get("country_code"),
        "circuit_short_name": df["circuit_short_name"],
        "location": df.get("location"),
        "date_start": _ts(df["date_start"]),
        "date_end": _ts(df["date_end"]),
    })
    out["duration_min"] = ((out["date_end"] - out["date_start"]).dt.total_seconds() // 60).astype("Int64")
    return out


def clean_drivers(raw: pd.DataFrame) -> pd.DataFrame:
    df = raw.assign(session_key=_int(raw["session_key"]), driver_number=_int(raw["driver_number"]))
    df = _latest(df[df["driver_number"].notna()], ["session_key", "driver_number"])
    return pd.DataFrame({
        "session_key": df["session_key"],
        "driver_number": df["driver_number"],
        "full_name": df["full_name"].str.title(),
        "name_acronym": df["name_acronym"].str.upper(),
        "team_name": df["team_name"].fillna("Inconnue"),
        "team_colour": "#" + df["team_colour"].fillna("888888").str.upper(),
    }).reset_index(drop=True)


def clean_pit(raw: pd.DataFrame) -> pd.DataFrame:
    df = raw.assign(session_key=_int(raw["session_key"]), driver_number=_int(raw["driver_number"]),
                    lap_number=_int(raw["lap_number"]))
    df = _latest(df[df["lap_number"].notna()], ["session_key", "driver_number", "lap_number"])
    dur = _num(df["pit_duration"])
    ok = dur.between(0.1, 60)
    return pd.DataFrame({
        "session_key": df["session_key"], "driver_number": df["driver_number"],
        "lap_number": df["lap_number"], "pit_time": _ts(df["date"]),
        "pit_duration": dur.where(ok), "stop_duration": _num(df.get("stop_duration", pd.Series(dtype=float))),
        "is_pit_outlier": ~ok,
    }).reset_index(drop=True)


def clean_weather(raw: pd.DataFrame) -> pd.DataFrame:
    df = raw.assign(session_key=_int(raw["session_key"]), weather_time=_ts(raw["date"]))
    df = df[df["weather_time"].notna() & _num(df["track_temperature"]).gt(0) & _num(df["track_temperature"]).le(75)]
    df = _latest(df, ["session_key", "date"])
    return pd.DataFrame({
        "session_key": df["session_key"], "weather_time": df["weather_time"],
        "air_temperature": _num(df["air_temperature"]), "track_temperature": _num(df["track_temperature"]),
        "humidity": _num(df["humidity"]), "pressure": _num(df["pressure"]),
        "is_raining": _num(df["rainfall"]).fillna(0) > 0,
        "wind_speed": _num(df["wind_speed"]), "wind_direction": _int(df["wind_direction"]),
    }).reset_index(drop=True)


def _typed_stints(raw: pd.DataFrame) -> pd.DataFrame:
    df = raw.assign(session_key=_int(raw["session_key"]), driver_number=_int(raw["driver_number"]),
                    stint_number=_int(raw["stint_number"]))
    df = _latest(df, ["session_key", "driver_number", "stint_number"])
    return pd.DataFrame({
        "session_key": df["session_key"], "driver_number": df["driver_number"],
        "stint_number": df["stint_number"], "lap_start": _int(df["lap_start"]), "lap_end": _int(df["lap_end"]),
        "compound": df["compound"].fillna("UNKNOWN").str.upper(),
        "tyre_age_at_start": _int(df["tyre_age_at_start"]).fillna(0),
    })


def clean_laps(raw_laps, raw_stints, pit, weather, drivers, sessions) -> pd.DataFrame:
    df = raw_laps.assign(session_key=_int(raw_laps["session_key"]),
                         driver_number=_int(raw_laps["driver_number"]),
                         lap_number=_int(raw_laps["lap_number"]))
    df = _latest(df[df["lap_number"].notna()], ["session_key", "driver_number", "lap_number"])
    laps = pd.DataFrame({
        "session_key": df["session_key"], "driver_number": df["driver_number"], "lap_number": df["lap_number"],
        "lap_start_time": _ts(df["date_start"]), "lap_duration": _num(df["lap_duration"]),
        "sector_1": _num(df["duration_sector_1"]), "sector_2": _num(df["duration_sector_2"]),
        "sector_3": _num(df["duration_sector_3"]), "speed_trap": _num(df["st_speed"]),
        "is_pit_out_lap": _bool(df["is_pit_out_lap"]),
    })

    # relais : jointure par intervalle lap_start <= lap_number <= lap_end
    stints = _typed_stints(raw_stints)
    m = laps.merge(stints, on=["session_key", "driver_number"], how="left")
    in_stint = (m["lap_number"] >= m["lap_start"]) & (m["lap_number"] <= m["lap_end"])
    m = m[in_stint.fillna(False)]
    laps = laps.merge(m[["session_key", "driver_number", "lap_number", "stint_number", "compound",
                         "tyre_age_at_start", "lap_start"]],
                      on=["session_key", "driver_number", "lap_number"], how="left")
    laps = laps.drop_duplicates(["session_key", "driver_number", "lap_number"])
    laps["tyre_age"] = laps["tyre_age_at_start"] + (laps["lap_number"] - laps["lap_start"])
    laps = laps.drop(columns=["tyre_age_at_start", "lap_start"])

    pit_keys = pit[["session_key", "driver_number", "lap_number"]].assign(is_pit_in_lap=True)
    laps = laps.merge(pit_keys, on=["session_key", "driver_number", "lap_number"], how="left")
    laps["is_pit_in_lap"] = laps["is_pit_in_lap"].fillna(False).astype(bool)

    laps["session_total_laps"] = laps.groupby("session_key")["lap_number"].transform("max")
    laps["race_progress"] = laps["lap_number"] / laps["session_total_laps"]
    laps = laps.merge(drivers[["session_key", "driver_number", "name_acronym", "full_name", "team_name",
                               "team_colour"]], on=["session_key", "driver_number"], how="left")
    laps = laps.merge(sessions[["session_key", "circuit_short_name", "country_name", "year"]],
                      on="session_key", how="left")

    # as-of join météo : dernier relevé <= début du tour
    w = weather[["session_key", "weather_time", "air_temperature", "track_temperature", "humidity",
                 "wind_speed", "is_raining"]].dropna(subset=["weather_time"])
    left = laps.copy()
    left["_order"] = np.arange(len(left))
    has_time = left["lap_start_time"].notna()
    joined = pd.merge_asof(
        left[has_time].sort_values("lap_start_time"),
        w.sort_values("weather_time"),
        left_on="lap_start_time", right_on="weather_time", by="session_key", direction="backward",
    ).drop(columns=["weather_time"])
    laps = pd.concat([joined, left[~has_time]], ignore_index=True).sort_values("_order").drop(columns="_order")
    laps["is_raining"] = laps["is_raining"].astype("boolean").fillna(False).astype(bool)

    candidate = (laps["lap_number"] > 1) & ~laps["is_pit_out_lap"] & ~laps["is_pit_in_lap"]
    laps["session_median_lap"] = (laps["lap_duration"].where(candidate)
                                  .groupby(laps["session_key"]).transform("median"))
    ratio = laps["lap_duration"] / laps["session_median_lap"]
    laps["is_clean_lap"] = (candidate & ratio.between(0.9, 1.07)).fillna(False).astype(bool)
    laps["lap_time_ratio"] = ratio
    return laps.reset_index(drop=True)


def clean_stints(raw_stints, laps, drivers, sessions) -> pd.DataFrame:
    stints = _typed_stints(raw_stints)
    stints = stints[stints["lap_end"] >= stints["lap_start"]].copy()
    clean = laps[laps["is_clean_lap"]]

    def _pace(g: pd.DataFrame) -> pd.Series:
        x, y = g["tyre_age"].astype(float), g["lap_duration"].astype(float)
        deg = np.cov(x, y, ddof=1)[0, 1] / x.var(ddof=1) if len(g) > 1 and x.var(ddof=1) > 0 else np.nan
        return pd.Series({
            "n_clean_laps": len(g), "avg_clean_lap": y.mean(), "std_clean_lap": y.std(ddof=1),
            "best_clean_lap": y.min(), "avg_lap_ratio": g["lap_time_ratio"].mean(), "deg_s_per_lap": deg,
        })

    keys = ["session_key", "driver_number", "stint_number"]
    pace = (clean.dropna(subset=["stint_number"]).groupby(keys)[["tyre_age", "lap_duration", "lap_time_ratio"]]
            .apply(_pace).reset_index())
    meteo = (laps.dropna(subset=["stint_number"]).groupby(keys)
             .agg(avg_track_temp=("track_temperature", "mean"), avg_air_temp=("air_temperature", "mean"),
                  had_rain=("is_raining", "max")).reset_index())
    out = stints.assign(stint_length=stints["lap_end"] - stints["lap_start"] + 1,
                        tyre_age_at_end=stints["tyre_age_at_start"] + stints["lap_end"] - stints["lap_start"])
    out = out.merge(pace, on=keys, how="left").merge(meteo, on=keys, how="left")
    out["n_clean_laps"] = out["n_clean_laps"].fillna(0).astype(int)
    out = out.merge(drivers[["session_key", "driver_number", "name_acronym", "team_name", "team_colour"]],
                    on=["session_key", "driver_number"], how="left")
    out = out.merge(sessions[["session_key", "circuit_short_name", "country_name", "year"]], on="session_key",
                    how="left")
    return out.reset_index(drop=True)


def clean_driver_summary(raw_result, raw_position, laps, pit, drivers, sessions) -> pd.DataFrame:
    res = raw_result.assign(session_key=_int(raw_result["session_key"]),
                            driver_number=_int(raw_result["driver_number"]))
    res = _latest(res, ["session_key", "driver_number"])
    res = pd.DataFrame({"session_key": res["session_key"], "driver_number": res["driver_number"],
                        "final_position": _int(res["position"]), "points": _num(res["points"])})
    pos = raw_position.assign(session_key=_int(raw_position["session_key"]),
                              driver_number=_int(raw_position["driver_number"]), _t=_ts(raw_position["date"]))
    pos = (pos.sort_values("_t", ascending=False).drop_duplicates(["session_key", "driver_number"])
              .assign(last_position=lambda d: _int(d["position"]))[["session_key", "driver_number", "last_position"]])
    clean = laps.assign(_clean_dur=laps["lap_duration"].where(laps["is_clean_lap"]),
                        _clean_ratio=laps["lap_time_ratio"].where(laps["is_clean_lap"]))
    lap_stats = clean.groupby(["session_key", "driver_number"]).agg(
        laps_completed=("lap_number", "size"), best_lap=("_clean_dur", "min"),
        avg_clean_lap=("_clean_dur", "mean"), avg_lap_ratio=("_clean_ratio", "mean")).reset_index()
    pit_stats = pit.groupby(["session_key", "driver_number"]).agg(
        n_pit_stops=("lap_number", "size"), avg_pit_duration=("pit_duration", "mean")).reset_index()

    keys = ["session_key", "driver_number"]
    out = (drivers.merge(sessions[["session_key", "year", "country_name", "circuit_short_name"]], on="session_key",
                         how="left")
           .merge(res, on=keys, how="left").merge(pos, on=keys, how="left")
           .merge(lap_stats, on=keys, how="left").merge(pit_stats, on=keys, how="left"))
    out["final_position"] = out["final_position"].fillna(out["last_position"]).astype("Int64")
    out["points"] = out["points"].fillna(0.0)
    out["n_pit_stops"] = out["n_pit_stops"].fillna(0).astype(int)
    cols = ["session_key", "year", "country_name", "circuit_short_name", "driver_number", "name_acronym",
            "full_name", "team_name", "team_colour", "final_position", "points", "laps_completed", "best_lap",
            "avg_clean_lap", "avg_lap_ratio", "n_pit_stops", "avg_pit_duration"]
    return out[cols].reset_index(drop=True)


def ml_features(laps: pd.DataFrame, stints: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    lap_cols = ["session_key", "driver_number", "stint_number", "lap_number", "circuit_short_name", "team_name",
                "name_acronym", "compound", "tyre_age", "race_progress", "session_total_laps",
                "track_temperature", "air_temperature", "humidity", "wind_speed", "is_raining", "lap_duration"]
    lap_f = laps[laps["is_clean_lap"]].dropna(subset=["compound", "tyre_age", "track_temperature"])[lap_cols].copy()
    lap_f["is_raining"] = lap_f["is_raining"].astype(int)
    stint_cols = ["session_key", "driver_number", "stint_number", "name_acronym", "team_name", "circuit_short_name",
                  "compound", "stint_length", "tyre_age_at_start", "n_clean_laps", "avg_lap_ratio", "std_clean_lap",
                  "deg_s_per_lap", "avg_track_temp"]
    stint_f = stints[stints["n_clean_laps"] >= 5].dropna(
        subset=["avg_lap_ratio", "deg_s_per_lap", "std_clean_lap"])[stint_cols].copy()
    return lap_f.reset_index(drop=True), stint_f.reset_index(drop=True)


def transform_local(wh: Warehouse) -> dict[str, int]:
    sessions = clean_sessions(_read(wh, "raw_sessions"))
    drivers = clean_drivers(_read(wh, "raw_drivers"))
    pit = clean_pit(_read(wh, "raw_pit"))
    weather = clean_weather(_read(wh, "raw_weather"))
    raw_stints = _read(wh, "raw_stints")
    laps = clean_laps(_read(wh, "raw_laps"), raw_stints, pit, weather, drivers, sessions)
    stints = clean_stints(raw_stints, laps, drivers, sessions)
    summary = clean_driver_summary(_read(wh, "raw_session_result"), _read(wh, "raw_position"),
                                   laps, pit, drivers, sessions)
    lap_f, stint_f = ml_features(laps, stints)

    outputs = {
        "clean_sessions": sessions, "clean_drivers": drivers, "clean_pit": pit, "clean_weather": weather,
        "clean_laps": laps, "clean_stints": stints, "clean_driver_summary": summary,
        "ml_lap_features": lap_f, "ml_stint_features": stint_f,
    }
    for name, df in outputs.items():
        wh.load_df(df, name, mode="replace")
    counts = {k: len(v) for k, v in outputs.items()}
    logger.info("Tables locales produites : %s", counts)
    return counts
