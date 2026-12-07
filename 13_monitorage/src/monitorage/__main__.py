"""`python -m monitorage` : le serveur, la sonde périodique et l'exporteur.

`python -m monitorage mesurer` : un passage à la main, journalisé, rendu sur la sortie
standard ; sans serveur, pour mesurer l'écart d'équivalence.

LA CADENCE DE LA SONDE (0.5.0) : un premier passage après `SONDE_DELAI_INITIAL_S`, puis
un par `SONDE_PERIODE_S`. Avec `SONDE_REPRISE_S` (le serveur ; 0 sur le poste : aucune
reprise), un passage bas ou en échec est repris plus tôt, dans un plafond fixe
(`suite_du_passage`) : jamais de boucle de reprises.
"""

from __future__ import annotations

import json
import os
import signal
import sys
import threading
import time
from dataclasses import dataclass
from types import FrameType
from typing import Any

from monitorage import journal
from monitorage.configuration import Configuration, ConfigurationInvalide, charger
from monitorage.exporteur import LecteurMesure
from monitorage.metriques import Metriques
from monitorage.serveur import creer_serveur
from monitorage.sonde import Sonde

TIC_S = 1.0
#: Après un passage en échec, au plus tant de reprises de suite, puis la période.
REPRISES_APRES_ECHEC = 3


@dataclass(frozen=True)
class Suite:
    """Le passage prévu : dans combien de temps, sous quelle origine au journal.

    `echecs_repris` : les reprises de suite qui ont déjà suivi un passage en échec.
    """

    delai_s: float
    origine: str = "sonde"
    echecs_repris: int = 0


def suite_du_passage(
    configuration: Configuration, prevue: Suite, ligne: dict[str, Any] | None
) -> Suite:
    """Le passage suivant, d'après celui qui vient d'être fait (`ligne`, `None` en
    échec).

    Sans reprise (`reprise_s` à 0) : la période. Sinon :
    - après un passage sous le seuil, UNE confirmation, puis la période quel que soit
      son résultat : deux bas de suite, la règle D notifie, la sonde n'insiste pas ;
    - après un passage en échec, au plus `REPRISES_APRES_ECHEC` reprises de suite,
      puis la période.
    """
    periode = Suite(configuration.periode_s)
    if configuration.reprise_s <= 0 or prevue.origine == "confirmation":
        return periode
    if ligne is None:
        if prevue.echecs_repris < REPRISES_APRES_ECHEC:
            return Suite(configuration.reprise_s, "reprise", prevue.echecs_repris + 1)
        return periode
    if ligne.get("tranches_sous_seuil", 0) > 0:
        return Suite(configuration.reprise_s, "confirmation")
    return periode


def executer(
    configuration: Configuration,
    sonde: Sonde,
    lecteur: LecteurMesure | None,
    arret: threading.Event,
) -> None:
    """La sonde à sa cadence, la mesure à sa période, jusqu'à l'arrêt."""
    prevue = Suite(configuration.delai_initial_s)
    prochaine_sonde = time.monotonic() + prevue.delai_s
    prochaine_base = time.monotonic()
    while not arret.is_set():
        if time.monotonic() >= prochaine_sonde:
            ligne = sonde.passage(origine=prevue.origine)
            prevue = suite_du_passage(configuration, prevue, ligne)
            prochaine_sonde = time.monotonic() + prevue.delai_s
        if lecteur is not None and time.monotonic() >= prochaine_base:
            lecteur.lire()
            prochaine_base = time.monotonic() + configuration.periode_base_s
        arret.wait(TIC_S)


def mesurer(sonde: Sonde) -> int:
    ligne = sonde.passage(origine="mesure")
    if ligne is None:
        return 1
    print(json.dumps(ligne, ensure_ascii=False), flush=True)
    return 0


def principal(arguments: list[str]) -> int:
    try:
        configuration = charger(os.environ)
    except ConfigurationInvalide as exc:
        print(f"configuration refusée : {exc}", file=sys.stderr)
        return 2
    metriques = Metriques(lecture_base=configuration.lecture_base)
    sonde = Sonde(configuration, metriques)
    if arguments == ["mesurer"]:
        return mesurer(sonde)
    if arguments:
        print(__doc__, file=sys.stderr)
        return 2
    lecteur = (
        LecteurMesure(configuration.dsn, metriques)
        if configuration.lecture_base and configuration.dsn
        else None
    )
    serveur = creer_serveur(configuration.hote, configuration.port, metriques)
    threading.Thread(target=serveur.serve_forever, daemon=True).start()
    arret = threading.Event()

    def arreter(_signal: int, _cadre: FrameType | None) -> None:
        arret.set()

    signal.signal(signal.SIGTERM, arreter)
    signal.signal(signal.SIGINT, arreter)
    journal.evenement(
        "demarrage",
        encodage=configuration.encodage,
        periode_s=configuration.periode_s,
        reprise_s=configuration.reprise_s,
        lecture_base=configuration.lecture_base,
    )
    try:
        executer(configuration, sonde, lecteur, arret)
    finally:
        serveur.shutdown()
        serveur.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(principal(sys.argv[1:]))
