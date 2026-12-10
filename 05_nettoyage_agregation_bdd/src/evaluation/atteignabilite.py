"""Atteignabilité — quelle part du catalogue le corpus peut-il seulement rendre ?

    uv run python -m evaluation.atteignabilite   # section de rapport, lecture seule

DÉFINITION (E6, 2026-09-29). Une série du catalogue est ATTEIGNABLE dans le
corpus `bench` si au moins un FRAGMENT de `bench.corpus_chunks` appartient à un
document rattaché à elle :

  - une critique (`ms_review`), par son `series_id` ;
  - un résumé de série (`ms_synopsis`, depuis le corpus v2), par son `series_id` ;
  - un synopsis Kitsu (`kitsu_synopsis`), dont le `kitsu_id` est rattaché à la
    série par le moyeu d'identité (`manga.work_identity`) — la cascade ;
  - une critique de libraire (`critique_libraire`, depuis le corpus v3), par le
    `series_id` de son document, comme une critique collectée.

Une source qu'aucune de ces quatre branches ne nomme n'est rattachée à rien : la
mesure s'arrête alors sur « fragment sans entité » (module 10), et c'est voulu.

Le fragment, et non le document : c'est sur les fragments que la récupération
opère. Un document sans fragment (plancher de 50 caractères du banc de
décembre) n'est pas atteignable, et l'écart est rapporté.

L'atteignabilité dépend du CORPUS mesuré, pas du jeu : elle n'est jamais écrite
dans le jeu, elle se recalcule à chaque mesure. Chaque mesure rend ses chiffres
sur toutes les questions et sur les questions atteignables.

LE CORPUS LU (2026-10-09, migration 021). Plusieurs versions du corpus
coexistent dans `bench` : chaque lecture porte sur UN corpus, nommé, sinon celui
de l'encodage en service (`corpus_lu`).

LE RATTACHEMENT, AU GRAIN FRAGMENT (2026-10-07). La règle ci-dessus est écrite
une seule fois, fragment par fragment : `SQL_RATTACHEMENT`. L'atteignabilité, sa
décomposition et le marqueur « synopsis seul » en sont dérivés ; le banc de
mesure (module 10) l'importe tel quel pour classer les fragments par entité.
"""

from __future__ import annotations

import os
import sys
from typing import Annotated

import psycopg
import typer

#: LA définition, au grain fragment : une ligne par fragment de
#: `bench.corpus_chunks`, avec la source de son document et ce à quoi il est
#: rattaché —
#:   - `series_id` : pour une critique, un résumé de série ou une critique de
#:     libraire, la série de son `series_id` ; pour un synopsis Kitsu, la série
#:     que le moyeu rattache à son `kitsu_id`, s'il y en a une (sinon NULL) ; pour
#:     une source inconnue, NULL — la mesure refuse alors le fragment ;
#:   - `kitsu_id` : celui du synopsis, rattaché ou non (NULL pour une critique).
#: Le moyeu porte `kitsu_id` et `series_id` UNIQUES : un synopsis est rattaché à
#: une série au plus, et un fragment n'a qu'une ligne. L'ENTITÉ d'un fragment est
#: sa série si elle existe, sinon son `kitsu_id`.
#: Tout ce qui suit en est dérivé ; la mesure et ce rapport exécutent ce
#: texte-ci, et lui seul.
SQL_RATTACHEMENT = """
SELECT k.chunk_id,
       d.source,
       CASE d.source
         WHEN 'ms_review'      THEN d.series_id
         WHEN 'ms_synopsis'    THEN d.series_id
         WHEN 'kitsu_synopsis' THEN w.series_id::bigint
         WHEN 'critique_libraire' THEN d.series_id
       END AS series_id,
       CASE d.source WHEN 'kitsu_synopsis' THEN d.kitsu_id END AS kitsu_id
FROM bench.corpus_chunks k
JOIN bench.corpus_docs d ON d.corpus_id = k.corpus_id AND d.doc_key = k.doc_key
LEFT JOIN manga.work_identity w
       ON d.source = 'kitsu_synopsis'
      AND w.kitsu_id = d.kitsu_id::text
      AND w.series_id IS NOT NULL
WHERE k.corpus_id = %(corpus)s
"""

#: Les séries atteignables : celles qu'au moins un fragment rattache.
SQL_ATTEIGNABLES = f"""
SELECT DISTINCT r.series_id
FROM ({SQL_RATTACHEMENT}) AS r
WHERE r.series_id IS NOT NULL
"""

#: Décomposition de l'atteignabilité par source : `c`, `k`, `s` et `l` viennent
#: du rattachement ; seul `au_niveau_document` (sans exiger de fragment) lit les
#: documents, puisque c'est précisément ce que le rattachement ne voit pas.
#: Les critiques de libraires (`l`, corpus v3) sont comptées à part, et entrent
#: dans l'union et dans le compte au niveau document : sur un corpus qui n'en
#: porte pas, tous les autres nombres sont ceux d'avant (décision du 2026-12-10).
SQL_DECOMPOSITION = f"""
WITH r AS ({SQL_RATTACHEMENT}),
critique_doc AS (
  SELECT DISTINCT series_id FROM bench.corpus_docs
  WHERE corpus_id = %(corpus)s
    AND source IN ('ms_review', 'ms_synopsis', 'critique_libraire')),
kitsu_doc AS (
  SELECT DISTINCT w.series_id::bigint AS series_id
  FROM bench.corpus_docs d
  JOIN manga.work_identity w ON w.kitsu_id = d.kitsu_id::text
  WHERE d.corpus_id = %(corpus)s AND d.source = 'kitsu_synopsis'
    AND w.series_id IS NOT NULL),
c AS (SELECT DISTINCT series_id FROM r
      WHERE source = 'ms_review' AND series_id IS NOT NULL),
k AS (SELECT DISTINCT series_id FROM r
      WHERE source = 'kitsu_synopsis' AND series_id IS NOT NULL),
s AS (SELECT DISTINCT series_id FROM r
      WHERE source = 'ms_synopsis' AND series_id IS NOT NULL),
l AS (SELECT DISTINCT series_id FROM r
      WHERE source = 'critique_libraire' AND series_id IS NOT NULL),
docs AS (SELECT series_id FROM critique_doc UNION SELECT series_id FROM kitsu_doc)
SELECT
  (SELECT count(*) FROM manga.ms_series_enriched)                 AS catalogue,
  (SELECT count(*) FROM c)                                        AS par_critique,
  (SELECT count(*) FROM k)                                        AS par_kitsu,
  (SELECT count(*) FROM c JOIN k USING (series_id))               AS les_deux,
  (SELECT count(*) FROM s)                                        AS par_resume,
  (SELECT count(*) FROM l)                                        AS par_libraire,
  (SELECT count(*) FROM (SELECT series_id FROM c UNION SELECT series_id FROM k
                         UNION SELECT series_id FROM s
                         UNION SELECT series_id FROM l) u)        AS atteignables,
  (SELECT count(*) FROM docs)                                     AS au_niveau_document
"""

#: Séries que la cascade rattache à une œuvre Kitsu, mais qu'aucun synopsis
#: Kitsu du corpus n'atteint. Depuis le 2026-09-29, la part Kitsu vient du raw
#: de juillet (`corpus.kitsu`) : une œuvre rattachée n'y manque que si elle n'a
#: pas de synopsis dans ce snapshot — le bilan du chargeur le compte à part
#: (« rattachées écartées faute de synopsis »), et les deux chiffres doivent
#: coïncider.
SQL_DEFAUT_KITSU = """
WITH liees AS (
  SELECT w.series_id, w.kitsu_id::bigint AS kitsu_id
  FROM manga.work_identity w WHERE w.kitsu_id IS NOT NULL),
docs AS (
  SELECT d.kitsu_id,
         EXISTS (SELECT 1 FROM bench.corpus_chunks k
                 WHERE k.corpus_id = d.corpus_id AND k.doc_key = d.doc_key)
           AS a_fragment
  FROM bench.corpus_docs d
  WHERE d.corpus_id = %(corpus)s AND d.source = 'kitsu_synopsis')
SELECT
  (SELECT count(*) FROM liees) AS liees_par_la_cascade,
  (SELECT count(*) FROM liees l
    WHERE NOT EXISTS (SELECT 1 FROM docs d
                      WHERE d.kitsu_id = l.kitsu_id AND d.a_fragment))
    AS sans_synopsis_atteignable,
  (SELECT count(*) FROM liees l
    WHERE NOT EXISTS (SELECT 1 FROM docs d WHERE d.kitsu_id = l.kitsu_id))
    AS sans_document_au_corpus,
  (SELECT count(*) FROM liees l
    WHERE EXISTS (SELECT 1 FROM docs d
                  WHERE d.kitsu_id = l.kitsu_id AND NOT d.a_fragment))
    AS document_sans_fragment
"""

#: Le marqueur « atteignable par synopsis anglais seulement » (décision du
#: 2026-09-30) : aucun texte français à fragment (critique, résumé de série
#: depuis le corpus v2, ou critique de libraire depuis le corpus v3), mais un
#: synopsis Kitsu à fragment
#: rattaché par la cascade. Comme l'atteignabilité, il dépend du CORPUS mesuré :
#: CALCULÉ à chaque mesure, JAMAIS écrit dans le jeu. Il partage F3 (et toute
#: famille) en deux sous-groupes — le lexical français se tait par la langue,
#: pas par la paraphrase. Seuls les contrôles du jeu (`evaluation.controles`) le
#: lisent, à titre d'information : ni la mesure ni l'API.
SQL_SYNOPSIS_SEUL = f"""
WITH r AS ({SQL_RATTACHEMENT})
SELECT s.series_id
FROM unnest(%(series)s::bigint[]) AS s(series_id)
WHERE NOT EXISTS (SELECT 1 FROM r
                  WHERE r.series_id = s.series_id
                    AND r.source IN ('ms_review', 'ms_synopsis',
                                     'critique_libraire'))
  AND EXISTS (SELECT 1 FROM r
              WHERE r.series_id = s.series_id AND r.source = 'kitsu_synopsis')
"""

#: LE CORPUS LU (migration 021 : plusieurs versions coexistent dans `bench`).
#: Nommé par l'appelant ; sinon, celui de l'encodage en service ; sinon — base
#: sans journal — le seul corpus de la base. Plusieurs corpus et aucun encodage en
#: service : on refuse de deviner.
SQL_CORPUS_PAR_DEFAUT = """
SELECT coalesce(
  (SELECT corpus_id FROM bench.v_encodage_en_service),
  (SELECT min(corpus_id) FROM bench.corpus HAVING count(*) = 1))
"""


class CorpusNonDesigne(Exception):
    """Plusieurs corpus, aucun en service : le corpus lu doit être nommé."""


def corpus_lu(cx: psycopg.Connection, corpus_id: str | None = None) -> str:
    if corpus_id is not None:
        return corpus_id
    (corpus,) = cx.execute(SQL_CORPUS_PAR_DEFAUT).fetchone()
    if corpus is None:
        raise CorpusNonDesigne(
            "plusieurs corpus dans bench et aucun encodage en service : "
            "nommer le corpus lu"
        )
    return corpus


app = typer.Typer(add_completion=False, help=__doc__)


def rattachement(cx: psycopg.Connection, corpus_id: str | None = None) -> list[tuple]:
    """(chunk_id, source, series_id, kitsu_id) de chaque fragment du corpus."""
    return cx.execute(
        SQL_RATTACHEMENT + " ORDER BY k.chunk_id", {"corpus": corpus_lu(cx, corpus_id)}
    ).fetchall()


def atteignables(cx: psycopg.Connection, corpus_id: str | None = None) -> set[int]:
    return {
        s for (s,) in cx.execute(SQL_ATTEIGNABLES, {"corpus": corpus_lu(cx, corpus_id)})
    }


def synopsis_seul(
    cx: psycopg.Connection, series_ids: list[int], corpus_id: str | None = None
) -> set[int]:
    """Parmi ces séries, celles que seul un synopsis Kitsu (anglais) atteint."""
    return {
        s
        for (s,) in cx.execute(
            SQL_SYNOPSIS_SEUL,
            {"series": list(series_ids), "corpus": corpus_lu(cx, corpus_id)},
        )
    }


def mesurer(cx: psycopg.Connection, corpus_id: str | None = None) -> tuple[dict, dict]:
    p = {"corpus": corpus_lu(cx, corpus_id)}
    d = cx.execute(SQL_DECOMPOSITION, p)
    decomposition = dict(
        zip([c.name for c in d.description], d.fetchone(), strict=True)
    )
    k = cx.execute(SQL_DEFAUT_KITSU, p)
    defaut = dict(zip([c.name for c in k.description], k.fetchone(), strict=True))
    return decomposition, defaut


def section(decomposition: dict, defaut: dict) -> str:
    def n(x: int) -> str:
        return f"{x:_}".replace("_", " ")

    t = decomposition
    pct = 100 * t["atteignables"] / t["catalogue"] if t["catalogue"] else 0
    return "\n".join(
        [
            "## Atteignabilité",
            "",
            "**Définition.** Une série du catalogue est atteignable si au moins un "
            "**fragment** du corpus appartient à un document rattaché à elle : une "
            "critique, un résumé de série ou une critique de libraire par son "
            "`series_id`, ou un synopsis "
            "Kitsu dont le `kitsu_id` "
            "est rattaché à la série par `manga.work_identity`. La requête exacte :",
            "",
            "```sql" + SQL_ATTEIGNABLES.rstrip() + "\n```",
            "",
            "| | Séries |",
            "|---|---:|",
            f"| Catalogue (`ms_series_enriched`) | {n(t['catalogue'])} |",
            f"| atteintes par une critique | {n(t['par_critique'])} |",
            f"| atteintes par un synopsis Kitsu, via la cascade "
            f"| {n(t['par_kitsu'])} |",
            f"| dont par les deux | {n(t['les_deux'])} |",
            f"| atteintes par un résumé de série (corpus v2) | {n(t['par_resume'])} |",
            f"| atteintes par une critique de libraire (corpus v3) "
            f"| {n(t['par_libraire'])} |",
            f"| **atteignables (union)** | **{n(t['atteignables'])} — "
            f"{pct:.1f} %**".replace(".", ",")
            + " |",
            f"| au niveau document (sans exiger de fragment) | "
            f"{n(t['au_niveau_document'])} |",
            "",
            "**Rattachées à Kitsu, sans synopsis atteignable.** Séries que la cascade "
            "rattache à une œuvre Kitsu, mais qu'aucun synopsis du corpus n'atteint. "
            "La part Kitsu venant du raw de juillet, une œuvre rattachée n'y manque "
            "que faute de synopsis dans ce snapshot (règle K1) :",
            "",
            "| | Séries |",
            "|---|---:|",
            f"| rattachées à Kitsu par la cascade "
            f"| {n(defaut['liees_par_la_cascade'])} |",
            f"| **sans synopsis atteignable** | "
            f"**{n(defaut['sans_synopsis_atteignable'])}** |",
            f"| — sans document Kitsu au corpus (pas de synopsis dans le snapshot) | "
            f"{n(defaut['sans_document_au_corpus'])} |",
            f"| — document au corpus, sans fragment | "
            f"{n(defaut['document_sans_fragment'])} |",
            "",
        ]
    )


@app.command()
def principal(
    # `Annotated` : appelée directement en Python (tests), le défaut reste None.
    corpus: Annotated[
        str | None,
        typer.Option("--corpus", help="Corpus lu (défaut : celui en service)."),
    ] = None,
) -> None:
    """Imprime la section « Atteignabilité », en session lecture seule."""
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise typer.BadParameter("DATABASE_URL n'est pas définie.")
    # Lecture seule dès la PREMIÈRE requête : `SET SESSION CHARACTERISTICS` ne
    # vaudrait que pour les transactions suivantes, pas pour celle qu'il ouvre.
    with psycopg.connect(url, options="-c default_transaction_read_only=on") as cx:
        typer.echo(section(*mesurer(cx, corpus)))


if __name__ == "__main__":
    sys.exit(app())
