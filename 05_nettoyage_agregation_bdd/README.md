# preparation_bdd — exploration JSON & CSV

Objectif : préparer un environnement Python simple pour explorer des fichiers `.json`, `.jsonl` et `.csv` (aperçu, schéma/colonnes, statistiques rapides).

## Prérequis

- Python 3.11+

## Installation

```bash
uv sync --all-extras
```

Optionnel : crée un fichier `.env` (voir `.env.example`) pour définir `DATA_DIR`.

## Exemples

```bash
uv run python -m preparation_bdd csv data/sample.csv --head 10
uv run python -m preparation_bdd json data/sample.jsonl --limit 5
```

## Notes Git (données / exports)

Le `.gitignore` ignore par défaut :

- `data/*` (sauf `data/sample.csv` et `data/sample.jsonl`)
- les exports volumineux en `exports/**/*.csv` et `exports/**/*.parquet`
- les sorties `out_ms_*`

Si tu veux versionner un fichier ignoré (ex: un KPI en JSON), utilise `git add -f <fichier>`.

## Notebooks

Notebooks disponibles dans `notebooks/` (exemples) :

- `notebooks/analyse_kitsutoprated_fixed_v2.ipynb`
- `notebooks/analyse_ms_volumes_step1_parquet_csv_jsonb_ready.ipynb`
- `notebooks/analyse_ms_reviews_step2_parquet_csv.ipynb`

Conseils :

- sélectionne le kernel Python de `.venv`
- si tu vois `PermissionError: ... ~/.jupyter` (sandbox/droits), définis `JUPYTER_CONFIG_DIR`, `JUPYTER_DATA_DIR` et `JUPYTER_RUNTIME_DIR` vers des dossiers du projet (voir `.env.example`), puis redémarre VS Code / le notebook
- certains notebooks exportent en CSV + Parquet ; les dépendances correspondantes
  sont installées par `uv sync --all-extras`

## Commandes

```bash
uv run python -m preparation_bdd --help
uv run python -m preparation_bdd csv --help
uv run python -m preparation_bdd json --help
uv run python src/identity/wikidata_dump.py --help
```

### Mesures (lecture seule)

Elles ne décident rien et n'écrivent rien en base : elles instruisent, et
produisent un rapport JSON horodaté dans `data/rapports/`.

```bash
# Par quel SCRIPT passent les concordances d'auteur de l'étage 1 (dette 22.3).
DATABASE_URL='postgresql://manga_api@localhost:5432/apimanga' \
    PYTHONPATH=src uv run python -m identity.mesure_formes_auteur
```

**Ce que ce chiffre veut dire.** Dénominateur : les séries dont la décision
courante est `method='exact_author'`, `status='auto'` — celles dont l'identité
existe parce que le signal auteur a tranché. « Forme latine » : `forme_norm`
sans idéogramme ni kana — c'est la **graphie** qui est mesurée, pas le tag
`langue` de Wikidata, les deux ne coïncidant pas.

Mesure du **2026-08-25** : **100,00 %** (1 058 / 1 058). Sans
`wd_auteurs_formes`, l'étage 1 tomberait à **21** séries. Ces valeurs
remplacent les chiffres indicatifs antérieurs (99,6 % et 4 séries), qui
venaient d'une requête de diagnostic non conservée — cf. ETAT,
section « Dette 22.3 — le 99,6 % certifié : il vaut 100,00 % ».

### Corpus RAG (`bench`)

Reconstruit `bench.corpus_docs` / `bench.corpus_chunks` depuis
`manga.ms_reviews_all` et le snapshot Manga Sanctuary 2026-07, sans donnée
d'auteur. Règle, décisions et résultats : `rapports/corpus_decisions_20260928.md`.

```bash
export DATABASE_URL='postgresql://postgres@localhost:5432/apimanga'
uv run python -m corpus.construire --dry-run   # gardes, diff, contrôles §7, ROLLBACK
uv run python -m corpus.construire             # applique (un rejeu n'écrit rien)
uv run python -m corpus.construire --a-blanc   # vide + reconstruit, compare, ROLLBACK
uv run python -m corpus.mesurer                # mesures, session en lecture seule
```

Chaque commande écrit un rapport horodaté dans `rapports/`. Les exemples
d'auto-référence que produit `mesurer` contiennent du texte à juger : ils vont
dans `data/corpus_exemples/`, hors dépôt. L'état du banc de décembre, avant
reconstruction, est archivé dans `data/archives/bench_2025-12/` (voir son
`MANIFEST.md`).

**Plusieurs corpus coexistent** dans `bench` depuis la migration 021 (E3, étape 1) :
`v1` (48 090 documents, 66 290 fragments, découpage `char_1200_overlap_200`) et `v2`
(56 775 / 77 006, découpage par phrases). Chacun est **clos** : la base refuse toute
écriture dans un corpus clos, sauf extension explicite. `corpus.construire` nomme
`v1` et lui seul.

```bash
uv run python -m corpus.phrases --enregistrer   # inscrit la stratégie de découpage (une fois)
uv run python -m corpus.construire_v2 --dry-run # tout, contrôles compris, ROLLBACK
uv run python -m corpus.construire_v2           # construit, contrôle, clôt le v2
```

- **Le v2** : la règle du v1, avec trois différences et seulement trois
  (`config/corpus_v2.toml`) :
  - les résumés de série du raw de juillet, sous la forme « Résumé Manga <titre> », un
    saut de ligne, puis le résumé ;
  - le découpage par phrases (`corpus.phrases`, réglages et motifs dans
    `config/decoupage_phrases.toml` : 1 200 caractères, recouvrement d'une phrase de
    200 au plus) ;
  - le texte des critiques n'est plus masqué : seul le nom de l'auteur reste
    anonymisé.
- **Résumés exclus**, dans cet ordre : moins de 50 caractères ; faux résumé (le texte
  contient l'amorce d'un lien vers une chronique, ou une critique entière) ;
  pseudonyme dans le texte. Les pseudonymes sont contrôlés avant d'écrire, et le
  contrôle est bloquant.
- **Une seule porte d'écriture** : `corpus.ecriture.ecrire_corpus(curseur,
  corpus_id=…)`, corpus en argument nommé, sans défaut (`CONTRIBUTING.md`). Un test
  vérifie qu'aucune autre écriture des documents ou des fragments n'existe dans le
  module.
- **Lire un corpus** : les mesures et contrôles (`corpus.mesurer`,
  `evaluation.atteignabilite`, `evaluation.controles`, `evaluation.hors_catalogue`,
  `identity.propagation_kitsu`) lisent le corpus nommé (`--corpus`, là où
  l'option existe). Sinon, celui de l'encodage **en service**
  (`bench.v_encodage_en_service`), sinon le seul corpus. Avec plusieurs candidats,
  ils refusent. Depuis la promotion du 2026-10-10, le corpus en service est le
  **v2** : un chiffre d'atteignabilité doit dire son corpus (v1 : 8 718 séries sur
  14 670 ; v2 : 11 155).
- **Le rattachement d'un fragment à sa série** (`SQL_RATTACHEMENT`,
  `evaluation/atteignabilite.py`, que les modules 10 et 11 chargent par son chemin) :
  quatre sources — une critique (`ms_review`) et un résumé de série (`ms_synopsis`) par
  leur `series_id`, un synopsis Kitsu par le moyeu d'identité, et, depuis le corpus v3,
  une **critique de libraire** (`critique_libraire`) par le `series_id` de son
  document, comme une critique collectée. Une source qu'aucune branche ne nomme n'est
  rattachée à rien : la mesure s'arrête sur « fragment sans entité », voulu. La
  décomposition de l'atteignabilité compte les critiques de libraires à part (« par
  une critique de libraire ») sans changer les trois autres nombres ; sur un corpus
  qui n'en contient pas, rien ne change : sur le v2 réel (préproduction, lecture
  seule, 2026-12-10), le code d'avant et celui d'après rendent les mêmes 77 006
  lignes, de même empreinte.

**Construire une version depuis sa parente** (`corpus.construire_version`) : la
commande est générale, la configuration nomme la version, son parent, sa règle (inscrite
dans `bench.corpus.regle`) et la forme de l'en-tête des critiques de libraires.
L'option `--config` est obligatoire : aucune version par défaut. `--donnees` désigne
un autre dossier de listes des pseudonymes (défaut : `database/donnees`).

```bash
uv run python -m corpus.construire_version --config config/corpus_v3.toml --dry-run
uv run python -m corpus.construire_version --config config/corpus_v3.toml
```

- **La version** : les documents du parent dont la source n'est pas
  `critique_libraire`, et leurs fragments, recopiés en base tels quels (mêmes clés,
  mêmes textes, mêmes bornes, mêmes condensés ; ni relus depuis les fichiers bruts, ni
  redécoupés), plus un document `critique_libraire:<id>` par critique de libraire
  **publiée**. Le parent doit être clos et découpé par `config/decoupage_phrases.toml`,
  comme le seront les nouveaux documents. Une version suivante a pour parent celle qui
  la précède, sans nouveau code : son propre fichier de configuration.
- **Le document `critique_libraire`** : l'en-tête, un saut de ligne, puis le texte de
  la critique, **inchangé**. L'en-tête, sur une ligne (forme dans
  `config/corpus_v3.toml`) :
  `Critique de libraire <nom affiché> — Manga <titre>[ <tome>] — note <note>/10[ — <label>]`.
  Le tome et le label n'y paraissent que s'ils existent ; le label est son code, où
  chaque tiret bas devient une espace (`coup_de_coeur` : « coup de coeur »). L'en-tête
  tient sur une ligne : dans le nom affiché, le titre et le tome, chaque suite de
  blancs (saut de ligne, tabulation, espace insécable, séparateur de ligne Unicode)
  devient une espace, et un tome fait de blancs seulement n'y paraît pas ; le texte de
  la critique et les métadonnées gardent les valeurs de la base, à l'octet.
  Métadonnées : l'identifiant de la critique, `series_id`, le titre, `libraire` (le nom
  affiché), la note, le label, le tome, les dates de publication et de modification (en
  UTC), la longueur du texte. Une critique dont la série est absente du catalogue (ou
  n'y a pas de titre) arrête la construction.
- **Une critique retirée ou modifiée** : les `critique_libraire` du parent ne sont pas
  héritées, elles sont relues dans la vue — une critique retirée sort, le texte courant
  d'une critique modifiée entre, **à la version suivante**. Une version construite est
  close : un rejeu sans écart n'écrit rien ; après une publication, un retrait ou une
  modification (ou un nom affiché, un titre de série changés), le rejeu est refusé par
  la base, et la commande dit que ces changements
  demandent la version suivante.
- **Les pseudonymes**, contrôlés avant toute écriture, pour le nouveau type (les
  documents hérités l'ont été à la construction du parent ; l'égalité des nombres et
  des empreintes héritées, contrôlée en base, prouve qu'ils n'ont pas changé) : dans le
  texte du libraire, l'en-tête et les métadonnées, une occurrence d'un pseudonyme de
  membre n'est admise que si le couple (document, empreinte) figure aux homonymes
  admis ; une entrée `critique_libraire:` qui ne correspond plus à rien est une erreur.
  **La liste blanche** : le nom affiché du libraire qui signe le document, pour ce
  document seul et à l'endroit de sa signature (l'en-tête et le champ `libraire`) ; le
  bilan compte ces signatures. Messages et rapport : des nombres, des identifiants et
  des empreintes — ni texte de critique, ni nom de libraire.
- **La liste des homonymes admis** (`database/donnees/corpus_homonymes_admis.csv`)
  porte trois familles d'entrées : `ms_review:` et `kitsu:` (v1 et v2),
  `critique_libraire:` (versions construites par `corpus.construire_version`). **Chaque
  constructeur ne vérifie que les siennes.**
- **Élévation déclarée** : le module 05 lit le schéma `application` — les critiques
  des libraires — par la seule vue `application.v_critiques_publiees` (migration
  `030`), sous le rôle qui construit ; aucun droit n'est accordé à un rôle.
- La même porte d'écriture (`ecrire_corpus`, la version nommée) ; contrôles en base
  avant validation (sources, rattachement des critiques, une critique par publication,
  héritage égal au parent, parent inchangé, fragments) ; rapport
  `data/rapports/corpus_<version>_<dryrun|execution>_<horodatage>.md`, hors dépôt.
- **La durée** : environ 25 minutes par passage. Le passage réel du v3 dans la chaîne
  de livraison (préproduction, parent v2, 2026-12-11) le mesure à 1 551,9 s pour la
  construction à blanc avec les empreintes du parent (étape 1), et à 1 502,0 s pour la
  construction validée (étape 2). Le rapport de livraison le date :
  `14_chaine/livraisons/20261211T211927Z_critiques_libraires_v3.md`. La part de
  chaque requête n'a pas été mesurée ; aucun seuil de durée n'est promis.

### Jeu d'évaluation (bloc 2)

Le jeu s'écrit à la main dans `database/donnees/jeu_evaluation/v1/` (mode
d'emploi : `database/donnees/jeu_evaluation/README.md`). Ces commandes ne
rédigent rien et n'exécutent aucune récupération : elles **confirment** les
réponses écrites contre le catalogue, par titre exact, auteur ou identifiant, en
session lecture seule. Décisions et définitions :
`rapports/jeu_evaluation_point_a_20260929.md`.

```bash
export DATABASE_URL='postgresql://postgres@localhost:5432/apimanga'
uv run python -m evaluation.confirmer            # vérifie, rapporte, n'écrit rien
uv run python -m evaluation.confirmer --ecrire   # remplit series_id / titre_catalogue / confirmation
uv run python -m evaluation.atteignabilite       # part du catalogue que le corpus peut atteindre
uv run python -m evaluation.atteignabilite --corpus v1   # d'un corpus nommé
```

## Makefile

```bash
make setup
make lint
make test
```
