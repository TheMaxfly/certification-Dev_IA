"""L'état de l'API, posé au démarrage, lu par les routes jusqu'à l'arrêt."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from fastapi import Request

from api_modele.base import Pool, Signature
from api_modele.classement import Classeur
from api_modele.configuration import Reglages
from api_modele.debit import Limiteur
from api_modele.demarrage import Coherence
from api_modele.erreurs import ErreurApi
from api_modele.fournisseurs import Fournisseurs
from api_modele.metriques import Metriques
from api_modele.pseudonymes import Pseudonymes
from api_modele.service import ClientService
from api_modele.traces import Traces


@dataclass(frozen=True, slots=True)
class EtatApi:
    reglages: Reglages
    pool: Pool
    client: ClientService
    coherence: Coherence
    classeur: Classeur
    limiteur: Limiteur
    metriques: Metriques
    #: La borne du test des clés (E4, lot 5) : 1 appel par minute et par clé, à part.
    limiteur_verification: Limiteur
    fournisseurs: Fournisseurs
    pseudonymes: Pseudonymes
    #: Les traces par requête (E3, étape 7) : éteintes, elles ne font rien.
    traces: Traces
    #: Les signatures des critiques de libraire du corpus en service (corpus v3),
    #: par document : vide sur un corpus sans libraire.
    signatures: Mapping[str, Signature]


def etat_de(request: Request) -> EtatApi:
    etat: object = getattr(request.app.state, "etat", None)
    if not isinstance(etat, EtatApi):
        raise ErreurApi(503, "api_non_prete", "L'API n'a pas fini de démarrer.")
    return etat
