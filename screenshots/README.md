# 📸 Guide des captures d'écran

Les **graphiques** sont générés automatiquement par le code dans [`../outputs/figures/`](../outputs/figures)
et n'ont pas besoin d'être capturés. Ce guide liste les captures **manuelles** qui prouvent l'exécution dans
**Google Colab** et dans la **console BigQuery**. Enregistrez chaque capture en PNG sous le nom indiqué,
puis référencez-les dans le README si vous le souhaitez.

> Conseils : fenêtre en plein écran, zoom navigateur à 90 %, **masquez votre adresse e-mail et l'ID du projet
> si le dépôt est public** (flou ou rognage). Ne capturez jamais une clé ou un token.

---

## A. Google Colab (`screenshots/colab/`)

| # | Fichier | Notebook / cellule | Ce qui doit être visible |
|---|---|---|---|
| 1 | `01_colab_ouverture_github.png` | *Fichier → Ouvrir un notebook → GitHub* | le dépôt GitHub et la liste des 5 notebooks |
| 2 | `02_colab_parametres.png` | n'importe quel notebook, cellule **Paramètres du projet** | formulaire rempli (projet GCP, dataset, backend `bigquery`) |
| 3 | `03_colab_authentification.png` | cellule **Authentification Google Cloud** | sortie `✅ Authentifié` et `Backend de stockage : bigquery -> <projet>.openf1_analytics` |
| 4 | `04_colab_sessions_openf1.png` | `01_extraction` § 1.1 | tableau des sessions ciblées (session_key, pays, circuit) |
| 5 | `05_colab_extraction_batch.png` | `01_extraction` § 1.2 | logs `laps session … lignes`, `BigQuery <- raw_laps` et dictionnaire des volumes |
| 6 | `06_colab_speed_layer.png` | `01_extraction` § 1.3 | logs `Micro-batch 1/2`, `2/2` avec les volumes incrémentaux |
| 7 | `07_colab_tables_raw.png` | `01_extraction` § 1.4 | tableau `__TABLES__` (row_count, size_mb) + répartition batch / speed |
| 8 | `08_colab_sql_transformation.png` | `02_traitement` § 2.2 | logs `SQL exécuté : 01…08 (x Mo traités)` + comptes des tables |
| 9 | `09_colab_controle_qualite.png` | `02_traitement` § 2.3 | raw vs clean, tours propres, arrêts aberrants |
| 10 | `10_colab_indicateurs_stints.png` | `02_traitement` § 2.4 | tableau dégradation et longueur des relais par circuit et composé |
| 11 | `11_colab_visualisations.png` | `03_visualisation` § 3.2 | graphique de stratégie pneumatique affiché dans Colab |
| 12 | `12_colab_plotly.png` | `03_visualisation` § 3.6 | graphique plotly interactif avec une infobulle ouverte |
| 13 | `13_colab_ml_metriques.png` | `04_machine_learning` § 4.1 | tableau MAE / RMSE / R² des 3 modèles + meilleur modèle |
| 14 | `14_colab_ml_clustering.png` | `04_machine_learning` § 4.3 | projection ACP K-Means + profils des clusters |
| 15 | `15_colab_execution_complete.png` | `00_pipeline_complet` | toutes les cellules exécutées (coches vertes) et temps d'exécution |

## B. Console BigQuery (`screenshots/bigquery/`)

Console : <https://console.cloud.google.com/bigquery> → sélectionner votre projet.

| # | Fichier | Où cliquer | Ce qui doit être visible |
|---|---|---|---|
| 1 | `01_bq_explorer_dataset.png` | panneau **Explorer** → projet → `openf1_analytics` | la liste complète des tables `raw_*`, `clean_*`, `ml_*` |
| 2 | `02_bq_dataset_details.png` | clic sur le dataset → onglet **Details** | région `EU`, description, date de création |
| 3 | `03_bq_schema_raw_laps.png` | `raw_laps` → **Schema** | colonnes STRING + `_ingested_at` (TIMESTAMP), `_batch_id`, `_ingest_mode` |
| 4 | `04_bq_details_raw_laps.png` | `raw_laps` → **Details** | nombre de lignes, taille, **clustering : session_key** |
| 5 | `05_bq_schema_clean_laps.png` | `clean_laps` → **Schema** | colonnes typées (INT64, FLOAT64, TIMESTAMP, BOOL) |
| 6 | `06_bq_preview_clean_laps.png` | `clean_laps` → **Preview** | données enrichies (compound, tyre_age, track_temperature, is_clean_lap) |
| 7 | `07_bq_requete_degradation.png` | **+ Requête SQL** → requête 1 ci-dessous → *Exécuter* | éditeur SQL + résultats + « Octets traités » |
| 8 | `08_bq_requete_pilotes.png` | requête 2 ci-dessous | classement / synthèse pilotes |
| 9 | `09_bq_graphique_resultats.png` | résultats de la requête 1 → onglet **Chart** (ou *Explorer avec Looker Studio* : capture uniquement, aucun traitement no-code) | graphique dégradation par composé |
| 10 | `10_bq_historique_jobs.png` | **Historique personnel** (*Personal history*) / **Historique des projets** | jobs `LOAD` (extraction) et `QUERY` / `CREATE TABLE` (SQL 01→08) lancés depuis Colab |
| 11 | `11_bq_ml_clusters.png` | requête 3 ci-dessous | résultats ML réinsérés (`ml_stint_clusters`) |
| 12 | `12_bq_iam_roles.png` *(optionnel)* | **IAM & Admin → IAM** | rôles BigQuery du compte (en masquant les e-mails) |

### Requêtes à exécuter dans la console (remplacer `<PROJECT_ID>`)

**Requête 1 - dégradation par composé et circuit**
```sql
SELECT circuit_short_name, compound,
       COUNT(*)                     AS n_relais,
       ROUND(AVG(stint_length), 1)  AS longueur_moy,
       ROUND(AVG(deg_s_per_lap), 3) AS degradation_s_par_tour
FROM `<PROJECT_ID>.openf1_analytics.clean_stints`
WHERE n_clean_laps >= 5
GROUP BY 1, 2
ORDER BY 1, 2;
```

**Requête 2 - synthèse pilotes d'un GP**
```sql
SELECT final_position, name_acronym, team_name, points,
       ROUND(best_lap, 3) AS meilleur_tour, ROUND(avg_clean_lap, 3) AS rythme_moyen,
       n_pit_stops, ROUND(avg_pit_duration, 1) AS duree_moy_stand
FROM `<PROJECT_ID>.openf1_analytics.clean_driver_summary`
WHERE circuit_short_name = 'Silverstone'
ORDER BY final_position;
```

**Requête 3 - résultats du clustering réinsérés**
```sql
SELECT c.cluster_kmeans, s.compound, COUNT(*) AS n_relais,
       ROUND(AVG(s.deg_s_per_lap), 3) AS degradation_moy,
       ROUND(AVG(s.stint_length), 1)  AS longueur_moy
FROM `<PROJECT_ID>.openf1_analytics.ml_stint_clusters` c
JOIN `<PROJECT_ID>.openf1_analytics.clean_stints` s
  USING (session_key, driver_number, stint_number)
GROUP BY 1, 2
ORDER BY 1, 3 DESC;
```

**Requête 4 (bonus) - volumes par mode d'ingestion (batch vs speed)**
```sql
SELECT _ingest_mode, COUNT(DISTINCT _batch_id) AS n_batchs, COUNT(*) AS n_lignes
FROM `<PROJECT_ID>.openf1_analytics.raw_laps`
GROUP BY 1;
```

## C. GitHub (`screenshots/`)

| Fichier | Ce qui doit être visible |
|---|---|
| `github_depot.png` | page d'accueil du dépôt avec le README rendu (schéma d'architecture visible) |
| `github_actions.png` | onglet **Actions** : workflow `tests` au vert |
