"""Sinks OPTIONNELS correspondant au bloc "Stockage cloud" du schéma d'architecture.

Le projet utilise **Google BigQuery** comme entrepôt principal (choix écosystème
Google). Ces deux exports sont fournis pour montrer la compatibilité avec le
schéma de référence ; ils sont désactivés par défaut et ne sont exécutés que si
les variables d'environnement correspondantes sont définies.

* MongoDB Atlas Free (cluster M0 = replica set de **3 nœuds**) : base documents,
  adaptée au stockage des réponses JSON brutes d'OpenF1.
      MONGODB_URI=mongodb+srv://<user>:<password>@<cluster>.mongodb.net
      MONGODB_DB=openf1
* Neo4j Aura Free (**1 instance / serveur**) : base graphe
  (Pilote)-[:COURT_POUR]->(Écurie), (Pilote)-[:A_PARTICIPÉ {position}]->(GP).
      NEO4J_URI=neo4j+s://<id>.databases.neo4j.io
      NEO4J_USER=neo4j
      NEO4J_PASSWORD=<mot de passe>

Dépendances (commentées dans requirements.txt) : `pip install pymongo neo4j`.
"""
from __future__ import annotations

import json
import logging
import os

import pandas as pd

logger = logging.getLogger(__name__)


def _records(df: pd.DataFrame) -> list[dict]:
    """DataFrame -> liste de dicts en types Python natifs (None, int, float, str)."""
    return json.loads(df.to_json(orient="records", date_format="iso"))


def export_raw_to_mongodb(tables: dict[str, pd.DataFrame]) -> dict[str, int]:
    """Écrit chaque table brute dans une collection MongoDB (upsert sur clé naturelle simple)."""
    uri = os.getenv("MONGODB_URI")
    if not uri:
        logger.info("MONGODB_URI non défini : export MongoDB ignoré.")
        return {}
    from pymongo import MongoClient

    db = MongoClient(uri, serverSelectionTimeoutMS=10_000)[os.getenv("MONGODB_DB", "openf1")]
    counts = {}
    for name, df in tables.items():
        if df.empty:
            continue
        docs = _records(df)
        coll = db[name]
        coll.delete_many({"session_key": {"$in": df["session_key"].dropna().unique().tolist()}}
                         if "session_key" in df else {})
        coll.insert_many(docs)
        if "session_key" in df:
            coll.create_index("session_key")
        counts[name] = len(docs)
    logger.info("MongoDB Atlas : %s", counts)
    return counts


def export_graph_to_neo4j(driver_summary: pd.DataFrame) -> int:
    """Crée le graphe Pilote / Écurie / Grand Prix à partir de `clean_driver_summary`."""
    uri = os.getenv("NEO4J_URI")
    if not uri:
        logger.info("NEO4J_URI non défini : export Neo4j ignoré.")
        return 0
    from neo4j import GraphDatabase

    query = """
    UNWIND $rows AS r
    MERGE (d:Pilote {acronyme: r.name_acronym}) SET d.nom = r.full_name, d.numero = r.driver_number
    MERGE (t:Ecurie {nom: r.team_name})
    MERGE (g:GrandPrix {session_key: r.session_key})
      SET g.pays = r.country_name, g.circuit = r.circuit_short_name, g.annee = r.year
    MERGE (d)-[:COURT_POUR {annee: r.year}]->(t)
    MERGE (d)-[p:A_PARTICIPE]->(g)
      SET p.position = r.final_position, p.points = r.points, p.arrets = r.n_pit_stops
    """
    cols = ["name_acronym", "full_name", "driver_number", "team_name", "session_key", "country_name",
            "circuit_short_name", "year", "final_position", "points", "n_pit_stops"]
    rows = _records(driver_summary[cols])
    driver = GraphDatabase.driver(uri, auth=(os.getenv("NEO4J_USER", "neo4j"), os.getenv("NEO4J_PASSWORD", "")))
    with driver.session() as session:
        session.run(query, rows=rows).consume()
    driver.close()
    logger.info("Neo4j Aura : %d relations pilote-GP", len(rows))
    return len(rows)
