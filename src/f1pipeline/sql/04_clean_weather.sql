-- =====================================================================
-- 04 - clean_weather : relevés météo (~1/min) typés et dédoublonnés.
-- =====================================================================
CREATE OR REPLACE TABLE `{{dataset}}.clean_weather`
CLUSTER BY session_key AS
SELECT
  SAFE_CAST(session_key AS INT64)         AS session_key,
  SAFE_CAST(date AS TIMESTAMP)            AS weather_time,
  SAFE_CAST(air_temperature AS FLOAT64)   AS air_temperature,
  SAFE_CAST(track_temperature AS FLOAT64) AS track_temperature,
  SAFE_CAST(humidity AS FLOAT64)          AS humidity,
  SAFE_CAST(pressure AS FLOAT64)          AS pressure,
  COALESCE(SAFE_CAST(rainfall AS FLOAT64) > 0, FALSE) AS is_raining,
  SAFE_CAST(wind_speed AS FLOAT64)        AS wind_speed,
  SAFE_CAST(wind_direction AS INT64)      AS wind_direction
FROM `{{dataset}}.raw_weather`
WHERE SAFE_CAST(date AS TIMESTAMP) IS NOT NULL
  -- garde-fou physique contre les valeurs aberrantes
  AND SAFE_CAST(track_temperature AS FLOAT64) BETWEEN -10 AND 75
QUALIFY ROW_NUMBER() OVER (PARTITION BY session_key, date ORDER BY _ingested_at DESC) = 1;
