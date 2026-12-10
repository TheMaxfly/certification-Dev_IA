"""La mesure et la critique de libraire (corpus v3, spec 03) — base jetable.

Le rattachement est celui du module 05, lu tel quel depuis son fichier
(`entites.FICHIER_ATTEIGNABILITE`) : un fragment de critique de libraire est rangé
sous la série de son document ; une source que le rattachement ne nomme pas
arrête toujours la mesure (« fragment sans entité »). Textes factices.
"""

from __future__ import annotations

import psycopg
import pytest

from mesures_recherche import entites


def semer(dsn: str, documents: list[tuple[str, str, int]]) -> None:
    """Deux séries, un corpus v3, un fragment par document (chunk_id 201…)."""
    with psycopg.connect(dsn) as cx:
        for sid in (1, 2):
            cx.execute(
                "INSERT INTO manga.ms_series_enriched (series_id, series_title)"
                " VALUES (%s, %s)",
                (sid, f"Série {sid}"),
            )
        cx.execute(
            "INSERT INTO bench.corpus (corpus_id, regle, chunking_id) SELECT 'v3',"
            " 'essai', chunking_id FROM bench.chunking_strategies"
            " WHERE name = 'char_1200_overlap_200'"
        )
        for i, (doc_key, source, sid) in enumerate(documents):
            cx.execute(
                "INSERT INTO bench.corpus_docs (corpus_id, doc_key, source,"
                " series_id, doc_text) VALUES ('v3', %s, %s, %s, 'texte factice')",
                (doc_key, source, sid),
            )
            cx.execute(
                "INSERT INTO bench.corpus_chunks (corpus_id, chunk_id, doc_key,"
                " chunk_index, chunk_text) VALUES ('v3', %s, %s, 0, 'texte factice')",
                (201 + i, doc_key),
            )


def test_la_mesure_range_le_fragment_du_libraire_sous_sa_serie(base):
    semer(
        base,
        [
            ("ms_review:1", "ms_review", 1),
            ("critique_libraire:1", "critique_libraire", 2),
        ],
    )
    with psycopg.connect(base) as cx:
        e = entites.charger(cx, "v3")
    assert e.chunk_ids.tolist() == [201, 202]
    libraire = int(e.entite[1])
    assert bool(e.est_serie[libraire]) and int(e.identifiant[libraire]) == 2
    assert e.atteignables == frozenset({1, 2})


def test_une_source_inconnue_arrete_toujours_la_mesure(base):
    semer(
        base,
        [
            ("ms_review:1", "ms_review", 1),
            ("autre:1", "source_inconnue", 2),
        ],
    )
    with (
        psycopg.connect(base) as cx,
        pytest.raises(ValueError, match="202 sans entité"),
    ):
        entites.charger(cx, "v3")
