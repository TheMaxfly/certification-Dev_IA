"""Retirer un encodage non terminé — corpus v3, spec 04 (P4). Un geste de Max, jamais
une étape de la chaîne.

    DATABASE_URL=… uv run python -m service_embedding.retrait --encodage <n>

Un encodage interrompu (arrêt pour le swap, clôture refusée : dette 9) reste non
terminé ; la chaîne refuse de le reprendre (un encodage relancé n'est pas un encodage
créé). Ce retrait en sort : il retire les vecteurs et la ligne de l'encodage, à quatre
conditions, toutes vérifiées dans la transaction qui retire, ligne verrouillée :

  1. l'encodage n'est pas terminé ;
  2. aucune ligne du journal des promotions ne le nomme — promu, refusé, remis en
     service, ou précédent (le journal n'admet que des encodages terminés : c'est
     une seconde garde) ;
  3. il n'est le parent d'aucun autre encodage (lu par `to_jsonb` : sans la
     migration 031, aucun) ;
  4. aucune mesure enregistrée ne le cite (`bench.eval_runs`).

Sinon : refus nommé, code 2, rien n'est retiré. Les vecteurs et la ligne sont
retirés par `encodage.retirer_encodage`, la sœur de `ecrire_vecteurs`, soumise à la
même règle et au même test. Les clés étrangères de la base (journal, parenté,
mesures) refuseraient aussi : elles sont une seconde garde, pas la première. Après le
retrait, la version peut être encodée de nouveau.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

import psycopg

from service_embedding.encodage import retirer_encodage


class RetraitRefuse(Exception):
    """Une des quatre conditions du retrait n'est pas tenue : rien n'est retiré."""


def retirer(dsn: str, encodage_id: int) -> dict:
    """Retire l'encodage s'il remplit les quatre conditions ; rend le bilan."""
    with psycopg.connect(dsn) as cx:
        ligne = cx.execute(
            "SELECT corpus_id, modele, termine_le IS NOT NULL FROM bench.encodages"
            " WHERE encodage_id = %s FOR UPDATE",
            (encodage_id,),
        ).fetchone()
        if ligne is None:
            raise RetraitRefuse(f"encodage {encodage_id} inconnu de bench.encodages")
        corpus_id, modele, termine = ligne
        if termine:
            raise RetraitRefuse(
                f"encodage {encodage_id} terminé : un encodage terminé ne se retire"
                " jamais"
            )
        (journal,) = cx.execute(
            "SELECT count(*) FROM bench.promotions"
            " WHERE encodage_id = %(e)s OR encodage_precedent_id = %(e)s",
            {"e": encodage_id},
        ).fetchone()
        if journal:
            raise RetraitRefuse(
                f"encodage {encodage_id} nommé par {journal} ligne(s) du journal des"
                " promotions"
            )
        (enfants,) = cx.execute(
            "SELECT count(*) FROM bench.encodages e"
            " WHERE (to_jsonb(e) ->> 'encodage_parent_id')::bigint = %s",
            (encodage_id,),
        ).fetchone()
        if enfants:
            raise RetraitRefuse(
                f"encodage {encodage_id} parent de {enfants} autre(s) encodage(s)"
            )
        (mesures,) = cx.execute(
            "SELECT count(*) FROM bench.eval_runs WHERE encodage_id = %s",
            (encodage_id,),
        ).fetchone()
        if mesures:
            raise RetraitRefuse(
                f"encodage {encodage_id} cité par {mesures} mesure(s) enregistrée(s)"
                " (bench.eval_runs)"
            )
        vecteurs = retirer_encodage(
            cx, corpus_id=corpus_id, encodage_id=encodage_id, modele=modele
        )
    return {
        "encodage_id": encodage_id,
        "corpus_id": corpus_id,
        "vecteurs_retires": vecteurs,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--encodage", type=int, required=True)
    args = parser.parse_args(argv)
    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        raise SystemExit("DATABASE_URL absente")
    try:
        bilan = retirer(dsn, args.encodage)
    except RetraitRefuse as refus:
        print(f"refus : {refus}", file=sys.stderr)
        return 2
    print(json.dumps(bilan, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
