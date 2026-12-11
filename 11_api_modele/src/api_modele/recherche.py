"""La recherche : une question → les séries classées, avec leurs passages.

1. La question est encodée par le client du module 09 (préfixe de question de sa
   configuration, refus de troncature). Plus longue que la borne : 422 avant tout
   appel (validation de l'entrée). Refusée par le service : on lui compte les jetons
   (`/tokenize`) ; au-delà de sa limite, 422 `question_trop_longue` ; sinon 503.
2. Le classement est celui du banc (`classement.Classeur`), sur les vecteurs de
   l'encodage en service, chargés au démarrage.
3. Une transaction en lecture seule, bornée : l'encodage est-il toujours en service
   (sinon 503 `encodage_en_service_change`) ; les titres et les métadonnées ; le texte
   des passages.

Chaque source du corpus a son type au contrat (`TYPES_DOCUMENT`) : une source sans
type refuse le démarrage, nommée (`controler_sources`), avant le chargement du
classement. Un passage de critique de libraire porte la signature de sa critique :
le découpage ne la laisse qu'au premier fragment, l'API la place devant l'extrait de
chacun des suivants (`extrait`), sans toucher au texte du fragment. Aucune écriture
en base.
"""

from __future__ import annotations

import time

from psycopg import Error as ErreurBase
from psycopg.errors import QueryCanceled
from psycopg_pool import PoolTimeout

from api_modele import __version__, base, demarrage, service
from api_modele.classement import EntiteClassee
from api_modele.configuration import Reglages
from api_modele.erreurs import ErreurApi
from api_modele.etat import EtatApi
from api_modele.modeles import (
    Contexte,
    Metadonnees,
    Passage,
    Recherche,
    ReglagesAppliques,
    Resultat,
    Serie,
    TypeDocument,
)
from api_modele.service import ErreurService, ServiceNonConforme

#: La source d'un document du corpus → son type au contrat. Une critique de libraire
#: (corpus v3) est une critique : le contrat n'a pas de type de plus.
TYPES_DOCUMENT: dict[str, TypeDocument] = {
    "ms_review": "critique",
    "ms_synopsis": "resume_serie",
    "kitsu_synopsis": "synopsis_kitsu",
    "critique_libraire": "critique",
}


def controler_sources(pool: base.Pool, reglages: Reglages, corpus_id: str) -> None:
    """Chaque source du corpus en service a son type au contrat ; sinon l'API ne
    démarre pas, et le refus nomme les sources inconnues et celles qu'elle sert."""
    try:
        with base.transaction(pool, reglages, reglages.delai_chargement_s) as cx:
            sources = base.lire_sources(cx, corpus_id)
    except (ErreurBase, PoolTimeout) as exc:
        raise demarrage.DemarrageRefuse(f"sources du corpus : {exc}") from exc
    inconnues = sorted(sources - TYPES_DOCUMENT.keys())
    if inconnues:
        raise demarrage.DemarrageRefuse(
            f"corpus {corpus_id} : source(s) sans type au contrat :"
            f" {', '.join(inconnues)} (sources servies :"
            f" {', '.join(sorted(TYPES_DOCUMENT))})"
        )


def charger_signatures(
    pool: base.Pool, reglages: Reglages, corpus_id: str
) -> dict[str, base.Signature]:
    """Les signatures des critiques de libraire du corpus en service, gardées en
    mémoire jusqu'à l'arrêt."""
    try:
        with base.transaction(pool, reglages, reglages.delai_chargement_s) as cx:
            return base.lire_signatures(cx, corpus_id)
    except (ErreurBase, PoolTimeout) as exc:
        raise demarrage.DemarrageRefuse(f"signatures des libraires : {exc}") from exc


def extrait(etat: EtatApi, doc_key: str, texte: str) -> str:
    """Le texte du fragment ; pour une critique de libraire, précédé de son en-tête
    s'il ne commence pas déjà par lui (le premier fragment le porte)."""
    signature = etat.signatures.get(doc_key)
    if signature is None or texte.startswith(signature.entete):
        return texte
    return f"{signature.entete}\n{texte}"


def encoder(etat: EtatApi, question: str) -> list[float]:
    """Le vecteur de la question ; une erreur du service devient son code."""
    try:
        return etat.client.encoder([question], role="requete")[0]
    except TimeoutError as exc:  # la réponse n'est pas venue dans le délai
        raise ErreurApi(
            503,
            "service_embedding_indisponible",
            "Le service d'embedding n'a pas répondu dans le délai.",
            {"cause": "delai_depasse", "delai_s": etat.reglages.delai_service_s},
        ) from exc
    except ErreurService as exc:
        raise _refus(etat, question) from exc
    except OSError as exc:
        raise ErreurApi(
            503,
            "service_embedding_indisponible",
            "Service d'embedding injoignable.",
            {"cause": "injoignable"},
        ) from exc


def _refus(etat: EtatApi, question: str) -> ErreurApi:
    """Pourquoi le service a refusé : trop de jetons, incohérence, ou indisponible."""
    client = etat.client
    limite = etat.coherence.info.get("max_input_length")
    try:
        jetons: int | None = client.compter_jetons([question], "requete")[0]
    except (ErreurService, OSError):
        jetons = None
    if isinstance(limite, int) and jetons is not None and jetons > limite:
        return ErreurApi(
            422,
            "question_trop_longue",
            f"La question dépasse {limite} jetons.",
            {"longueur": jetons, "maximum": limite, "unite": "jetons"},
        )
    try:
        service.confronter_au_registre(client, etat.coherence.encodage)
        cause = "refus"
    except ServiceNonConforme:
        return ErreurApi(
            503,
            "service_embedding_incoherent",
            "Le service d'embedding ne sert plus l'encodage en service.",
        )
    except (ErreurService, OSError):
        cause = "injoignable"
    return ErreurApi(
        503,
        "service_embedding_indisponible",
        "Le service d'embedding a refusé la question.",
        {"cause": cause},
    )


#: Les champs de `Metadonnees`, dans l'ordre de la vue.
CHAMPS_METADONNEES = tuple(Metadonnees.model_fields)


def metadonnees_de(valeurs: tuple[object, ...] | None) -> Metadonnees:
    """Les valeurs lues de la vue ; aucune ligne (une œuvre hors catalogue) : `null`."""
    if valeurs is None:
        valeurs = (None,) * len(CHAMPS_METADONNEES)
    return Metadonnees.model_validate(
        dict(zip(CHAMPS_METADONNEES, valeurs, strict=True))
    )


def completer(etat: EtatApi, entites: list[EntiteClassee]) -> list[Serie]:
    """Titres, métadonnées et passages, lus dans une transaction bornée, en lecture
    seule."""
    charge = etat.coherence.encodage
    corpus = charge.corpus_id
    try:
        with base.transaction(etat.pool, etat.reglages) as cx:
            en_service = base.lire_en_service(cx)
            if en_service is None or en_service.encodage_id != charge.encodage_id:
                raise ErreurApi(
                    503,
                    "encodage_en_service_change",
                    "L'encodage en service a changé depuis le démarrage : redémarrer.",
                    {
                        "charge": charge.encodage_id,
                        "en_service": None
                        if en_service is None
                        else en_service.encodage_id,
                    },
                )
            titres_series, titres_kitsu = base.lire_titres(
                cx,
                corpus,
                [e.serie_id for e in entites if e.serie_id is not None],
                [e.kitsu_id for e in entites if e.kitsu_id is not None],
            )
            metadonnees = base.lire_metadonnees(
                cx, [e.serie_id for e in entites if e.serie_id is not None]
            )
            textes = base.lire_passages(
                cx, corpus, [f.chunk_id for e in entites for f in e.fragments]
            )
    except QueryCanceled as exc:
        raise ErreurApi(
            503,
            "base_indisponible",
            "La base n'a pas répondu dans le délai.",
            {"cause": "delai_depasse", "delai_s": etat.reglages.delai_base_s},
        ) from exc
    except (ErreurBase, PoolTimeout) as exc:
        raise ErreurApi(
            503, "base_indisponible", "Base injoignable.", {"cause": "injoignable"}
        ) from exc

    series: list[Serie] = []
    for e in entites:
        titre = (
            titres_series.get(e.serie_id, "")
            if e.serie_id is not None
            else titres_kitsu.get(e.kitsu_id or 0, "")
        )
        passages = [
            Passage(
                fragment_id=f.chunk_id,
                doc_key=textes[f.chunk_id][0],
                type_document=TYPES_DOCUMENT[textes[f.chunk_id][1]],
                score=f.score,
                extrait=extrait(etat, textes[f.chunk_id][0], textes[f.chunk_id][2]),
            )
            for f in e.fragments
        ]
        series.append(
            Serie(
                rang=e.rang,
                entite=e.entite,
                serie_id=e.serie_id,
                kitsu_id=e.kitsu_id,
                titre=titre,
                score=e.score,
                passages=passages,
                metadonnees=metadonnees_de(
                    None if e.serie_id is None else metadonnees.get(e.serie_id)
                ),
            )
        )
    return series


def rechercher(
    etat: EtatApi, corps: Recherche, identifiant: str, debut: float
) -> Resultat:
    vecteur = encoder(etat, corps.question)
    entites = etat.classeur.classer(
        vecteur,
        catalogue_seul=corps.catalogue_seul,
        nombre=corps.nombre_series,
        passages=corps.passages_par_serie,
    )
    series = completer(etat, entites)
    e = etat.coherence.encodage
    return Resultat(
        series=series,
        contexte=Contexte(
            reglages=ReglagesAppliques(
                nombre_series=corps.nombre_series,
                passages_par_serie=corps.passages_par_serie,
                catalogue_seul=corps.catalogue_seul,
            ),
            modele=e.modele,
            revision=str(etat.coherence.info.get("model_sha", e.revision)),
            precision=e.precision_calcul,
            corpus_id=e.corpus_id,
            encodage_id=e.encodage_id,
            identifiant_requete=identifiant,
            duree_ms=round((time.perf_counter() - debut) * 1000, 3),
            version_api=__version__,
        ),
    )
