"""Le scénario figé de la commande de verdict SANS règle désignée (corpus v3, spec 03).

Un jeu déterministe — identifiants de runs fixes, dates d'inscription fixes, les
lectures MLflow doublées — sur lequel `promotion.main` est lancée sans `--regle`,
donc avec la règle du corpus v2 (`config/promotion_corpus_v2.toml`, réelle,
inchangée). `produire` rend ce que la commande imprime, le fichier qu'elle écrit, et
le message de chacun de six refus. La sortie de référence
(`sorties_figees/verdict_sans_regle_designee.json`) a été produite par ce même
scénario avec le code d'AVANT la règle désignée ; le test la compare à l'octet.

Le commit de la mesure est celui du dépôt (HEAD, présent même dans un clone
superficiel) : il change à chaque commit, et s'écrit `<commit>` dans la sortie
figée. Rien d'autre n'y varie.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime

import psycopg
import pytest

from mesures_recherche import promotion

#: Le run de référence de la règle du v2, tel que le fichier le nomme.
REFERENCE = "28aa0e60e8014b078bf48f5c7c2ce78a"
#: Le run mesuré : un identifiant fixe, pour que la sortie ne varie pas.
MESURE = "00000000000040008000000000000008"
#: Un run sans commit, et un run mesuré avant que la règle n'existe.
SANS_COMMIT = "00000000000040008000000000000009"
TARDIF = "0000000000004000800000000000000a"
#: L'arbre vide de git : un état du dépôt où la règle n'existait pas.
ARBRE_VIDE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"
INSCRIT_LE = datetime(2026, 12, 10, 8, 0, tzinfo=UTC)


def _question(qid: str, mode: str, famille: str, reussie: bool, rang: int | None):
    return {
        "question_id": qid,
        "mode": mode,
        "famille": famille,
        "de_rang": True,
        "rang_premiere_attendue": rang,
        "metriques": {"hit_rate@10": 1.0 if reussie else 0.0},
    }


def resultat(reconnaissance: int, proposition: int, ndcg: float) -> dict:
    """59 questions de rang (23 en reconnaissance, 36 en proposition), dont tant de
    réussies à dix ; les autres, rangées à 30 ou hors des cinquante premiers."""
    qs = [
        _question(
            f"R{i:02}",
            "reconnaissance",
            ("F1", "F4", "F11")[i % 3],
            i < reconnaissance,
            1 + i % 10 if i < reconnaissance else (30 if i % 2 else None),
        )
        for i in range(23)
    ]
    qs += [
        _question(
            f"P{i:02}",
            "proposition",
            ("F2", "F3", "F5", "F6")[i % 4],
            i < proposition,
            1 + i % 10 if i < proposition else (30 if i % 3 else 80),
        )
        for i in range(36)
    ]
    return {
        "questions": qs,
        "agregats": [
            {
                "portee": "global",
                "perimetre": "toutes",
                "metrique": "ndcg",
                "k": 10,
                "valeur": ndcg,
            }
        ],
    }


#: Référence : 31 / 59, 21 / 23, 10 / 36 (les nombres de la règle) ; mesure : 33,
#: 22, 11 — promotion proposée, hypothèse de proposition démentie.
RESULTATS = {
    REFERENCE: resultat(21, 10, 0.31),
    MESURE: resultat(22, 11, 0.33),
    SANS_COMMIT: resultat(22, 11, 0.33),
    TARDIF: resultat(22, 11, 0.33),
}


def semer(dsn: str) -> tuple[int, int]:
    """Sur le banc : un corpus v2, un encodage du v2, les quatre lignes eval_runs,
    l'encodage du v1 en service. Rend (encodage du v1, encodage du v2)."""
    with psycopg.connect(dsn) as cx:
        (e1,) = cx.execute("SELECT encodage_id FROM bench.encodages").fetchone()
        cx.execute(
            "INSERT INTO bench.corpus (corpus_id, regle, chunking_id) SELECT 'v2',"
            " 'essai', chunking_id FROM bench.chunking_strategies"
            " WHERE name = 'char_1200_overlap_200'"
        )
        (e2,) = cx.execute(
            "INSERT INTO bench.encodages (corpus_id, modele, revision, dimension,"
            " precision_calcul, prefixe_document, prefixe_requete, outil,"
            " outil_version, image, image_digest, taille_lot, nb_fragments,"
            " termine_le) SELECT 'v2', modele, revision, dimension,"
            " precision_calcul, prefixe_document, prefixe_requete, outil,"
            " outil_version, image, image_digest, taille_lot, 0, %s"
            " FROM bench.encodages WHERE encodage_id = %s RETURNING encodage_id",
            (INSCRIT_LE, e1),
        ).fetchone()
        for run_id, corpus, encodage in (
            (REFERENCE, "v1", e1),
            (MESURE, "v2", e2),
            (SANS_COMMIT, "v2", e2),
            (TARDIF, "v2", e2),
        ):
            cx.execute(
                "INSERT INTO bench.eval_runs (run_id, corpus_id, encodage_id,"
                " inscrit_le, note) VALUES (%s, %s, %s, %s, 'scénario figé')",
                (uuid.UUID(run_id), corpus, encodage, INSCRIT_LE),
            )
        cx.execute(
            "INSERT INTO bench.promotions (decision, encodage_id, motif, decide_par)"
            " VALUES ('promu', %s, 'essai', 'essai')",
            (e1,),
        )
    return e1, e2


def produire(dsn: str, head: str, monkeypatch, tmp_path, capsys) -> dict:
    """La commande, sans `--regle` : sa sortie, son fichier, ses six refus."""
    _, e2 = semer(dsn)
    commits = {MESURE: head, REFERENCE: head, SANS_COMMIT: None, TARDIF: ARBRE_VIDE}
    resultats = dict(RESULTATS)
    monkeypatch.setenv("DATABASE_URL", dsn)
    monkeypatch.setattr(
        promotion,
        "parametres_du_run",
        lambda run_id, stockage=None: (
            {"commit": commits[run_id]} if commits.get(run_id) else {}
        ),
    )
    monkeypatch.setattr(
        promotion, "resultat_du_run", lambda run_id, stockage=None: resultats[run_id]
    )

    def lancer(run_id: str, nom: str) -> str:
        sortie = tmp_path / f"{nom}.json"
        assert promotion.main(["--run", run_id, "--sortie", str(sortie)]) == 0
        return sortie.read_text(encoding="utf-8")

    def refus(run_id: str) -> str:
        with pytest.raises(promotion.VerdictRefuse) as e:
            promotion.main(["--run", run_id, "--sortie", str(tmp_path / "r.json")])
        assert not (tmp_path / "r.json").exists()
        return str(e.value)

    capsys.readouterr()
    fichier = lancer(MESURE, "comparaison")
    sortie_standard = capsys.readouterr().out
    refuses = {
        "sans_ligne_eval_runs": refus("0000000000004000800000000000000b"),
        "autre_corpus": refus(REFERENCE),
        "sans_commit": refus(SANS_COMMIT),
        "regle_absente_au_commit": refus(TARDIF),
    }
    resultats[REFERENCE] = resultat(21, 9, 0.30)
    refuses["reference_qui_a_bouge"] = refus(MESURE)
    resultats[REFERENCE] = RESULTATS[REFERENCE]
    with psycopg.connect(dsn) as cx:
        (e1,) = cx.execute(
            "SELECT encodage_id FROM bench.v_encodage_en_service"
        ).fetchone()
        cx.execute(
            "INSERT INTO bench.promotions (decision, encodage_id,"
            " encodage_precedent_id, motif, decide_par)"
            " VALUES ('promu', %s, %s, 'essai', 'essai')",
            (e2, e1),
        )
    refuses["encodage_en_service"] = refus(MESURE)
    return {
        "sortie_standard": sortie_standard.replace(head, "<commit>"),
        "fichier": fichier.replace(head, "<commit>"),
        "refus": refuses,
    }


def lire_figee(chemin) -> dict:
    return json.loads(chemin.read_text(encoding="utf-8"))
