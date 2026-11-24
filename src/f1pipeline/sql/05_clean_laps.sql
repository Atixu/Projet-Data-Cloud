-- =====================================================================
-- 05 - clean_laps : table centrale tour par tour, enrichie.
--   * typage des durées / dates, dédoublonnage (session, pilote, tour)
--   * jointure stints  -> composé, n° de relais, âge du pneu au tour
--   * jointure pit     -> tour d'entrée aux stands (in-lap)
--   * jointure météo   -> dernier relevé avant le début du tour (as-of join)
--   * jointure pilotes / sessions -> acronyme, écurie, circuit
--   * is_clean_lap : hors tour 1, hors in/out-lap, durée connue et comprise
--     entre 90 % et 107 % de la médiane de la session (élimine SC/VSC/aberrations)
-- =====================================================================
CREATE OR REPLACE TABLE `{{dataset}}.clean_laps`
CLUSTER BY session_key, driver_number AS
WITH laps AS (
  SELECT
    SAFE_CAST(session_key AS INT64)            AS session_key,
    SAFE_CAST(driver_number AS INT64)          AS driver_number,
    SAFE_CAST(lap_number AS INT64)             AS lap_number,
    SAFE_CAST(date_start AS TIMESTAMP)         AS lap_start_time,
    SAFE_CAST(lap_duration AS FLOAT64)         AS lap_duration,
    SAFE_CAST(duration_sector_1 AS FLOAT64)    AS sector_1,
    SAFE_CAST(duration_sector_2 AS FLOAT64)    AS sector_2,
    SAFE_CAST(duration_sector_3 AS FLOAT64)    AS sector_3,
    SAFE_CAST(st_speed AS FLOAT64)             AS speed_trap,
    COALESCE(SAFE_CAST(LOWER(is_pit_out_lap) AS BOOL), FALSE) AS is_pit_out_lap
  FROM `{{dataset}}.raw_laps`
  WHERE SAFE_CAST(lap_number AS INT64) IS NOT NULL
  QUALIFY ROW_NUMBER() OVER (PARTITION BY session_key, driver_number, lap_number ORDER BY _ingested_at DESC) = 1
),
stints AS (
  SELECT
    SAFE_CAST(session_key AS INT64)        AS session_key,
    SAFE_CAST(driver_number AS INT64)      AS driver_number,
    SAFE_CAST(stint_number AS INT64)       AS stint_number,
    SAFE_CAST(lap_start AS INT64)          AS lap_start,
    SAFE_CAST(lap_end AS INT64)            AS lap_end,
    UPPER(COALESCE(compound, 'UNKNOWN'))   AS compound,
    COALESCE(SAFE_CAST(tyre_age_at_start AS INT64), 0) AS tyre_age_at_start
  FROM `{{dataset}}.raw_stints`
  WHERE TRUE
  QUALIFY ROW_NUMBER() OVER (PARTITION BY session_key, driver_number, stint_number ORDER BY _ingested_at DESC) = 1
),
session_stats AS (
  SELECT session_key, MAX(lap_number) AS session_total_laps
  FROM laps
  GROUP BY session_key
),
enriched AS (
  SELECT
    l.*,
    s.stint_number,
    s.compound,
    s.tyre_age_at_start + (l.lap_number - s.lap_start) AS tyre_age,
    p.lap_number IS NOT NULL                           AS is_pit_in_lap,
    ss.session_total_laps,
    SAFE_DIVIDE(l.lap_number, ss.session_total_laps)   AS race_progress,
    d.name_acronym, d.full_name, d.team_name, d.team_colour,
    se.circuit_short_name, se.country_name, se.year
  FROM laps l
  LEFT JOIN stints s
    ON s.session_key = l.session_key AND s.driver_number = l.driver_number
   AND l.lap_number BETWEEN s.lap_start AND s.lap_end
  LEFT JOIN `{{dataset}}.clean_pit` p
    ON p.session_key = l.session_key AND p.driver_number = l.driver_number AND p.lap_number = l.lap_number
  LEFT JOIN session_stats ss
    ON ss.session_key = l.session_key
  LEFT JOIN `{{dataset}}.clean_drivers` d
    ON d.session_key = l.session_key AND d.driver_number = l.driver_number
  LEFT JOIN `{{dataset}}.clean_sessions` se
    ON se.session_key = l.session_key
),
with_weather AS (
  -- "as-of join" : dernier relevé météo antérieur au début du tour
  SELECT
    e.*,
    w.air_temperature, w.track_temperature, w.humidity, w.wind_speed,
    COALESCE(w.is_raining, FALSE) AS is_raining
  FROM enriched e
  LEFT JOIN `{{dataset}}.clean_weather` w
    ON w.session_key = e.session_key AND w.weather_time <= e.lap_start_time
  WHERE TRUE
  QUALIFY ROW_NUMBER() OVER (
    PARTITION BY e.session_key, e.driver_number, e.lap_number
    ORDER BY w.weather_time DESC) = 1
),
flagged AS (
  SELECT
    *,
    PERCENTILE_CONT(
      IF(lap_number > 1 AND NOT is_pit_out_lap AND NOT is_pit_in_lap, lap_duration, NULL), 0.5
    ) OVER (PARTITION BY session_key) AS session_median_lap
  FROM with_weather
)
SELECT
  *,
  COALESCE(
    lap_number > 1
    AND NOT is_pit_out_lap
    AND NOT is_pit_in_lap
    AND lap_duration BETWEEN 0.9 * session_median_lap AND 1.07 * session_median_lap,
    FALSE) AS is_clean_lap,
  SAFE_DIVIDE(lap_duration, session_median_lap) AS lap_time_ratio
FROM flagged;
