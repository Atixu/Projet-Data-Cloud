"""Génère les notebooks Google Colab du dossier notebooks/ (format .ipynb v4).

    python scripts/build_notebooks.py

Les notebooks sont volontairement fins : la logique vit dans `src/f1pipeline/`
(testable, versionnée), les notebooks orchestrent, affichent et documentent.
"""
from __future__ import annotations

import json
from pathlib import Path

NB_DIR = Path(__file__).resolve().parents[1] / "notebooks"
REPO_URL = "https://github.com/Atixu/Projet-Data-Cloud.git"


def md(text: str) -> dict:
    return {"cell_type": "markdown", "metadata": {}, "source": text.strip("\n").splitlines(keepends=True)}


def code(text: str) -> dict:
    return {"cell_type": "code", "metadata": {}, "execution_count": None, "outputs": [],
            "source": text.strip("\n").splitlines(keepends=True)}


def notebook(title: str, cells: list[dict]) -> dict:
    return {
        "nbformat": 4, "nbformat_minor": 5,
        "metadata": {
            "colab": {"name": title, "provenance": [], "toc_visible": True},
            "kernelspec": {"name": "python3", "display_name": "Python 3"},
            "language_info": {"name": "python"},
        },
        "cells": cells,
    }


SETUP = [
    md("""
## ⚙️ Configuration (à exécuter en premier)
Renseignez votre **projet GCP** dans le formulaire ci-dessous. Aucun secret n'est stocké dans le notebook :
l'authentification passe par votre compte Google (`google.colab.auth.authenticate_user()`).
Vous pouvez aussi définir `GCP_PROJECT_ID` dans les **Secrets Colab** (icône 🔑 à gauche).
"""),
    code(f"""
# @title Paramètres du projet
REPO_URL = "{REPO_URL}"  # @param {{type:"string"}}
GCP_PROJECT_ID = "mon-projet-gcp"  # @param {{type:"string"}}
BQ_DATASET = "openf1_analytics"  # @param {{type:"string"}}
BQ_LOCATION = "EU"  # @param ["EU", "US"]
STORAGE_BACKEND = "bigquery"  # @param ["bigquery", "auto", "local"]
OPENF1_USE_MOCK = "fallback"  # @param ["fallback", "false", "true"]
F1_YEARS = "2024"  # @param {{type:"string"}}
F1_COUNTRIES = "Bahrain,Spain,United Kingdom,Netherlands"  # @param {{type:"string"}}
F1_MAX_SESSIONS = 4  # @param {{type:"integer"}}

import os, sys
IN_COLAB = "google.colab" in sys.modules

if IN_COLAB:
    try:  # secret Colab optionnel, prioritaire sur le formulaire
        from google.colab import userdata
        GCP_PROJECT_ID = userdata.get("GCP_PROJECT_ID") or GCP_PROJECT_ID
    except Exception:
        pass
    if not os.path.exists("/content/repo"):
        !git clone -q {{REPO_URL}} /content/repo
    %cd /content/repo
    !pip install -q -r requirements.txt
else:  # exécution locale (Jupyter / VS Code) depuis notebooks/
    if os.path.basename(os.getcwd()) == "notebooks":
        os.chdir("..")

sys.path.insert(0, os.path.abspath("src"))
os.environ.update({{
    "GCP_PROJECT_ID": GCP_PROJECT_ID, "BQ_DATASET": BQ_DATASET, "BQ_LOCATION": BQ_LOCATION,
    "STORAGE_BACKEND": STORAGE_BACKEND, "OPENF1_USE_MOCK": OPENF1_USE_MOCK, "F1_YEARS": F1_YEARS,
    "F1_COUNTRIES": F1_COUNTRIES, "F1_MAX_SESSIONS": str(F1_MAX_SESSIONS),
}})
print("Répertoire :", os.getcwd(), "| Colab :", IN_COLAB)
"""),
    code("""
# @title Authentification Google Cloud (BigQuery)
if IN_COLAB and STORAGE_BACKEND != "local":
    from google.colab import auth
    auth.authenticate_user()   # ouvre la fenêtre de consentement Google
    print("✅ Authentifié sur Google Cloud")

import logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s - %(message)s",
                    datefmt="%H:%M:%S", force=True)

from f1pipeline.config import get_settings
from f1pipeline.storage import get_warehouse

settings = get_settings()
wh = get_warehouse(settings)
print(f"Backend de stockage : {wh.kind}" + (f" -> {wh.dataset}" if wh.kind == "bigquery" else ""))
if wh.kind == "bigquery":
    wh.ensure_dataset()
"""),
]

SHOW_IMAGES = """
from IPython.display import Image, display
for p in sorted(settings.figures_dir.glob("{pattern}")):
    print(p.name)
    display(Image(filename=str(p), width=900))
"""


def nb_extraction() -> dict:
    return notebook("01_extraction_openf1.ipynb", [
        md("""
# Étape 1 - Extraction OpenF1 → BigQuery (`raw_*`)
**Source** : API OpenF1 (`https://api.openf1.org/v1`, doc : https://openf1.org/docs/#api-endpoints).
**Outils** : Python, `requests`, `pandas`, `google-cloud-bigquery` dans Google Colab.

| Mode | Rôle | Fonction |
|---|---|---|
| **Batch layer** | historique de plusieurs GP (2023+) | `extract_batch()` |
| **Speed layer** | micro-batch incrémental sur la session la plus récente (watermark) | `extract_speed()` |

Le client gère : filtres OpenF1, timeouts, retries avec backoff, **rate-limit 3 req/s & 30 req/min**,
réponses 404 « No results found » et bascule automatique en données mock si l'API est injoignable.
"""),
        *SETUP,
        md("## 1.1 Découverte de l'API : sessions ciblées"),
        code("""
from f1pipeline.openf1_client import OpenF1Client
client = OpenF1Client(settings)
sessions = client.find_sessions(settings.years, settings.session_name, settings.countries, settings.max_sessions)
sessions[["session_key", "meeting_key", "year", "country_name", "circuit_short_name", "date_start"]]
"""),
        code("""
# Exemple d'appel brut avec filtres (opérateurs >=, <= supportés)
sk = int(sessions.iloc[0]["session_key"])
client.get_df("laps", {"session_key": sk, "driver_number": 1, "lap_number<=": 5})
"""),
        md("## 1.2 Batch layer : chargement de l'historique dans BigQuery"),
        code("""
from f1pipeline.extract import extract_batch
stats = extract_batch(client=client, wh=wh, settings=settings)   # idempotent : sessions déjà chargées ignorées
stats
"""),
        md("## 1.3 Speed layer : micro-batchs incrémentaux (session la plus récente)"),
        code("""
from f1pipeline.extract import extract_speed
# Pendant un week-end de GP, augmenter iterations (ex. 30) et garder interval_s=60.
history = extract_speed(client=client, wh=wh, settings=settings, session_key="latest", iterations=2, interval_s=20)
history
"""),
        md("## 1.4 Contrôle des tables brutes"),
        code("""
import pandas as pd
if wh.kind == "bigquery":
    display(wh.query_df(f'''
        SELECT table_id, row_count, ROUND(size_bytes/1e6, 2) AS size_mb
        FROM `{wh.dataset}.__TABLES__` WHERE table_id LIKE 'raw_%' ORDER BY table_id'''))
    display(wh.query_df(f'''
        SELECT _ingest_mode, _batch_id, COUNT(*) AS n_rows, MIN(_ingested_at) AS ingested_at
        FROM `{wh.dataset}.raw_laps` GROUP BY 1, 2 ORDER BY ingested_at'''))
else:
    display(pd.DataFrame({t: [len(wh.read_table(t))] for t in wh.list_tables() if t.startswith("raw_")}).T
            .rename(columns={0: "lignes"}))
"""),
    ])


def nb_transform() -> dict:
    return notebook("02_traitement_bigquery.ipynb", [
        md("""
# Étape 2 - Traitement & nettoyage dans BigQuery (`raw_*` → `clean_*` → `ml_*`)
Les transformations sont écrites en **SQL BigQuery** (`src/f1pipeline/sql/01…08`) et exécutées depuis Colab
avec `google-cloud-bigquery`. Les résultats sont **réinsérés dans BigQuery** sous forme de tables propres et
de tables de features.

| Script | Table produite | Traitements |
|---|---|---|
| 01 | `clean_sessions` | typage TIMESTAMP, dédoublonnage |
| 02 | `clean_drivers` | normalisation noms / écuries |
| 03 | `clean_pit` | durées aberrantes → NULL + flag |
| 04 | `clean_weather` | typage, garde-fous physiques |
| 05 | `clean_laps` | jointures relais / stands / météo (as-of) / pilotes, `is_clean_lap`, `lap_time_ratio` |
| 06 | `clean_stints` | longueur, âge pneus, rythme moyen, **dégradation (pente COVAR/VAR)** |
| 07 | `clean_driver_summary` | classement, meilleur tour, arrêts |
| 08 | `ml_lap_features`, `ml_stint_features` | jeux de données ML |
"""),
        *SETUP,
        md("## 2.1 Aperçu d'un script SQL"),
        code("""
from f1pipeline.config import SQL_DIR
print((SQL_DIR / "05_clean_laps.sql").read_text(encoding="utf-8"))
"""),
        md("## 2.2 Exécution du pipeline de transformation"),
        code("""
from f1pipeline.transform import run_transform, SQL_STEPS
counts = run_transform(wh=wh, settings=settings)
counts
"""),
        md("## 2.3 Contrôles qualité (avant / après nettoyage)"),
        code("""
if wh.kind == "bigquery":
    display(wh.query_df(f'''
    SELECT
      (SELECT COUNT(*) FROM `{wh.dataset}.raw_laps`)                         AS raw_laps,
      (SELECT COUNT(*) FROM `{wh.dataset}.clean_laps`)                       AS clean_laps_dedup,
      (SELECT COUNTIF(lap_duration IS NULL) FROM `{wh.dataset}.clean_laps`)  AS laps_sans_duree,
      (SELECT COUNTIF(is_pit_out_lap OR is_pit_in_lap) FROM `{wh.dataset}.clean_laps`) AS in_out_laps,
      (SELECT COUNTIF(is_clean_lap) FROM `{wh.dataset}.clean_laps`)          AS tours_propres,
      (SELECT COUNTIF(is_pit_outlier) FROM `{wh.dataset}.clean_pit`)         AS arrets_aberrants
    '''))
else:
    raw, laps = wh.read_table("raw_laps"), wh.read_table("clean_laps")
    print({"raw_laps": len(raw), "clean_laps_dedup": len(laps),
           "laps_sans_duree": int(laps["lap_duration"].isna().sum()),
           "in_out_laps": int((laps["is_pit_out_lap"] | laps["is_pit_in_lap"]).sum()),
           "tours_propres": int(laps["is_clean_lap"].sum())})
"""),
        md("## 2.4 Indicateurs F1 calculés : rythme et dégradation par composé"),
        code("""
if wh.kind == "bigquery":
    df = wh.query_df(f'''
      SELECT circuit_short_name, compound, COUNT(*) AS n_relais,
             ROUND(AVG(stint_length), 1)    AS longueur_moy,
             ROUND(AVG(avg_clean_lap), 3)   AS tour_moyen_s,
             ROUND(AVG(deg_s_per_lap), 3)   AS degradation_s_par_tour
      FROM `{wh.dataset}.clean_stints`
      WHERE n_clean_laps >= 5
      GROUP BY 1, 2 ORDER BY 1, 2''')
else:
    st = wh.read_table("clean_stints")
    df = (st[st["n_clean_laps"] >= 5].groupby(["circuit_short_name", "compound"])
          .agg(n_relais=("stint_number", "size"), longueur_moy=("stint_length", "mean"),
               tour_moyen_s=("avg_clean_lap", "mean"), degradation_s_par_tour=("deg_s_per_lap", "mean"))
          .round(3).reset_index())
df
"""),
        md("""
## 2.5 (Optionnel) BigQuery DataFrames - `bigframes`
`bigframes` offre une API pandas exécutée **côté BigQuery** (aucune donnée rapatriée tant qu'on n'appelle pas
`to_pandas()`), utile si le volume grossit (ex. endpoints `car_data` / `location`).
"""),
        code("""
if wh.kind == "bigquery":
    import bigframes.pandas as bpd
    bpd.options.bigquery.project = settings.gcp_project_id
    bpd.options.bigquery.location = settings.bq_location
    bdf = bpd.read_gbq(f"{wh.dataset}.clean_laps")
    display(bdf[bdf["is_clean_lap"]].groupby(["team_name"])["lap_time_ratio"].mean().sort_values().to_pandas())
"""),
    ])


def nb_visualisation() -> dict:
    return notebook("03_visualisation.ipynb", [
        md("""
# Étape 3 - Visualisation (lecture depuis BigQuery)
Les tables `clean_*` sont lues depuis **BigQuery** puis tracées avec **matplotlib** (PNG) et **plotly** (HTML
interactif). Les fichiers sont enregistrés dans `outputs/figures/` et `outputs/tables/`.
"""),
        *SETUP,
        md("## 3.1 Génération de toutes les figures"),
        code("""
from f1pipeline.visualize import run_visualizations
paths = run_visualizations(wh=wh, settings=settings)
for p in paths: print(p)
"""),
        md("## 3.2 Stratégies pneumatiques (relais par pilote)"),
        code(SHOW_IMAGES.format(pattern="01_strategie_pneus_*.png")),
        md("## 3.3 Distribution des temps au tour"),
        code(SHOW_IMAGES.format(pattern="02_distribution_*.png")),
        md("## 3.4 Dégradation pneumatique, météo, arrêts aux stands"),
        code(SHOW_IMAGES.format(pattern="0[345]_*.png")),
        md("## 3.5 Tableaux de synthèse pilotes"),
        code("""
import pandas as pd
for p in sorted(settings.tables_dir.glob("synthese_pilotes_*.csv")):
    print(p.name); display(pd.read_csv(p))
"""),
        md("## 3.6 Graphique interactif plotly (affiché dans Colab)"),
        code("""
import plotly.express as px
from f1pipeline.visualize import numeric
laps = numeric(wh.read_table("clean_laps"))
sk = int(laps["session_key"].iloc[0])
d = laps[(laps["session_key"] == sk) & laps["is_clean_lap"]]
px.scatter(d, x="lap_number", y="lap_duration", color="compound", hover_data=["name_acronym", "tyre_age"],
           color_discrete_map={"SOFT": "#e34948", "MEDIUM": "#eda100", "HARD": "#9a9993",
                               "INTERMEDIATE": "#1baf7a", "WET": "#2a78d6"},
           title=f"Temps au tour par composé - session {sk}", template="plotly_white")
"""),
    ])


def nb_ml() -> dict:
    return notebook("04_machine_learning.ipynb", [
        md("""
# Étape 4 - Machine Learning (2 familles d'algorithmes)
Données : tables `ml_lap_features` et `ml_stint_features` produites aux étapes 1 et 2 (BigQuery).

1. **Régression** - prédire le temps au tour : *Régression linéaire* (baseline), *Random Forest*,
   *Gradient Boosting*. Split train/test **groupé par relais** (pas de fuite entre tours d'un même stint).
2. **Clustering** - profils de relais : *K-Means* (k par silhouette) et *DBSCAN*, visualisés par ACP.

Les prédictions et labels de clusters sont **réécrits dans BigQuery** (`ml_lap_predictions`, `ml_stint_clusters`).
"""),
        *SETUP,
        md("## 4.1 Entraînement et évaluation"),
        code("""
import json, pandas as pd
from f1pipeline.ml import run_ml
metrics = run_ml(wh=wh, settings=settings)
pd.DataFrame(metrics["regression"]["models"]).T
"""),
        code("""
print("Baseline (prédire la moyenne) MAE :", metrics["regression"]["baseline_MAE_s (moyenne)"], "s")
print("Meilleur modèle :", metrics["regression"]["best_model"])
print(json.dumps(metrics["clustering"], indent=2, ensure_ascii=False))
"""),
        md("## 4.2 Graphiques - Régression"),
        code(SHOW_IMAGES.format(pattern="ml_0[123]_*.png")),
        md("## 4.3 Graphiques - Clustering"),
        code(SHOW_IMAGES.format(pattern="ml_0[4567]_*.png")),
        code("""
pd.read_csv(settings.tables_dir / "ml_profils_clusters_kmeans.csv")
"""),
        md("## 4.4 Résultats réinsérés dans BigQuery"),
        code("""
if wh.kind == "bigquery":
    display(wh.query_df(f'''
      SELECT c.cluster_kmeans, s.compound, COUNT(*) AS n_relais,
             ROUND(AVG(s.deg_s_per_lap), 3) AS degradation_moy, ROUND(AVG(s.stint_length), 1) AS longueur_moy
      FROM `{wh.dataset}.ml_stint_clusters` c
      JOIN `{wh.dataset}.clean_stints` s USING (session_key, driver_number, stint_number)
      GROUP BY 1, 2 ORDER BY 1, 3 DESC'''))
else:
    display(wh.read_table("ml_stint_clusters").head())
"""),
    ])


def nb_full() -> dict:
    return notebook("00_pipeline_complet.ipynb", [
        md("""
# Pipeline complet OpenF1 → BigQuery → Visualisation → ML
Exécute les 4 étapes d'un coup (≈ 3-5 min pour 4 GP, limité par le rate-limit OpenF1).
Pour le détail de chaque étape, voir les notebooks `01` à `04`.
"""),
        *SETUP,
        code("""
from f1pipeline.extract import extract_batch
from f1pipeline.transform import run_transform
from f1pipeline.visualize import run_visualizations
from f1pipeline.ml import run_ml

print("1) Extraction :", extract_batch(wh=wh, settings=settings))
print("2) Traitement :", run_transform(wh=wh, settings=settings))
print("3) Visualisation :", len(run_visualizations(wh=wh, settings=settings)), "fichiers")
metrics = run_ml(wh=wh, settings=settings)
print("4) ML - meilleur modèle :", metrics["regression"]["best_model"],
      metrics["regression"]["models"][metrics["regression"]["best_model"]])
"""),
        md("## Télécharger les sorties (figures + tableaux)"),
        code("""
import shutil
archive = shutil.make_archive("outputs_openf1", "zip", "outputs")
if IN_COLAB:
    from google.colab import files
    files.download(archive)
print(archive)
"""),
    ])


def main() -> None:
    NB_DIR.mkdir(exist_ok=True)
    builders = {
        "00_pipeline_complet.ipynb": nb_full,
        "01_extraction_openf1.ipynb": nb_extraction,
        "02_traitement_bigquery.ipynb": nb_transform,
        "03_visualisation.ipynb": nb_visualisation,
        "04_machine_learning.ipynb": nb_ml,
    }
    for name, build in builders.items():
        (NB_DIR / name).write_text(json.dumps(build(), indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        print("Notebook :", NB_DIR / name)


if __name__ == "__main__":
    main()
