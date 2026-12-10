"""Le contrôle de démonstration (corpus v3, spec 03) — base jetable, service doublé.

Un mini-corpus v3 encodé par une instance EmbeddingGemma simulée (768 dimensions) :
douze séries, une critique de libraire de la série 2. Chaque question « vise » un axe
du vecteur ; les composantes des fragments sur cet axe sont leurs scores, posés ici à
la main, à l'échelle ½ : la table veut des vecteurs de norme 1, le complément va sur
le dernier axe, qu'aucune question ne vise. Les fichiers de questions vivent dans un
dépôt git jetable (`tmp_path`), pris pour le dépôt le temps du test : aucun fichier
n'est écrit dans le dépôt.
Textes factices et neutres.
"""

from __future__ import annotations

import json
import math
import subprocess
from pathlib import Path

import numpy as np
import psycopg
import pytest

from mesures_recherche import configuration, demonstration, executer, recherche

DIM = 768
#: Les scores posés sont multipliés par ECHELLE dans les vecteurs (norme ≤ 1).
ECHELLE = 0.5
EXEMPLE = configuration.RACINE_MODULE / "config" / "demonstration_exemple.toml"

#: chunk_id : (doc_key, scores posés sur les axes 0 à 3). La série 2 a trois sources de
#: passages : sa critique `ms_review:2`, une autre critique (`ms_review:20`) et la
#: critique de libraire (`critique_libraire:1`).
FRAGMENTS = {
    **{
        100 + sid: (f"ms_review:{sid}", (0.1, 0.9 - 0.01 * sid, 0.1, 0.1))
        for sid in range(1, 13)
        if sid != 2
    },
    102: ("ms_review:2", (0.1, 0.05, 0.1, 0.1)),
    201: ("ms_review:20", (0.9, 0.1, 0.9, 0.5)),
    202: ("ms_review:20", (0.3, 0.1, 0.85, 0.5)),
    203: ("ms_review:20", (0.2, 0.1, 0.8, 0.5)),
    301: ("critique_libraire:1", (0.95, 0.2, 0.7, 0.5)),
    302: ("critique_libraire:1", (0.5, 0.15, 0.1, 0.5)),
    401: ("kitsu:900", (0.0, 0.0, 0.0, 0.0)),
}
DOCUMENTS = {
    **{f"ms_review:{sid}": ("ms_review", sid, None) for sid in range(1, 13)},
    "ms_review:20": ("ms_review", 2, None),
    "critique_libraire:1": ("critique_libraire", 2, None),
    "critique_libraire:2": ("critique_libraire", 3, None),  # sans fragment
    "kitsu:900": ("kitsu_synopsis", None, 900),  # rattaché à aucune série
}
#: Le texte d'une question → l'axe qu'elle vise.
AXES = {
    "une question factice tenue": 0,
    "une question factice dont la série est loin": 1,
    "une question factice dont le document est loin": 2,
    "une question factice à égalité": 3,
}
LIBRAIRE = "critique_libraire:1"


def vecteur(scores) -> str:
    """Les scores à l'échelle sur les premiers axes, le complément sur le dernier."""
    v = [0.0] * DIM
    v[: len(scores)] = [ECHELLE * s for s in scores]
    v[-1] = math.sqrt(1 - sum(x * x for x in v))
    return "[" + ",".join(map(str, v)) + "]"


@pytest.fixture
def corpus(base) -> tuple[str, int]:
    """Le corpus v3 encodé (encodage EmbeddingGemma terminé) ; rend (dsn, encodage)."""
    with psycopg.connect(base) as cx:
        for sid in range(1, 13):
            cx.execute(
                "INSERT INTO manga.ms_series_enriched (series_id, series_title)"
                " VALUES (%s, %s)",
                (sid, f"Série {sid}"),
            )
        cx.execute(
            "INSERT INTO bench.corpus (corpus_id, regle, chunking_id) SELECT 'v3',"
            " 'essai', chunking_id FROM bench.chunking_strategies"
            " WHERE name = 'char_1200_overlap_200'"
        )
        for doc_key, (source, sid, kid) in DOCUMENTS.items():
            cx.execute(
                "INSERT INTO bench.corpus_docs (corpus_id, doc_key, source,"
                " series_id, kitsu_id, doc_text)"
                " VALUES ('v3', %s, %s, %s, %s, 'texte factice')",
                (doc_key, source, sid, kid),
            )
        for chunk_id, (doc_key, _) in sorted(FRAGMENTS.items()):
            cx.execute(
                "INSERT INTO bench.corpus_chunks (corpus_id, chunk_id, doc_key,"
                " chunk_index, chunk_text) VALUES ('v3', %s, %s, %s, 'texte')",
                (chunk_id, doc_key, chunk_id % 100),
            )
        (eid,) = cx.execute(
            "INSERT INTO bench.encodages (corpus_id, modele, revision, dimension,"
            " precision_calcul, prefixe_document, prefixe_requete, outil,"
            " outil_version, image, image_digest, taille_lot, nb_fragments,"
            " termine_le) VALUES ('v3', 'google/embeddinggemma-300m', %s, 768,"
            " 'float32', 'title: none | text: ', 'task: search result | query: ',"
            " 'text-embeddings-inference', '1.9.4', 'img', %s, 16, %s, now())"
            " RETURNING encodage_id",
            ("c" * 40, "sha256:" + "d" * 64, len(FRAGMENTS)),
        ).fetchone()
        for chunk_id, (_, scores) in FRAGMENTS.items():
            cx.execute(
                "INSERT INTO bench.vecteurs_embeddinggemma (chunk_id, corpus_id,"
                " encodage_id, embedding) VALUES (%s, 'v3', %s, %s)",
                (chunk_id, eid, vecteur(scores)),
            )
    return base, eid


@pytest.fixture
def service(monkeypatch):
    """L'instance du service, doublée : la question → l'axe qu'elle vise ; compte
    les encodages."""
    appels = []

    def fabrique(designation):
        def encoder(texte):
            appels.append(texte)
            v = np.zeros(DIM)
            v[AXES[texte]] = 1.0
            return v

        return encoder, {"service_version": "doublure"}

    monkeypatch.setattr(executer, "encodeur_du_service", fabrique)
    return appels


@pytest.fixture
def depot(tmp_path, monkeypatch) -> Path:
    """Un dépôt git jetable, pris pour le dépôt (son `config/` pour celui du module)."""
    racine = tmp_path / "depot"
    (racine / "config").mkdir(parents=True)
    for args in (
        ["init", "-q"],
        ["config", "user.email", "essai@example.invalid"],
        ["config", "user.name", "essai"],
    ):
        subprocess.run(["git", *args], cwd=racine, check=True)
    monkeypatch.setattr(configuration, "RACINE_MODULE", racine)
    monkeypatch.setattr(configuration, "RACINE_DEPOT", racine)
    return racine


def questions(depot: Path, *paires, commiter: bool = True) -> Path:
    fichier = depot / "config" / "questions.toml"
    fichier.write_text(
        "".join(
            f'[[question]]\ntexte = "{texte}"\ndocument = "{doc}"\n\n'
            for texte, doc in paires
        ),
        encoding="utf-8",
    )
    if commiter:
        subprocess.run(["git", "add", str(fichier)], cwd=depot, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "q"], cwd=depot, check=True)
    return fichier


def controler(corpus, fichier):
    dsn, eid = corpus
    return demonstration.controler(dsn, eid, fichier)


# --------------------------------------------------------------------------- #
#  Tenue, ou non
# --------------------------------------------------------------------------- #


def test_une_question_tenue(corpus, service, depot):
    r = controler(corpus, questions(depot, ("une question factice tenue", LIBRAIRE)))
    (q,) = r["resultats"]
    assert (q["rang_serie"], q["rang_document_dans_serie"], q["tenue"]) == (1, 1, True)
    assert (q["rang"], q["document"], q["series_id"]) == (1, LIBRAIRE, 2)
    assert q["score_serie"] == pytest.approx(0.95 * ECHELLE)
    assert q["score_document"] == pytest.approx(0.95 * ECHELLE)
    assert q["passages_de_la_serie"] == 6
    assert (r["mesure"], r["encodage_id"], r["corpus_id"]) == (8, corpus[1], "v3")
    assert (r["tenues"], r["sur"]) == (1, 1)


def test_une_serie_hors_des_dix_premieres(corpus, service, depot):
    fichier = questions(
        depot, ("une question factice dont la série est loin", LIBRAIRE)
    )
    (q,) = controler(corpus, fichier)["resultats"]
    assert (q["rang_serie"], q["rang_document_dans_serie"], q["tenue"]) == (
        12,
        1,
        False,
    )


def test_un_document_hors_des_trois_premiers_passages(corpus, service, depot):
    fichier = questions(
        depot, ("une question factice dont le document est loin", LIBRAIRE)
    )
    (q,) = controler(corpus, fichier)["resultats"]
    assert (q["rang_serie"], q["rang_document_dans_serie"], q["tenue"]) == (
        1,
        4,
        False,
    )


def test_a_egalite_de_score_le_plus_petit_chunk_id_passe_devant(corpus, service, depot):
    """Cinq fragments de la série à 0,5 : les trois de `ms_review:20` (201 à 203)
    passent devant ceux du libraire (301, 302)."""
    fichier = questions(depot, ("une question factice à égalité", LIBRAIRE))
    (q,) = controler(corpus, fichier)["resultats"]
    assert (q["rang_document_dans_serie"], q["tenue"]) == (4, False)


def test_les_passages_d_une_serie(corpus):
    dsn, _ = corpus
    from mesures_recherche import entites

    with psycopg.connect(dsn) as cx:
        ents = entites.charger(cx, "v3")
    scores = np.zeros(len(ents.chunk_ids))
    pos = ents.position([102, 201, 202, 203, 301, 302])
    scores[pos] = [0.1, 0.5, 0.9, 0.5, 0.5, 0.2]
    serie = ents.index_serie[2]
    assert recherche.passages(ents, scores, serie).tolist() == [
        202,
        201,
        203,
        301,
        302,
        102,
    ]


def test_une_question_encodee_une_seule_fois(corpus, service, depot):
    controler(corpus, questions(depot, ("une question factice tenue", LIBRAIRE)))
    assert service == ["une question factice tenue"]


# --------------------------------------------------------------------------- #
#  Les refus
# --------------------------------------------------------------------------- #


def test_un_document_absent_du_corpus_est_refuse(corpus, service, depot):
    fichier = questions(depot, ("une question factice tenue", "critique_libraire:99"))
    with pytest.raises(demonstration.DemonstrationRefusee, match="absent du corpus"):
        controler(corpus, fichier)
    assert service == [], "refusé avant tout appel au service"


@pytest.mark.parametrize("document", ["critique_libraire:2", "kitsu:900"])
def test_un_document_sans_fragment_de_serie_est_refuse(
    corpus, service, depot, document
):
    fichier = questions(depot, ("une question factice tenue", document))
    with pytest.raises(demonstration.DemonstrationRefusee, match="aucun fragment"):
        controler(corpus, fichier)
    assert service == []


@pytest.mark.parametrize(
    "contenu, motif",
    [
        ('[[question]]\ndocument = "critique_libraire:1"\n', "texte absent"),
        ('[[question]]\ntexte = "une question factice tenue"\n', "document attendu"),
    ],
)
def test_une_question_incomplete_est_refusee(depot, contenu, motif):
    """Refusée à la lecture du fichier, avant toute connexion à la base."""
    fichier = depot / "config" / "questions.toml"
    fichier.write_text(contenu, encoding="utf-8")
    subprocess.run(["git", "add", str(fichier)], cwd=depot, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "q"], cwd=depot, check=True)
    with pytest.raises(demonstration.DemonstrationRefusee, match=motif):
        demonstration.controler("postgresql://essai.invalid/essai", 1, fichier)


def test_un_fichier_de_questions_non_commite_est_refuse(corpus, service, depot):
    fichier = questions(depot, ("une question factice tenue", LIBRAIRE), commiter=False)
    with pytest.raises(demonstration.DemonstrationRefusee, match="non suivi par git"):
        controler(corpus, fichier)


def test_un_fichier_de_questions_modifie_depuis_son_commit_est_refuse(
    corpus, service, depot
):
    fichier = questions(depot, ("une question factice tenue", LIBRAIRE))
    fichier.write_text(fichier.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    with pytest.raises(demonstration.DemonstrationRefusee, match="modifié depuis"):
        controler(corpus, fichier)


def test_un_fichier_hors_du_dossier_de_configuration_est_refuse(
    corpus, service, depot, tmp_path
):
    hors = tmp_path / "questions.toml"
    hors.write_text('[[question]]\ntexte = "x"\ndocument = "y"\n', encoding="utf-8")
    with pytest.raises(demonstration.DemonstrationRefusee, match="hors du dossier"):
        controler(corpus, hors)


@pytest.mark.parametrize("nombre", [0, 4])
def test_une_a_trois_questions(corpus, service, depot, nombre):
    fichier = questions(depot, *[("une question factice tenue", LIBRAIRE)] * nombre)
    with pytest.raises(demonstration.DemonstrationRefusee, match="une à 3"):
        controler(corpus, fichier)


def test_trois_questions_passent(corpus, service, depot):
    fichier = questions(
        depot,
        ("une question factice tenue", LIBRAIRE),
        ("une question factice dont la série est loin", LIBRAIRE),
        ("une question factice dont le document est loin", LIBRAIRE),
    )
    r = controler(corpus, fichier)
    assert [q["rang"] for q in r["resultats"]] == [1, 2, 3]
    assert (r["tenues"], r["sur"]) == (1, 3)


# --------------------------------------------------------------------------- #
#  Rien en base, aucun texte dans la sortie
# --------------------------------------------------------------------------- #


def test_la_session_est_en_lecture_seule(corpus):
    dsn, _ = corpus
    with demonstration.ouvrir(dsn) as cx:
        assert cx.execute("SHOW default_transaction_read_only").fetchone() == ("on",)
        with pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
            cx.execute("CREATE TEMP TABLE essai (x int)")


def test_la_commande_n_ecrit_rien_en_base_et_aucun_texte(
    corpus, service, depot, monkeypatch, tmp_path, capsys
):
    dsn, eid = corpus
    tables = (
        "bench.corpus_docs",
        "bench.corpus_chunks",
        "bench.encodages",
        "bench.vecteurs_embeddinggemma",
        "bench.eval_runs",
        "bench.promotions",
    )

    def etat():
        with psycopg.connect(dsn) as cx:
            return [cx.execute(f"SELECT count(*) FROM {t}").fetchone() for t in tables]

    avant = etat()
    fichier = questions(depot, ("une question factice tenue", LIBRAIRE))
    sortie = tmp_path / "demonstration.json"
    monkeypatch.setenv("DATABASE_URL", dsn)
    assert (
        demonstration.main(
            [
                "--encodage",
                str(eid),
                "--questions",
                str(fichier),
                "--sortie",
                str(sortie),
            ]
        )
        == 0
    )
    assert etat() == avant
    ecrit = sortie.read_text(encoding="utf-8")
    affiche = capsys.readouterr().out
    for texte in (*AXES, "texte factice"):
        assert texte not in ecrit and texte not in affiche
    r = json.loads(ecrit)
    commit = subprocess.run(
        ["git", "log", "-1", "--format=%H"],
        cwd=depot,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    assert r["questions"]["fichier"] == "config/questions.toml"
    assert r["questions"]["commit"] == commit
    assert json.loads(affiche) == {
        "tenues": 1,
        "sur": 1,
        "questions": [{"rang": 1, "document": LIBRAIRE, "tenue": True}],
    }


def test_le_fichier_d_exemple():
    """Le fichier d'exemple du dépôt : une à trois questions factices, chacune avec
    son document attendu."""
    qs = demonstration.lire_questions(EXEMPLE)
    assert 1 <= len(qs) <= 3
    assert all(q["document"].startswith("critique_libraire:") for q in qs)
