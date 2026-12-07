# Archive du module 01

Éléments conservés pour l'historique, **non maintenus, hors Ruff, non exécutables
tels quels** : leurs chemins internes (`scripts/…`, `src/…`) datent de leur
emplacement d'origine. Aucun ne sert à la construction de la base du projet,
`apimanga`. Archivés le 2026-12-07 ; l'historique Git de chaque fichier suit le
déplacement (`git log --follow`).

Le module actif se limite à la collecte (`scripts/run_scrape.py`, les araignées) et
à la validation Great Expectations (`scripts/run_all_validations_gx110.py`).

## `import_manganews/` — chargement vers la base distincte `manganews`

| Fichier | Rôle | Dernier usage relevé |
|---|---|---|
| `backfill_jsonl.py` | remettait les JSONL de décembre 2025 au schéma attendu par les contrôles (version, date de collecte, indicateurs) ; les araignées produisent ces champs depuis le 2026-01-04 | janvier 2026 |
| `run_import_series.py` | JSONL → `manga.mn_series_staging` (par `run_id`) → upsert `manga.mn_series` | janvier 2026 : `mn_series` porte 11 415 séries, collectées au plus tard le 2025-12-31 |
| `run_import_populaires.py` | même chaîne pour `manga.mn_populaires` | janvier 2026 |
| `run_pipeline_backfill_then_validate.py` | enveloppe de `run_all_validations_gx110.py --do-backfill`, appelée par `run_prod_import.py` | janvier 2026 |
| `run_prod_import.py` | validation, import, journal `manga.mn_import_runs`, purge du staging de plus de 30 jours | 2026-01-06, deux passages « populaires » |
| `run_pipeline_backfill_validate_import.py` | variante sans journal d'audit, appelée par aucun script | aucun relevé |

La base `manganews` n'est relue par aucun module : les snapshots du 2026-07-14
(11 717 séries) et du 2026-09-07 (11 781) n'y ont pas été chargés. L'option
`--do-backfill` de `run_all_validations_gx110.py` a été retirée avec ce dossier.

## `prototype_rag/` — premier essai RAG, janvier 2026

`run_embeddings_e5_pgvector.py`, `run_embeddings_resume_missing.py` (encodage
`multilingual-e5` par Ollama vers `manga.mn_series_chunks`, 13 046 fragments, dernier
encodage le 2026-01-12) et `rag_search.py` (recherche sur ces fragments).
Remplacés par les modules 09, 10 et 11. Leurs dépendances (`requests`, `pgvector`)
ne figuraient pas au `pyproject.toml`.

## `gabarit_scrapy/` — code Scrapy jamais activé

- `items.py` : `MangaNewsSeriesItem`, jamais importé (les araignées émettent des
  dictionnaires) ;
- `middlewares.py` : gabarit de `scrapy startproject`, jamais activé.

## `great_expectations/` — configurations non lues

`gx/` (GX 1.x) et `great_expectations_017_backup/` (GX 0.17) : les validateurs
utilisent un contexte éphémère (`gx.get_context(mode="ephemeral")`) et ne lisent
aucun de ces dossiers.

## `etat_scrapy_2025-12/` — files d'un crawl de décembre 2025

`checkpoints_job_state/` (anciennement `data/checkpoints/job_state/`) et
`job_state/` : états `JOBDIR` de Scrapy versionnés à l'époque. Le lanceur actuel
crée une file neuve par run sous `data/runs/`, ignoré par Git.
