-- =====================================================================
-- 02 - clean_drivers : un pilote par (session_key, driver_number)
-- =====================================================================
CREATE OR REPLACE TABLE `{{dataset}}.clean_drivers`
CLUSTER BY session_key AS
SELECT
  SAFE_CAST(session_key AS INT64)        AS session_key,
  SAFE_CAST(driver_number AS INT64)      AS driver_number,
  INITCAP(full_name)                     AS full_name,
  UPPER(name_acronym)                    AS name_acronym,
  COALESCE(team_name, 'Inconnue')        AS team_name,
  CONCAT('#', UPPER(COALESCE(team_colour, '888888'))) AS team_colour
FROM `{{dataset}}.raw_drivers`
WHERE SAFE_CAST(driver_number AS INT64) IS NOT NULL
QUALIFY ROW_NUMBER() OVER (PARTITION BY session_key, driver_number ORDER BY _ingested_at DESC) = 1;
