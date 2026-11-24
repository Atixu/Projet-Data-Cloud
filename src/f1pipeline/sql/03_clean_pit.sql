-- =====================================================================
-- 03 - clean_pit : arrêts aux stands. Les durées aberrantes (> 60 s,
-- ex. arrêt sous drapeau rouge, ou <= 0) sont remplacées par NULL et signalées.
-- =====================================================================
CREATE OR REPLACE TABLE `{{dataset}}.clean_pit`
CLUSTER BY session_key AS
WITH typed AS (
  SELECT
    SAFE_CAST(session_key AS INT64)       AS session_key,
    SAFE_CAST(driver_number AS INT64)     AS driver_number,
    SAFE_CAST(lap_number AS INT64)        AS lap_number,
    SAFE_CAST(date AS TIMESTAMP)          AS pit_time,
    SAFE_CAST(pit_duration AS FLOAT64)    AS pit_duration_raw,
    SAFE_CAST(stop_duration AS FLOAT64)   AS stop_duration,
    _ingested_at
  FROM `{{dataset}}.raw_pit`
)
SELECT
  session_key, driver_number, lap_number, pit_time,
  IF(pit_duration_raw BETWEEN 0.1 AND 60, pit_duration_raw, NULL) AS pit_duration,
  stop_duration,
  COALESCE(NOT (pit_duration_raw BETWEEN 0.1 AND 60), TRUE) AS is_pit_outlier
FROM typed
WHERE lap_number IS NOT NULL
QUALIFY ROW_NUMBER() OVER (PARTITION BY session_key, driver_number, lap_number ORDER BY _ingested_at DESC) = 1;
