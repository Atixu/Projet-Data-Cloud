"""Couche de stockage : Google BigQuery (cible) ou entrepôt local Parquet (fallback).

Les deux backends exposent la même interface (`load_df`, `read_table`,
`table_exists`, `max_value`), ce qui permet de tester tout le pipeline sans
compte GCP puis de basculer sur BigQuery sans changer le code des étapes.
"""
from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from pathlib import Path

import pandas as pd

from .config import SQL_DIR, Settings, get_settings

logger = logging.getLogger(__name__)


class Warehouse(ABC):
    kind: str = "abstract"

    def __init__(self, settings: Settings):
        self.settings = settings

    @abstractmethod
    def load_df(self, df: pd.DataFrame, table: str, mode: str = "append",
                clustering_fields: list[str] | None = None) -> int: ...

    @abstractmethod
    def read_table(self, table: str) -> pd.DataFrame: ...

    @abstractmethod
    def table_exists(self, table: str) -> bool: ...

    @abstractmethod
    def max_value(self, table: str, column: str, where: dict | None = None): ...

    @abstractmethod
    def distinct_values(self, table: str, column: str) -> list: ...

    def list_tables(self) -> list[str]:
        return []


# ============================================================== BigQuery
class BigQueryWarehouse(Warehouse):
    kind = "bigquery"

    def __init__(self, settings: Settings, client=None):
        super().__init__(settings)
        from google.cloud import bigquery

        self.bq = bigquery
        if not settings.gcp_project_id:
            raise ValueError("GCP_PROJECT_ID n'est pas défini (voir .env.example).")
        self.client = client or bigquery.Client(project=settings.gcp_project_id, location=settings.bq_location)
        self.dataset = settings.dataset_ref

    # --- dataset -----------------------------------------------------
    def ensure_dataset(self) -> None:
        ds = self.bq.Dataset(self.dataset)
        ds.location = self.settings.bq_location
        ds.description = "Projet Data & IA - données OpenF1 (raw_*, clean_*, ml_*)"
        self.client.create_dataset(ds, exists_ok=True)
        logger.info("Dataset BigQuery prêt : %s (%s)", self.dataset, self.settings.bq_location)

    def fq(self, table: str) -> str:
        return f"{self.dataset}.{table}"

    # --- écriture ----------------------------------------------------
    def load_df(self, df, table, mode="append", clustering_fields=None) -> int:
        if df is None or df.empty:
            logger.info("Rien à charger dans %s", table)
            return 0
        self.ensure_dataset()
        disposition = {"append": "WRITE_APPEND", "replace": "WRITE_TRUNCATE"}[mode]
        job_config = self.bq.LoadJobConfig(
            write_disposition=disposition,
            # Tolère l'ajout de nouveaux champs côté OpenF1 (évolution de schéma)
            schema_update_options=(
                [self.bq.SchemaUpdateOption.ALLOW_FIELD_ADDITION] if mode == "append" else None
            ),
            clustering_fields=clustering_fields,
        )
        job = self.client.load_table_from_dataframe(df, self.fq(table), job_config=job_config)
        job.result()
        logger.info("BigQuery <- %s : %d lignes (%s)", table, len(df), disposition)
        return len(df)

    # --- lecture / SQL -----------------------------------------------
    def query_df(self, sql: str) -> pd.DataFrame:
        return self.client.query(sql).to_dataframe()

    def execute(self, sql: str):
        job = self.client.query(sql)
        job.result()
        return job

    def render_sql(self, sql_file: str | Path) -> str:
        path = Path(sql_file)
        if not path.is_absolute():
            path = SQL_DIR / path
        return path.read_text(encoding="utf-8").replace("{{dataset}}", self.dataset)

    def run_sql_file(self, sql_file: str | Path):
        sql = self.render_sql(sql_file)
        job = self.execute(sql)
        logger.info("SQL exécuté : %s (%.1f Mo traités)", Path(sql_file).name,
                    (job.total_bytes_processed or 0) / 1e6)
        return job

    def read_table(self, table: str) -> pd.DataFrame:
        return self.query_df(f"SELECT * FROM `{self.fq(table)}`")

    def table_exists(self, table: str) -> bool:
        from google.api_core.exceptions import NotFound

        try:
            self.client.get_table(self.fq(table))
            return True
        except NotFound:
            return False

    def max_value(self, table, column, where=None):
        if not self.table_exists(table):
            return None
        clause = ""
        if where:
            clause = "WHERE " + " AND ".join(f"{k} = '{v}'" for k, v in where.items())
        df = self.query_df(f"SELECT MAX({column}) AS m FROM `{self.fq(table)}` {clause}")
        value = df["m"].iloc[0]
        return None if pd.isna(value) else value

    def distinct_values(self, table, column) -> list:
        df = self.query_df(f"SELECT DISTINCT {column} AS v FROM `{self.fq(table)}` WHERE {column} IS NOT NULL")
        return df["v"].tolist()

    def list_tables(self) -> list[str]:
        return sorted(t.table_id for t in self.client.list_tables(self.dataset))


# ============================================================== Local
class LocalWarehouse(Warehouse):
    """Fallback : une table = un fichier Parquet dans `data/local_warehouse/`."""

    kind = "local"

    def __init__(self, settings: Settings):
        super().__init__(settings)
        self.root = settings.local_warehouse_dir
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, table: str) -> Path:
        return self.root / f"{table}.parquet"

    def load_df(self, df, table, mode="append", clustering_fields=None) -> int:
        if df is None or df.empty:
            return 0
        path = self._path(table)
        n_new = len(df)
        if mode == "append" and path.exists():
            df = pd.concat([pd.read_parquet(path), df], ignore_index=True)
        df.to_parquet(path, index=False)
        logger.info("Local <- %s : %d lignes (total %d)", table, n_new, len(df))
        return n_new

    def read_table(self, table: str) -> pd.DataFrame:
        path = self._path(table)
        if not path.exists():
            raise FileNotFoundError(f"Table locale absente : {path}")
        return pd.read_parquet(path)

    def table_exists(self, table: str) -> bool:
        return self._path(table).exists()

    def max_value(self, table, column, where=None):
        if not self.table_exists(table):
            return None
        df = self.read_table(table)
        for k, v in (where or {}).items():
            df = df[df[k].astype(str) == str(v)]
        if df.empty or column not in df:
            return None
        return df[column].dropna().max() if df[column].notna().any() else None

    def distinct_values(self, table, column) -> list:
        df = self.read_table(table)
        return df[column].dropna().unique().tolist() if column in df else []

    def list_tables(self) -> list[str]:
        return sorted(p.stem for p in self.root.glob("*.parquet"))


# ============================================================== Factory
def bigquery_available(settings: Settings) -> bool:
    """Vrai si une identité GCP est disponible (Colab auth, ADC ou compte de service)."""
    if not settings.gcp_project_id:
        return False
    try:
        import google.auth
        from google.cloud import bigquery  # noqa: F401

        credentials, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/bigquery"])
        return credentials is not None
    except Exception as exc:  # DefaultCredentialsError, ImportError...
        logger.warning("BigQuery indisponible (%s) -> fallback local.", type(exc).__name__)
        return False


def get_warehouse(settings: Settings | None = None) -> Warehouse:
    settings = settings or get_settings()
    backend = settings.storage_backend
    if backend == "bigquery" or (backend == "auto" and bigquery_available(settings)):
        wh = BigQueryWarehouse(settings)
        logger.info("Backend de stockage : BigQuery (%s)", wh.dataset)
        return wh
    logger.info("Backend de stockage : local Parquet (%s)", settings.local_warehouse_dir)
    return LocalWarehouse(settings)
