"""La trace d'une requête de `/v1/reponse` (E3, étape 7) : ses étapes et leurs champs,
ses nombres, son silence quand les traces sont éteintes, sa tenue quand Langfuse est en
panne.

Langfuse est doublé, sans réseau : soit l'exportateur du client est remplacé par une
mémoire (ou par un exportateur qui lève, qui tarde) ; soit un serveur du bouclage reçoit
l'envoi réel du client (il accepte, refuse ou coupe). Les clés sont factices, une clé
publique par essai : le client garde ses ressources par clé, pour tout le processus.
"""

from __future__ import annotations

import gzip
import importlib.abc
import json
import logging
import re
import socket
import sys
import threading
import time
import uuid
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, ClassVar

import httpx
import pytest
from conftest import (
    AUTEURS,
    CLE_A,
    CLE_APPLICATION,
    CLE_B,
    CLES_FACTICES,
    QUESTION,
    DoublureFournisseur,
    dsn_du_role,
    entetes,
    environnement,
    reglages_factices,
)
from fastapi import FastAPI
from fastapi.testclient import TestClient
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import (
    ExportTraceServiceRequest,
)
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export import SpanExporter, SpanExportResult
from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
    InMemorySpanExporter,
)

from api_modele import __version__, journal, recherche, traces
from api_modele import reponse as route
from api_modele.application import creer_application
from api_modele.configuration import ReglagesTraces, charger
from api_modele.erreurs import ENTETE_IDENTIFIANT, ErreurApi
from api_modele.modeles import Resultat
from api_modele.reponse import CONTROLES_DE_SENS

SECRETE = "sk-lf-essai-factice"
NOM = AUTEURS[0]  # un nom de membre factice, lu par la vue des pseudonymes
REFORMULEE = "une aventure de pirates en mer"
CONVERSATION = [
    {"role": "libraire", "contenu": "Vous auriez des mangas de pirates ?"},
    {"role": "assistant", "contenu": "Oui, une série d'aventure en mer."},
]
ATTRIBUT = "langfuse.observation."
METADONNEE = "langfuse.observation.metadata."
#: Ce qui change d'une requête à l'autre : écarté des comparaisons.
VOLATILES = {
    "identifiant_requete",
    "duree_ms",
    "latence_ms",
    "latences_ms",
    "date_appel",
    "horodatage",
}


def cle_publique() -> str:
    return f"pk-lf-essai-{uuid.uuid4().hex[:8]}"


def brut_ou_json(valeur: object) -> Any:
    if isinstance(valeur, str):
        try:
            return json.loads(valeur)
        except ValueError:
            return valeur
    return valeur


@dataclass
class Etape:
    nom: str
    type: str
    id: int
    parent: int | None
    trace: int
    entree: Any
    sortie: Any
    meta: dict[str, Any]
    niveau: str | None
    message: str | None
    attributs: dict[str, Any]


def lire(span: ReadableSpan) -> Etape:
    a = dict(span.attributes or {})
    return Etape(
        nom=span.name,
        type=str(a.get(f"{ATTRIBUT}type")),
        id=span.context.span_id,
        parent=span.parent.span_id if span.parent else None,
        trace=span.context.trace_id,
        entree=brut_ou_json(a.get(f"{ATTRIBUT}input")),
        sortie=brut_ou_json(a.get(f"{ATTRIBUT}output")),
        meta={
            k[len(METADONNEE) :]: brut_ou_json(v)
            for k, v in a.items()
            if k.startswith(METADONNEE)
        },
        niveau=a.get(f"{ATTRIBUT}level"),
        message=a.get(f"{ATTRIBUT}status_message"),
        attributs=a,
    )


def etapes(memoire: InMemorySpanExporter) -> list[Etape]:
    return [lire(s) for s in memoire.get_finished_spans()]


def par_nom(vues: list[Etape]) -> dict[str, Etape]:
    noms = [e.nom for e in vues]
    assert len(noms) == len(set(noms)), noms
    return {e.nom: e for e in vues}


def sans_volatiles(valeur: Any) -> Any:
    if isinstance(valeur, dict):
        return {k: sans_volatiles(v) for k, v in valeur.items() if k not in VOLATILES}
    if isinstance(valeur, list):
        return [sans_volatiles(v) for v in valeur]
    return valeur


@dataclass
class Tracee:
    application: FastAPI
    memoire: SpanExporter | None
    environ: dict[str, str]
    duree_arret_s: float = 0.0

    def jouer(
        self, *corps: dict[str, object], metriques: bool = False
    ) -> tuple[list[httpx.Response], str]:
        """Les requêtes, l'API démarrée puis arrêtée (la file des traces vidée) ;
        la durée de l'arrêt est gardée."""
        api = TestClient(self.application, client=("127.0.0.1", 50000))
        api.__enter__()
        try:
            rendues = [
                api.post(
                    "/v1/reponse",
                    json={"question": QUESTION, **c},
                    headers=entetes(),
                )
                for c in corps
            ]
            texte = api.get("/metrics").text if metriques else ""
        finally:
            debut = time.monotonic()
            api.__exit__(None, None, None)
            self.duree_arret_s = time.monotonic() - debut
        return rendues, texte

    def vues(self) -> list[Etape]:
        assert isinstance(self.memoire, InMemorySpanExporter)
        return etapes(self.memoire)


@pytest.fixture
def tracee(base_api, pgpass, service_doublure, doublures, horloge, tmp_path):
    """L'API sur les deux profils factices, les traces allumées ; Langfuse doublé."""

    def fabriquer(
        *,
        exportateur: SpanExporter | None = None,
        memoire: bool = True,
        adresse: str = "http://127.0.0.1:9",
        delai_s: int = 1,
    ) -> Tracee:
        env = (
            environnement(dsn_du_role(base_api.dsn_admin))
            | CLES_FACTICES
            | {"LANGFUSE_PUBLIC_KEY": cle_publique(), "LANGFUSE_SECRET_KEY": SECRETE}
        )
        reglages = replace(
            charger(env, reglages_factices(tmp_path, doublures)),
            pool_attente_s=2.0,
            traces=ReglagesTraces(actives=True, delai_s=delai_s, adresse=adresse),
        )
        if exportateur is None and memoire:
            exportateur = InMemorySpanExporter()
        application = creer_application(
            reglages,
            instance=service_doublure.instance,
            horloge=horloge,
            environ=env,
            ouvrir_traces=lambda r, e: traces.ouvrir(r, e, exportateur=exportateur),
        )
        return Tracee(application, exportateur, env)

    return fabriquer


def evenements(caplog, nom: str) -> list[dict[str, Any]]:
    return [r.champs for r in caplog.records if r.getMessage() == nom]


# --------------------------------------------------------------------------- #
#  Éteintes : rien
# --------------------------------------------------------------------------- #
CLIENT = re.compile(r"^(langfuse|opentelemetry)(\.|$)")
FILS_DU_CLIENT = re.compile(r"otel|langfuse|traces-arret|media|score", re.I)


class Barriere(importlib.abc.MetaPathFinder):
    """Toute importation du client est notée, et refusée."""

    def __init__(self) -> None:
        self.tentees: list[str] = []
        #: Les fils d'un client déjà présents (laissés par un essai précédent).
        self.fils_avant = {
            t.ident for t in threading.enumerate() if FILS_DU_CLIENT.search(t.name)
        }

    def find_spec(self, fullname: str, path: object, target: object = None) -> None:
        if CLIENT.match(fullname):
            self.tentees.append(fullname)
            raise ImportError(f"importation refusée par l'essai : {fullname}")
        return None


@pytest.fixture
def sans_client(monkeypatch) -> Iterator[Barriere]:
    """Le client retiré des modules chargés, et son importation barrée : à poser
    avant que l'API ne démarre."""
    for nom in [n for n in sys.modules if CLIENT.match(n)]:
        monkeypatch.delitem(sys.modules, nom)
    barriere = Barriere()
    monkeypatch.setattr(sys, "meta_path", [barriere, *sys.meta_path])
    yield barriere


def test_eteintes_rien_n_est_importe_connecte_ni_lance(sans_client, api_reponse):
    r = api_reponse.post("/v1/reponse", json={"question": QUESTION}, headers=entetes())

    assert r.status_code == 200
    assert api_reponse.app.state.etat.traces is traces.SANS_TRACES
    assert sans_client.tentees == []
    assert not [n for n in sys.modules if CLIENT.match(n)]
    assert not [
        t.name
        for t in threading.enumerate()
        if FILS_DU_CLIENT.search(t.name) and t.ident not in sans_client.fils_avant
    ]


def test_allumees_la_reponse_est_celle_des_traces_eteintes(api_reponse, tracee):
    DoublureFournisseur.lire_le_contexte = True
    eteinte = api_reponse.post(
        "/v1/reponse", json={"question": QUESTION}, headers=entetes()
    )
    (allumee,), _ = tracee().jouer({})

    assert allumee.status_code == eteinte.status_code == 200
    assert sans_volatiles(allumee.json()) == sans_volatiles(eteinte.json())


def test_le_journal_et_les_metriques_sont_les_memes_allumees_ou_eteintes(
    api_reponse, tracee, caplog
):
    def compteurs(texte: str) -> dict[str, str]:
        return dict(
            ligne.rsplit(" ", 1)
            for ligne in texte.splitlines()
            if ligne.startswith("api_modele_")
            and not re.search(r"seconde|_bucket|_sum|_count|_created", ligne)
        )

    def lignes() -> list[dict[str, Any]]:
        return [
            sans_volatiles(r.champs)
            for r in caplog.records
            if r.getMessage() == "appel_modele"
            or (r.getMessage() == "requete" and r.champs["route"] == "/v1/reponse")
        ]

    DoublureFournisseur.lire_le_contexte = True
    corps = {"question": QUESTION, "historique": CONVERSATION}
    with caplog.at_level(logging.INFO, logger="api_modele"):
        api_reponse.post("/v1/reponse", json=corps, headers=entetes())
        eteint = (lignes(), compteurs(api_reponse.get("/metrics").text))
        caplog.clear()
        _, texte = tracee().jouer({"historique": CONVERSATION}, metriques=True)
        allume = (lignes(), compteurs(texte))

    assert eteint[0] and eteint[1]
    assert allume == eteint


# --------------------------------------------------------------------------- #
#  Allumées : une requête, une trace
# --------------------------------------------------------------------------- #
def test_une_requete_une_trace_et_ses_etapes(tracee, base_api, caplog):
    DoublureFournisseur.lire_le_contexte = True
    t = tracee()
    with caplog.at_level(logging.INFO, logger="api_modele"):
        (r,), _ = t.jouer({})
    corps = r.json()
    vues = t.vues()
    e = par_nom(vues)

    assert set(e) == {"reponse", "recherche", "generation", "controles"}
    assert len({v.trace for v in vues}) == 1
    racine = e["reponse"]
    assert racine.parent is None
    assert all(
        e[n].parent == racine.id for n in ("recherche", "generation", "controles")
    )
    assert all(v.attributs["langfuse.trace.name"] == "reponse" for v in vues)
    assert [e[n].type for n in ("reponse", "recherche", "generation", "controles")] == [
        "span",
        "retriever",
        "generation",
        "span",
    ]
    # La racine : la question, la réponse rendue, le contexte de la requête.
    assert racine.entree == {"question": QUESTION}
    assert racine.meta["identifiant_requete"] == r.headers[ENTETE_IDENTIFIANT]
    assert racine.meta["version_api"] == __version__
    assert racine.meta["mode"] == "strict"
    assert racine.meta["profil"] == "factice-a"
    assert (racine.meta["corpus_id"], racine.meta["encodage_id"]) == (
        "v7",
        base_api.encodage_id,
    )
    assert racine.meta["reglages_appliques"] == corps["contexte"]["reglages_appliques"]
    assert racine.meta["latences_ms"] == corps["contexte"]["latences_ms"]
    assert racine.sortie["reponse"] == corps["reponse"]
    assert (racine.sortie["refus"], racine.sortie["statut"]) == (False, 200)
    assert racine.sortie["series_citees"] == corps["series_citees"]
    # La recherche : la question cherchée, et chaque passage retenu.
    assert e["recherche"].entree == {"question": QUESTION}
    assert e["recherche"].sortie["passages"] == [
        {
            "serie_id": s["serie_id"],
            "fragment_id": p["fragment_id"],
            "rang": s["rang"],
            "score": p["score"],
            "texte": p["extrait"],
        }
        for s in corps["series"]
        for p in s["passages"]
    ]
    # La génération : l'invite et le message envoyés, la sortie brute du modèle.
    (recu,) = [
        r for r in DoublureFournisseur.recus if r["chemin"].endswith("/completions")
    ]
    generation = e["generation"]
    assert generation.entree == [
        {"role": "system", "content": recu["corps"]["messages"][0]["content"]},
        {"role": "user", "content": recu["corps"]["messages"][-1]["content"]},
    ]
    assert generation.attributs[f"{ATTRIBUT}model.name"] == "modele-a"
    assert generation.attributs[f"{ATTRIBUT}output"] == corps_du_modele(recu)
    assert generation.meta["statut"] == "ok"
    # Les contrôles : chacun tenu, dans l'ordre de la route.
    assert e["controles"].sortie == {
        "verdicts": [
            {"role": "reponse", "controle": c, "verdict": "tenu"}
            for c in ("schema", *CONTROLES_DE_SENS)
        ],
        "premier_refus": None,
    }
    (demarrage,) = evenements(caplog, "demarrage")
    assert demarrage["traces"] == "actives"
    assert evenements(caplog, "traces_indisponibles") == []


def corps_du_modele(recu: dict[str, Any]) -> str:
    """La sortie que la doublure a rendue pour cette requête (elle la lit dans le
    contexte reçu)."""
    from conftest import sortie_lue_du_contexte

    return sortie_lue_du_contexte(recu["corps"]["messages"][-1]["content"])


@pytest.mark.parametrize("vide", ["aucune_serie", "series_sans_passage"])
def test_sans_passage_ni_generation_ni_controles(tracee, monkeypatch, vide):
    vraie = recherche.rechercher

    def sans_passage(*args: Any) -> Resultat:
        r = vraie(*args)
        if vide == "aucune_serie":
            return r.model_copy(update={"series": []})
        series = [s.model_copy(update={"passages": []}) for s in r.series]
        return r.model_copy(update={"series": series})

    monkeypatch.setattr(recherche, "rechercher", sans_passage)
    t = tracee()
    (r,), _ = t.jouer({})
    e = par_nom(t.vues())

    assert r.status_code == 200
    assert set(e) == {"reponse", "recherche"}
    assert e["recherche"].sortie == {"passages": []}
    assert e["reponse"].sortie["motif_refus"] == "aucun_passage"


def test_la_reformulation_a_son_etape(tracee):
    DoublureFournisseur.contenu_reformulation = json.dumps({"question": REFORMULEE})
    DoublureFournisseur.lire_le_contexte = True
    t = tracee()
    (r,), _ = t.jouer({"historique": CONVERSATION})
    e = par_nom(t.vues())

    assert r.status_code == 200
    assert set(e) == {
        "reponse",
        "reformulation",
        "recherche",
        "generation",
        "controles",
    }
    reformulation = e["reformulation"]
    assert reformulation.type == "generation"
    assert reformulation.meta["role"] == "reformulation"
    assert reformulation.meta["question_reecrite"] == REFORMULEE
    assert brut_ou_json(reformulation.sortie) == {"question": REFORMULEE}
    assert "Question :" in reformulation.entree[1]["content"]
    assert e["recherche"].entree == {"question": REFORMULEE}
    assert e["reponse"].meta["question_reformulee"] == REFORMULEE
    assert [
        (v["role"], v["controle"], v["verdict"])
        for v in e["controles"].sortie["verdicts"]
    ][:3] == [
        ("reformulation", "schema", "tenu"),
        ("reformulation", "pseudonyme", "tenu"),
        ("reponse", "schema", "tenu"),
    ]


def test_une_reformulation_ignoree_le_dit(tracee):
    DoublureFournisseur.contenu_reformulation = json.dumps({"question": "x" * 501})
    DoublureFournisseur.lire_le_contexte = True
    t = tracee()
    (r,), _ = t.jouer({"historique": CONVERSATION})
    e = par_nom(t.vues())

    assert r.status_code == 200
    assert e["reformulation"].meta["reformulation_ignoree"] == "trop_longue"
    assert "question_reecrite" not in e["reformulation"].meta
    assert e["recherche"].entree == {"question": QUESTION}
    verdicts = [(v["role"], v["controle"]) for v in e["controles"].sortie["verdicts"]]
    assert ("reformulation", "pseudonyme") not in verdicts


def test_un_nouvel_essai_est_une_seconde_generation(tracee, monkeypatch):
    async def dormir(secondes: float) -> None:
        DoublureFournisseur.statut = 200
        DoublureFournisseur.corps_brut = None

    monkeypatch.setattr(route, "dormir", dormir)
    DoublureFournisseur.statut = 429
    DoublureFournisseur.corps_brut = json.dumps(
        {"object": "error", "message": "m", "type": "rate_limited", "code": "1300"}
    ).encode()
    t = tracee()
    (r,), _ = t.jouer({})
    vues = t.vues()
    generations = sorted(
        (v for v in vues if v.nom == "generation"), key=lambda v: v.meta["tentative"]
    )

    assert r.status_code == 200
    refusee, rendue = generations
    assert (refusee.niveau, refusee.message) == ("ERROR", "fournisseur_refus")
    assert refusee.meta["statut"] == "fournisseur_refus"
    assert rendue.meta["statut"] == "ok"
    assert len({v.parent for v in generations}) == 1


def test_une_sortie_refusee_est_dans_la_trace_jamais_au_journal(tracee, caplog):
    fautive = f"Une critique de {NOM} le dit [S:1]."
    DoublureFournisseur.contenu = json.dumps(
        {
            "refus": False,
            "motif_refus": None,
            "reponse": fautive,
            "series_citees": [{"serie_id": 1, "fragment_ids": [702]}],
        }
    )
    t = tracee()
    with caplog.at_level(logging.DEBUG):
        (r,), _ = t.jouer({})
    e = par_nom(t.vues())

    assert (r.status_code, r.json()["details"]["motif"]) == (503, "pseudonyme")
    assert fautive in e["generation"].attributs[f"{ATTRIBUT}output"]
    assert e["controles"].sortie == {
        "verdicts": [
            {"role": "reponse", "controle": "schema", "verdict": "tenu"},
            {"role": "reponse", "controle": "serie_inconnue", "verdict": "tenu"},
            {"role": "reponse", "controle": "fragment_inconnu", "verdict": "tenu"},
            {"role": "reponse", "controle": "refus_incoherent", "verdict": "tenu"},
            {"role": "reponse", "controle": "pseudonyme", "verdict": "refus"},
            {"role": "reponse", "controle": "disponibilite", "verdict": "non_joue"},
            {"role": "reponse", "controle": "demographie", "verdict": "non_joue"},
        ],
        "premier_refus": "pseudonyme",
    }
    racine = e["reponse"]
    assert (racine.niveau, racine.message) == ("ERROR", "sortie_modele_invalide")
    assert racine.sortie == {
        "statut": 503,
        "code": "sortie_modele_invalide",
        "details": {"motif": "pseudonyme", "role": "reponse"},
    }
    assert NOM not in caplog.text


def test_une_erreur_du_fournisseur_a_sa_trace(tracee):
    DoublureFournisseur.statut = 500
    DoublureFournisseur.corps_brut = b"{}"
    t = tracee()
    (r,), _ = t.jouer({})
    e = par_nom(t.vues())

    assert r.status_code == 503
    code = r.json()["code"]
    assert (e["generation"].niveau, e["generation"].message) == ("ERROR", code)
    assert (e["reponse"].niveau, e["reponse"].sortie["code"]) == ("ERROR", code)
    assert "controles" not in e


def test_un_profil_inconnu_a_sa_trace(tracee):
    t = tracee()
    (r,), _ = t.jouer({"profil": "inconnu"})
    e = par_nom(t.vues())

    assert r.status_code == 422
    assert set(e) == {"reponse"}
    assert e["reponse"].sortie["code"] == "profil_inconnu"


def test_les_nombres_sont_ceux_de_la_reponse_et_des_compteurs(tracee):
    DoublureFournisseur.lire_le_contexte = True
    DoublureFournisseur.usage = {
        "prompt_tokens": 120,
        "completion_tokens": 30,
        "completion_tokens_details": {"reasoning_tokens": 7},
    }
    t = tracee()
    (r,), texte = t.jouer({}, metriques=True)
    contexte = r.json()["contexte"]
    (appel,) = contexte["appels"]
    generation = par_nom(t.vues())["generation"]

    usage = brut_ou_json(generation.attributs[f"{ATTRIBUT}usage_details"])
    cout = brut_ou_json(generation.attributs[f"{ATTRIBUT}cost_details"])
    assert usage == {
        "input": appel["jetons_entree"],
        "output": appel["jetons_sortie"],
        "reasoning": appel["jetons_raisonnement"],
    }
    assert cout == {"total": contexte["cout_estime_usd"]}
    assert (
        par_nom(t.vues())["reponse"].meta["cout_estime_usd"]
        == contexte["cout_estime_usd"]
    )

    def compteur(motif: str) -> float:
        (ligne,) = [x for x in texte.splitlines() if x.startswith(motif)]
        return float(ligne.rsplit(" ", 1)[1])

    jetons = 'api_modele_llm_jetons_total{profil="factice-a",role="reponse",type='
    assert compteur(f'{jetons}"entree"}}') == usage["input"]
    assert compteur(f'{jetons}"sortie"}}') == usage["output"]
    assert compteur(f'{jetons}"raisonnement"}}') == usage["reasoning"]
    assert compteur('api_modele_llm_cout_usd_total{profil="factice-a"}') == (
        pytest.approx(cout["total"])
    )


def test_aucun_secret_ni_identite_dans_une_trace(tracee):
    DoublureFournisseur.lire_le_contexte = True
    t = tracee()
    t.jouer({"historique": CONVERSATION, "identite": "libelle-identite-essai"})
    dump = json.dumps([v.attributs for v in t.vues()], ensure_ascii=False)

    for interdit in (
        t.environ["LANGFUSE_PUBLIC_KEY"],
        SECRETE,
        CLE_A,
        CLE_B,
        CLE_APPLICATION,
        "libelle-identite-essai",
        "Authorization",
        "Bearer",
        "postgresql://",
        "pgpass",
    ):
        assert interdit not in dump, interdit


# --------------------------------------------------------------------------- #
#  En panne : la réponse ne change pas
# --------------------------------------------------------------------------- #
class Leve(SpanExporter):
    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        raise RuntimeError("doublure de Langfuse en panne")

    def shutdown(self) -> None:
        pass


class Tarde(SpanExporter):
    def __init__(self, secondes: float) -> None:
        self.secondes = secondes

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        time.sleep(self.secondes)
        return SpanExportResult.SUCCESS

    def shutdown(self) -> None:
        pass


def un_evenement(caplog) -> dict[str, Any]:
    (evenement,) = evenements(caplog, "traces_indisponibles")
    assert set(evenement) == {"source", "signalements"}
    return evenement


def test_un_exportateur_qui_leve_ne_change_pas_la_reponse(api_reponse, tracee, caplog):
    DoublureFournisseur.lire_le_contexte = True
    eteinte = api_reponse.post(
        "/v1/reponse", json={"question": QUESTION}, headers=entetes()
    )
    with caplog.at_level(logging.INFO, logger="api_modele"):
        (r,), _ = tracee(exportateur=Leve()).jouer({})

    assert sans_volatiles(r.json()) == sans_volatiles(eteinte.json())
    assert un_evenement(caplog)["source"] == "client"


def test_un_exportateur_qui_tarde_ne_retarde_ni_la_reponse_ni_l_arret(tracee, caplog):
    DoublureFournisseur.lire_le_contexte = True
    t = tracee(exportateur=Tarde(5.0), delai_s=1)
    with caplog.at_level(logging.INFO, logger="api_modele"):
        (r,), _ = t.jouer({})

    assert r.status_code == 200
    assert r.json()["contexte"]["duree_ms"] < 1000
    assert t.duree_arret_s < 1 + 1.0, t.duree_arret_s
    assert un_evenement(caplog)["source"] == "arret"


def test_une_erreur_de_l_enveloppe_ne_change_pas_la_reponse(
    api_reponse, tracee, caplog, monkeypatch
):
    def panne(*args: object, **kwargs: object) -> None:
        raise RuntimeError("panne de l'enveloppe")

    monkeypatch.setattr(traces.TraceLangfuse, "_enfant_generation", panne)
    DoublureFournisseur.lire_le_contexte = True
    eteinte = api_reponse.post(
        "/v1/reponse", json={"question": QUESTION}, headers=entetes()
    )
    with caplog.at_level(logging.INFO, logger="api_modele"):
        (r,), _ = tracee().jouer({})

    assert sans_volatiles(r.json()) == sans_volatiles(eteinte.json())
    assert un_evenement(caplog)["source"] == "enveloppe"


# --------------------------------------------------------------------------- #
#  L'envoi réel du client, vers une doublure du bouclage
# --------------------------------------------------------------------------- #
class DoublureLangfuse(BaseHTTPRequestHandler):
    """Le point d'entrée OpenTelemetry de Langfuse, simulé : il accepte (et lit les
    noms des étapes reçues), refuse (401) ou coupe la connexion."""

    mode: ClassVar[str] = "accepte"
    recus: ClassVar[list[dict[str, Any]]] = []

    def log_message(self, *args: object) -> None:
        pass

    def do_POST(self) -> None:  # noqa: N802
        corps = self.rfile.read(int(self.headers.get("Content-Length", "0")))
        if self.headers.get("Content-Encoding") == "gzip":
            corps = gzip.decompress(corps)
        demande = ExportTraceServiceRequest()
        demande.ParseFromString(corps)
        DoublureLangfuse.recus.append(
            {
                "chemin": self.path,
                "autorisation": bool(self.headers.get("Authorization")),
                "noms": [
                    s.name
                    for rs in demande.resource_spans
                    for ss in rs.scope_spans
                    for s in ss.spans
                ],
            }
        )
        if DoublureLangfuse.mode == "coupe":
            self.close_connection = True
            self.connection.shutdown(socket.SHUT_RDWR)
            return
        statut = 401 if DoublureLangfuse.mode == "refuse" else 200
        self.send_response(statut)
        self.send_header("Content-Length", "0")
        self.end_headers()


@pytest.fixture
def langfuse_doublee() -> Iterator[Callable[[str], str]]:
    serveur = ThreadingHTTPServer(("127.0.0.1", 0), DoublureLangfuse)
    DoublureLangfuse.recus = []
    threading.Thread(
        target=serveur.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True
    ).start()

    def adresse(mode: str) -> str:
        DoublureLangfuse.mode = mode
        return f"http://127.0.0.1:{serveur.server_address[1]}"

    yield adresse
    serveur.shutdown()
    serveur.server_close()


def port_ferme() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_le_client_n_envoie_qu_a_l_adresse_des_traces(
    tracee, langfuse_doublee, monkeypatch
):
    connexions: list[tuple[str, str, int]] = []
    resolus: list[str] = []
    connecter = socket.socket.connect
    resoudre = socket.getaddrinfo

    def noter(prise: socket.socket, adresse: Any) -> Any:
        if isinstance(adresse, tuple):
            connexions.append(
                (threading.current_thread().name, str(adresse[0]), int(adresse[1]))
            )
        return connecter(prise, adresse)

    def noter_le_nom(hote: Any, *args: Any, **kwargs: Any) -> Any:
        resolus.append(str(hote))
        return resoudre(hote, *args, **kwargs)

    adresse = langfuse_doublee("accepte")
    port = int(adresse.rsplit(":", 1)[1])
    t = tracee(memoire=False, adresse=adresse, delai_s=2)
    monkeypatch.setattr(socket.socket, "connect", noter)
    monkeypatch.setattr(socket, "getaddrinfo", noter_le_nom)
    DoublureFournisseur.lire_le_contexte = True
    (r,), _ = t.jouer({})

    assert r.status_code == 200
    assert {h for _, h, _ in connexions} <= {"127.0.0.1", "::1"}
    assert set(resolus) <= {"127.0.0.1", "localhost", "::1"}
    du_client = {(h, p) for fil, h, p in connexions if FILS_DU_CLIENT.search(fil)}
    assert du_client == {("127.0.0.1", port)}
    (recu,) = DoublureLangfuse.recus
    assert recu["chemin"] == "/api/public/otel/v1/traces"
    assert recu["autorisation"] is True
    assert sorted(recu["noms"]) == ["controles", "generation", "recherche", "reponse"]


@pytest.mark.parametrize("panne", ["injoignable", "refuse", "coupe"])
def test_langfuse_en_panne_les_sorties_du_service_restent_du_json(
    api_reponse, tracee, langfuse_doublee, capfd, panne
):
    DoublureFournisseur.lire_le_contexte = True
    eteinte = api_reponse.post(
        "/v1/reponse", json={"question": QUESTION}, headers=entetes()
    )
    adresse = (
        f"http://127.0.0.1:{port_ferme()}"
        if panne == "injoignable"
        else langfuse_doublee(panne)
    )
    t = tracee(memoire=False, adresse=adresse, delai_s=1)
    racine = logging.getLogger()
    avant = (list(racine.handlers), list(journal.JOURNAL.handlers))
    propagation = journal.JOURNAL.propagate
    try:
        # Le service : le journal configuré comme au lancement, la racine sans
        # gestionnaire (un message non capté irait en clair sur la sortie d'erreur).
        racine.handlers[:] = []
        journal.configurer()
        logging.getLogger("essai.temoin").warning("témoin non capté")
        assert "témoin non capté" in capfd.readouterr().err
        (r,), _ = t.jouer({})
        sortie, erreur = capfd.readouterr()
    finally:
        racine.handlers[:] = avant[0]
        journal.JOURNAL.handlers[:] = avant[1]
        journal.JOURNAL.propagate = propagation

    assert sans_volatiles(r.json()) == sans_volatiles(eteinte.json())
    assert sortie == ""
    lignes = [json.loads(ligne) for ligne in erreur.splitlines() if ligne.strip()]
    assert lignes, "le journal de l'API est vide ?"
    indisponibles = [x for x in lignes if x["evenement"] == "traces_indisponibles"]
    assert len(indisponibles) == 1
    assert set(indisponibles[0]) == {
        "horodatage",
        "niveau",
        "evenement",
        "source",
        "signalements",
    }
    assert "/api/public" not in erreur


# --------------------------------------------------------------------------- #
#  Les bords de l'enveloppe
# --------------------------------------------------------------------------- #
def test_l_evenement_est_borne_en_frequence(caplog):
    temps = [0.0]
    indisponibilite = traces.Indisponibilite(lambda: temps[0], intervalle_s=60.0)
    with caplog.at_level(logging.INFO, logger="api_modele"):
        indisponibilite.signaler("client")
        temps[0] = 30.0
        indisponibilite.signaler("client")
        indisponibilite.signaler("arret")
        temps[0] = 61.0
        indisponibilite.signaler("enveloppe")

    assert evenements(caplog, "traces_indisponibles") == [
        {"source": "client", "signalements": 1},
        {"source": "enveloppe", "signalements": 3},
    ]


def ouvrir_seules(memoire: SpanExporter | None = None) -> traces.TracesLangfuse:
    """Les traces allumées, hors de l'API, sur une mémoire."""
    ouvertes = traces.ouvrir(
        ReglagesTraces(actives=True, delai_s=1, adresse="http://127.0.0.1:9"),
        {"LANGFUSE_PUBLIC_KEY": cle_publique(), "LANGFUSE_SECRET_KEY": SECRETE},
        exportateur=memoire or InMemorySpanExporter(),
    )
    assert isinstance(ouvertes, traces.TracesLangfuse)
    return ouvertes


def test_un_groupe_interrompu_par_une_autre_erreur_le_dit():
    memoire = InMemorySpanExporter()
    ouvertes = ouvrir_seules(memoire)
    trace = ouvertes.requete(identifiant="i", question="q", mode="enrichi", reglages={})
    trace.controles("reponse", ("schema",))
    trace.controles("reponse", ("complement_pseudonyme", "complement_marque"))
    trace.fermer_en_erreur(503, "base_indisponible", {"cause": "injoignable"}, {})
    ouvertes.fermer()

    controles = par_nom(etapes(memoire))["controles"]
    assert controles.sortie == {
        "verdicts": [
            {"role": "reponse", "controle": "schema", "verdict": "tenu"},
            {
                "role": "reponse",
                "controle": "complement_pseudonyme",
                "verdict": "interrompu",
            },
            {
                "role": "reponse",
                "controle": "complement_marque",
                "verdict": "interrompu",
            },
        ],
        "premier_refus": None,
    }


def test_une_fin_sans_debut_ne_fait_rien():
    memoire = InMemorySpanExporter()
    ouvertes = ouvrir_seules(memoire)
    trace = ouvertes.requete(identifiant="i", question="q", mode="strict", reglages={})
    trace.echec_appel("fournisseur_delai", 1.0)
    trace.fin_recherche([], 1.0)
    trace.reformulee("q")
    trace.fermer_en_erreur(422, "profil_inconnu", None, {})
    ouvertes.fermer()

    assert [e.nom for e in etapes(memoire)] == ["reponse"]


def test_une_trace_qui_ne_s_ouvre_pas_rend_la_trace_vide(caplog, monkeypatch):
    def panne(*args: object, **kwargs: object) -> None:
        raise RuntimeError("panne à l'ouverture")

    ouvertes = ouvrir_seules()
    monkeypatch.setattr(traces, "TraceLangfuse", panne)
    with caplog.at_level(logging.INFO, logger="api_modele"):
        trace = ouvertes.requete(
            identifiant="i", question="q", mode="strict", reglages={}
        )
    ouvertes.fermer()

    assert trace is traces.SANS_TRACE
    assert un_evenement(caplog)["source"] == "enveloppe"


def test_un_arret_qui_echoue_le_dit_sans_lever(caplog):
    ouvertes = ouvrir_seules()

    def panne() -> None:
        raise RuntimeError("panne au vidage")

    ouvertes.client.flush = panne  # type: ignore[method-assign]
    with caplog.at_level(logging.INFO, logger="api_modele"):
        ouvertes.fermer()

    assert un_evenement(caplog)["source"] == "arret"


def test_une_recherche_en_echec_a_sa_trace(tracee, monkeypatch):
    def en_panne(*args: object) -> Resultat:
        raise ErreurApi(
            503,
            "service_embedding_indisponible",
            "Service d'embedding injoignable.",
            {"cause": "injoignable"},
        )

    monkeypatch.setattr(recherche, "rechercher", en_panne)
    t = tracee()
    (r,), _ = t.jouer({})
    e = par_nom(t.vues())

    assert r.status_code == 503
    code = r.json()["code"]
    assert set(e) == {"reponse", "recherche"}
    assert (e["recherche"].niveau, e["recherche"].message) == ("ERROR", code)
    assert e["reponse"].sortie["code"] == code


def test_un_client_qui_ne_se_cree_pas_refuse_le_demarrage(
    base_api, pgpass, service_doublure, doublures, horloge, tmp_path, caplog
):
    def panne(*args: object) -> traces.Traces:
        raise RuntimeError("panne à la création")

    env = environnement(dsn_du_role(base_api.dsn_admin)) | CLES_FACTICES
    reglages = charger(env, reglages_factices(tmp_path, doublures))
    application = creer_application(
        reglages,
        instance=service_doublure.instance,
        horloge=horloge,
        environ=env,
        ouvrir_traces=panne,
    )
    with caplog.at_level(logging.INFO, logger="api_modele"):
        with pytest.raises(Exception, match="client non créé"):
            with TestClient(application):
                pass

    (refus,) = evenements(caplog, "demarrage_refuse")
    assert refus["raison"] == "traces : client non créé (RuntimeError)"


# --------------------------------------------------------------------------- #
#  Le banc de la réponse
# --------------------------------------------------------------------------- #
def test_le_banc_trace_et_vide_la_file_avant_de_se_terminer(
    base_api, pgpass, service_doublure, doublures, horloge, tmp_path, monkeypatch
):
    """Le banc ouvre l'API dans le processus avec les réglages de son environnement :
    les traces allumées, chaque appel de la route est tracé, et la file n'est vidée
    qu'à la sortie du banc. L'application est celle des profils factices (le banc
    lit le fichier versionné, dont les profils joignent des fournisseurs réels)."""
    from api_modele.banc_reponse import __main__ as cli

    memoire = InMemorySpanExporter()
    env_api = (
        environnement(dsn_du_role(base_api.dsn_admin))
        | CLES_FACTICES
        | {"LANGFUSE_PUBLIC_KEY": cle_publique(), "LANGFUSE_SECRET_KEY": SECRETE}
    )
    env_banc = env_api | {
        "API_MODELE_TRACES": "1",
        "LANGFUSE_BASE_URL": "http://127.0.0.1:9",
        "MISTRAL_API_KEY": "factice",
    }
    vus: list[tuple[ReglagesTraces, object]] = []

    def application(reglages, *, environ=None, **autres: object) -> FastAPI:
        vus.append((reglages.traces, environ))
        factices = replace(
            charger(env_api, reglages_factices(tmp_path, doublures)),
            pool_attente_s=2.0,
            traces=reglages.traces,
        )
        return creer_application(
            factices,
            instance=service_doublure.instance,
            horloge=horloge,
            environ=environ,
            ouvrir_traces=lambda r, e: traces.ouvrir(r, e, exportateur=memoire),
        )

    monkeypatch.setattr(cli, "creer_application", application)
    DoublureFournisseur.lire_le_contexte = True
    with cli.ouvrir(env_banc) as banc_:
        r = banc_.api.post(
            "/v1/reponse", json={"question": QUESTION}, headers=entetes()
        )
        assert r.status_code == 200
        assert memoire.get_finished_spans() == ()  # encore dans la file du client

    assert vus == [
        (
            ReglagesTraces(actives=True, delai_s=3, adresse="http://127.0.0.1:9"),
            env_banc,
        )
    ]
    assert sorted(e.nom for e in etapes(memoire)) == [
        "controles",
        "generation",
        "recherche",
        "reponse",
    ]
