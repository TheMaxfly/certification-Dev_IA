"""Le rattachement d'une critique de libraire (corpus v3, spec 03) — base jetable.

Un fragment d'un document `critique_libraire` est rattaché à la série de son
document, comme un fragment de critique collectée : une branche de plus au
rattachement, et une seule. Ce qui doit tenir :

  - le fragment du libraire désigne la série de son document ;
  - une source inconnue n'est rattachée à rien (la mesure la refuse) ;
  - sur un corpus SANS critique de libraire, le rattachement, la décomposition
    et le marqueur « synopsis anglais seulement » rendent exactement ce que
    rendaient les requêtes d'avant, gelées ici VERBATIM (code de `develop` au
    commit `fd8fc52`) pour la seule non-régression ;
  - la décomposition compte les libraires à part, sans changer les nombres des
    trois autres sources ; une série atteinte par le seul libraire est
    atteignable ; un texte de libraire est un texte français.

Textes neutres et factices.
"""

from __future__ import annotations

import psycopg
import pytest

from evaluation import atteignabilite

#: Les requêtes d'avant la spec 03 du corpus v3 (`develop`, `fd8fc52`), gelées
#: VERBATIM : elles ne sont exécutées par rien d'autre que ce test.
SQL_RATTACHEMENT_AVANT = """
SELECT k.chunk_id,
       d.source,
       CASE d.source
         WHEN 'ms_review'      THEN d.series_id
         WHEN 'ms_synopsis'    THEN d.series_id
         WHEN 'kitsu_synopsis' THEN w.series_id::bigint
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

SQL_DECOMPOSITION_AVANT = f"""
WITH r AS ({SQL_RATTACHEMENT_AVANT}),
critique_doc AS (
  SELECT DISTINCT series_id FROM bench.corpus_docs
  WHERE corpus_id = %(corpus)s AND source IN ('ms_review', 'ms_synopsis')),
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
docs AS (SELECT series_id FROM critique_doc UNION SELECT series_id FROM kitsu_doc)
SELECT
  (SELECT count(*) FROM manga.ms_series_enriched)                 AS catalogue,
  (SELECT count(*) FROM c)                                        AS par_critique,
  (SELECT count(*) FROM k)                                        AS par_kitsu,
  (SELECT count(*) FROM c JOIN k USING (series_id))               AS les_deux,
  (SELECT count(*) FROM s)                                        AS par_resume,
  (SELECT count(*) FROM (SELECT series_id FROM c UNION SELECT series_id FROM k
                         UNION SELECT series_id FROM s) u)        AS atteignables,
  (SELECT count(*) FROM docs)                                     AS au_niveau_document
"""

SQL_SYNOPSIS_SEUL_AVANT = f"""
WITH r AS ({SQL_RATTACHEMENT_AVANT})
SELECT s.series_id
FROM unnest(%(series)s::bigint[]) AS s(series_id)
WHERE NOT EXISTS (SELECT 1 FROM r
                  WHERE r.series_id = s.series_id
                    AND r.source IN ('ms_review', 'ms_synopsis'))
  AND EXISTS (SELECT 1 FROM r
              WHERE r.series_id = s.series_id AND r.source = 'kitsu_synopsis')
"""

#: (doc_key, source, series_id, kitsu_id, fragments) — le corpus sans libraire.
DOCS_SANS = [
    ("ms_review:1", "ms_review", 3, None, 2),
    ("kitsu:900", "kitsu_synopsis", None, 900, 2),  # rattaché à la série 1
    ("kitsu:999", "kitsu_synopsis", None, 999, 2),  # rattaché à rien
    ("ms_synopsis:5", "ms_synopsis", 5, None, 2),
    ("kitsu:902", "kitsu_synopsis", None, 902, 2),  # rattaché à la série 2
]
#: Le même, plus des critiques de libraires.
DOCS_AVEC = DOCS_SANS + [
    ("critique_libraire:1", "critique_libraire", 6, None, 2),  # série 6 : seul
    ("critique_libraire:2", "critique_libraire", 2, None, 2),  # série 2 : + Kitsu
    ("critique_libraire:3", "critique_libraire", 7, None, 0),  # sans fragment
]
SERIES = [1, 2, 3, 4, 5, 6, 7]
SANS, AVEC = "v2", "v3"


def _lignes(cx, sql: str, corpus: str) -> list[tuple]:
    return cx.execute(sql + " ORDER BY k.chunk_id", {"corpus": corpus}).fetchall()


def _decomposition(cx, sql: str, corpus: str) -> dict:
    r = cx.execute(sql, {"corpus": corpus})
    return dict(zip([c.name for c in r.description], r.fetchone(), strict=True))


def _synopsis_seul(cx, sql: str, corpus: str) -> set[int]:
    return {s for (s,) in cx.execute(sql, {"series": SERIES, "corpus": corpus})}


@pytest.fixture
def corpus(base):
    """Le catalogue, le moyeu, et deux corpus : v2 (aucun libraire) et v3."""
    with psycopg.connect(base) as cx:
        for sid in range(1, 9):
            cx.execute(
                "INSERT INTO manga.ms_series_enriched (series_id, series_title)"
                " VALUES (%s, %s)",
                (sid, f"Série {sid}"),
            )
        cx.execute(
            "INSERT INTO manga.work_identity (series_id, kitsu_id) VALUES"
            " (1, '900'), (2, '902'), (4, '905')"
        )
        chunk = 100
        for nom, docs in ((SANS, DOCS_SANS), (AVEC, DOCS_AVEC)):
            cx.execute(
                "INSERT INTO bench.corpus (corpus_id, regle, chunking_id) SELECT %s,"
                " 'essai', chunking_id FROM bench.chunking_strategies"
                " WHERE name = 'char_1200_overlap_200'",
                (nom,),
            )
            for doc_key, source, sid, kid, fragments in docs:
                cx.execute(
                    "INSERT INTO bench.corpus_docs (corpus_id, doc_key, source,"
                    " series_id, kitsu_id, doc_text)"
                    " VALUES (%s, %s, %s, %s, %s, 'texte factice')",
                    (nom, doc_key, source, sid, kid),
                )
                for index in range(fragments):
                    chunk += 1
                    cx.execute(
                        "INSERT INTO bench.corpus_chunks (corpus_id, chunk_id,"
                        " doc_key, chunk_index, chunk_text)"
                        " VALUES (%s, %s, %s, %s, 'texte factice')",
                        (nom, chunk, doc_key, index),
                    )
    return base


def test_un_fragment_de_libraire_est_rattache_a_la_serie_de_son_document(corpus):
    with psycopg.connect(corpus) as cx:
        lignes = atteignabilite.rattachement(cx, AVEC)
    libraires = [r for r in lignes if r[1] == "critique_libraire"]
    assert libraires == [
        (121, "critique_libraire", 6, None),
        (122, "critique_libraire", 6, None),
        (123, "critique_libraire", 2, None),
        (124, "critique_libraire", 2, None),
    ]


def test_les_autres_lignes_ne_changent_pas_avec_des_libraires(corpus):
    with psycopg.connect(corpus) as cx:
        apres = atteignabilite.rattachement(cx, AVEC)
        avant = _lignes(cx, SQL_RATTACHEMENT_AVANT, AVEC)
    assert len(apres) == len(avant) == 14
    assert [r for r in apres if r[1] != "critique_libraire"] == [
        r for r in avant if r[1] != "critique_libraire"
    ]


def test_sans_libraire_le_rattachement_d_avant(corpus):
    with psycopg.connect(corpus) as cx:
        apres = atteignabilite.rattachement(cx, SANS)
        avant = _lignes(cx, SQL_RATTACHEMENT_AVANT, SANS)
    assert apres == avant and len(apres) == 10


def test_une_source_inconnue_n_est_rattachee_a_rien(corpus):
    with psycopg.connect(corpus) as cx:
        cx.execute(
            "INSERT INTO bench.corpus_docs (corpus_id, doc_key, source, series_id,"
            " doc_text) VALUES ('v3', 'autre:1', 'source_inconnue', 3, 'texte')"
        )
        cx.execute(
            "INSERT INTO bench.corpus_chunks (corpus_id, chunk_id, doc_key,"
            " chunk_index, chunk_text) VALUES ('v3', 500, 'autre:1', 0, 'texte')"
        )
        lignes = atteignabilite.rattachement(cx, AVEC)
    assert lignes[-1] == (500, "source_inconnue", None, None)


def test_sans_libraire_la_decomposition_d_avant(corpus):
    with psycopg.connect(corpus) as cx:
        apres, _ = atteignabilite.mesurer(cx, SANS)
        avant = _decomposition(cx, SQL_DECOMPOSITION_AVANT, SANS)
    assert apres.pop("par_libraire") == 0
    assert apres == avant
    assert avant == {
        "catalogue": 8,
        "par_critique": 1,
        "par_kitsu": 2,
        "les_deux": 0,
        "par_resume": 1,
        "atteignables": 4,
        "au_niveau_document": 4,
    }


def test_la_decomposition_compte_les_libraires_a_part(corpus):
    with psycopg.connect(corpus) as cx:
        apres, _ = atteignabilite.mesurer(cx, AVEC)
        avant = _decomposition(cx, SQL_DECOMPOSITION_AVANT, AVEC)
    assert apres["par_libraire"] == 2  # séries 6 et 2 ; la 7 n'a pas de fragment
    for source in ("catalogue", "par_critique", "par_kitsu", "les_deux", "par_resume"):
        assert apres[source] == avant[source], source


def test_une_serie_atteinte_par_le_seul_libraire_est_atteignable(corpus):
    with psycopg.connect(corpus) as cx:
        series = atteignabilite.atteignables(cx, AVEC)
        decomposition, _ = atteignabilite.mesurer(cx, AVEC)
    assert series == {1, 2, 3, 5, 6}
    assert decomposition["atteignables"] == len(series) == 5


def test_au_niveau_document_compte_les_documents_de_libraire(corpus):
    """La série 7 n'a qu'un document de libraire, sans fragment : comptée au
    niveau document, pas atteignable."""
    with psycopg.connect(corpus) as cx:
        decomposition, _ = atteignabilite.mesurer(cx, AVEC)
    assert decomposition["au_niveau_document"] == 6  # 1, 2, 3, 5, 6, 7


def test_sans_libraire_le_marqueur_d_avant(corpus):
    with psycopg.connect(corpus) as cx:
        apres = atteignabilite.synopsis_seul(cx, SERIES, SANS)
        avant = _synopsis_seul(cx, SQL_SYNOPSIS_SEUL_AVANT, SANS)
    assert apres == avant == {1, 2}


def test_un_texte_de_libraire_est_un_texte_francais(corpus):
    """La série 2 : un synopsis Kitsu et une critique de libraire — elle n'est
    plus « atteignable par synopsis anglais seulement »."""
    with psycopg.connect(corpus) as cx:
        apres = atteignabilite.synopsis_seul(cx, SERIES, AVEC)
        avant = _synopsis_seul(cx, SQL_SYNOPSIS_SEUL_AVANT, AVEC)
    assert avant == {1, 2}
    assert apres == {1}


def test_la_section_porte_la_ligne_des_libraires(corpus):
    with psycopg.connect(corpus) as cx:
        texte = atteignabilite.section(*atteignabilite.mesurer(cx, AVEC))
    assert "| atteintes par une critique de libraire (corpus v3) | 2 |" in texte
    assert "| **atteignables (union)** | **5 — 62,5 %** |" in texte
