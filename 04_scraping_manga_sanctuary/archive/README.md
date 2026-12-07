# Archive du module 04

Ce dossier conserve, pour l'historique, des fichiers qui ne servent ni à la collecte
ni à la construction de la base `apimanga`. Ils ne sont **plus maintenus, sont exclus
de Ruff et ne s'exécutent pas tels quels**. Ils ont été archivés le 2026-12-08, et
`git log --follow` retrouve l'historique de chacun malgré le déplacement.

## `gabarit/` : des squelettes générés, jamais utilisés

| Fichier | Emplacement d'origine | Ce que c'est |
|---|---|---|
| `main.py` | racine du module | le squelette de `uv init`, qui affiche « Hello from scraping! » ; rien ne l'appelle |
| `middlewares.py` | `manga_sanctuary/manga_sanctuary/` | le gabarit de `scrapy startproject` ; ses deux classes ne sont jamais activées, et les lignes qui les citent restent commentées dans `settings.py` |

La collecte passe par `scripts/run_scrape.py`, qui lance l'araignée
`manga_sanctuary_volumes`.
