"""L'égalité avec le banc : ce qui est servi est ce qui a été mesuré (étape 2, 03, B).

Les 69 questions du jeu gelé v2, rejouées par l'API avec les valeurs par défaut :
les dix premières séries de chaque question égales, dans l'ordre, au `top` de
`resultat.json` du run de référence de l'encodage en service. Encodage 3 : le run
a3b7f0e025e4476ea4b60e7d0498876b (mesure 8, corpus v2), son empreinte, en dur. Un autre
encodage (corpus v3) : le run que l'appelant donne par `API_MODELE_EGALITE_RUN`, dont la
pièce doit désigner l'encodage et le corpus que l'API sert et la mesure 8 au catalogue
(`egalite_reference.py`) ; sans run donné, une condition manquante. Puis les mêmes
questions hors catalogue : le réglage doit changer au moins un classement (le banc n'a
pas de run « tout le corpus » sur le v2 : pas d'égalité à vérifier de ce côté).

Demande la base réelle et l'instance EmbeddingGemma : joué par l'étape
« équivalence de l'API » de `make verify-poste` (seconde exception de
CONTRIBUTING.md : sous `modele_api`, en lecture seule), qui pose
`API_MODELE_EGALITE_DSN` pour ce seul test ; sauté partout ailleurs (plafond 1 dans
`verification/sauts_attendus.tsv`). L'étape pose aussi `API_MODELE_EGALITE_EXIGEE=1` :
alors une condition manquante est un échec, jamais un saut.

Le jeu n'est lu que par ce test, depuis ses fichiers versionnés, empreinte vérifiée ;
aucun réglage n'en dépend. Les sorties ne portent que des identifiants et des nombres :
parmi eux, les fragments de chaque passage rendu, que l'étape « état d'apimanga »
relit sous `verif_ro` pour y chercher les pseudonymes (règle 3.1 de l'étape 1).
"""

from __future__ import annotations

import csv
import json
import os
import secrets
import statistics
import time
from dataclasses import replace
from pathlib import Path
from typing import NoReturn

import egalite_reference as egalite
import pytest
from conftest import RACINE_DEPOT
from fastapi.testclient import TestClient

from api_modele import banc, memoire
from api_modele.application import creer_application
from api_modele.configuration import charger

#: Le magasin MLflow du module 10 : les pièces des runs (celui de la chaîne aussi).
PIECES = RACINE_DEPOT / "10_mesures_recherche" / "mlflow" / "pieces"
JEU = RACINE_DEPOT / "database" / "donnees" / "jeu_evaluation" / "v2"
EMPREINTE_JEU = "31712b0d0b0cbd318ef228da105673af0cba2db431a72462f7635b2f6ec78b30"


def manque(raison: str) -> NoReturn:
    if os.environ.get("API_MODELE_EGALITE_EXIGEE") == "1":
        pytest.fail(f"égalité avec le banc exigée, mais {raison}")
    pytest.skip(f"égalité avec le banc : {raison} (étape de make verify-poste)")


def test_egalite_avec_le_banc_sur_les_69_questions():
    dsn = os.environ.get("API_MODELE_EGALITE_DSN")
    if not dsn:
        manque("API_MODELE_EGALITE_DSN n'est pas posée")
    assert dsn is not None
    # Les entrées, vérifiées avant toute comparaison : le run et sa pièce (son
    # empreinte pour l'encodage 3), puis le jeu.
    try:
        ref = egalite.reference(os.environ.get("API_MODELE_EGALITE_RUN"), PIECES)
        reference = egalite.lire_piece(ref)
    except egalite.Manque as exc:
        manque(str(exc))
    except egalite.Refus as exc:
        pytest.fail(f"refus de comparer : {exc}")
    assert banc.module("jeu").empreinte_fichiers(JEU) == EMPREINTE_JEU
    assert reference["jeu_empreinte"] == EMPREINTE_JEU
    with (JEU / "questions.csv").open(encoding="utf-8", newline="") as f:
        questions = {q["question_id"]: q["texte"] for q in csv.DictReader(f)}
    attendus = {
        q["question_id"]: [cle for cle, _ in q["top"]] for q in reference["questions"]
    }
    scores_banc = {q["question_id"]: dict(q["top"]) for q in reference["questions"]}
    assert len(questions) == 69
    assert set(questions) == set(attendus)

    cle = secrets.token_urlsafe(32)
    environ = {
        "API_MODELE_CLES": f"egalite:{cle}",
        "API_MODELE_DSN": dsn,
        # Le profil actif exige sa clé au démarrage ; la recherche n'appelle aucun
        # fournisseur : une valeur factice, comme dans conftest.py.
        "MISTRAL_API_KEY": "factice",
    }
    reglages = replace(charger(environ), debit_par_minute=100_000)
    entetes = {"X-API-Key": cle}
    differentes: list[str] = []
    durees_ms: list[float] = []
    ecart_score = 0.0
    hors_catalogue_differents = 0
    fragments_rendus: set[int] = set()
    with TestClient(creer_application(reglages, environ=environ)) as api:
        info = api.get("/v1/info", headers=entetes).json()
        try:
            egalite.confronter(ref, reference, info["encodage_id"], info["corpus_id"])
        except egalite.Manque as exc:
            manque(str(exc))
        except egalite.Refus as exc:
            pytest.fail(f"refus de comparer : {exc}")
        rss_apres_demarrage = memoire.rss_octets()
        for qid, texte in sorted(questions.items()):
            debut = time.perf_counter()
            r = api.post("/v1/recherche", json={"question": texte}, headers=entetes)
            durees_ms.append((time.perf_counter() - debut) * 1000)
            assert r.status_code == 200, (qid, r.json()["code"])
            series = r.json()["series"]
            fragments_rendus.update(
                p["fragment_id"] for s in series for p in s["passages"]
            )
            obtenu = [s["entite"] for s in series]
            if obtenu != attendus[qid]:
                differentes.append(qid)
            for s in series:
                if s["entite"] in scores_banc[qid]:
                    ecart = abs(s["score"] - scores_banc[qid][s["entite"]])
                    ecart_score = max(ecart_score, ecart)
            toutes = api.post(
                "/v1/recherche",
                json={"question": texte, "catalogue_seul": False},
                headers=entetes,
            )
            assert toutes.status_code == 200, (qid, toutes.json()["code"])
            series_toutes = toutes.json()["series"]
            fragments_rendus.update(
                p["fragment_id"] for s in series_toutes for p in s["passages"]
            )
            if [s["entite"] for s in series_toutes] != obtenu:
                hors_catalogue_differents += 1
        pic = memoire.pic_octets()

    bilan = {
        "run_de_reference": ref.run,
        "questions": len(questions),
        "egales": len(questions) - len(differentes),
        "differentes": differentes,
        "ecart_de_score_maximal": ecart_score,
        "hors_catalogue_classements_differents": hors_catalogue_differents,
        "duree_ms_mediane": round(statistics.median(durees_ms), 1),
        "duree_ms_p95": round(statistics.quantiles(durees_ms, n=20)[18], 1),
        "memoire_residente_apres_demarrage_octets": rss_apres_demarrage,
        "memoire_pic_octets": pic,
        "passages": {
            "corpus_id": info["corpus_id"],
            "encodage_id": info["encodage_id"],
            "fragments": sorted(fragments_rendus),
        },
    }
    sortie = os.environ.get("API_MODELE_EGALITE_SORTIE")
    if sortie:
        Path(sortie).write_text(json.dumps(bilan, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in bilan.items() if k != "passages"}))

    assert differentes == [], f"{len(differentes)} question(s) : {differentes}"
    assert hors_catalogue_differents >= 1
