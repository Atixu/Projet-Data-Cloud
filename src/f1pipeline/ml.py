"""Étape 4 - Machine Learning sur les données des étapes 1 et 2 (tables `ml_*`).

1. **Régression** (supervisé) - prédire le temps au tour (s) d'un tour propre à
   partir du composé, de l'âge du pneu, de l'avancement de la course (proxy
   charge en carburant), de la météo, du circuit et de l'écurie.
   Modèles comparés : Régression linéaire (baseline), Random Forest,
   Gradient Boosting. Découpage train/test **groupé par relais** (un même stint
   n'est jamais à la fois en train et en test -> pas de fuite d'information).

2. **Clustering** (non supervisé) - regrouper les relais (stints) selon leur
   profil : rythme relatif, dégradation, régularité, longueur, âge des pneus.
   K-Means (k choisi par score de silhouette) + DBSCAN (eps choisi sur la courbe
   des distances au k-ième voisin, en maximisant la silhouette), projection ACP 2D.

Les métriques sont sauvegardées dans `outputs/tables/ml_metrics.json`, les
graphiques dans `outputs/figures/`, et les prédictions / labels de clusters sont
**réinsérés dans BigQuery** (`ml_lap_predictions`, `ml_stint_clusters`).
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from sklearn.cluster import DBSCAN, KMeans  # noqa: E402
from sklearn.compose import ColumnTransformer  # noqa: E402
from sklearn.decomposition import PCA  # noqa: E402
from sklearn.ensemble import GradientBoostingRegressor, RandomForestRegressor  # noqa: E402
from sklearn.linear_model import LinearRegression  # noqa: E402
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score, silhouette_score  # noqa: E402
from sklearn.model_selection import GroupShuffleSplit  # noqa: E402
from sklearn.neighbors import NearestNeighbors  # noqa: E402
from sklearn.pipeline import Pipeline  # noqa: E402
from sklearn.preprocessing import OneHotEncoder, StandardScaler  # noqa: E402

from .config import Settings, get_settings  # noqa: E402
from .storage import Warehouse, get_warehouse  # noqa: E402
from .visualize import COMPOUND_COLORS, COMPOUND_ORDER, INK, INK_2, INK_3, PALETTE, apply_style, numeric  # noqa: E402

logger = logging.getLogger(__name__)
RANDOM_STATE = 42

REG_NUMERIC = ["tyre_age", "race_progress", "session_total_laps", "track_temperature", "air_temperature",
               "humidity", "wind_speed", "is_raining"]
REG_CATEGORICAL = ["compound", "circuit_short_name", "team_name"]
REG_TARGET = "lap_duration"

CLUSTER_FEATURES = ["avg_lap_ratio", "deg_s_per_lap", "std_clean_lap", "stint_length", "tyre_age_at_start",
                    "avg_track_temp"]
MARKERS = ["o", "s", "^", "D", "v", "P", "X", "*"]


# ====================================================================== Régression
def _onehot():
    try:
        return OneHotEncoder(handle_unknown="ignore", sparse_output=False)
    except TypeError:  # scikit-learn < 1.2
        return OneHotEncoder(handle_unknown="ignore", sparse=False)


def build_regressors() -> dict[str, Pipeline]:
    def pipe(model, scale: bool) -> Pipeline:
        pre = ColumnTransformer([
            ("num", StandardScaler() if scale else "passthrough", REG_NUMERIC),
            ("cat", _onehot(), REG_CATEGORICAL),
        ])
        return Pipeline([("pre", pre), ("model", model)])

    return {
        "Régression linéaire": pipe(LinearRegression(), scale=True),
        "Random Forest": pipe(RandomForestRegressor(n_estimators=300, min_samples_leaf=3, n_jobs=-1,
                                                    random_state=RANDOM_STATE), scale=False),
        "Gradient Boosting": pipe(GradientBoostingRegressor(n_estimators=300, learning_rate=0.05, max_depth=3,
                                                            random_state=RANDOM_STATE), scale=False),
    }


def train_regression(lap_features: pd.DataFrame, fig_dir: Path) -> tuple[dict, pd.DataFrame, dict]:
    df = numeric(lap_features).dropna(subset=REG_NUMERIC + REG_CATEGORICAL + [REG_TARGET]).reset_index(drop=True)
    for c in REG_CATEGORICAL:
        df[c] = df[c].astype(str)
    X, y = df[REG_NUMERIC + REG_CATEGORICAL], df[REG_TARGET].astype(float)
    groups = df["session_key"].astype(str) + "_" + df["driver_number"].astype(str) + "_" + df["stint_number"].astype(str)
    train_idx, test_idx = next(GroupShuffleSplit(n_splits=1, test_size=0.2, random_state=RANDOM_STATE)
                               .split(X, y, groups))
    X_tr, X_te, y_tr, y_te = X.iloc[train_idx], X.iloc[test_idx], y.iloc[train_idx], y.iloc[test_idx]

    metrics, preds, fitted = {}, {}, {}
    baseline_mae = mean_absolute_error(y_te, np.full(len(y_te), y_tr.mean()))
    for name, model in build_regressors().items():
        model.fit(X_tr, y_tr)
        p = model.predict(X_te)
        preds[name], fitted[name] = p, model
        metrics[name] = {
            "MAE_s": round(float(mean_absolute_error(y_te, p)), 4),
            "RMSE_s": round(float(np.sqrt(mean_squared_error(y_te, p))), 4),
            "R2": round(float(r2_score(y_te, p)), 4),
        }
        logger.info("%-20s MAE=%.3fs RMSE=%.3fs R²=%.3f", name, *metrics[name].values())
    best = min(metrics, key=lambda k: metrics[k]["MAE_s"])

    _plot_model_comparison(metrics, baseline_mae, fig_dir)
    _plot_pred_vs_actual(y_te.values, preds[best], X_te["compound"].values, best, metrics[best], fig_dir)
    _plot_feature_importance(fitted["Random Forest"], fig_dir)

    predictions = df.iloc[test_idx][["session_key", "driver_number", "stint_number", "lap_number", "compound"]].copy()
    predictions["lap_duration"] = y_te.values
    for name, p in preds.items():
        key = {"Régression linéaire": "pred_linear", "Random Forest": "pred_random_forest",
               "Gradient Boosting": "pred_gradient_boosting"}[name]
        predictions[key] = p
    result = {"n_train": int(len(train_idx)), "n_test": int(len(test_idx)),
              "baseline_MAE_s (moyenne)": round(float(baseline_mae), 4),
              "models": metrics, "best_model": best}
    return result, predictions.reset_index(drop=True), fitted


def _plot_model_comparison(metrics: dict, baseline_mae: float, fig_dir: Path) -> None:
    names = list(metrics)
    maes = [metrics[n]["MAE_s"] for n in names]
    fig, ax = plt.subplots(figsize=(8, 3.6))
    ax.barh(names, maes, color=PALETTE[0], height=0.55)
    for i, (m, n) in enumerate(zip(maes, names)):
        ax.text(m, i, f"  {m:.3f} s  (R² {metrics[n]['R2']:.2f})", va="center", fontsize=9, color=INK_2)
    ax.axvline(baseline_mae, color=INK_3, linestyle="--", linewidth=1.2)
    ax.text(baseline_mae, len(names) - 0.45, f" baseline (moyenne) {baseline_mae:.2f} s", fontsize=8, color=INK_3)
    ax.invert_yaxis()
    ax.set_xlim(0, max(maes + [baseline_mae]) * 1.45)
    ax.set_xlabel("Erreur absolue moyenne sur le jeu de test (s) - plus bas = meilleur")
    ax.grid(axis="y", visible=False)
    ax.set_title("Régression du temps au tour : comparaison des modèles")
    fig.savefig(fig_dir / "ml_01_regression_comparaison_modeles.png")
    plt.close(fig)


def _plot_pred_vs_actual(y_true, y_pred, compounds, name, m, fig_dir: Path) -> None:
    fig, ax = plt.subplots(figsize=(6.5, 6))
    for comp in [c for c in COMPOUND_ORDER if c in set(compounds)]:
        mask = compounds == comp
        ax.scatter(y_true[mask], y_pred[mask], s=12, alpha=0.5, color=COMPOUND_COLORS[comp], label=comp,
                   edgecolors="none")
    lo, hi = float(min(y_true.min(), y_pred.min())), float(max(y_true.max(), y_pred.max()))
    ax.plot([lo, hi], [lo, hi], color=INK, linewidth=1.2, linestyle="--")
    ax.set_xlabel("Temps au tour réel (s)")
    ax.set_ylabel("Temps au tour prédit (s)")
    ax.set_title(f"{name} : prédit vs réel")
    ax.text(0.02, 0.97, f"MAE {m['MAE_s']:.3f} s · RMSE {m['RMSE_s']:.3f} s · R² {m['R2']:.3f}",
            transform=ax.transAxes, va="top", fontsize=9, color=INK_2)
    ax.legend(loc="lower right", title="Composé")
    fig.savefig(fig_dir / "ml_02_regression_predit_vs_reel.png")
    plt.close(fig)


def _plot_feature_importance(rf_pipe: Pipeline, fig_dir: Path) -> None:
    """Importances du Random Forest, agrégées par variable d'origine (one-hot regroupé)."""
    names = rf_pipe.named_steps["pre"].get_feature_names_out()
    imp = rf_pipe.named_steps["model"].feature_importances_
    agg: dict[str, float] = {}
    for n, v in zip(names, imp):
        raw = n.split("__", 1)[1]
        base = next((c for c in REG_CATEGORICAL if raw.startswith(c + "_")), raw)
        agg[base] = agg.get(base, 0.0) + float(v)
    s = pd.Series(agg).sort_values()
    fig, ax = plt.subplots(figsize=(8, 4.5))
    ax.barh(s.index, s.values * 100, color=PALETTE[0], height=0.6)
    for i, v in enumerate(s.values * 100):
        ax.text(v, i, f" {v:.1f} %", va="center", fontsize=8, color=INK_2)
    ax.set_xlabel("Importance (réduction d'impureté, %)")
    ax.grid(axis="y", visible=False)
    ax.set_title("Random Forest : importance des variables")
    fig.savefig(fig_dir / "ml_03_regression_importance_variables.png")
    plt.close(fig)


# ====================================================================== Clustering
def _dbscan_eps(X: np.ndarray, min_samples: int) -> tuple[float, np.ndarray]:
    """Choix de eps : on balaie les percentiles (40 -> 95) de la distance au k-ième
    voisin (courbe "k-distance") et on retient le eps qui maximise la silhouette
    (hors bruit) avec >= 2 clusters et <= 25 % de bruit. Repli : 90e percentile."""
    nn = NearestNeighbors(n_neighbors=min_samples).fit(X)
    dist = np.sort(nn.kneighbors(X)[0][:, -1])
    best = (None, -1.0, None)
    for q in range(40, 96, 5):
        eps = float(np.percentile(dist, q))
        labels = DBSCAN(eps=eps, min_samples=min_samples).fit_predict(X)
        core = labels != -1
        n = len(set(labels[core]))
        if n >= 2 and (~core).mean() <= 0.25:
            sil = silhouette_score(X[core], labels[core])
            if sil > best[1]:
                best = (eps, sil, labels)
    if best[0] is None:
        eps = float(np.percentile(dist, 90))
        return eps, DBSCAN(eps=eps, min_samples=min_samples).fit_predict(X)
    return best[0], best[2]


def train_clustering(stint_features: pd.DataFrame, fig_dir: Path, table_dir: Path,
                     k_range: range = range(2, 7)) -> tuple[dict, pd.DataFrame]:
    df = numeric(stint_features).dropna(subset=CLUSTER_FEATURES).reset_index(drop=True)
    if len(df) < 10:
        raise ValueError(f"Trop peu de relais pour le clustering ({len(df)}).")
    X = StandardScaler().fit_transform(df[CLUSTER_FEATURES].astype(float))

    # --- K-Means : choix de k par silhouette
    scores, inertias = {}, {}
    for k in k_range:
        if k >= len(df):
            break
        km = KMeans(n_clusters=k, n_init=10, random_state=RANDOM_STATE).fit(X)
        scores[k], inertias[k] = float(silhouette_score(X, km.labels_)), float(km.inertia_)
    best_k = max(scores, key=scores.get)
    kmeans = KMeans(n_clusters=best_k, n_init=10, random_state=RANDOM_STATE).fit(X)
    df["cluster_kmeans"] = kmeans.labels_

    # --- DBSCAN
    min_samples = max(4, min(10, len(df) // 20))
    eps, db_labels = _dbscan_eps(X, min_samples)
    df["cluster_dbscan"] = db_labels
    core = db_labels != -1
    n_db = len(set(db_labels[core]))
    db_sil = float(silhouette_score(X[core], db_labels[core])) if n_db >= 2 else None

    # --- ACP 2D pour visualiser
    pca = PCA(n_components=2, random_state=RANDOM_STATE)
    coords = pca.fit_transform(X)
    df["pca_1"], df["pca_2"] = coords[:, 0], coords[:, 1]

    # --- Profils des clusters (valeurs d'origine)
    profile = (df.groupby("cluster_kmeans")
               .agg(n_relais=("stint_number", "size"),
                    rythme_relatif_pct=("avg_lap_ratio", lambda s: (s.mean() - 1) * 100),
                    degradation_s_par_tour=("deg_s_per_lap", "mean"),
                    ecart_type_s=("std_clean_lap", "mean"),
                    longueur_tours=("stint_length", "mean"),
                    age_pneu_depart=("tyre_age_at_start", "mean"),
                    temp_piste=("avg_track_temp", "mean"),
                    composé_majoritaire=("compound", lambda s: s.mode().iat[0]))
               .round(3))
    profile.to_csv(table_dir / "ml_profils_clusters_kmeans.csv")

    _plot_k_selection(scores, inertias, best_k, fig_dir)
    _plot_clusters(df, "cluster_kmeans", f"K-Means (k={best_k}) - relais projetés sur l'ACP",
                   pca.explained_variance_ratio_, fig_dir / "ml_05_clustering_kmeans_acp.png")
    _plot_clusters(df, "cluster_dbscan", f"DBSCAN (eps={eps:.2f}, min_samples={min_samples})",
                   pca.explained_variance_ratio_, fig_dir / "ml_06_clustering_dbscan_acp.png")
    _plot_cluster_compounds(df, fig_dir)

    result = {
        "n_stints": int(len(df)), "features": CLUSTER_FEATURES,
        "kmeans": {"silhouette_par_k": {str(k): round(v, 4) for k, v in scores.items()},
                   "inertie_par_k": {str(k): round(v, 2) for k, v in inertias.items()},
                   "best_k": int(best_k), "silhouette": round(scores[best_k], 4)},
        "dbscan": {"eps": round(eps, 4), "min_samples": int(min_samples), "n_clusters": int(n_db),
                   "bruit_pct": round(float((~core).mean() * 100), 2),
                   "silhouette_hors_bruit": None if db_sil is None else round(db_sil, 4)},
        "pca_variance_expliquee": [round(float(v), 4) for v in pca.explained_variance_ratio_],
    }
    cols = ["session_key", "driver_number", "stint_number", "name_acronym", "compound", "cluster_kmeans",
            "cluster_dbscan", "pca_1", "pca_2"]
    return result, df[cols]


def _plot_k_selection(scores, inertias, best_k, fig_dir: Path) -> None:
    # deux panneaux côte à côte (pas de double axe)
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(11, 3.8))
    ks = list(scores)
    a1.plot(ks, [inertias[k] for k in ks], marker="o", color=PALETTE[0])
    a1.set_xlabel("k"), a1.set_ylabel("Inertie intra-cluster"), a1.set_title("Méthode du coude")
    a2.plot(ks, [scores[k] for k in ks], marker="o", color=PALETTE[0])
    a2.scatter([best_k], [scores[best_k]], s=120, facecolors="none", edgecolors=INK, linewidths=1.5, zorder=3)
    a2.annotate(f"k retenu = {best_k}", (best_k, scores[best_k]), xytext=(8, -12), textcoords="offset points",
                fontsize=9, color=INK_2)
    a2.set_xlabel("k"), a2.set_ylabel("Score de silhouette"), a2.set_title("Silhouette (plus haut = meilleur)")
    for a in (a1, a2):
        a.set_xticks(ks)
    fig.tight_layout()
    fig.savefig(fig_dir / "ml_04_clustering_choix_k.png")
    plt.close(fig)


def _plot_clusters(df, col, title, var_ratio, path: Path) -> None:
    fig, ax = plt.subplots(figsize=(8, 6))
    labels = sorted(df[col].unique())
    for i, lab in enumerate([lab for lab in labels if lab != -1]):
        sub = df[df[col] == lab]
        # forme + couleur : la forme reste lisible si les couleurs se confondent (> 3 clusters)
        ax.scatter(sub["pca_1"], sub["pca_2"], s=36, alpha=0.8, color=PALETTE[i % len(PALETTE)],
                   marker=MARKERS[i % len(MARKERS)], edgecolors="white", linewidths=0.6,
                   label=f"Cluster {lab} ({len(sub)})")
    if -1 in labels:
        sub = df[df[col] == -1]
        ax.scatter(sub["pca_1"], sub["pca_2"], s=22, color=INK_3, marker="x", label=f"Bruit ({len(sub)})")
    ax.set_xlabel(f"ACP 1 ({var_ratio[0] * 100:.0f} % de variance)")
    ax.set_ylabel(f"ACP 2 ({var_ratio[1] * 100:.0f} % de variance)")
    ax.set_title(title)
    ax.legend(loc="best")
    fig.savefig(path)
    plt.close(fig)


def _plot_cluster_compounds(df, fig_dir: Path) -> None:
    ct = pd.crosstab(df["cluster_kmeans"], df["compound"], normalize="index") * 100
    ct = ct[[c for c in COMPOUND_ORDER if c in ct.columns]]
    fig, ax = plt.subplots(figsize=(8, 0.6 * len(ct) + 1.6))
    left = np.zeros(len(ct))
    for comp in ct.columns:
        vals = ct[comp].values
        ax.barh([f"Cluster {i}" for i in ct.index], vals, left=left, color=COMPOUND_COLORS[comp],
                edgecolor="white", linewidth=2, label=comp, height=0.6)
        for y, (l, v) in enumerate(zip(left, vals)):
            if v >= 12:
                ax.text(l + v / 2, y, f"{v:.0f} %", ha="center", va="center", fontsize=8, color=INK)
        left += vals
    ax.invert_yaxis()
    ax.set_xlim(0, 100)
    ax.set_xlabel("Part des relais (%)")
    ax.grid(axis="y", visible=False)
    ax.legend(ncol=len(ct.columns), loc="upper left", bbox_to_anchor=(0, -0.18))
    ax.set_title("Composition des clusters K-Means par composé")
    fig.savefig(fig_dir / "ml_07_clusters_composition_pneus.png")
    plt.close(fig)


# ====================================================================== Orchestration
def run_ml(wh: Warehouse | None = None, settings: Settings | None = None, write_back: bool = True) -> dict:
    settings = settings or get_settings()
    wh = wh or get_warehouse(settings)
    apply_style()
    fig_dir, table_dir = settings.figures_dir, settings.tables_dir

    lap_f = wh.read_table("ml_lap_features")
    stint_f = wh.read_table("ml_stint_features")
    logger.info("Features : %d tours, %d relais", len(lap_f), len(stint_f))

    reg_metrics, predictions, models = train_regression(lap_f, fig_dir)
    clu_metrics, clusters = train_clustering(stint_f, fig_dir, table_dir)
    metrics = {"regression": reg_metrics, "clustering": clu_metrics, "backend": wh.kind}
    (table_dir / "ml_metrics.json").write_text(json.dumps(metrics, indent=2, ensure_ascii=False), encoding="utf-8")

    try:  # sérialisation du meilleur modèle (non versionnée, cf. .gitignore)
        import joblib

        joblib.dump(models[reg_metrics["best_model"]], settings.models_dir / "regression_best_model.joblib")
    except Exception as exc:  # pragma: no cover
        logger.warning("Modèle non sauvegardé : %s", exc)

    if write_back:  # réinsertion des résultats ML dans l'entrepôt (BigQuery ou local)
        wh.load_df(predictions, "ml_lap_predictions", mode="replace")
        wh.load_df(clusters, "ml_stint_clusters", mode="replace")
    return metrics
