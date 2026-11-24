-- =====================================================================
-- 06 - clean_stints : indicateurs par relais (stint)
--   longueur, âge des pneus au début/à la fin, rythme moyen sur tours propres,
--   dégradation = pente de la régression durée ~ âge pneu (COVAR / VAR)
-- =====================================================================
CREATE OR REPLACE TABLE `{{dataset}}.clean_stints`
CLUSTER BY session_key AS
WITH stints AS (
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
pace AS (
  SELECT
    session_key, driver_number, stint_number,
    COUNTIF(is_clean_lap)                                   AS n_clean_laps,
    AVG(IF(is_clean_lap, lap_duration, NULL))               AS avg_clean_lap,
    STDDEV(IF(is_clean_lap, lap_duration, NULL))            AS std_clean_lap,
    MIN(IF(is_clean_lap, lap_duration, NULL))               AS best_clean_lap,
    AVG(IF(is_clean_lap, lap_time_ratio, NULL))             AS avg_lap_ratio,
    SAFE_DIVIDE(
      COVAR_SAMP(IF(is_clean_lap, tyre_age, NULL), IF(is_clean_lap, lap_duration, NULL)),
      VAR_SAMP(IF(is_clean_lap, tyre_age, NULL)))           AS deg_s_per_lap,
    AVG(track_temperature)                                  AS avg_track_temp,
    AVG(air_temperature)                                    AS avg_air_temp,
    LOGICAL_OR(is_raining)                                  AS had_rain
  FROM `{{dataset}}.clean_laps`
  WHERE stint_number IS NOT NULL
  GROUP BY session_key, driver_number, stint_number
)
SELECT
  s.*,
  s.lap_end - s.lap_start + 1                       AS stint_length,
  s.tyre_age_at_start + (s.lap_end - s.lap_start)   AS tyre_age_at_end,
  p.* EXCEPT (session_key, driver_number, stint_number),
  d.name_acronym, d.team_name, d.team_colour,
  se.circuit_short_name, se.country_name, se.year
FROM stints s
LEFT JOIN pace p USING (session_key, driver_number, stint_number)
LEFT JOIN `{{dataset}}.clean_drivers` d USING (session_key, driver_number)
LEFT JOIN `{{dataset}}.clean_sessions` se USING (session_key)
WHERE s.lap_end >= s.lap_start;
