-- =====================================================================
-- 01 - clean_sessions : typage + dédoublonnage des sessions OpenF1
-- Dédoublonnage : on garde la dernière ingestion de chaque session_key.
-- =====================================================================
CREATE OR REPLACE TABLE `{{dataset}}.clean_sessions`
CLUSTER BY session_key AS
SELECT
  SAFE_CAST(session_key AS INT64)           AS session_key,
  SAFE_CAST(meeting_key AS INT64)           AS meeting_key,
  session_name,
  session_type,
  SAFE_CAST(year AS INT64)                  AS year,
  country_name,
  country_code,
  circuit_short_name,
  location,
  SAFE_CAST(date_start AS TIMESTAMP)        AS date_start,
  SAFE_CAST(date_end AS TIMESTAMP)          AS date_end,
  TIMESTAMP_DIFF(SAFE_CAST(date_end AS TIMESTAMP), SAFE_CAST(date_start AS TIMESTAMP), MINUTE) AS duration_min
FROM `{{dataset}}.raw_sessions`
WHERE SAFE_CAST(session_key AS INT64) IS NOT NULL
QUALIFY ROW_NUMBER() OVER (PARTITION BY session_key ORDER BY _ingested_at DESC) = 1;
