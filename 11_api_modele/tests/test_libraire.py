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
    CLES_FACTICES,
    DOCUMENT_LIBRAIRE,
    LIBRAIRE,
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

from api_modele import base
from api_modele.application import creer_application
from api_modele.configuration import charger
from api_modele.demarrage import DemarrageRefuse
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
