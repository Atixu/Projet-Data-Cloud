"""Point d'entrée CLI du pipeline (utilisable en local, dans Colab via `!python`, ou en CI).

Exemples :
    python scripts/run_pipeline.py all                     # 4 étapes (batch)
    python scripts/run_pipeline.py extract --mode batch
    python scripts/run_pipeline.py extract --mode speed --iterations 5 --interval 60
    python scripts/run_pipeline.py transform
    python scripts/run_pipeline.py visualize
    python scripts/run_pipeline.py ml
    python scripts/run_pipeline.py all --mock --backend local   # démo 100 % hors-ligne
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))


def main() -> None:
    parser = argparse.ArgumentParser(description="Pipeline OpenF1 -> BigQuery -> Visualisation -> ML")
    parser.add_argument("step", choices=["extract", "transform", "visualize", "ml", "all"])
    parser.add_argument("--mode", choices=["batch", "speed"], default="batch", help="mode d'extraction")
    parser.add_argument("--session-keys", type=int, nargs="*", help="session_key OpenF1 explicites")
    parser.add_argument("--session-key", default="latest", help="session du speed layer (défaut : latest)")
    parser.add_argument("--iterations", type=int, default=3, help="nb de micro-batchs (speed)")
    parser.add_argument("--interval", type=int, default=60, help="secondes entre micro-batchs (speed)")
    parser.add_argument("--no-skip", action="store_true", help="recharger les sessions déjà présentes")
    parser.add_argument("--mock", action="store_true", help="données synthétiques (hors-ligne)")
    parser.add_argument("--backend", choices=["bigquery", "local", "auto"], help="force le backend de stockage")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args()

    if args.mock:
        os.environ["OPENF1_USE_MOCK"] = "true"
    if args.backend:
        os.environ["STORAGE_BACKEND"] = args.backend

    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)-7s %(name)s - %(message)s", datefmt="%H:%M:%S")

    from f1pipeline.config import get_settings
    from f1pipeline.storage import get_warehouse

    settings = get_settings()
    wh = get_warehouse(settings)
    logging.info("Backend : %s", wh.kind)

    if args.step in ("extract", "all"):
        from f1pipeline.extract import extract_batch, extract_speed

        if args.mode == "batch":
            print(json.dumps(extract_batch(wh=wh, settings=settings, session_keys=args.session_keys,
                                           skip_existing=not args.no_skip), indent=2))
        else:
            sk = int(args.session_key) if str(args.session_key).isdigit() else args.session_key
            print(json.dumps(extract_speed(wh=wh, settings=settings, session_key=sk,
                                           iterations=args.iterations, interval_s=args.interval), indent=2))
    if args.step in ("transform", "all"):
        from f1pipeline.transform import run_transform

        print(json.dumps(run_transform(wh=wh, settings=settings), indent=2))
    if args.step in ("visualize", "all"):
        from f1pipeline.visualize import run_visualizations

        for p in run_visualizations(wh=wh, settings=settings):
            print("  ->", p.relative_to(Path.cwd()) if p.is_relative_to(Path.cwd()) else p)
    if args.step in ("ml", "all"):
        from f1pipeline.ml import run_ml

        print(json.dumps(run_ml(wh=wh, settings=settings), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
