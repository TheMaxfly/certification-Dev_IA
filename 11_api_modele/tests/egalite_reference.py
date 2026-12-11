"""La référence de l'égalité avec le banc : quel run comparer, et sa pièce confrontée à
ce que l'API sert (`tests/test_egalite_banc.py`).

- Encodage 3 en service : son run et l'empreinte de sa pièce, en dur ; rien ne change.
- Un autre encodage : le run donné par l'appelant (`API_MODELE_EGALITE_RUN`) ; sa pièce,
  au magasin MLflow du module 10, doit désigner l'encodage que l'API sert, le corpus
  qu'elle sert, et la mesure 8 limitée au catalogue. Aucun run donné : une condition
  manquante (échec si l'égalité est exigée, saut sinon).
- Un run donné ne remplace jamais le run en dur de l'encodage 3 : refus.

Aucune table n'est lue ici : l'encodage et le corpus servis sont ceux que rend
`/v1/info`. Éprouvé sans base par `tests/test_egalite_reference.py`.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

ENCODAGE_3 = 3
RUN_ENCODAGE_3 = "a3b7f0e025e4476ea4b60e7d0498876b"
EMPREINTE_RUN_ENCODAGE_3 = (
    "5184cc00c9773404629c31eb486e1c618bb3d4a4a1c9fdb2ca5ab0ee5276b50b"
)
#: Un identifiant de run MLflow : le chemin de la pièce en dépend.
FORME_RUN = re.compile(r"[0-9a-f]{32}")


class Manque(Exception):
    """Une condition manque : échec si l'égalité est exigée, saut sinon."""


class Refus(Exception):
    """La référence ne convient pas : refus nommé de comparer."""


@dataclass(frozen=True)
class Reference:
    run: str
    piece: Path
    #: Le run vient de l'appelant.
    donne: bool
    #: L'empreinte attendue de la pièce, connue pour le run de l'encodage 3 seul.
    empreinte: str | None


def piece_du_run(pieces: Path, run: str) -> Path:
    return pieces / run / "artifacts" / "resultat.json"


def reference(run_donne: str | None, pieces: Path) -> Reference:
    """Avant le démarrage : le run que le test comparera, et où est sa pièce."""
    if not run_donne:
        return Reference(
            RUN_ENCODAGE_3,
            piece_du_run(pieces, RUN_ENCODAGE_3),
            False,
            EMPREINTE_RUN_ENCODAGE_3,
        )
    if not FORME_RUN.fullmatch(run_donne):
        raise Refus(f"run donné mal formé : {run_donne!r} (32 caractères hexadécimaux)")
    empreinte = EMPREINTE_RUN_ENCODAGE_3 if run_donne == RUN_ENCODAGE_3 else None
    return Reference(run_donne, piece_du_run(pieces, run_donne), True, empreinte)


def lire_piece(ref: Reference) -> dict[str, Any]:
    """La pièce du run ; son empreinte vérifiée quand elle est connue."""
    if not ref.piece.is_file():
        if ref.donne:
            raise Refus(f"la pièce du run donné est absente : {ref.piece}")
        raise Manque(f"la pièce du run de référence est absente : {ref.piece}")
    octets = ref.piece.read_bytes()
    if ref.empreinte is not None and (
        hashlib.sha256(octets).hexdigest() != ref.empreinte
    ):
        raise Refus(f"la pièce du run {ref.run} n'a pas son empreinte")
    return cast(dict[str, Any], json.loads(octets))


def confronter(
    ref: Reference, piece: dict[str, Any], encodage: int, corpus: str
) -> None:
    """Après le démarrage : la référence contre l'encodage et le corpus que l'API
    déclare servir (`/v1/info`)."""
    if encodage == ENCODAGE_3:
        if ref.run != RUN_ENCODAGE_3:
            raise Refus(
                f"encodage 3 en service : sa référence est le run {RUN_ENCODAGE_3} ;"
                f" le run donné ({ref.run}) ne la remplace pas"
            )
    elif not ref.donne:
        raise Manque(
            f"l'encodage {encodage} est en service et aucun run de référence n'est"
            " donné (API_MODELE_EGALITE_RUN)"
        )
    if piece.get("encodage_id") != encodage:
        raise Refus(
            f"la pièce du run {ref.run} désigne l'encodage {piece.get('encodage_id')} ;"
            f" l'API sert l'encodage {encodage}"
        )
    if piece.get("corpus_id") != corpus:
        raise Refus(
            f"la pièce du run {ref.run} désigne le corpus {piece.get('corpus_id')} ;"
            f" l'API sert le corpus {corpus}"
        )
    if (piece.get("mesure"), piece.get("perimetre_entites")) != (8, "catalogue"):
        raise Refus(
            f"la pièce du run {ref.run} n'est pas la mesure 8 limitée au catalogue"
            f" (mesure {piece.get('mesure')}, périmètre"
            f" {piece.get('perimetre_entites')})"
        )
