"""Étape 3 - Visualisation : lecture des tables `clean_*` (BigQuery ou local) et
production de graphiques (PNG matplotlib + HTML interactif plotly) et de tableaux.

Toutes les figures sont écrites dans `outputs/figures/`, les tableaux dans
`outputs/tables/`.
"""
from __future__ import annotations

import logging
from pathlib import Path

import matplotlib

matplotlib.use("Agg")  # rendu fichier (fonctionne aussi dans Colab)
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from .config import Settings, get_settings  # noqa: E402
from .storage import Warehouse, get_warehouse  # noqa: E402

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------- style
# Palette catégorielle validée (ordre fixe, jamais cyclé)
PALETTE = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948"]
INK, INK_2, INK_3, GRID, SURFACE = "#0b0b0b", "#52514e", "#8a8984", "#e6e5e0", "#fcfcfb"
# Couleurs conventionnelles F1 des gommes (le dur "blanc" est rendu en gris pour rester lisible)
COMPOUND_COLORS = {"SOFT": "#e34948", "MEDIUM": "#eda100", "HARD": "#9a9993",
                   "INTERMEDIATE": "#1baf7a", "WET": "#2a78d6", "UNKNOWN": "#d6d5cf"}
COMPOUND_ORDER = ["SOFT", "MEDIUM", "HARD", "INTERMEDIATE", "WET", "UNKNOWN"]


def apply_style() -> None:
    plt.rcParams.update({
        "figure.facecolor": SURFACE, "axes.facecolor": SURFACE, "savefig.facecolor": SURFACE,
        "axes.edgecolor": GRID, "axes.labelcolor": INK_2, "axes.titlecolor": INK,
        "axes.titlesize": 13, "axes.titleweight": "bold", "axes.titlelocation": "left",
        "axes.labelsize": 10, "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.8,
        "axes.spines.top": False, "axes.spines.right": False,
        "xtick.color": INK_2, "ytick.color": INK_2, "xtick.labelsize": 9, "ytick.labelsize": 9,
        "legend.frameon": False, "legend.fontsize": 9, "lines.linewidth": 2,
        "font.family": "DejaVu Sans", "figure.dpi": 110, "savefig.dpi": 150, "savefig.bbox": "tight",
    })


def numeric(df: pd.DataFrame) -> pd.DataFrame:
    """Convertit les types nullables pandas/BigQuery (Int64, Float64, boolean) en types numpy."""
    out = df.copy()
    for col in out.columns:
        dtype = str(out[col].dtype)
        if dtype in ("Int64", "Int32", "Float64", "Float32") or dtype.startswith("dbdate"):
            out[col] = out[col].astype("float64")
        elif dtype == "boolean":
            out[col] = out[col].fillna(False).astype(bool)
    return out


def _save(fig, path: Path) -> Path:
    fig.savefig(path)
    plt.close(fig)
    logger.info("Figure : %s", path)
    return path


def _session_label(sessions: pd.DataFrame, session_key: int) -> str:
    row = sessions[sessions["session_key"] == session_key]
    if row.empty:
        return f"Session {session_key}"
    r = row.iloc[0]
    return f"GP {r['country_name']} {int(r['year'])} ({r['circuit_short_name']})"


def _driver_order(summary: pd.DataFrame, session_key: int) -> list[str]:
    s = summary[summary["session_key"] == session_key].sort_values("final_position", na_position="last")
    return s["name_acronym"].dropna().tolist()


# ---------------------------------------------------------------- graphiques
def plot_tyre_strategy(stints, summary, sessions, session_key, out_dir) -> Path:
    """Stratégies pneumatiques : un relais = un segment coloré par composé."""
    data = stints[stints["session_key"] == session_key]
    order = [d for d in _driver_order(summary, session_key) if d in set(data["name_acronym"])]
    fig, ax = plt.subplots(figsize=(11, 0.38 * max(len(order), 6) + 1.4))
    for i, drv in enumerate(order):
        for _, st in data[data["name_acronym"] == drv].iterrows():
            width = st["lap_end"] - st["lap_start"] + 1
            ax.barh(i, width, left=st["lap_start"] - 1, height=0.72,
                    color=COMPOUND_COLORS.get(st["compound"], "#d6d5cf"), edgecolor=SURFACE, linewidth=2)
            if width >= 4:  # libellé texte = encodage secondaire (pas seulement la couleur)
                ax.text(st["lap_start"] - 1 + width / 2, i, st["compound"][0], ha="center", va="center",
                        fontsize=8, color=INK, fontweight="bold")
    ax.set_yticks(range(len(order)), order)
    ax.invert_yaxis()
    ax.set_xlabel("Tour")
    ax.grid(axis="y", visible=False)
    ax.set_title(f"Stratégies pneumatiques - {_session_label(sessions, session_key)}")
    present = [c for c in COMPOUND_ORDER if c in set(data["compound"])]
    handles = [plt.Rectangle((0, 0), 1, 1, color=COMPOUND_COLORS[c]) for c in present]
    ax.legend(handles, present, ncol=len(present), loc="upper left", bbox_to_anchor=(0, -0.08))
    return _save(fig, out_dir / f"01_strategie_pneus_{session_key}.png")


def plot_lap_distribution(laps, summary, sessions, session_key, out_dir, top_n: int = 10) -> Path:
    """Distribution des temps au tour (tours propres) des N premiers du classement."""
    data = laps[(laps["session_key"] == session_key) & laps["is_clean_lap"]]
    order = [d for d in _driver_order(summary, session_key) if d in set(data["name_acronym"])][:top_n]
    values = [data.loc[data["name_acronym"] == d, "lap_duration"].dropna().values for d in order]
    fig, ax = plt.subplots(figsize=(11, 5))
    bp = ax.boxplot(values, patch_artist=True, widths=0.55, showfliers=True,
                    medianprops={"color": INK, "linewidth": 2},
                    flierprops={"marker": "o", "markersize": 3, "markerfacecolor": INK_3, "markeredgecolor": "none"},
                    whiskerprops={"color": INK_3}, capprops={"color": INK_3})
    for patch in bp["boxes"]:
        patch.set(facecolor=PALETTE[0], alpha=0.35, edgecolor=PALETTE[0])
    ax.set_xticks(range(1, len(order) + 1), order)  # compatible matplotlib 3.8 -> 3.10+
    ax.set_ylabel("Temps au tour (s)")
    ax.set_xlabel("Pilotes, dans l'ordre d'arrivée")
    ax.set_title(f"Distribution des temps au tour (tours propres) - {_session_label(sessions, session_key)}")
    return _save(fig, out_dir / f"02_distribution_temps_tour_{session_key}.png")


def plot_tyre_degradation(laps, out_dir) -> Path:
    """Dégradation par composé : écart (s) au début du relais en fonction du nombre
    de tours effectués sur ce relais.

    - référence = moyenne des 3 premiers tours propres du relais (neutralise les
      écarts entre circuits, pilotes et phases de course) ;
    - seuls les GP secs sont retenus (aucun pneu INTERMEDIATE/WET utilisé) ;
    - la baisse de carburant (~0,03-0,06 s/tour) compense en partie l'usure :
      la courbe montre l'effet net observé en piste.
    """
    data = laps[laps["is_clean_lap"]].dropna(subset=["tyre_age", "lap_duration", "compound", "stint_number"]).copy()
    wet_sessions = set(data.loc[data["compound"].isin(["INTERMEDIATE", "WET"]), "session_key"])
    data = data[~data["session_key"].isin(wet_sessions)]
    keys = ["session_key", "driver_number", "stint_number"]
    data = data.sort_values(keys + ["lap_number"])
    data["lap_in_stint"] = data.groupby(keys).cumcount()
    ref = data[data["lap_in_stint"] < 3].groupby(keys)["lap_duration"].mean().rename("ref")
    data = data.join(ref, on=keys)
    data["delta"] = data["lap_duration"] - data["ref"]
    agg = data.groupby(["compound", "lap_in_stint"])["delta"].agg(["median", "count"]).reset_index()
    agg = agg[agg["count"] >= 8]

    fig, ax = plt.subplots(figsize=(10, 5))
    for comp in [c for c in COMPOUND_ORDER if c in set(agg["compound"])]:
        g = agg[agg["compound"] == comp].sort_values("lap_in_stint")
        ax.plot(g["lap_in_stint"], g["median"], color=COMPOUND_COLORS[comp], label=comp)
        last = g.iloc[-1]
        ax.annotate(comp, (last["lap_in_stint"], last["median"]), xytext=(6, 0),
                    textcoords="offset points", va="center", fontsize=9, color=INK_2)
    ax.axhline(0, color=INK_3, linewidth=1)
    ax.set_xlabel("Tours effectués sur le relais")
    ax.set_ylabel("Écart au début du relais (s, médiane)")
    n_dry = data["session_key"].nunique()
    ax.set_title(f"Dégradation pneumatique nette par composé ({n_dry} GP secs)")
    ax.legend(loc="upper left")
    return _save(fig, out_dir / "03_degradation_pneus.png")


def plot_weather_impact(laps, weather, sessions, out_dir) -> Path:
    """Deux panneaux (pas de double axe) : température de piste pendant chaque GP,
    puis relation température de piste / rythme relatif, tendance calculée GP par GP
    (une tendance tous circuits confondus mélangerait des effets de circuit)."""
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13, 4.8))
    # une couleur fixe par GP : jusqu'à len(PALETTE) GP affichés (batch + speed layer)
    keys = sessions.sort_values("date_start")["session_key"].tolist()[:len(PALETTE)]
    labels = {sk: _session_label(sessions, sk).split(" (")[0] for sk in keys}
    for i, sk in enumerate(keys):
        w = weather[weather["session_key"] == sk].sort_values("weather_time")
        if w.empty:
            continue
        t = (w["weather_time"] - w["weather_time"].min()).dt.total_seconds() / 60
        ax1.plot(t, w["track_temperature"], color=PALETTE[i], label=labels[sk])
    ax1.set_xlabel("Minutes depuis le premier relevé")
    ax1.set_ylabel("Température de piste (°C)")
    ax1.set_title("Température de piste pendant la session")
    ax1.legend()

    data = laps[laps["is_clean_lap"] & laps["session_key"].isin(keys)].dropna(
        subset=["track_temperature", "lap_time_ratio"])
    ax2.scatter(data["track_temperature"], (data["lap_time_ratio"] - 1) * 100, s=7, alpha=0.18,
                color=INK_3, edgecolors="none")
    for i, sk in enumerate(keys):
        d = data[data["session_key"] == sk]
        if len(d) < 20 or d["track_temperature"].nunique() < 3:
            continue
        y = (d["lap_time_ratio"] - 1) * 100
        slope, intercept = np.polyfit(d["track_temperature"], y, 1)
        xs = np.linspace(d["track_temperature"].min(), d["track_temperature"].max(), 20)
        ax2.plot(xs, slope * xs + intercept, color=PALETTE[i], linewidth=2.2,
                 label=f"{labels[sk]} : {slope:+.2f} %/°C")
    ax2.set_xlabel("Température de piste (°C)")
    ax2.set_ylabel("Écart à la médiane de la session (%)")
    ax2.set_title("Température de piste et rythme (tendance par GP)")
    ax2.legend(loc="upper right", fontsize=8)
    fig.tight_layout()
    return _save(fig, out_dir / "04_impact_meteo.png")


def plot_pit_stops(summary, out_dir) -> Path:
    """Durée moyenne de passage aux stands par écurie (toutes sessions)."""
    data = (summary.dropna(subset=["avg_pit_duration"]).groupby("team_name")["avg_pit_duration"]
            .mean().sort_values())
    fig, ax = plt.subplots(figsize=(9, 0.42 * max(len(data), 4) + 1.2))
    ax.barh(data.index, data.values, color=PALETTE[0], height=0.6)
    for y, v in enumerate(data.values):
        ax.text(v + 0.1, y, f"{v:.1f} s", va="center", fontsize=8, color=INK_2)
    ax.set_xlim(left=max(0, data.min() - 2) if len(data) else 0)
    ax.set_xlabel("Durée moyenne dans la voie des stands (s)")
    ax.grid(axis="y", visible=False)
    ax.set_title("Passages aux stands : durée moyenne par écurie")
    return _save(fig, out_dir / "05_arrets_stands_ecuries.png")


def driver_summary_table(summary, sessions, session_key, fig_dir, table_dir) -> pd.DataFrame:
    """Tableau récapitulatif pilotes (CSV + Markdown + PNG)."""
    s = summary[summary["session_key"] == session_key].sort_values("final_position", na_position="last")
    table = pd.DataFrame({
        "Pos": s["final_position"].map(lambda v: "-" if pd.isna(v) else int(v)),
        "Pilote": s["name_acronym"], "Écurie": s["team_name"],
        "Pts": s["points"].fillna(0).map(lambda v: f"{v:g}"),
        "Tours": s["laps_completed"].map(lambda v: "-" if pd.isna(v) else int(v)),
        "Meilleur tour": s["best_lap"].map(lambda v: "-" if pd.isna(v) else f"{v:.3f}"),
        "Moy. propre": s["avg_clean_lap"].map(lambda v: "-" if pd.isna(v) else f"{v:.3f}"),
        "Arrêts": s["n_pit_stops"].astype(int),
        "Moy. stand": s["avg_pit_duration"].map(lambda v: "-" if pd.isna(v) else f"{v:.1f}"),
    })
    table.to_csv(table_dir / f"synthese_pilotes_{session_key}.csv", index=False)
    try:
        (table_dir / f"synthese_pilotes_{session_key}.md").write_text(table.to_markdown(index=False),
                                                                      encoding="utf-8")
    except ImportError:  # `tabulate` absent
        pass

    fig, ax = plt.subplots(figsize=(12, 0.32 * len(table) + 1.2))
    ax.axis("off")
    tbl = ax.table(cellText=table.values, colLabels=table.columns, loc="center", cellLoc="center")
    tbl.auto_set_font_size(False)
    tbl.set_fontsize(8.5)
    tbl.scale(1, 1.3)
    tbl.auto_set_column_width(list(range(len(table.columns))))
    for (r, _), cell in tbl.get_celld().items():
        cell.set_edgecolor(GRID)
        if r == 0:
            cell.set_text_props(fontweight="bold", color=INK)
            cell.set_facecolor("#efeee9")
    ax.set_title(f"Synthèse pilotes - {_session_label(sessions, session_key)}  (durées en secondes)", loc="left")
    _save(fig, fig_dir / f"06_synthese_pilotes_{session_key}.png")
    return table


def plotly_lap_evolution(laps, summary, sessions, session_key, out_dir, top_n: int = 6) -> Path | None:
    """Graphique interactif (HTML) : évolution du temps au tour, tours propres."""
    try:
        import plotly.express as px
    except ImportError:
        logger.warning("plotly non installé : graphique interactif ignoré.")
        return None
    order = _driver_order(summary, session_key)[:top_n]
    data = laps[(laps["session_key"] == session_key) & laps["is_clean_lap"] & laps["name_acronym"].isin(order)]
    fig = px.line(data.sort_values("lap_number"), x="lap_number", y="lap_duration", color="name_acronym",
                  category_orders={"name_acronym": order}, color_discrete_sequence=PALETTE,
                  hover_data=["compound", "tyre_age", "track_temperature"],
                  labels={"lap_number": "Tour", "lap_duration": "Temps au tour (s)", "name_acronym": "Pilote"},
                  title=f"Évolution du temps au tour - {_session_label(sessions, session_key)}")
    fig.update_layout(template="plotly_white", hovermode="x unified")
    path = out_dir / f"07_evolution_temps_tour_{session_key}.html"
    fig.write_html(path, include_plotlyjs="cdn")
    logger.info("Figure interactive : %s", path)
    return path


# ---------------------------------------------------------------- orchestration
def run_visualizations(wh: Warehouse | None = None, settings: Settings | None = None,
                       session_keys: list[int] | None = None) -> list[Path]:
    settings = settings or get_settings()
    wh = wh or get_warehouse(settings)
    apply_style()
    fig_dir, table_dir = settings.figures_dir, settings.tables_dir

    sessions = numeric(wh.read_table("clean_sessions"))
    laps = numeric(wh.read_table("clean_laps"))
    stints = numeric(wh.read_table("clean_stints"))
    weather = numeric(wh.read_table("clean_weather"))
    summary = numeric(wh.read_table("clean_driver_summary"))
    for df in (laps, stints, summary):
        df["session_key"] = df["session_key"].astype("int64")
    sessions["session_key"] = sessions["session_key"].astype("int64")
    weather["session_key"] = weather["session_key"].astype("int64")

    keys = session_keys or sessions.sort_values("date_start")["session_key"].tolist()
    paths: list[Path] = []
    for sk in keys:
        paths.append(plot_tyre_strategy(stints, summary, sessions, sk, fig_dir))
        paths.append(plot_lap_distribution(laps, summary, sessions, sk, fig_dir))
        driver_summary_table(summary, sessions, sk, fig_dir, table_dir)
        html = plotly_lap_evolution(laps, summary, sessions, sk, fig_dir)
        if html:
            paths.append(html)
    paths.append(plot_tyre_degradation(laps, fig_dir))
    paths.append(plot_weather_impact(laps, weather, sessions, fig_dir))
    paths.append(plot_pit_stops(summary, fig_dir))
    return paths
