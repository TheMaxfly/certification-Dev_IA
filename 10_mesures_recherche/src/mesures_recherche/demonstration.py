"""Le contrôle de démonstration : le document visé remonte-t-il dans sa série ?

    uv run python -m mesures_recherche.demonstration --encodage <id> \\
        --questions config/<fichier>.toml --sortie demonstration.json

DISTINCT DE LA RÈGLE (corpus v3, spec 03). Le jeu gelé ne vise aucune critique de
libraire : ce contrôle dit, pour une à trois questions écrites avant la mesure, si la
critique visée remonte. Il ne change pas le verdict de la règle de promotion ; il
s'ajoute au rapport, et Max le lit avant de promouvoir. Il n'écrit rien en base
(session en lecture seule), rien dans MLflow, et n'entre pas dans le jeu gelé.

LES QUESTIONS, AVANT LA MESURE. Le fichier de questions est sous `config/`, suivi par
git et commité, sans modification depuis : sinon, refus. Chaque question porte son
texte et la clé du document attendu (`doc_key` du corpus de l'encodage). Une à trois
questions, pas plus.

LE CLASSEMENT EST CELUI DE LA MESURE 8, sans copie : son instance, sa table, sa
représentation et son périmètre (`config/mesures.toml`) ; les vecteurs de l'encodage
DÉSIGNÉ ; la question encodée une seule fois par le service confronté à la ligne de
l'encodage (`executer.encodeur_du_service`) ; le rang de la série par
`Semantique.scores` et `recherche.classer`. Le rang du document parmi les passages de
sa série vient de `recherche.passages` (score décroissant, puis `chunk_id` croissant).

UNE QUESTION EST TENUE si la série du document est dans les dix premières ET si un
fragment du document est parmi les trois premiers passages de sa série.

REFUS NOMMÉS, avant tout appel au service : un document absent du corpus ; un document
sans fragment rattaché à une série du catalogue (aucun fragment, ou un synopsis Kitsu
sans série). La sortie ne porte aucun texte — ni question, ni corpus : le rang de la
question dans le fichier, la clé du document, des identifiants, des rangs, des scores.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tomllib
from pathlib import Path

import numpy as np
import psycopg

from mesures_recherche import configuration, entites, executer, recherche
from mesures_recherche.jeu import Question

#: La mesure de la règle de promotion : celle dont on reprend le classement.
NUMERO = 8
#: Une question est tenue si la série est dans les SERIE_MAX premières et si un
#: fragment du document est parmi les PASSAGES_MAX premiers passages de sa série.
SERIE_MAX = 10
PASSAGES_MAX = 3
QUESTIONS_MAX = 3


class DemonstrationRefusee(RuntimeError):
    """Le contrôle ne rend pas de résultat : rien n'a été encodé."""


def lire_questions(chemin: Path) -> list[dict]:
    """Les questions du fichier : une à trois, chacune avec `texte` et `document`."""
    questions = tomllib.loads(chemin.read_text(encoding="utf-8")).get("question", [])
    if not 1 <= len(questions) <= QUESTIONS_MAX:
        raise DemonstrationRefusee(
            f"{chemin.name} : {len(questions)} question(s) — une à"
            f" {QUESTIONS_MAX} questions de démonstration"
        )
    for i, q in enumerate(questions, 1):
        if not (isinstance(q.get("texte"), str) and q["texte"].strip()):
            raise DemonstrationRefusee(f"question {i} : texte absent")
        if not (isinstance(q.get("document"), str) and q["document"]):
            raise DemonstrationRefusee(f"question {i} : document attendu absent")
    return questions


def charger_questions(chemin: Path) -> tuple[list[dict], dict]:
    """Le fichier, s'il est sous `config/`, suivi et commité sans modification ; ses
    questions, et sa provenance (chemin, empreinte, dernier commit)."""
    try:
        resolu = configuration.exiger_suivi(chemin, commite=True)
    except configuration.FichierRefuse as e:
        raise DemonstrationRefusee(f"questions refusées — {e}") from e
    racine = configuration.RACINE_DEPOT.resolve()
    relatif = resolu.relative_to(racine).as_posix()
    commit = subprocess.run(  # nosec B603 B607 — commande fixe, sans shell
        ["git", "log", "-1", "--format=%H", "--", relatif],
        cwd=racine,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    provenance = {
        "fichier": relatif,
        "empreinte": hashlib.sha256(resolu.read_bytes()).hexdigest(),
        "commit": commit,
    }
    return lire_questions(resolu), provenance


def ouvrir(dsn: str) -> psycopg.Connection:
    """La session du contrôle : en lecture seule dès la première requête."""
    return psycopg.connect(dsn, options="-c default_transaction_read_only=on")


def serie_du_document(cx, ents: entites.Entites, document: str) -> tuple[int, list]:
    """L'entité (une série) d'un document du corpus, et ses fragments ; sinon refus."""
    present = cx.execute(
        "SELECT 1 FROM bench.corpus_docs WHERE corpus_id = %s AND doc_key = %s",
        (ents.corpus_id, document),
    ).fetchone()
    if present is None:
        raise DemonstrationRefusee(
            f"le document {document} est absent du corpus {ents.corpus_id}"
        )
    fragments = [
        c
        for (c,) in cx.execute(
            "SELECT chunk_id FROM bench.corpus_chunks"
            " WHERE corpus_id = %s AND doc_key = %s ORDER BY chunk_id",
            (ents.corpus_id, document),
        )
    ]
    serie = None
    if fragments:
        (entite,) = set(ents.entite[ents.position(fragments)].tolist())
        serie = entite if ents.est_serie[entite] else None
    if serie is None:
        raise DemonstrationRefusee(
            f"le document {document} n'a aucun fragment rattaché à une série du"
            f" catalogue ({len(fragments)} fragment(s)) : il ne peut pas remonter"
            " parmi les passages d'une série"
        )
    return serie, fragments


def controler(dsn: str, encodage_id: int, chemin: Path) -> dict:
    questions, provenance = charger_questions(chemin)
    m = configuration.mesure(configuration.charger(), NUMERO)
    with ouvrir(dsn) as cx:
        e = executer.encodage_designe(cx, m["modele"], encodage_id)
        ents = entites.charger(cx, e["corpus_id"])
        cibles = [serie_du_document(cx, ents, q["document"]) for q in questions]
        encoder, service = executer.encodeur_du_service(
            executer.Designation(m["instance"], e)
        )
        vecteurs: dict[str, np.ndarray] = {}

        def une_fois(texte: str) -> np.ndarray:
            if texte not in vecteurs:
                vecteurs[texte] = np.asarray(encoder(texte), dtype=np.float64)
            return vecteurs[texte]

        s = recherche.Semantique.charger(
            cx,
            ents,
            m["table"],
            une_fois,
            representation=configuration.representation(m),
            encodage_id=e["encodage_id"],
        )
        resultats = []
        for rang, (q, (serie, fragments)) in enumerate(
            zip(questions, cibles, strict=True), 1
        ):
            question = Question(f"D{rang}", q["texte"], "demonstration", "-", "-")
            scores = s.scores(question)
            classement = recherche.classer(ents, scores, configuration.perimetre(m))
            scores_fragments = s.matrice @ une_fois(q["texte"])
            passages = recherche.passages(ents, scores_fragments, serie)
            dans_serie = np.flatnonzero(np.isin(passages, fragments))
            rang_serie = classement.rang(serie)
            rang_document = int(dans_serie[0]) + 1
            resultats.append(
                {
                    "rang": rang,
                    "document": q["document"],
                    "series_id": int(ents.identifiant[serie]),
                    "rang_serie": rang_serie,
                    "score_serie": float(scores[serie]),
                    "rang_document_dans_serie": rang_document,
                    "score_document": float(
                        scores_fragments[ents.position(fragments)].max()
                    ),
                    "passages_de_la_serie": len(passages),
                    "tenue": rang_serie <= SERIE_MAX and rang_document <= PASSAGES_MAX,
                }
            )
    return {
        "mesure": NUMERO,
        "encodage_id": e["encodage_id"],
        "corpus_id": e["corpus_id"],
        "questions": provenance,
        "service": service,
        "seuils": {"serie": SERIE_MAX, "passages": PASSAGES_MAX},
        "resultats": resultats,
        "tenues": sum(r["tenue"] for r in resultats),
        "sur": len(resultats),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--encodage", type=int, required=True)
    parser.add_argument(
        "--questions",
        type=Path,
        required=True,
        help="fichier de questions, sous config/, suivi par git et commité",
    )
    parser.add_argument("--sortie", type=Path, required=True)
    args = parser.parse_args(argv)
    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        raise SystemExit("DATABASE_URL absente")
    r = controler(dsn, args.encodage, args.questions)
    args.sortie.parent.mkdir(parents=True, exist_ok=True)
    args.sortie.write_text(json.dumps(r, ensure_ascii=False, indent=1), "utf-8")
    print(
        json.dumps(
            {
                "tenues": r["tenues"],
                "sur": r["sur"],
                "questions": [
                    {k: x[k] for k in ("rang", "document", "tenue")}
                    for x in r["resultats"]
                ],
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
