"""Générateur de données OpenF1 synthétiques (mode mock / fallback hors-ligne).

Reproduit le schéma des endpoints OpenF1 (mêmes noms de colonnes) avec des
valeurs plausibles : dégradation pneumatique, tours de sortie des stands plus
lents, météo qui évolue, quelques valeurs nulles/aberrantes et doublons pour
exercer le pipeline de nettoyage.
"""
from __future__ import annotations

import operator
from datetime import datetime, timedelta, timezone
from typing import Any

import numpy as np

_OPS = {">=": operator.ge, "<=": operator.le, ">": operator.gt, "<": operator.lt, "=": operator.eq}

DRIVERS = [
    (1, "Max VERSTAPPEN", "VER", "Red Bull Racing", "3671C6"),
    (11, "Sergio PEREZ", "PER", "Red Bull Racing", "3671C6"),
    (16, "Charles LECLERC", "LEC", "Ferrari", "E8002D"),
    (55, "Carlos SAINZ", "SAI", "Ferrari", "E8002D"),
    (4, "Lando NORRIS", "NOR", "McLaren", "FF8000"),
    (81, "Oscar PIASTRI", "PIA", "McLaren", "FF8000"),
    (44, "Lewis HAMILTON", "HAM", "Mercedes", "27F4D2"),
    (63, "George RUSSELL", "RUS", "Mercedes", "27F4D2"),
    (14, "Fernando ALONSO", "ALO", "Aston Martin", "229971"),
    (18, "Lance STROLL", "STR", "Aston Martin", "229971"),
]

CIRCUITS = [
    # session_key, meeting_key, country, circuit, base lap (s), laps, date
    (9001, 1001, "Bahrain", "Sakhir", 96.5, 57, "2024-03-02T15:00:00"),
    (9002, 1002, "Spain", "Catalunya", 79.5, 66, "2024-06-23T13:00:00"),
    (9003, 1003, "United Kingdom", "Silverstone", 91.0, 52, "2024-07-07T14:00:00"),
]

COMPOUND_PACE = {"SOFT": -0.6, "MEDIUM": 0.0, "HARD": 0.4}
COMPOUND_DEG = {"SOFT": 0.085, "MEDIUM": 0.055, "HARD": 0.035}


def _iso(dt: datetime) -> str:
    return dt.isoformat()


class MockOpenF1:
    def __init__(self, seed: int = 42):
        self.rng = np.random.default_rng(seed)
        self.tables: dict[str, list[dict]] = {k: [] for k in (
            "meetings", "sessions", "drivers", "laps", "stints", "pit",
            "weather", "position", "race_control", "session_result")}
        for circuit in CIRCUITS:
            self._build_session(*circuit)

    # ------------------------------------------------------------ build
    def _build_session(self, sk, mk, country, circuit, base, n_laps, start):
        rng = self.rng
        t0 = datetime.fromisoformat(start).replace(tzinfo=timezone.utc)
        common = {"session_key": sk, "meeting_key": mk}
        self.tables["meetings"].append({"meeting_key": mk, "meeting_name": f"{country} Grand Prix",
                                         "country_name": country, "circuit_short_name": circuit,
                                         "date_start": _iso(t0 - timedelta(days=2)), "year": t0.year})
        self.tables["sessions"].append({**common, "session_type": "Race", "session_name": "Race",
                                         "date_start": _iso(t0), "date_end": _iso(t0 + timedelta(hours=2)),
                                         "circuit_key": sk % 100, "circuit_short_name": circuit,
                                         "country_code": country[:3].upper(), "country_name": country,
                                         "location": circuit, "gmt_offset": "00:00:00", "year": t0.year,
                                         "is_cancelled": False})
        # Météo : 1 relevé / minute, piste qui refroidit doucement
        track0 = rng.uniform(28, 45)
        for minute in range(0, 125):
            self.tables["weather"].append({**common, "date": _iso(t0 + timedelta(minutes=minute)),
                                            "air_temperature": round(track0 - 12 - minute * 0.02 + rng.normal(0, .2), 1),
                                            "track_temperature": round(track0 - minute * 0.05 + rng.normal(0, .3), 1),
                                            "humidity": round(rng.uniform(35, 60), 1), "pressure": 1013.0,
                                            "rainfall": 0, "wind_direction": int(rng.integers(0, 360)),
                                            "wind_speed": round(rng.uniform(0, 4), 1)})
        totals = []
        for rank, (num, name, acr, team, colour) in enumerate(DRIVERS):
            first, last = name.split(" ", 1)
            self.tables["drivers"].append({**common, "driver_number": num, "broadcast_name": f"{first[0]} {last}",
                                            "full_name": name, "name_acronym": acr, "team_name": team,
                                            "team_colour": colour, "first_name": first,
                                            "last_name": last.title(), "country_code": None})
            skill = rank * 0.08 + rng.normal(0, 0.05)
            # Stratégie : 1 ou 2 arrêts
            plan = [("MEDIUM", 0.45), ("HARD", 1.0)] if rng.random() < 0.6 else [("SOFT", 0.3), ("HARD", 0.7), ("SOFT", 1.0)]
            lap_start, clock, stint_no = 1, t0, 1
            for compound, frac in plan:
                lap_end = n_laps if frac >= 1 else int(n_laps * frac) + int(rng.integers(-2, 3))
                age0 = int(rng.choice([0, 0, 3]))
                self.tables["stints"].append({**common, "driver_number": num, "stint_number": stint_no,
                                               "lap_start": lap_start, "lap_end": lap_end,
                                               "compound": compound, "tyre_age_at_start": age0})
                for lap in range(lap_start, lap_end + 1):
                    age = age0 + lap - lap_start
                    fuel = (n_laps - lap) * 0.03
                    dur = base + skill + fuel + COMPOUND_PACE[compound] + COMPOUND_DEG[compound] * age + rng.normal(0, 0.25)
                    pit_out = lap == lap_start and stint_no > 1
                    if lap == 1:
                        dur += 6
                    if pit_out:
                        dur += 21
                    if lap == lap_end and lap != n_laps:
                        dur += 3  # tour d'entrée aux stands
                    record = {**common, "driver_number": num, "lap_number": lap, "date_start": _iso(clock),
                              "duration_sector_1": round(dur * 0.32, 3), "duration_sector_2": round(dur * 0.43, 3),
                              "duration_sector_3": round(dur * 0.25, 3), "i1_speed": int(rng.integers(220, 300)),
                              "i2_speed": int(rng.integers(220, 300)), "st_speed": int(rng.integers(280, 330)),
                              "is_pit_out_lap": pit_out, "lap_duration": round(dur, 3)}
                    if rng.random() < 0.01:   # valeur manquante (télémétrie perdue)
                        record["lap_duration"] = None
                    if rng.random() < 0.004:  # valeur aberrante
                        record["lap_duration"] = round(dur * 3, 3)
                    self.tables["laps"].append(record)
                    if rng.random() < 0.01:   # doublon d'ingestion
                        self.tables["laps"].append(dict(record))
                    clock += timedelta(seconds=dur)
                if lap_end != n_laps:
                    stop = round(rng.uniform(2.1, 3.5), 1)
                    self.tables["pit"].append({**common, "driver_number": num, "lap_number": lap_end,
                                                "date": _iso(clock), "pit_duration": round(stop + 19.5, 1),
                                                "lane_duration": round(stop + 19.5, 1), "stop_duration": stop})
                lap_start, stint_no = lap_end + 1, stint_no + 1
            totals.append((clock, num))
        totals.sort()
        winner_time = totals[0][0]
        for pos, (clock, num) in enumerate(totals, start=1):
            self.tables["position"].append({**common, "driver_number": num, "position": pos, "date": _iso(clock)})
            self.tables["session_result"].append({**common, "driver_number": num, "position": pos,
                                                   "number_of_laps": n_laps, "points": [25, 18, 15, 12, 10, 8, 6, 4, 2, 1][pos - 1],
                                                   "dnf": False, "dns": False, "dsq": False,
                                                   "duration": round((clock - t0).total_seconds(), 3),
                                                   "gap_to_leader": round((clock - winner_time).total_seconds(), 3)})
        self.tables["race_control"].append({**common, "date": _iso(t0), "category": "Flag", "flag": "GREEN",
                                             "message": "GREEN LIGHT - PIT EXIT OPEN", "lap_number": 1,
                                             "driver_number": None, "scope": "Track", "sector": None})

    # ------------------------------------------------------------ query
    def get(self, endpoint: str, filters: dict[str, Any] | None = None) -> list[dict]:
        rows = self.tables.get(endpoint, [])
        if not filters:
            return [dict(r) for r in rows]
        filters = dict(filters)
        if filters.get("session_key") == "latest":
            filters["session_key"] = max(r["session_key"] for r in self.tables["sessions"])
        if filters.get("meeting_key") == "latest":
            filters["meeting_key"] = max(r["meeting_key"] for r in self.tables["meetings"])

        def match(row: dict) -> bool:
            for key, expected in filters.items():
                if expected is None:
                    continue
                op = next((o for o in (">=", "<=", ">", "<") if key.endswith(o)), "=")
                name = key[: -len(op)] if op != "=" else key
                value = row.get(name)
                if value is None:
                    return False
                candidates = expected if isinstance(expected, (list, tuple)) else [expected]
                if not any(_OPS[op](_coerce(value), _coerce(c, value)) for c in candidates):
                    return False
            return True

        return [dict(r) for r in rows if match(r)]


def _coerce(value, like=None):
    if isinstance(like, (int, float)) and not isinstance(like, bool) and isinstance(value, str):
        return float(value)
    if isinstance(value, str) and len(value) >= 10 and value[4] == "-":
        # comparaison de dates ISO : on ignore le fuseau pour rester simple
        return value[:19]
    return value
