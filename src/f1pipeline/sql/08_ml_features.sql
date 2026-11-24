-- =====================================================================
-- 08 - Tables de features pour le Machine Learning
--   ml_lap_features   : régression du temps au tour (1 ligne = 1 tour propre)
--   ml_stint_features : clustering des relais (1 ligne = 1 stint, >= 5 tours propres)
-- =====================================================================
CREATE OR REPLACE TABLE `{{dataset}}.ml_lap_features` AS
SELECT
  session_key, driver_number, stint_number, lap_number,
  circuit_short_name, team_name, name_acronym, compound,
  tyre_age, race_progress, session_total_laps,
  track_temperature, air_temperature, humidity, wind_speed,
  CAST(is_raining AS INT64) AS is_raining,
  lap_duration            -- cible de la régression (secondes)
FROM `{{dataset}}.clean_laps`
WHERE is_clean_lap
  AND compound IS NOT NULL
  AND tyre_age IS NOT NULL
  AND track_temperature IS NOT NULL;

CREATE OR REPLACE TABLE `{{dataset}}.ml_stint_features` AS
SELECT
  session_key, driver_number, stint_number, name_acronym, team_name,
  circuit_short_name, compound,
  stint_length, tyre_age_at_start, n_clean_laps,
  avg_lap_ratio, std_clean_lap, deg_s_per_lap, avg_track_temp
FROM `{{dataset}}.clean_stints`
WHERE n_clean_laps >= 5
  AND avg_lap_ratio IS NOT NULL
  AND deg_s_per_lap IS NOT NULL
  AND std_clean_lap IS NOT NULL;
