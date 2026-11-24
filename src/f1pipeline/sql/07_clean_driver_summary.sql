-- =====================================================================
-- 07 - clean_driver_summary : synthèse pilote x session
--   classement (session_result, sinon dernière position connue),
--   meilleur tour, rythme moyen, nombre d'arrêts, durée moyenne d'arrêt.
-- =====================================================================
CREATE OR REPLACE TABLE `{{dataset}}.clean_driver_summary`
CLUSTER BY session_key AS
WITH result AS (
  SELECT SAFE_CAST(session_key AS INT64)   AS session_key,
         SAFE_CAST(driver_number AS INT64) AS driver_number,
         SAFE_CAST(position AS INT64)      AS final_position,
         SAFE_CAST(points AS FLOAT64)      AS points
  FROM `{{dataset}}.raw_session_result`
  WHERE TRUE
  QUALIFY ROW_NUMBER() OVER (PARTITION BY session_key, driver_number ORDER BY _ingested_at DESC) = 1
),
last_pos AS (
  SELECT SAFE_CAST(session_key AS INT64)   AS session_key,
         SAFE_CAST(driver_number AS INT64) AS driver_number,
         SAFE_CAST(position AS INT64)      AS last_position
  FROM `{{dataset}}.raw_position`
  WHERE TRUE
  QUALIFY ROW_NUMBER() OVER (PARTITION BY session_key, driver_number
                             ORDER BY SAFE_CAST(date AS TIMESTAMP) DESC) = 1
),
laps AS (
  SELECT session_key, driver_number,
         COUNT(*)                                     AS laps_completed,
         MIN(IF(is_clean_lap, lap_duration, NULL))    AS best_lap,
         AVG(IF(is_clean_lap, lap_duration, NULL))    AS avg_clean_lap,
         AVG(IF(is_clean_lap, lap_time_ratio, NULL))  AS avg_lap_ratio
  FROM `{{dataset}}.clean_laps`
  GROUP BY session_key, driver_number
),
pits AS (
  SELECT session_key, driver_number,
         COUNT(*)          AS n_pit_stops,
         AVG(pit_duration) AS avg_pit_duration
  FROM `{{dataset}}.clean_pit`
  GROUP BY session_key, driver_number
)
SELECT
  d.session_key, se.year, se.country_name, se.circuit_short_name,
  d.driver_number, d.name_acronym, d.full_name, d.team_name, d.team_colour,
  COALESCE(r.final_position, lp.last_position) AS final_position,
  COALESCE(r.points, 0)                        AS points,
  l.laps_completed, l.best_lap, l.avg_clean_lap, l.avg_lap_ratio,
  COALESCE(p.n_pit_stops, 0)                   AS n_pit_stops,
  p.avg_pit_duration
FROM `{{dataset}}.clean_drivers` d
LEFT JOIN `{{dataset}}.clean_sessions` se USING (session_key)
LEFT JOIN result r   USING (session_key, driver_number)
LEFT JOIN last_pos lp USING (session_key, driver_number)
LEFT JOIN laps l     USING (session_key, driver_number)
LEFT JOIN pits p     USING (session_key, driver_number);
