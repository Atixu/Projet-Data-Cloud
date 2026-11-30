# 🏎️ Projet Data & IA - OpenF1 × Google Colab × BigQuery

Pipeline Data & IA **100 % code** (Python + SQL) qui extrait les données de Formule 1 de l'**API OpenF1**,
les stocke et les transforme dans **Google BigQuery**, les visualise et entraîne des modèles de
**Machine Learning**, le tout exécuté depuis **Google Colab**.

> Projet M2 Data & IA - architecture de référence : `projet_M2_data_ia_Vinci.png`
> (4 étapes : Extraction → Traitement → Visualisation → Machine Learning, stockage cloud, livrables GitHub).

---

## Sommaire
1. [Contexte et choix techniques](#1-contexte-et-choix-techniques)
2. [Architecture et workflow](#2-architecture-et-workflow)
3. [Source de données : endpoints OpenF1](#3-source-de-données--endpoints-openf1)
4. [Arborescence du dépôt](#4-arborescence-du-dépôt)
5. [Exécution dans Google Colab](#5-exécution-dans-google-colab)
6. [Exécution locale et tests](#6-exécution-locale-et-tests)
7. [Étape 1 - Extraction (batch / speed layer)](#7-étape-1--extraction-batch--speed-layer)
8. [Étape 2 - Traitement dans BigQuery](#8-étape-2--traitement-dans-bigquery)
9. [Étape 3 - Visualisations](#9-étape-3--visualisations)
10. [Étape 4 - Machine Learning](#10-étape-4--machine-learning)
11. [Captures d'écran](#11-captures-décran)
12. [Limites et pistes d'amélioration](#12-limites-et-pistes-damélioration)

---

## 1. Contexte et choix techniques

**Objectif** : analyser les stratégies de course en F1 (relais, pneumatiques, arrêts aux stands, météo),
puis **prédire le temps au tour** et **regrouper les relais par profil** à partir de données ouvertes.

| Besoin du schéma de référence | Choix retenu | Pourquoi |
|---|---|---|
| Approche Python · Colab *ou* no-code | **100 % code** : Python + SQL dans Google Colab | reproductible, versionnable, testable (aucun Talend / KNIME / Power BI / Tableau) |
| Source Open Data (API, JSON) | **API OpenF1** `https://api.openf1.org/v1` | données F1 publiques en JSON, depuis 2023 |
| Traitement pandas / PySpark | **SQL BigQuery** exécuté depuis Colab (+ équivalent pandas en fallback) | moteur serverless, montée en charge sans cluster Spark |
| Stockage cloud MongoDB Atlas *et/ou* Neo4j Aura | **Google BigQuery** (entrepôt principal) ; MongoDB / Neo4j en **option** (`optional_sinks.py`) | rester dans l'écosystème Google ; SQL analytique natif ; intégration Colab |
| Visualisation matplotlib / plotly | **matplotlib** (PNG) + **plotly** (HTML interactif) | rendu fichier pour le dépôt + exploration interactive |
| ML : min. 2 algorithmes | **Régression** (linéaire, Random Forest, Gradient Boosting) + **Clustering** (K-Means, DBSCAN) | couvre supervisé et non supervisé, comme le schéma |

**Bibliothèques** : `requests`, `pandas`, `google-cloud-bigquery`, `pandas-gbq`, `bigframes`, `matplotlib`,
`plotly`, `scikit-learn`.

**Sécurité** : authentification GCP via `google.colab.auth.authenticate_user()` (Colab) ou Application Default
Credentials (local). **Aucune clé JSON n'est versionnée** : `.env` et `*credentials*.json` sont exclus par
`.gitignore`, et seul `.env.example` est commité.

---

## 2. Architecture et workflow

### Schéma visuel (généré par le code)

![Architecture du workflow](docs/architecture_workflow.png)

*Généré par `python scripts/generate_architecture_diagram.py`.*

### Diagramme Mermaid

```mermaid
flowchart LR
    subgraph SRC["Source Open Data"]
        API["API OpenF1<br/>api.openf1.org/v1<br/>JSON"]
    end

    subgraph COLAB["Google Colab - Python (notebooks/ + src/f1pipeline)"]
        E1["1 · Extraction<br/>requests + pandas<br/>batch layer / speed layer"]
        E2["2 · Traitement<br/>SQL BigQuery 01→08<br/>(fallback pandas)"]
        E3["3 · Visualisation<br/>matplotlib + plotly"]
        E4["4 · Machine Learning<br/>Régression : Linéaire, RF, GBoost<br/>Clustering : K-Means, DBSCAN"]
    end

    subgraph BQ["Google BigQuery - dataset openf1_analytics (serverless)"]
        RAW[("raw_*<br/>zone brute STRING<br/>+ métadonnées")]
        CLEAN[("clean_*<br/>typées, dédoublonnées,<br/>enrichies")]
        ML[("ml_*<br/>features, prédictions,<br/>clusters")]
    end

    subgraph OPT["Option (désactivée par défaut)"]
        MDB[("MongoDB Atlas Free<br/>3 nœuds")]
        NEO[("Neo4j Aura Free<br/>1 serveur")]
    end

    OUT["outputs/<br/>figures PNG/HTML<br/>tables CSV, métriques JSON"]

    API -->|"HTTP GET<br/>retries + 3 req/s"| E1
    E1 -->|"load_table_from_dataframe"| RAW
    RAW -->|"CREATE OR REPLACE TABLE"| E2
    E2 -->|"réinsertion"| CLEAN
    E2 -->|"réinsertion"| ML
    CLEAN -->|"lecture"| E3
    ML -->|"lecture"| E4
    E4 -->|"prédictions + labels"| ML
    E3 --> OUT
    E4 --> OUT
    RAW -.->|"export JSON"| MDB
    CLEAN -.->|"graphe pilotes/écuries/GP"| NEO
```

### Composants et nombre de nœuds

| Composant | Rôle | Nœuds / ressources | Coût |
|---|---|---|---|
| **Google Colab** | exécution des notebooks et modules Python | 1 VM Colab (runtime CPU standard) | gratuit |
| **Google BigQuery** | entrepôt + moteur SQL (raw / clean / ml) | **serverless : 0 nœud à provisionner** (slots de calcul alloués à la demande) | Sandbox / free tier : 10 Go stockage + 1 To requêtes / mois |
| API OpenF1 | source de données | service externe | gratuit (3 req/s, 30 req/min) |
| *MongoDB Atlas Free (option)* | base documents pour le JSON brut | **cluster M0 = replica set de 3 nœuds** | gratuit |
| *Neo4j Aura Free (option)* | graphe Pilote → Écurie → Grand Prix | **1 instance (1 serveur)** | gratuit |

**Configuration retenue** : Colab (1 runtime) + BigQuery (serverless). Activer les options MongoDB / Neo4j
ajoute respectivement 3 nœuds et 1 serveur, sans changer le reste du pipeline (variables `MONGODB_URI`,
`NEO4J_URI` ; voir [`src/f1pipeline/optional_sinks.py`](src/f1pipeline/optional_sinks.py)).

### Modèle de données BigQuery (dataset `openf1_analytics`)

| Couche | Tables | Description |
|---|---|---|
| **raw** | `raw_sessions`, `raw_meetings`, `raw_drivers`, `raw_laps`, `raw_stints`, `raw_pit`, `raw_weather`, `raw_position`, `raw_race_control`, `raw_session_result` | copie fidèle de l'API, toutes colonnes STRING, plus `_ingested_at`, `_batch_id`, `_ingest_mode` (batch/speed), `_source_endpoint` ; clustering sur `session_key` |
| **clean** | `clean_sessions`, `clean_drivers`, `clean_pit`, `clean_weather`, `clean_laps`, `clean_stints`, `clean_driver_summary` | typées, dédoublonnées, jointes, indicateurs F1 |
| **ml** | `ml_lap_features`, `ml_stint_features`, `ml_lap_predictions`, `ml_stint_clusters` | jeux d'entraînement et résultats des modèles réinsérés |

---

## 3. Source de données : endpoints OpenF1

Documentation : <https://openf1.org/docs/#api-endpoints>

| Endpoint | Usage dans le projet | Volume (1 course) |
|---|---|---|
| `/sessions` | sélection des GP (année, type `Race`, pays) | 1 ligne |
| `/meetings` | métadonnées des week-ends de course | ~25 / an |
| `/drivers` | pilote, acronyme, écurie, couleur | 20 |
| `/laps` | temps au tour, secteurs, vitesses, out-lap | ~1 200 |
| `/stints` | relais : composé, tours de début/fin, âge du pneu | ~60 |
| `/pit` | arrêts aux stands, durée dans la voie | ~40 |
| `/weather` | températures air/piste, humidité, pluie, vent (1/min) | ~150 |
| `/position` | évolution des positions | ~550 |
| `/race_control` | drapeaux, safety car, messages de direction de course | ~90 |
| `/session_result` | classement final, points | 20 |

`/car_data` et `/location` (télémétrie haute fréquence, environ 1 million de lignes par session) sont exclus
volontairement ; le pipeline peut les ajouter sans modification (`endpoints=`).

**Robustesse du client** ([`openf1_client.py`](src/f1pipeline/openf1_client.py)) :
- filtres OpenF1 avec opérateurs (`{"lap_number>=": 10, "date_start>": "..."}`) ;
- timeout configurable, **retries avec backoff exponentiel** (erreurs réseau, HTTP 429, 5xx, en-tête `Retry-After`) ;
- **rate-limiter double fenêtre** : 3 requêtes/s **et** 30 requêtes/min (limites publiques) ;
- HTTP 404 « No results found » traité comme une liste vide ;
- **mode mock** (`OPENF1_USE_MOCK=true`) et **fallback** automatique sur des données synthétiques si l'API
  est injoignable (`OPENF1_USE_MOCK=fallback`) ;
- **fallback de stockage** : sans authentification GCP, `STORAGE_BACKEND=auto` bascule sur un entrepôt local
  Parquet avec la même interface que BigQuery.

---

## 4. Arborescence du dépôt

```
.
├── README.md
├── requirements.txt
├── .env.example                 # modèle de configuration (le .env réel n'est jamais commité)
├── .gitignore
├── .github/workflows/tests.yml  # CI : tests hors-ligne
├── docs/
│   └── architecture_workflow.png
├── notebooks/                   # à ouvrir dans Google Colab
│   ├── 00_pipeline_complet.ipynb
│   ├── 01_extraction_openf1.ipynb
│   ├── 02_traitement_bigquery.ipynb
│   ├── 03_visualisation.ipynb
│   └── 04_machine_learning.ipynb
├── src/f1pipeline/
│   ├── config.py                # paramètres (variables d'environnement)
│   ├── openf1_client.py         # client HTTP : retries, rate-limit, mock
│   ├── mock_data.py             # données synthétiques au schéma OpenF1
│   ├── storage.py               # BigQueryWarehouse / LocalWarehouse
│   ├── extract.py               # étape 1 : batch + speed layer
│   ├── transform.py             # étape 2 : orchestration SQL (+ équivalent pandas)
│   ├── sql/01…08_*.sql          # transformations BigQuery
│   ├── visualize.py             # étape 3
│   ├── ml.py                    # étape 4
│   └── optional_sinks.py        # MongoDB Atlas / Neo4j Aura (option)
├── scripts/
│   ├── run_pipeline.py          # CLI : extract | transform | visualize | ml | all
│   ├── build_notebooks.py       # génère les notebooks
│   └── generate_architecture_diagram.py
├── tests/test_pipeline.py       # 8 tests pytest hors-ligne
├── outputs/
│   ├── figures/                 # graphiques générés (PNG + HTML plotly)
│   ├── tables/                  # synthèses CSV, profils de clusters, ml_metrics.json
│   └── models/                  # modèles .joblib (non versionnés)
└── screenshots/                 # captures Colab + console BigQuery (voir guide)
    ├── README.md
    ├── colab/
    └── bigquery/
```

---

## 5. Exécution dans Google Colab

### 5.1 Préparer Google Cloud (une seule fois)
1. Créer un projet sur <https://console.cloud.google.com> (ex. `openf1-data-ia`). La **BigQuery Sandbox**
   suffit et ne demande pas de carte bancaire. Les tables y expirent après 60 jours.
2. Activer l'API BigQuery : *APIs & Services → Enable APIs → BigQuery API*, ou :
   ```bash
   gcloud services enable bigquery.googleapis.com --project=<PROJECT_ID>
   ```
3. Votre compte Google doit avoir les rôles **BigQuery User** et **BigQuery Data Editor**
   (accordés par défaut au propriétaire du projet).
4. Il n'est pas nécessaire de créer le dataset : le code le crée (`openf1_analytics`, région `EU`).

### 5.2 Lancer les notebooks
1. Pousser ce dépôt sur GitHub (voir [§ Commandes Git](#commandes-git)).
2. Dans Colab : *Fichier → Ouvrir un notebook → GitHub*, coller l'URL du dépôt, puis ouvrir
   `notebooks/00_pipeline_complet.ipynb` (ou les notebooks `01` à `04` dans l'ordre).
3. Dans la cellule **Paramètres du projet**, renseigner :
   - `REPO_URL` : l'URL de votre dépôt GitHub. S'il est privé, l'ouvrir via le connecteur GitHub de Colab
     et cloner avec un token stocké dans les Secrets Colab, jamais en clair ;
   - `GCP_PROJECT_ID` : votre identifiant de projet (ou le secret Colab `GCP_PROJECT_ID`).
4. *Exécution → Tout exécuter*. Une fenêtre Google demande l'autorisation d'accès : c'est
   `authenticate_user()`.
5. Durée indicative : environ 3 à 5 minutes pour 4 GP au premier lancement, la limite étant le rate-limit
   OpenF1. Les relances suivantes ne prennent que 1 à 2 minutes : les GP déjà chargés sont ignorés.

| Notebook | Contenu |
|---|---|
| `00_pipeline_complet` | les 4 étapes d'un coup + téléchargement zip des sorties |
| `01_extraction_openf1` | découverte API, batch layer, speed layer, contrôle des tables `raw_*` |
| `02_traitement_bigquery` | affichage du SQL, exécution 01→08, contrôles qualité, indicateurs, `bigframes` |
| `03_visualisation` | génération et affichage des graphiques et tableaux |
| `04_machine_learning` | entraînement, métriques, graphiques, résultats relus depuis BigQuery |

**Paramètres utiles** (formulaire ou `.env`) : `F1_YEARS=2023,2024`, `F1_COUNTRIES=` (vide = toute la saison),
`F1_MAX_SESSIONS`, `STORAGE_BACKEND=bigquery|auto|local`, `OPENF1_USE_MOCK=fallback|true|false`.

---

## 6. Exécution locale et tests

```bash
python -m venv .venv && source .venv/bin/activate     # Windows : .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env                                  # puis renseigner GCP_PROJECT_ID
gcloud auth application-default login                 # identité locale pour BigQuery (aucune clé à stocker)

python scripts/run_pipeline.py all                    # 4 étapes, mode batch
python scripts/run_pipeline.py extract --mode speed --iterations 10 --interval 60
python scripts/run_pipeline.py all --mock --backend local   # démo 100 % hors-ligne, sans GCP ni réseau
pytest -q                                             # 8 tests hors-ligne
```

---

## 7. Étape 1 - Extraction (batch / speed layer)

Code : [`src/f1pipeline/extract.py`](src/f1pipeline/extract.py) · notebook `01_extraction_openf1.ipynb`

| | **Batch layer** - `extract_batch()` | **Speed layer** - `extract_speed()` |
|---|---|---|
| Périmètre | liste de GP (année, pays, `session_key`) | session la plus récente (`session_key=latest`) |
| Fréquence | à la demande | micro-batch toutes les `interval_s` secondes |
| Incrémental | **idempotent** : les sessions déjà présentes dans `raw_laps` sont ignorées | **watermark** `MAX(date)` par endpoint, avec relecture d'une fenêtre de recouvrement de 3 min (tours encore incomplets) |
| Chargement | `WRITE_APPEND` vers `raw_*` (clustering `session_key`, `ALLOW_FIELD_ADDITION`) | idem, `_ingest_mode='speed'` |

**Zone brute en STRING** : on stocke la donnée telle que reçue. Cela évite les échecs de chargement dus aux
types mixtes (ex. `gap_to_leader` = `22.457` ou `"+1 LAP"`) ou aux colonnes entièrement nulles. Le typage
est fait à l'étape 2. Les doublons créés par les relectures sont éliminés en aval :
`QUALIFY ROW_NUMBER() OVER (... ORDER BY _ingested_at DESC) = 1`.

**Exécution réelle dans Google Colab → BigQuery** : **5 GP** chargés par les deux couches.

| Couche | GP | Lot (`_batch_id`) | Tours (`raw_laps`) |
|---|---|---|---:|
| **Batch** | Bahreïn, Espagne, Grande-Bretagne, Pays-Bas **2024** | 1 lot | 4 827 |
| **Speed** | **Qatar 2026** (Lusail), session la plus récente au moment de l'exécution | 2 micro-batchs | 1 135 + 39 |

Le 2ᵉ micro-batch relit la fenêtre de recouvrement de 3 minutes : ses 39 tours sont des doublons volontaires,
éliminés à l'étape 2 (6 001 tours bruts → 5 962 tours dédoublonnés). Les données du speed layer traversent
ensuite tout le pipeline (traitement, visualisations, ML), comme dans une architecture lambda.

| Table | Lignes | Table | Lignes |
|---|---:|---|---:|
| `raw_sessions` | 5 | `raw_pit` | 199 |
| `raw_meetings` | 25 | `raw_weather` | 758 |
| `raw_drivers` | 102 | `raw_position` | 2 928 |
| `raw_laps` | 6 001 | `raw_race_control` | 510 |
| `raw_stints` | 362 | `raw_session_result` | 80 |

---

## 8. Étape 2 - Traitement dans BigQuery

Code : [`src/f1pipeline/sql/`](src/f1pipeline/sql) exécuté par [`transform.py`](src/f1pipeline/transform.py)
· notebook `02_traitement_bigquery.ipynb`

| Script | Table | Nettoyage et indicateurs |
|---|---|---|
| `01_clean_sessions.sql` | `clean_sessions` | `SAFE_CAST` en INT64/TIMESTAMP, durée, dédoublonnage |
| `02_clean_drivers.sql` | `clean_drivers` | noms normalisés, écurie manquante → `Inconnue`, couleur `#RRGGBB` |
| `03_clean_pit.sql` | `clean_pit` | durée hors de [0,1 ; 60] s → `NULL` + `is_pit_outlier` |
| `04_clean_weather.sql` | `clean_weather` | garde-fou physique : température de piste dans ]0 ; 75] °C (un relevé à 0 °C = coupure du capteur), `is_raining` |
| `05_clean_laps.sql` | `clean_laps` | dédoublonnage ; jointure **par intervalle** avec les relais (composé, `tyre_age`) ; tour d'entrée aux stands ; **as-of join météo** (dernier relevé avant le tour) ; `race_progress` ; médiane de session (`PERCENTILE_CONT`) ; **`is_clean_lap`** = hors tour 1, hors in/out-lap, entre 90 et 107 % de la médiane (élimine safety car et anomalies) ; `lap_time_ratio` |
| `06_clean_stints.sql` | `clean_stints` | longueur du relais, âge des pneus en début et fin, rythme moyen, écart-type, **dégradation = pente de la régression durée ~ âge du pneu** (`COVAR_SAMP / VAR_SAMP`), météo moyenne |
| `07_clean_driver_summary.sql` | `clean_driver_summary` | classement (`session_result`, sinon dernière `position`), points, meilleur tour, rythme, nombre d'arrêts |
| `08_ml_features.sql` | `ml_lap_features`, `ml_stint_features` | jeux de données ML (tours propres ; relais avec au moins 5 tours propres) |

Les tables propres et de features sont **réinsérées dans BigQuery** (`CREATE OR REPLACE TABLE … CLUSTER BY`).
Sans BigQuery, la même logique est exécutée en pandas (`transform_local`) avec les mêmes tables et les mêmes
colonnes.

**Résultat sur les 5 GP** : 5 962 tours dédoublonnés, dont **5 227 tours propres**, et 299 relais
(269 exploitables pour le ML).

> 🔎 **Exemple de valeur aberrante traitée** : au GP du Qatar 2026, le capteur a renvoyé deux relevés de
> température de piste à **0 °C** au milieu d'une course à environ 29 °C. Le garde-fou de `04_clean_weather.sql`
> les écarte et les tours concernés reprennent le dernier relevé valide. Sans ce filtre, ces deux points
> faussaient la température moyenne de plusieurs relais et dégradaient nettement le clustering
> (K-Means : k = 6 et silhouette 0,27 avant correction, contre k = 2 et silhouette 0,35 après).

---

## 9. Étape 3 - Visualisations

Code : [`src/f1pipeline/visualize.py`](src/f1pipeline/visualize.py) · notebook `03_visualisation.ipynb`.
Toutes les figures ci-dessous sont **générées par le code** à partir des tables `clean_*`.

| | |
|---|---|
| **Stratégies pneumatiques** : un relais = un segment ; le GP de Grande-Bretagne 2024 montre le passage aux intermédiaires sous la pluie<br>![](outputs/figures/01_strategie_pneus_9558.png) | **Stratégies pneumatiques, GP du Qatar 2026** (données du speed layer) : MEDIUM puis HARD pour la quasi-totalité du plateau<br>![](outputs/figures/01_strategie_pneus_11428.png) |
| **Distribution des temps au tour** (tours propres, top 10)<br>![](outputs/figures/02_distribution_temps_tour_9472.png) | **Tableau de synthèse pilotes**<br>![](outputs/figures/06_synthese_pilotes_9472.png) |
| **Dégradation nette par composé** : écart au début du relais, GP secs uniquement<br>![](outputs/figures/03_degradation_pneus.png) | **Impact météo** : température de piste et rythme, tendance par GP<br>![](outputs/figures/04_impact_meteo.png) |
| **Arrêts aux stands par écurie** (toutes sessions confondues)<br>![](outputs/figures/05_arrets_stands_ecuries.png) | |

Graphiques interactifs plotly : `outputs/figures/07_evolution_temps_tour_<session>.html`.
Tableaux : `outputs/tables/synthese_pilotes_<session>.csv`.

> ⚠️ Lecture de l'impact météo : il s'agit de **corrélations**. Au cours d'une course, la température de
> piste varie en même temps que la charge en carburant et l'usure des pneus, ce qui explique des pentes de
> signes opposés selon les GP.

---

## 10. Étape 4 - Machine Learning

Code : [`src/f1pipeline/ml.py`](src/f1pipeline/ml.py) · notebook `04_machine_learning.ipynb` ·
métriques : [`outputs/tables/ml_metrics.json`](outputs/tables/ml_metrics.json)

### 10.1 Régression : prédire le temps au tour
- **Cible** : `lap_duration` (s) des tours propres. **Variables** : composé, âge du pneu, avancement de la
  course (proxy de la charge en carburant), nombre de tours de la course, températures air et piste,
  humidité, vent, pluie, circuit, écurie.
- **Validation** : `GroupShuffleSplit` 80/20 **groupé par relais**. Les tours d'un même relais ne sont jamais
  à la fois en train et en test.

| Modèle | MAE (s) | RMSE (s) | R² |
|---|---:|---:|---:|
| Baseline (prédire la moyenne) | 7,351 | - | - |
| Régression linéaire | 0,567 | 0,818 | 0,989 |
| Random Forest | 0,689 | 0,959 | 0,986 |
| **Gradient Boosting** | **0,509** | **0,757** | **0,991** |

*(4 109 tours en entraînement, 1 118 en test, 5 GP ; exécution Colab avec `STORAGE_BACKEND=bigquery`.
Chiffres de référence : [`ml_metrics.json`](outputs/tables/ml_metrics.json). Les notebooks `02` à `04`
enregistrés ont été exécutés juste avant la correction du filtre météo et affichent des valeurs très proches.)*

La **MAE** est la métrique à retenir. Le R² est gonflé par les écarts entre circuits (médiane d'environ 76 s à
Zandvoort contre environ 97 s à Bahreïn), que la variable circuit explique à elle seule. Le graphique
d'importance le confirme : `session_total_laps` pèse 85 % dans le Random Forest, car chaque GP a un nombre de
tours différent et cette variable joue en pratique le rôle d'**identifiant du circuit** (ce n'est pas une fuite
de la cible). Avec une erreur moyenne d'environ 0,5 s, le modèle capte surtout l'effet circuit, puis la
température de piste, l'effet carburant et l'usure des pneus.

| | | |
|---|---|---|
| ![](outputs/figures/ml_01_regression_comparaison_modeles.png) | ![](outputs/figures/ml_02_regression_predit_vs_reel.png) | ![](outputs/figures/ml_03_regression_importance_variables.png) |

### 10.2 Clustering : profils de relais
- **Variables standardisées** : rythme relatif, dégradation (s/tour), régularité (écart-type), longueur,
  âge des pneus au départ, température de piste.
- **K-Means** : k testé de 2 à 6. Le meilleur score de silhouette est obtenu pour **k = 2**
  (silhouette 0,35).
- **DBSCAN** : `eps` choisi sur la courbe des distances au k-ième voisin en maximisant la silhouette.
  Résultat : **2 clusters**, 14 % de bruit, silhouette hors bruit 0,38.

| Cluster K-Means | Relais | Dégradation | Longueur | Âge des pneus au départ | Composé majoritaire | Interprétation |
|---|---:|---:|---:|---:|---|---|
| 0 | 242 | 0,027 s/tour | 22 tours | neufs | HARD | relais « standard » de gestion, sur pneus neufs |
| 1 | 27 | 0,059 s/tour | 15 tours | ~3 tours | SOFT (100 %) | relais courts et agressifs, sur pneus déjà utilisés |

Le profil « agressif » (27 relais) est **stable** : il ressort à l'identique avec 4 GP ou 5 GP. Les numéros
de clusters, eux, sont arbitraires et peuvent s'inverser d'une exécution à l'autre.

| | | |
|---|---|---|
| ![](outputs/figures/ml_04_clustering_choix_k.png) | ![](outputs/figures/ml_05_clustering_kmeans_acp.png) | ![](outputs/figures/ml_06_clustering_dbscan_acp.png) |

Les prédictions et les labels de clusters sont **réécrits dans BigQuery** (`ml_lap_predictions`,
`ml_stint_clusters`) pour être interrogés en SQL.

---

## 11. Captures d'écran

Le dossier [`screenshots/`](screenshots) contient le **guide détaillé des captures** à réaliser dans Google
Colab et dans la console BigQuery (datasets, tables, requêtes, graphiques), avec les noms de fichiers attendus.
Voir [`screenshots/README.md`](screenshots/README.md).

**Authentification Colab et connexion au dataset BigQuery**
![Authentification Colab](screenshots/colab/03_colab_authentification.png)

**Extraction batch depuis Colab : chargement des tables `raw_*` dans BigQuery**
![Extraction batch](screenshots/colab/05_colab_extraction_batch.png)

**Sessions ciblées via l'API OpenF1 (notebook `01_extraction_openf1`)**
![Sessions OpenF1](screenshots/colab/04_colab_sessions_openf1.png)

**Speed layer : micro-batchs incrémentaux sur la session la plus récente, chargés dans BigQuery**
![Speed layer](screenshots/colab/06_colab_speed_layer.png)

**Contrôle des tables brutes et répartition batch / speed dans `raw_laps`**

| Volumes des tables `raw_*` | Lots d'ingestion (`_ingest_mode`, `_batch_id`) |
|---|---|
| ![Tables raw](screenshots/colab/07_colab_tables_raw.png) | ![Batch vs speed](screenshots/colab/07b_colab_batch_vs_speed.png) |

**Traitement BigQuery (notebook `02_traitement_bigquery`) : exécution des scripts SQL 01 → 08 et tables produites**
![Transformation SQL](screenshots/colab/08_colab_sql_transformation.png)

**Contrôle qualité : 6 001 tours bruts → 5 962 après dédoublonnage (les 39 relectures du speed layer), dont 5 227 tours propres**
![Contrôle qualité](screenshots/colab/09_colab_controle_qualite.png)

| Indicateurs F1 calculés en SQL (rythme, dégradation par composé) | Même table lue avec `bigframes` (pandas exécuté côté BigQuery) |
|---|---|
| ![Indicateurs relais](screenshots/colab/10_colab_indicateurs_stints.png) | ![bigframes](screenshots/colab/10b_colab_bigframes.png) |

**Visualisation (notebook `03_visualisation`) : figures générées à partir des tables `clean_*` lues dans BigQuery**
![Génération des figures](screenshots/colab/11a_colab_generation_figures.png)

| Stratégies pneumatiques affichées dans Colab | Graphique plotly interactif |
|---|---|
| ![Stratégie pneus](screenshots/colab/11_colab_visualisations.png) | ![Plotly](screenshots/colab/12_colab_plotly.png) |

**Machine learning (notebook `04_machine_learning`) : entraînement, métriques et écriture des résultats dans BigQuery**
![Métriques ML](screenshots/colab/13_colab_ml_metriques.png)

| Projection ACP des clusters K-Means | Profils des clusters |
|---|---|
| ![Clustering](screenshots/colab/14_colab_ml_clustering.png) | ![Profils](screenshots/colab/14b_colab_ml_profils_clusters.png) |

**Labels de clusters relus depuis BigQuery (`ml_stint_clusters` ⨝ `clean_stints`)**
![Résultats ML dans BigQuery](screenshots/colab/14c_colab_ml_resultats_bigquery.png)

**Pipeline complet (notebook `00_pipeline_complet`) : les 4 étapes enchaînées en moins d'une minute**
(extraction ignorée car déjà chargée, traitement SQL, figures, ML)
![Exécution complète](screenshots/colab/15_colab_execution_complete.png)

**Dépôt GitHub et intégration continue : tests hors-ligne au vert à chaque push (workflow `tests`)**

| Page du dépôt | GitHub Actions |
|---|---|
| ![Dépôt GitHub](screenshots/github_depot.png) | ![GitHub Actions](screenshots/github_actions.png) |

> 🕒 Les captures de la **console BigQuery** ont été prises après le chargement batch (4 GP 2024), avant
> l'exécution du speed layer : `raw_laps` y affiche 4 827 lignes et la requête sur les clusters reflète la
> version à 4 GP. Les captures **Colab** des notebooks `01` à `04` montrent l'état à 5 GP. Dans le notebook
> `01` enregistré, la cellule du speed layer (§ 1.3) est volontairement vide : elle n'a pas été relancée pour
> ne pas recharger la session, et son exécution est prouvée par la capture `06_colab_speed_layer.png`.

**Console BigQuery : dataset `openf1_analytics` avec les couches `raw_*`, `clean_*` et `ml_*`**
![Explorateur BigQuery](screenshots/bigquery/01_bq_explorer_dataset.png)

**Dataset `openf1_analytics` : région EU, expiration Sandbox 60 jours**
![Détails du dataset](screenshots/bigquery/02_bq_dataset_details.png)

**Zone brute → zone propre : typage effectué par le SQL de l'étape 2**

| `raw_laps` : tout en STRING + métadonnées d'ingestion | `clean_laps` : colonnes typées et enrichies |
|---|---|
| ![Schéma raw_laps](screenshots/bigquery/03_bq_schema_raw_laps.png) | ![Schéma clean_laps](screenshots/bigquery/05_bq_schema_clean_laps.png) |

**Aperçu de `clean_laps` : jointure avec les relais (composé, tour de sortie des stands)**
![Aperçu clean_laps](screenshots/bigquery/06_bq_preview_clean_laps.png)

**Table `raw_laps` : 4 827 lignes, région EU, clustering sur `session_key`**
![Détails raw_laps](screenshots/bigquery/04_bq_details_raw_laps.png)

**Requêtes SQL exécutées dans la console BigQuery**

| Dégradation par composé et circuit (`clean_stints`) | Synthèse pilotes, GP de Grande-Bretagne (`clean_driver_summary`) |
|---|---|
| ![Requête dégradation](screenshots/bigquery/07_bq_requete_degradation.png) | ![Requête pilotes](screenshots/bigquery/08_bq_requete_pilotes.png) |

**Résultats du clustering réinsérés dans BigQuery (`ml_stint_clusters` ⨝ `clean_stints`)**
![Clusters ML dans BigQuery](screenshots/bigquery/11_bq_ml_clusters.png)

**Graphique natif BigQuery sur les résultats de la requête de dégradation**
![Graphique BigQuery](screenshots/bigquery/09_bq_graphique_resultats.png)

**Historique des jobs : chargements (`LOAD`) et transformations SQL (`QUERY`) lancés depuis Colab**
![Historique des jobs](screenshots/bigquery/10_bq_historique_jobs.png)

---

## 12. Limites et pistes d'amélioration
- **Speed layer** : en dehors d'un week-end de course, `session_key=latest` renvoie la dernière session
  terminée. Le mécanisme incrémental est fonctionnel, mais n'apporte de nouvelles lignes qu'en direct.
  L'accès temps réel OpenF1 nécessite un compte payant ; une orchestration par Cloud Scheduler et Cloud Run
  Jobs serait l'étape suivante.
- **Neutralisations** : le seuil de 107 % retire la plupart des tours sous safety car ; l'endpoint
  `race_control` (déjà chargé) permettrait un marquage exact.
- **Effet carburant** : il est modélisé implicitement par `race_progress`. Une correction explicite
  (≈ 0,03 à 0,06 s/tour) affinerait la mesure de la dégradation.
- **Volume** : passer à `car_data` / `location` (télémétrie à environ 4 Hz) ferait pleinement jouer BigQuery et
  `bigframes`.
- **Deux saisons mélangées** : le batch porte sur 2024 et le speed layer a ramené le GP du Qatar **2026**,
  disputé avec le nouveau règlement technique. Les comparaisons entre GP restent valables à l'intérieur d'une
  course, mais les écuries changent de nom d'une saison à l'autre (« RB » puis « Racing Bulls », « Kick Sauber »
  puis « Audi ») et de nouvelles équipes apparaissent (Cadillac). Une table de correspondance des écuries, ou un
  filtre `year` dans `08_ml_features.sql`, permettrait d'isoler une saison.
- **Clustering** : la silhouette (0,35) reste modérée ; hormis le profil « agressif », les relais forment un
  continuum plutôt que des groupes nets.
- **BigQuery ML** : les mêmes modèles pourraient être entraînés en SQL (`CREATE MODEL … OPTIONS(model_type='boosted_tree_regressor')`)
  pour comparaison.

---

## Commandes Git

```bash
git init
git add .
git commit -m "Projet Data & IA OpenF1 : Colab + BigQuery, pipeline 4 étapes"
git branch -M main
git remote add origin https://github.com/Atixu/Projet-Data-Cloud.git
git push -u origin main
```

Avant le premier push, vérifier qu'aucun secret n'est suivi :
`git status` ne doit lister ni `.env` ni aucun fichier `*.json` de clé.
