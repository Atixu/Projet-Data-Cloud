"""Génère le schéma visuel du workflow : docs/architecture_workflow.png

    python scripts/generate_architecture_diagram.py
"""
from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch  # noqa: E402

OUT = Path(__file__).resolve().parents[1] / "docs" / "architecture_workflow.png"

BG, PANEL, INK, INK2, MUTED = "#fcfcfb", "#f1f0ec", "#0b0b0b", "#52514e", "#8a8984"
TEAL, BLUE, ORANGE, GREEN = "#1a9e8f", "#2a78d6", "#eb6834", "#008300"


def box(ax, x, y, w, h, title, sub="", edge=MUTED, face=PANEL, lw=1.2, dashed=False, title_size=10.5):
    ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.02,rounding_size=0.12",
                                linewidth=lw, edgecolor=edge, facecolor=face,
                                linestyle=(0, (4, 3)) if dashed else "solid"))
    n_lines = sub.count("\n") + 1 if sub else 0
    ty = y + h / 2 + (0.1 + 0.09 * n_lines if sub else 0)
    ax.text(x + w / 2, ty, title, ha="center", va="center", fontsize=title_size, fontweight="bold", color=INK)
    if sub:
        ax.text(x + w / 2, ty - 0.2, sub, ha="center", va="top", fontsize=8.3, color=INK2, linespacing=1.35)


def arrow(ax, x1, y1, x2, y2, label="", color=INK2, rad=0.0):
    ax.add_patch(FancyArrowPatch((x1, y1), (x2, y2), arrowstyle="-|>", mutation_scale=13, color=color,
                                 linewidth=1.4, connectionstyle=f"arc3,rad={rad}"))
    if label:
        ax.text((x1 + x2) / 2, (y1 + y2) / 2 + 0.1, label, ha="center", va="bottom", fontsize=7.6, color=color,
                linespacing=1.2)


def main() -> None:
    fig, ax = plt.subplots(figsize=(15, 9.4))
    fig.patch.set_facecolor(BG)
    ax.set_xlim(0, 15)
    ax.set_ylim(0, 9.4)
    ax.axis("off")

    # Cadre dépôt GitHub
    ax.add_patch(FancyBboxPatch((0.15, 0.15), 14.7, 9.1, boxstyle="round,pad=0,rounding_size=0.25",
                                fill=False, linestyle=(0, (5, 4)), edgecolor=MUTED, linewidth=1.2))
    ax.text(0.45, 8.9, "Dépôt GitHub du projet - 100 % code (Python · SQL)", fontsize=13, fontweight="bold",
            color=INK)
    ax.text(14.6, 8.9, "écosystème Google : Colab + BigQuery", fontsize=9, color=INK2, ha="right")

    # Source
    box(ax, 3.0, 7.7, 5.0, 0.95, "API OpenF1  (Open Data, JSON)",
        "api.openf1.org/v1 · sessions, drivers, laps,\nstints, pit, weather, position, session_result", edge=ORANGE)

    steps = [
        ("1 · Extraction", "batch / speed layer", "Python · Colab", "requests, pandas\nretries + rate-limit 3 req/s",
         "écrit\nraw_*"),
        ("2 · Traitement", "pipeline, nettoyage", "SQL BigQuery + Colab", "google-cloud-bigquery\n(fallback pandas)",
         "réinsère\nclean_* / ml_*"),
        ("3 · Visualisation", "graphiques, tableaux", "Python · Colab", "matplotlib, plotly",
         "lit\nclean_*"),
        ("4 · Machine learning", "2 familles d'algorithmes", "Régression + Clustering",
         "Linéaire · Random Forest · GBoost\nK-Means · DBSCAN", "lit ml_*\nécrit résultats"),
    ]
    ys = [6.35, 4.75, 3.15, 1.55]
    for (title, sub, tech, libs, flow), y in zip(steps, ys):
        box(ax, 0.5, y, 2.5, 1.05, title, sub, edge=MUTED)
        box(ax, 3.3, y, 4.3, 1.05, tech, libs, edge=TEAL, lw=1.8)
        incoming = flow.startswith("lit")
        flow = flow
        if incoming:
            arrow(ax, 9.05, y + 0.52, 7.7, y + 0.52, flow, color=BLUE)
        else:
            arrow(ax, 7.7, y + 0.52, 9.05, y + 0.52, flow, color=BLUE)
    for y1, y2 in zip(ys[:-1], ys[1:]):
        arrow(ax, 1.75, y1, 1.75, y2 + 1.05)
    arrow(ax, 5.45, 7.7, 5.45, 7.42, color=ORANGE)

    # Stockage cloud
    ax.add_patch(FancyBboxPatch((9.15, 1.2), 5.4, 6.8, boxstyle="round,pad=0,rounding_size=0.2",
                                facecolor="#f7f6f2", edgecolor=MUTED, linewidth=1.1))
    ax.text(11.85, 7.7, "Stockage cloud", ha="center", fontsize=10, color=INK2)
    box(ax, 9.45, 4.05, 4.8, 3.3, "", "", edge=BLUE, lw=2.2, face="#eef4fc")
    ax.text(11.85, 7.0, "Google BigQuery", ha="center", va="center", fontsize=13, fontweight="bold", color=INK)
    ax.text(11.85, 6.6, "entrepôt serverless · dataset openf1_analytics (EU)", ha="center", fontsize=8.5,
            color=INK2)
    layers = [("raw_*", "zone brute (STRING + métadonnées)"),
              ("clean_*", "typées, dédoublonnées, enrichies"),
              ("ml_*", "features + prédictions + clusters")]
    for i, (name, desc) in enumerate(layers):
        yy = 5.85 - i * 0.6
        ax.add_patch(FancyBboxPatch((9.75, yy - 0.22), 4.2, 0.46, boxstyle="round,pad=0,rounding_size=0.08",
                                    facecolor="white", edgecolor=BLUE, linewidth=0.9))
        ax.text(9.9, yy, name, fontsize=9.5, fontweight="bold", color=INK, va="center")
        ax.text(10.75, yy, desc, fontsize=8.2, color=INK2, va="center")
    ax.text(11.85, 4.3, "Nœuds : 0 à gérer (slots de calcul alloués automatiquement)", ha="center", fontsize=8,
            color=INK2, style="italic")

    ax.text(11.85, 3.72, "option (hors écosystème Google, désactivée par défaut)", ha="center", fontsize=8,
            color=MUTED)
    box(ax, 9.45, 1.45, 2.3, 2.0, "MongoDB Atlas", "base documents\nFree M0 : 3 nœuds\n(replica set)",
        edge=GREEN, dashed=True)
    box(ax, 11.95, 1.45, 2.3, 2.0, "Neo4j Aura", "base graphe\nFree : 1 serveur", edge=MUTED, dashed=True)

    # Bandeau bas
    box(ax, 0.5, 0.35, 7.1, 0.85, "Exécution : notebooks Colab (notebooks/) + modules (src/f1pipeline)",
        "auth : google.colab.auth.authenticate_user() · aucun secret commité", edge=ORANGE, title_size=9)
    box(ax, 9.15, 0.35, 5.4, 0.7, "Livrables : README · captures · schéma + nb de nœuds", "",
        edge=MUTED, title_size=8.8)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(OUT, dpi=160, bbox_inches="tight", facecolor=BG)
    print(f"Schéma écrit : {OUT}")


if __name__ == "__main__":
    main()
