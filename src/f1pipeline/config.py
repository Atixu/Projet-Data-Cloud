"""Configuration centralisée du pipeline.

Toutes les valeurs viennent de variables d'environnement (fichier `.env` en local,
`os.environ` ou Secrets dans Google Colab). Aucune clé n'est écrite en dur.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

try:  # python-dotenv est optionnel (inutile dans Colab)
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # pragma: no cover
    pass

# Racine du dépôt (src/f1pipeline/config.py -> ../../)
PROJECT_ROOT = Path(__file__).resolve().parents[2]
SQL_DIR = Path(__file__).resolve().parent / "sql"


def _env(name: str, default: str = "") -> str:
    value = os.getenv(name)
    return default if value is None or value.strip() == "" else value.strip()


def _env_list(name: str, default: str = "") -> list[str]:
    return [v.strip() for v in _env(name, default).split(",") if v.strip()]


@dataclass
class Settings:
    # --- GCP / BigQuery ---
    gcp_project_id: str = field(default_factory=lambda: _env("GCP_PROJECT_ID"))
    bq_dataset: str = field(default_factory=lambda: _env("BQ_DATASET", "openf1_analytics"))
    bq_location: str = field(default_factory=lambda: _env("BQ_LOCATION", "EU"))
    storage_backend: str = field(default_factory=lambda: _env("STORAGE_BACKEND", "auto").lower())

    # --- OpenF1 ---
    openf1_base_url: str = field(default_factory=lambda: _env("OPENF1_BASE_URL", "https://api.openf1.org/v1"))
    openf1_timeout: float = field(default_factory=lambda: float(_env("OPENF1_TIMEOUT", "30")))
    openf1_max_retries: int = field(default_factory=lambda: int(_env("OPENF1_MAX_RETRIES", "5")))
    openf1_rate_per_second: float = field(default_factory=lambda: float(_env("OPENF1_RATE_PER_SECOND", "3")))
    openf1_rate_per_minute: float = field(default_factory=lambda: float(_env("OPENF1_RATE_PER_MINUTE", "30")))
    # "true" | "false" | "fallback"
    openf1_use_mock: str = field(default_factory=lambda: _env("OPENF1_USE_MOCK", "fallback").lower())

    # --- Périmètre batch ---
    years: list[int] = field(default_factory=lambda: [int(y) for y in _env_list("F1_YEARS", "2024")])
    session_name: str = field(default_factory=lambda: _env("F1_SESSION_NAME", "Race"))
    countries: list[str] = field(default_factory=lambda: _env_list("F1_COUNTRIES", "Bahrain,Spain,United Kingdom,Netherlands"))
    max_sessions: int = field(default_factory=lambda: int(_env("F1_MAX_SESSIONS", "4")))

    # --- Sorties ---
    output_dir: Path = field(default_factory=lambda: PROJECT_ROOT / _env("OUTPUT_DIR", "outputs"))
    local_warehouse_dir: Path = field(
        default_factory=lambda: PROJECT_ROOT / _env("LOCAL_WAREHOUSE_DIR", "data/local_warehouse")
    )

    @property
    def figures_dir(self) -> Path:
        path = self.output_dir / "figures"
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def tables_dir(self) -> Path:
        path = self.output_dir / "tables"
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def models_dir(self) -> Path:
        path = self.output_dir / "models"
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def dataset_ref(self) -> str:
        """Référence complète `projet.dataset` utilisée dans le SQL BigQuery."""
        return f"{self.gcp_project_id}.{self.bq_dataset}"


def get_settings() -> Settings:
    return Settings()
