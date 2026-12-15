"""Un passage de critique de libraire (corpus v3) : servi sous le type `critique`.

Le jeu du libraire de `conftest.py` : le jeu d'essai, plus une critique de libraire de
la série 1 en deux fragments (705 commence par l'en-tête, 706 non), signée d'un nom
factice homonyme d'un membre factice. Textes neutres, inventés.
"""

from __future__ import annotations

import json
import logging
from dataclasses import replace

import psycopg
import pytest
from conftest import (
    AUTEURS,
    CLES_FACTICES,
    DOCUMENT_LIBRAIRE,
    ENTETE_LIBRAIRE,
    FRAGMENTS,
    FRAGMENTS_LIBRAIRE,
    LIBRAIRE,
    QUESTION,
    QUESTION_LIBRAIRE,
    TEXTES_LIBRAIRE,
    DoublureFournisseur,
    dsn_du_role,
    entetes,
    environnement,
    garnir,
    promouvoir,
    reglages_factices,
)
from fastapi.testclient import TestClient
from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
    InMemorySpanExporter,
)
from test_traces_route import SECRETE, cle_publique, etapes, par_nom

from api_modele import base, pseudonymes, traces
from api_modele import reponse as route
from api_modele.application import creer_application
from api_modele.configuration import ReglagesTraces, charger
from api_modele.demarrage import DemarrageRefuse
from api_modele.modeles import Passage
from api_modele.recherche import TYPES_DOCUMENT

#: Une sortie du modèle qui cite le second fragment de la critique de libraire.
SORTIE_LIBRAIRE = json.dumps(
    {
        "refus": False,
        "motif_refus": None,
        "reponse": "Une suite qui tient ses promesses [S:1].",
        "series_citees": [{"serie_id": 1, "fragment_ids": [706]}],
    }
)


def rechercher(api: TestClient) -> dict:
    r = api.post(
        "/v1/recherche",
        json={"question": QUESTION_LIBRAIRE, "passages_par_serie": 2},
        headers=entetes(),
    )
    assert r.status_code == 200, r.json()
    return r.json()


# --------------------------------------------------------------------------- #
#  La source et le type
# --------------------------------------------------------------------------- #
def test_un_passage_de_libraire_est_servi_sous_le_type_critique(api_libraire):
    (serie, *_) = rechercher(api_libraire)["series"]

    assert serie["serie_id"] == 1
    assert [p["fragment_id"] for p in serie["passages"]] == [706, 705]
    assert {p["type_document"] for p in serie["passages"]} == {"critique"}
    assert {p["doc_key"] for p in serie["passages"]} == {DOCUMENT_LIBRAIRE}


def test_une_reponse_stricte_cite_un_passage_de_libraire(api_libraire, doublures):
    DoublureFournisseur.contenu = SORTIE_LIBRAIRE

    r = api_libraire.post(
        "/v1/reponse",
        json={"question": QUESTION_LIBRAIRE, "nombre_series": 1},
        headers=entetes(),
    )

    assert r.status_code == 200, r.json()
    (citee,) = r.json()["series_citees"]
    assert citee["fragment_ids"] == [706]
    (serie,) = [s for s in r.json()["series"] if s["serie_id"] == 1]
    assert {p["type_document"] for p in serie["passages"]} == {"critique"}


def test_le_mode_enrichi_tient_avec_un_passage_de_libraire(api_libraire, doublures):
    DoublureFournisseur.contenu = json.dumps(
        json.loads(SORTIE_LIBRAIRE) | {"complement": "", "complement_titres": []}
    )

    r = api_libraire.post(
        "/v1/reponse",
        json={"question": QUESTION_LIBRAIRE, "nombre_series": 1, "mode": "enrichi"},
        headers=entetes(),
    )

    assert r.status_code == 200, r.json()


def test_les_sources_du_corpus_sont_lues_et_toutes_servies(base_libraire, pgpass):
    with psycopg.connect(dsn_du_role(base_libraire.dsn_admin)) as cx:
        sources = base.lire_sources(cx, "v7")
        autre = base.lire_sources(cx, "v_absent")

    assert sources == {"ms_review", "kitsu_synopsis", "critique_libraire"}
    assert sources <= TYPES_DOCUMENT.keys()
    assert autre == set()


# --------------------------------------------------------------------------- #
#  Une source inconnue : refus de démarrage nommé
# --------------------------------------------------------------------------- #
def test_une_source_inconnue_refuse_le_demarrage_en_la_nommant(
    base, pgpass, service_doublure, doublures, tmp_path
):
    encodage_id = garnir(base, service_doublure.instance, libraire="source_inventee")
    with psycopg.connect(base) as cx:
        promouvoir(cx, encodage_id)
    env = environnement(dsn_du_role(base)) | CLES_FACTICES
    reglages = replace(
        charger(env, reglages_factices(tmp_path, doublures)), pool_attente_s=2.0
    )
    application = creer_application(
        reglages, instance=service_doublure.instance, environ=env
    )

    with pytest.raises(DemarrageRefuse) as refus, TestClient(application):
        pass

    message = str(refus.value)
    assert "source(s) sans type au contrat : source_inventee" in message
    assert "critique_libraire" in message  # les sources servies, nommées
    assert "sans entité" not in message  # pas le refus indirect du classement


# --------------------------------------------------------------------------- #
#  Journal et métriques : ni texte, ni nom de libraire
# --------------------------------------------------------------------------- #
def test_ni_journal_ni_metriques_ne_portent_le_texte_ni_le_nom_du_libraire(
    api_libraire, doublures, caplog
):
    DoublureFournisseur.contenu = SORTIE_LIBRAIRE
    with caplog.at_level(logging.INFO, logger="api_modele"):
        rechercher(api_libraire)
        r = api_libraire.post(
            "/v1/reponse",
            json={"question": QUESTION_LIBRAIRE, "nombre_series": 1},
            headers=entetes(),
        )
        assert r.status_code == 200, r.json()
    metriques = api_libraire.get("/metrics").text
    journal = str([r.__dict__ for r in caplog.records])

    for porte in (journal, metriques):
        assert LIBRAIRE not in porte
        for texte in TEXTES_LIBRAIRE:
            assert texte not in porte


# --------------------------------------------------------------------------- #
#  La signature suit le fragment (P1)
# --------------------------------------------------------------------------- #
def passages_par_fragment(api: TestClient, question: str) -> dict[int, dict]:
    """Tous les passages que la question atteint, catalogue ou non."""
    r = api.post(
        "/v1/recherche",
        json={
            "question": question,
            "nombre_series": 10,
            "passages_par_serie": 5,
            "catalogue_seul": False,
        },
        headers=entetes(),
    )
    assert r.status_code == 200, r.json()
    return {p["fragment_id"]: p for s in r.json()["series"] for p in s["passages"]}


def test_le_premier_fragment_ne_porte_l_entete_qu_une_fois(api_libraire):
    premier = passages_par_fragment(api_libraire, QUESTION_LIBRAIRE)[705]

    assert premier["extrait"] == FRAGMENTS_LIBRAIRE[705][1]
    assert premier["extrait"].count(ENTETE_LIBRAIRE) == 1


def test_un_fragment_suivant_porte_l_entete_devant_son_extrait(api_libraire, doublures):
    suivant = passages_par_fragment(api_libraire, QUESTION_LIBRAIRE)[706]
    DoublureFournisseur.contenu = SORTIE_LIBRAIRE
    r = api_libraire.post(
        "/v1/reponse",
        json={"question": QUESTION_LIBRAIRE, "nombre_series": 1},
        headers=entetes(),
    )
    assert r.status_code == 200, r.json()
    (recu,) = [x for x in doublures.recus() if x["corps"]]
    contexte = recu["corps"]["messages"][-1]["content"]

    attendu = f"{ENTETE_LIBRAIRE}\n{TEXTES_LIBRAIRE[1]}"
    assert suivant["extrait"] == attendu
    assert f"[F:706]\n{attendu}" in contexte  # ce que reçoit le modèle de langage


def test_le_texte_du_fragment_est_rendu_inchange(api_libraire, base_libraire):
    passages = passages_par_fragment(api_libraire, QUESTION_LIBRAIRE)
    with psycopg.connect(base_libraire.dsn_admin) as cx:
        textes = dict(
            cx.execute(
                "SELECT chunk_id, chunk_text FROM bench.corpus_chunks"
                " WHERE corpus_id = 'v7' AND chunk_id IN (705, 706)"
            ).fetchall()
        )

    assert textes == {k: v for k, (_, v) in FRAGMENTS_LIBRAIRE.items()}
    for chunk_id, texte in textes.items():
        assert passages[chunk_id]["extrait"].endswith(texte)


def test_un_passage_d_une_autre_source_n_est_jamais_prefixe(api_libraire):
    passages = passages_par_fragment(api_libraire, QUESTION)

    autres = {k: p for k, p in passages.items() if p["doc_key"] != DOCUMENT_LIBRAIRE}
    assert {k: p["extrait"] for k, p in autres.items()} == {
        k: texte for k, (_, texte) in FRAGMENTS.items()
    }


def test_les_signatures_sont_lues_ou_la_construction_les_a_posees(
    base_libraire, pgpass
):
    with psycopg.connect(dsn_du_role(base_libraire.dsn_admin)) as cx:
        signatures = base.lire_signatures(cx, "v7")

    assert signatures == {
        DOCUMENT_LIBRAIRE: base.Signature(ENTETE_LIBRAIRE, LIBRAIRE),
    }


def test_la_trace_porte_la_signature_avec_le_texte_de_son_passage_seulement(
    base_libraire, pgpass, service_doublure, doublures, horloge, tmp_path
):
    env = (
        environnement(dsn_du_role(base_libraire.dsn_admin))
        | CLES_FACTICES
        | {"LANGFUSE_PUBLIC_KEY": cle_publique(), "LANGFUSE_SECRET_KEY": SECRETE}
    )
    reglages = replace(
        charger(env, reglages_factices(tmp_path, doublures)),
        pool_attente_s=2.0,
        traces=ReglagesTraces(actives=True, delai_s=1, adresse="http://127.0.0.1:9"),
    )
    memoire = InMemorySpanExporter()
    application = creer_application(
        reglages,
        instance=service_doublure.instance,
        horloge=horloge,
        environ=env,
        ouvrir_traces=lambda r, e: traces.ouvrir(r, e, exportateur=memoire),
    )
    DoublureFournisseur.contenu = SORTIE_LIBRAIRE
    with TestClient(application, client=("127.0.0.1", 50000)) as api:
        r = api.post(
            "/v1/reponse",
            json={
                "question": QUESTION_LIBRAIRE,
                "nombre_series": 1,
                "passages_par_serie": 2,
            },
            headers=entetes(),
        )
    assert r.status_code == 200, r.json()
    e = par_nom(etapes(memoire))
    rendus = {
        p["fragment_id"]: p["extrait"]
        for s in r.json()["series"]
        for p in s["passages"]
    }
    passages = e["recherche"].sortie["passages"]

    # Le texte d'un passage de libraire entre dans la trace tel qu'il est rendu,
    # signature comprise, comme celui d'un passage ordinaire.
    assert {p["fragment_id"]: p["texte"] for p in passages} == rendus
    assert all(t.startswith(ENTETE_LIBRAIRE) for t in rendus.values())
    # Ailleurs que dans ces textes et dans ce que reçoit le modèle, nulle part.
    sans_textes = [{k: v for k, v in p.items() if k != "texte"} for p in passages]
    reste = [
        (v.entree, v.sortie, v.meta)
        for n, v in e.items()
        if n not in ("recherche", "generation")
    ] + [e["recherche"].entree, sans_textes, e["generation"].sortie]
    assert LIBRAIRE not in json.dumps(reste, ensure_ascii=False, default=str)


# --------------------------------------------------------------------------- #
#  Le libellé du libraire (P2)
# --------------------------------------------------------------------------- #
def lignes_de_titre(contexte: str) -> dict[int, str]:
    """La ligne de titre de chaque passage du contexte, par fragment."""
    return {
        int(ligne.rsplit("[F:", 1)[1].rstrip("]")): ligne
        for ligne in contexte.splitlines()
        if ligne.startswith("[S:") and "[F:" in ligne
    }


def test_le_modele_recoit_le_libelle_du_libraire(api_libraire, doublures):
    DoublureFournisseur.contenu = SORTIE_LIBRAIRE
    r = api_libraire.post(
        "/v1/reponse",
        json={
            "question": QUESTION_LIBRAIRE,
            "nombre_series": 1,
            "passages_par_serie": 2,
        },
        headers=entetes(),
    )
    assert r.status_code == 200, r.json()
    (recu,) = [x for x in doublures.recus() if x["corps"]]
    lignes = lignes_de_titre(recu["corps"]["messages"][-1]["content"])

    assert set(lignes) == {705, 706}
    for ligne in lignes.values():
        assert ligne.split(" — ")[1] == "critique d'un libraire du réseau"


def test_les_trois_autres_libelles_sont_inchanges(api_libraire, doublures):
    DoublureFournisseur.lire_le_contexte = True
    r = api_libraire.post(
        "/v1/reponse",
        json={"question": QUESTION, "nombre_series": 2, "passages_par_serie": 2},
        headers=entetes(),
    )
    assert r.status_code == 200, r.json()
    (recu,) = [x for x in doublures.recus() if x["corps"]]
    lignes = lignes_de_titre(recu["corps"]["messages"][-1]["content"])

    assert {k: v.split(" — ")[1] for k, v in lignes.items()} == {
        701: "critique de tome",
        702: "critique de tome",
        703: "synopsis",
    }
    assert route.LIBELLES == {
        "critique": "critique de tome",
        "synopsis_kitsu": "synopsis",
        "resume_serie": "résumé de série",
    }
    for type_document, doc_key in (
        ("critique", "ms_review:1"),
        ("synopsis_kitsu", "kitsu:50"),
        ("resume_serie", "ms_synopsis:1"),
    ):
        p = Passage(
            fragment_id=1,
            doc_key=doc_key,
            type_document=type_document,
            score=0.5,
            extrait="x",
        )
        assert route.libelle(p) == route.LIBELLES[type_document]


# --------------------------------------------------------------------------- #
#  La liste blanche à la sortie : la signature d'un passage envoyé
# --------------------------------------------------------------------------- #
def sortie_qui_nomme(nom: str, fragment_id: int) -> str:
    return json.dumps(
        {
            "refus": False,
            "motif_refus": None,
            "reponse": f"D'après {nom}, une suite qui tient ses promesses [S:1].",
            "series_citees": [{"serie_id": 1, "fragment_ids": [fragment_id]}],
        }
    )


def repondre(api: TestClient, question: str, **corps: object):
    return api.post(
        "/v1/reponse",
        json={"question": question, "nombre_series": 1, "passages_par_serie": 1}
        | corps,
        headers=entetes(),
    )


def test_la_regle_de_la_signature_dans_le_controle():
    p = pseudonymes.Pseudonymes(AUTEURS, [], {DOCUMENT_LIBRAIRE: LIBRAIRE})
    sortie = f"D'après {LIBRAIRE}, une bonne suite."
    signe = (DOCUMENT_LIBRAIRE, f"{ENTETE_LIBRAIRE}\n{TEXTES_LIBRAIRE[1]}")

    assert p.fautifs(sortie, [signe]) == 0
    assert p.fautifs(sortie, [("ms_review:1", "Un texte sans nom.")]) == 1
    assert p.fautifs(sortie, [("ms_review:1", signe[1])]) == 1  # autre document
    assert p.fautifs(sortie, [(DOCUMENT_LIBRAIRE, TEXTES_LIBRAIRE[1])]) == 1
    assert p.fautifs(sortie, [], f"une critique de {LIBRAIRE}") == 1
    assert p.fautifs(f"{AUTEURS[1]} l'a lue.", [signe]) == 1
    assert repr(p) == "Pseudonymes(noms=2, homonymes_admis=0)"


def test_la_signature_d_un_passage_envoye_est_admise(api_libraire, doublures):
    DoublureFournisseur.contenu = sortie_qui_nomme(LIBRAIRE, 706)

    r = repondre(api_libraire, QUESTION_LIBRAIRE)

    assert r.status_code == 200, r.json()
    assert LIBRAIRE in r.json()["reponse"]


def test_la_signature_sans_son_passage_est_refusee(api_libraire, doublures):
    DoublureFournisseur.contenu = sortie_qui_nomme(LIBRAIRE, 702)

    r = repondre(api_libraire, QUESTION)

    assert (r.status_code, r.json()["details"]["motif"]) == (503, "pseudonyme")


def test_le_nom_d_un_autre_membre_reste_refuse(api_libraire, doublures):
    DoublureFournisseur.contenu = sortie_qui_nomme(AUTEURS[1], 706)

    r = repondre(api_libraire, QUESTION_LIBRAIRE)

    assert (r.status_code, r.json()["details"]["motif"]) == (503, "pseudonyme")


def test_le_complement_admet_la_signature_d_un_passage_envoye(api_libraire, doublures):
    DoublureFournisseur.contenu = json.dumps(
        json.loads(SORTIE_LIBRAIRE)
        | {
            "complement": f"Un libraire, {LIBRAIRE}, la recommande aussi.",
            "complement_titres": [],
        }
    )

    r = repondre(api_libraire, QUESTION_LIBRAIRE, mode="enrichi")

    assert r.status_code == 200, r.json()
    assert LIBRAIRE in r.json()["complement"]
