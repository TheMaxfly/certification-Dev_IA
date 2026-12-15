"""Les pseudonymes des membres, en mémoire : le contrôle « aucun nom de membre ».

Décision du 26 octobre 2026 (§ 7 bis du document de décisions de l'étape 3). Au
démarrage, l'API lit les noms de `manga.v_pseudonymes` (migration 024 : les noms
distincts, jamais qui a écrit quelle critique) sous son rôle, et la liste des
homonymes admis de l'étape 1 (`database/donnees/corpus_homonymes_admis.csv`, des
empreintes, aucun nom). Ni l'une ni l'autre n'est journalisée ni rendue : seuls leurs
nombres sortent. Vue illisible ou vide, liste illisible : l'API refuse de démarrer.

La méthode est celle du corpus v2 : `corpus/pseudonymes.py` du module 05 (le nom en
mot entier, casse ignorée ; son empreinte, 16 caractères du SHA-256 ; la lecture des
listes versionnées), chargée par son chemin comme le fait
`verification/pseudonymes_passages.py` — pas de copie, le module 05 ne change pas.

Règle des homonymes : un nom trouvé dans une sortie du modèle n'est admis que s'il
figure dans un passage envoyé POUR CETTE REQUÊTE et que le couple (document de ce
passage, empreinte du nom) est dans la liste admise, ou — décision 7 bis amendée le
30 octobre 2026 — s'il figure dans la question de la requête et que son empreinte est
admise pour un document au moins. Le modèle peut répéter un nom de personnage qu'on
lui a donné, dans un passage ou dans la question ; il ne peut en produire aucun autre.

Signature d'un libraire (corpus v3) : le nom d'un libraire peut être celui d'un membre.
Un nom trouvé dans une sortie est aussi admis s'il figure dans la signature d'une
critique de libraire dont un passage a été envoyé POUR CETTE REQUÊTE, et dans le texte
de ce passage (que l'API fait commencer par l'en-tête). La signature est lue là où la
construction l'a posée (le nom des métadonnées du document) ; elle ne vaut que pour son
document, jamais par la question.
"""

from __future__ import annotations

import importlib.util
import re
import sys
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from types import ModuleType
from typing import Any, cast

from psycopg import Error as ErreurBase
from psycopg_pool import PoolTimeout

from api_modele import base
from api_modele.base import Pool
from api_modele.configuration import Reglages
from api_modele.demarrage import DemarrageRefuse

RACINE_DEPOT = Path(__file__).resolve().parents[3]
METHODE = (
    RACINE_DEPOT / "05_nettoyage_agregation_bdd" / "src" / "corpus" / "pseudonymes.py"
)
FICHIER_HOMONYMES = RACINE_DEPOT / "database" / "donnees" / "corpus_homonymes_admis.csv"
#: Le nom sous lequel la méthode est chargée (celui de `verification/`).
NOM_METHODE = "pseudonymes_du_corpus_v2"
VUE = "manga.v_pseudonymes"
SQL_NOMS = "SELECT review_author FROM manga.v_pseudonymes"

type Couple = tuple[str, str]  # (doc_key, empreinte)


def methode() -> ModuleType:
    """`corpus/pseudonymes.py` du module 05, par son chemin ; une fois par processus."""
    deja = sys.modules.get(NOM_METHODE)
    if deja is not None:
        return deja
    spec = importlib.util.spec_from_file_location(NOM_METHODE, METHODE)
    if spec is None or spec.loader is None:
        raise ImportError(f"méthode des pseudonymes introuvable : {METHODE}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[NOM_METHODE] = module  # les dataclasses du module le demandent
    spec.loader.exec_module(module)
    return module


def empreinte(nom: str) -> str:
    return cast(Callable[[str], str], methode().empreinte)(nom)


def motif(nom: str) -> re.Pattern[str]:
    return cast(Callable[[str], re.Pattern[str]], methode().motif)(nom)


def lire_homonymes(fichier: Path = FICHIER_HOMONYMES) -> frozenset[Couple]:
    """Les couples (document, empreinte) admis, lus et vérifiés par la méthode du 05."""
    m = methode()
    lire = cast(Callable[[Path, str, tuple[str, ...]], list[Any]], m.lire_liste)
    entrees = lire(fichier, "motif", cast(tuple[str, ...], m.MOTIFS_HOMONYMIE))
    return frozenset((str(e.doc_key), str(e.empreinte)) for e in entrees)


class Pseudonymes:
    """Les noms (un motif par empreinte), les homonymes admis et les signatures des
    libraires (document → nom). `repr` ne montre que des nombres ; le contrôle rend un
    nombre, jamais un nom."""

    __slots__ = ("_admis", "_empreintes_admises", "_motifs", "_signatures")

    def __init__(
        self,
        noms: Iterable[str],
        admis: Iterable[Couple],
        signatures: Mapping[str, str] | None = None,
    ) -> None:
        self._motifs = {empreinte(n): motif(n) for n in noms}
        self._admis = frozenset(admis)
        self._empreintes_admises = frozenset(e for _, e in self._admis)
        self._signatures = dict(signatures or {})

    def __repr__(self) -> str:
        return f"Pseudonymes(noms={self.nb_noms}, homonymes_admis={self.nb_admis})"

    @property
    def nb_noms(self) -> int:
        return len(self._motifs)

    @property
    def nb_admis(self) -> int:
        return len(self._admis)

    def empreintes_trouvees(self, texte: str) -> list[str]:
        """Les empreintes des noms présents dans `texte`, jamais les noms : le
        diagnostic du banc de mesure (la route n'emploie que `fautifs`)."""
        return [h for h, m in self._motifs.items() if m.search(texte)]

    def homonyme_admis(self, h: str) -> bool:
        """L'empreinte est-elle admise comme homonyme, pour un document au moins ?"""
        return h in self._empreintes_admises

    def fautifs(
        self, texte: str, passages: Iterable[tuple[str, str]], question: str = ""
    ) -> int:
        """Le nombre de noms présents dans `texte` et non admis. `passages` : les
        passages envoyés pour cette requête, `(doc_key, texte)` ; `question` : la
        question de la requête."""
        envoyes = list(passages)
        n = 0
        for h, m in self._motifs.items():
            if m.search(texte) is None:
                continue
            if any((doc, h) in self._admis and m.search(t) for doc, t in envoyes):
                continue
            if any(self._signe(doc, m) and m.search(t) for doc, t in envoyes):
                continue
            if h in self._empreintes_admises and m.search(question):
                continue
            n += 1
        return n

    def _signe(self, doc: str, m: re.Pattern[str]) -> bool:
        """Le nom est-il dans la signature du libraire de ce document ?"""
        signature = self._signatures.get(doc)
        return signature is not None and m.search(signature) is not None


def charger(
    pool: Pool,
    reglages: Reglages,
    fichier_homonymes: Path = FICHIER_HOMONYMES,
    signatures: Mapping[str, str] | None = None,
) -> Pseudonymes:
    """La liste du démarrage ; `DemarrageRefuse` (le nom de la vue ou du fichier,
    jamais un contenu) si elle ne se lit pas ou si elle est vide."""
    try:
        with base.transaction(pool, reglages) as cx:
            noms = [str(n) for (n,) in cx.execute(SQL_NOMS).fetchall() if n]
    except (ErreurBase, PoolTimeout) as exc:
        raise DemarrageRefuse(
            f"{VUE} illisible sous le rôle de l'API ({type(exc).__name__})"
        ) from None
    if not noms:
        raise DemarrageRefuse(
            f"{VUE} est vide : le contrôle « aucun nom de membre » serait sans objet"
        )
    erreur_liste = cast(type[Exception], methode().ListeInvalide)
    try:
        admis = lire_homonymes(fichier_homonymes)
    except (OSError, erreur_liste):
        raise DemarrageRefuse(
            f"liste des homonymes admis illisible : {fichier_homonymes.name}"
        ) from None
    return Pseudonymes(noms, admis, signatures)
