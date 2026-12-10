# database — migrations PostgreSQL versionnées

Schéma de la base `apimanga` en **fichiers SQL versionnés**, joués par un runner
minimal. Objectif : que le schéma soit reconstructible depuis le dépôt, et que
l'écart entre le dépôt et une base réelle soit **détectable**.

## Pourquoi PostgreSQL

Trois contraintes du projet ont dicté ce choix.

Le modèle est **multi-entités et fortement contraint** : 32 tables, 20 clés
étrangères, des identités qui doivent rester cohérentes entre quatre sources.
L'intégrité référentielle et les transactions DDL sont ici des besoins — une
migration qui échoue à mi-parcours ne doit laisser aucun schéma intermédiaire.

Les données sont **partiellement semi-structurées** : genres, tags et
correspondances externes vivent en `jsonb`, indexés en GIN. Le référentiel
accueille donc du vocabulaire ouvert sans renoncer aux contraintes sur le reste.

La **mise à disposition** suppose une recherche plein texte, des vues, et des
rôles de lecture seule vérifiables. Trois mécanismes natifs, sans composant
supplémentaire à installer ni à documenter — ce qui compte pour une procédure
d'installation reproductible.

Un moteur documentaire aurait accueilli le semi-structuré sans porter les
contraintes d'intégrité que la cascade d'identité exige. Un moteur strictement
relationnel aurait imposé de normaliser des vocabulaires dont la forme varie
selon la source.

## Usage

```bash
export DATABASE_URL='postgresql://postgres@localhost:5432/apimanga' # mot de passe via ~/.pgpass
uv run python migrate.py status          # appliquées / en attente
uv run python migrate.py up              # applique tout ce qui manque
uv run python migrate.py up --target 001 # s'arrête à 001 incluse
uv run python migrate.py mark-applied 000 # enregistre SANS exécuter (cf. 000)
uv run --extra dev pytest tests/         # suite sur base jetable (Docker)
```

## Ce qui est livré

| Migration | Contenu |
|---|---|
| `000_baseline.sql` | **baseline d'héritage** : le schéma qui préexistait au versionnement — `ms_*`, `kitsu_*`, `rag_*` et les vues RAG (module 05), schéma `bench` (module 06) |
| `001_socle_identite.sql` | schémas `manga` et `staging` ; `work_identity`, `volume_identity`, `match_decision` + vue `v_match_current` |
| `002_staging_referentiels.sql` | staging des référentiels : `wd_*` (pivot Wikidata), `kitsu_formes`, `mi_sorties` / `mi_series` (Manga Insight) |
| `003_evolution_ms.sql` | évolution `ms_*` pour le snapshot 2026-07 : `volume_ean`, `work_uid` (moyeu), `review_grain` ; table `ms_formes` + index trigramme |
| `004_staging_ms.sql` | staging du snapshot Manga Sanctuary : `staging.ms_volumes` (39 clés), `staging.ms_reviews` (12 clés) |
| `005_unicite_review_url.sql` | index UNIQUE partiel sur `ms_reviews_all.review_url` — la clé d'upsert du cycle mensuel |
| `006_referentiels.sql` | référentiels typés de la cascade : `staging.kitsu_mappings` ; `manga.wd_pivot` / `wd_formes` / `wd_auteurs` ; `manga.kitsu_mappings` / `kitsu_formes` |
| `007_referentiel_mi.sql` | Manga Insight typé : `manga.mi_sorties` / `mi_series` + vue `v_mi_ean_multiples` |
| `008_hydratation_auteurs_jawiki.sql` | préalables à l'étage 1 : `wd_pivot.wiki_ja`, hydratation des auteurs Wikidata |
| `009_referentiel_kitsu_staff_meta.sql` | ce qu'exige l'étage 2 : `kitsu_staff`, `kitsu_meta`, élargissement du CHECK des méthodes |
| `010_avis_llm.sql` | `manga.llm_avis` — le juge écrit ses avis hors du journal des décisions |
| `011_methode_human_review.sql` | `human_review` au CHECK des méthodes : la correction humaine devient traçable |
| `012_roles_lecture.sql` | **accès en consultation** : rôle de groupe `manga_ro`, `SELECT` sur `manga` et rien d'autre (cf. « Accès en consultation ») |
| `013_referentiel_genres.sql` | **référentiel de genres** : `genre_ref` (codes + libellés fr/en/ja) et `genre_mapping` (libellé brut → code) — schéma seul, contenu dans `donnees/` (cf. « Données de référence ») |
| `014_hierarchie_genres.sql` | `genre_ref.type` (genre \| format) et `genre_ref.parent` — FK **DEFERRABLE**, auto-référencée : c'est l'état à la validation qui doit être correct, pas l'ordre d'écriture |
| `015_personnages_multisources.sql` | **personnages** multi-sources : tables à noms neutres et colonne `source` obligatoire (Kitsu, puis Wikipédia français), formes typées et indexées, graphie japonaise sur index dédié |
| `016_jeu_evaluation.sql` | **jeu d'évaluation** du bloc 2, au grain entité : `bench.eval_jeux` / `eval_questions` / `eval_attendus` / `eval_mesures`, sans aucun lien vers `corpus_docs` ; règles tenues par `CHECK`, FK vers le catalogue, déclencheur différé (nombre de séries attendues) et immuabilité d'une version gelée |
| `017_hors_catalogue_toute_famille.sql` | l'issue `reconnue_hors_catalogue` admise dans **toute famille**, en reconnaissance — la réserve F1/F2 de 016 était trop étroite (un romaji jamais édité relève de F5). Un CHECK remplacé |
| `018_methode_kitsu_propagation.sql` | `kitsu_propagation` au CHECK des méthodes : l'étage qui propage le `kitsu_id` d'une identité déjà décidée, par ses identifiants MAL / AniList. Une valeur ajoutée, aucune table ni donnée |
| `019_famille_par_reference.sql` | **F11 « par référence »** au jeu d'évaluation : les CHECK de la famille (`eval_questions`) et de la portée d'une mesure (`eval_mesures`) s'ouvrent à F11 — la similarité à un titre connu, dont la référence n'est pas une réponse |
| `020_vecteurs_pgvector.sql` | **pgvector dans la chaîne** (`CREATE EXTENSION vector`, **superutilisateur**) et l'encodage E2 : `bench.encodages` (ce qui a produit les vecteurs) et une table de vecteurs **par modèle**, `vecteurs_bge_m3` en `vector(1024)` et `vecteurs_embeddinggemma` en `vector(768)` — unitaires (CHECK), clé `chunk_id` vers `corpus_chunks` **sans cascade**, aucun index approximatif (cf. « Notes sur `020` ») |
| `021_corpus_cohabitation.sql` | **Plusieurs corpus et plusieurs encodages côte à côte** (E3, étape 1) : `bench.corpus` (une ligne par version : règle, découpage, clôture) ; `corpus_id` sur les documents, les fragments, les encodages et les vecteurs, clé des documents `(corpus_id, doc_key)`, vecteurs identifiés par `(encodage_id, chunk_id)` et reliés à leur corpus par clés composites ; **journal des promotions** en ajout seul et vue `v_encodage_en_service` ; `eval_runs` (corpus et encodage d'un run) ; **un corpus clos refuse toute écriture**, sauf `bench.autoriser_extension` (insertion seule). Aucune élévation de privilège (cf. « Notes sur `021` ») |
| `022_role_verification.sql` | **lecture de vérification** : rôle de groupe `verif_ro`, `SELECT` sur `manga`, `bench` et `public.schema_migrations` — l'étape « état d'apimanga » de `make verify-poste` (cf. « La lecture de vérification ») |
| `023_role_modele.sql` | **lecture de l'API du modèle** (module 11) : rôle de groupe `modele_ro`, `SELECT` **énumérés** — six relations de `bench` (corpus, documents, fragments, registre des encodages, vecteurs EmbeddingGemma, encodage en service) et quatre colonnes de `manga` (rattachement et titre) ; aucun droit par défaut (cf. « La lecture de l'API du modèle ») |
| `024_vue_pseudonymes.sql` | **la vue `manga.v_pseudonymes`** : les pseudonymes distincts, seule chose que `modele_ro` lit de la table des critiques, pour le contrôle « aucun nom de membre » de la route de réponse ; un droit, élévation déclarée |
| `025_vue_metadonnees_serie.sql` | **la vue `manga.v_metadonnees_serie`** : disponibilité, nombre de tomes et sa source, statut, public, année française par série, calculés à la lecture sur les volumes, la fiche, le moyeu et Kitsu, règles dans `COMMENT ON VIEW` ; un droit pour `modele_ro`, élévation déclarée, aucune table, aucune donnée |
| `026_auteurs_metadonnees_serie.sql` | **les auteurs dans `manga.v_metadonnees_serie`** : le scénariste puis le dessinateur, tels quels, un même nom une fois, une colonne de plus sur la vue (`CREATE OR REPLACE`) ; aucun droit, aucune table, aucune donnée |
| `027_schema_application.sql` | **le schéma `application`** (E4) : les six tables de l'application du libraire — `comptes`, `critiques`, `journal_actions`, `listes`, `couts_jour`, `reglages` —, toutes en une migration ; le rôle de groupe `app_rw`, qui écrit là et n'a **rien** ailleurs, pas même en lecture ; journal en ajout seul et critiques sans suppression, **par les droits** ; aucune clé étrangère vers le catalogue (cf. « L'écriture de l'application ») |
| `028_recherche_normalisation.sql` | **la normalisation de la recherche du catalogue** (E4, lot 2b) : l'extension `unaccent` (et `pg_trgm`, déjà là), la fonction `manga.normaliser(text)` — `lower(public.unaccent('public.unaccent'::regdictionary, …))`, `IMMUTABLE` parce que le dictionnaire est nommé et qualifié —, quatre index GIN de trigrammes sur ses valeurs (titre, autres titres, scénariste, dessinateur) ; aucune colonne, aucune donnée, aucun droit ; l'API data (02) la détecte et garde la table du lot 2a en repli |
| `029_quota_comptes.sql` | **le compteur de questions par compte et par jour** (E4, lot 2b) : `application.questions_jour` (compte, jour civil UTC, nombre), le quota des comptes clients du conseiller ; aucun texte ; part avec le compte (`ON DELETE CASCADE`) ; `app_rw` : `SELECT`, `INSERT`, `UPDATE`, pas de `DELETE` |
| `030_vue_critiques_publiees.sql` | **la vue des critiques publiées des libraires** (corpus v3, spec 01) : `application.v_critiques_publiees` — l'identifiant, `series_id`, le libellé du tome, le texte, la note, le label, les deux dates et le nom affiché du libraire, pour les seules critiques au statut `publiee` ; ni identifiant de compte, ni pseudo, ni empreinte de mot de passe. La seule porte par laquelle la construction du corpus (module 05, `corpus.construire_version`) lit le schéma `application` ; **aucun droit accordé** (élévation déclarée en tête, non `security_invoker`, comme `024`) ; **en attente** jusqu'à la mise en production du corpus v3 |
| `031_encodages_derives.sql` | **le parent d'un encodage et ses vecteurs repris** (corpus v3, spec 02) : deux colonnes nullables sur `bench.encodages`, `encodage_parent_id` (clé `(encodage_parent_id, modele)` vers `(encodage_id, modele)` : le parent existe et encode avec le même modèle) et `nb_vecteurs_repris` (≥ 0, au plus `nb_fragments`) ; le nombre est présent si, et seulement si, l'encodage a un parent et est terminé. Écrites par l'encodage dérivé du module 09 (`--parent`) ; ni table, ni vue, ni donnée, ni droit, ni élévation ; **en attente** jusqu'à la mise en production du corpus v3 |

## `000` — la frontière héritage / versionné

`apimanga` a été construite **avant** que son schéma ne soit versionné. Les tables
du module 05 et le schéma `bench` du module 06 existaient déjà quand `001` est
arrivée — c'est pourquoi `001` crée ses schémas en `IF NOT EXISTS`. Rien dans le
dépôt ne les décrivait : une base neuve rejouant `001` et `002` **n'obtenait pas
`apimanga`**, et aucun contrôle ne le signalait.

`000` ferme cet écart. C'est un fichier **généré** (`pg_dump --schema-only`), dont
le périmètre est défini **par soustraction** : tout ce que `001`, `002` et le
runner ne créent pas. Il ne porte **aucune** `CREATE EXTENSION` — l'héritage n'en
requiert aucune : les index GIN de `manga` portent sur du `jsonb` ou sur
`to_tsvector(...)`, jamais sur des trigrammes.

Il s'applique **différemment selon la base** :

- **base neuve** (tests, reconstruction) : `up` la joue normalement, puis `001`,
  `002`, … La base obtenue est enfin celle du dépôt.
- **`apimanga`** : ces objets y existent déjà, avec leurs données. L'y rejouer
  échouerait, et c'est voulu — d'où l'absence d'`IF NOT EXISTS`, qui masquerait
  les divergences que `000` doit rendre visibles. On l'y a **enregistrée sans
  l'exécuter**, via `mark-applied`.

`mark-applied` dit au runner qu'un état est atteint sans l'avoir produit. C'est
son seul emploi légitime, et il est réservé à ce cas.

## État de la base réelle

`001`, `002` et `003` ont été **appliquées à `apimanga` le 2026-07-15**, `004`
à `007` le 2026-07-16, `008` à `011` entre le 2026-07-17 et le 2026-07-24, `012`
le 2026-07-30, `013` et `014` le 2026-08-21, `015` le 2026-09-12, `016` et
`017` le 2026-09-29, `018` et `019` le 2026-09-30, `020` le 2026-10-07, `021` le
2026-10-09 (22:03 UTC, après sauvegarde), `022` le 2026-10-19 (21:53 UTC, après
sauvegarde), `023` le 2026-10-20 (11:53 UTC, après sauvegarde, rôle de connexion
`modele_api` créé par son script), `024` le 2026-10-27 (00:22 UTC, après sauvegarde),
`025` le 2026-11-02 (23:35 UTC, après sauvegarde), `026` le 2026-11-03 (10:30 UTC, après
sauvegarde), `027`, `028` et `029` le 2026-11-11 (14:27 UTC, en un passage, après
sauvegarde) ; `000` y a été **marquée appliquée** le
2026-07-15, sans exécution. Le contrôle affiche **30 migrations appliquées, 0 en
attente**, et `outils/fidelite.sh` rend un **diff vide** (extensions et versions
identiques, 2026-11-11).

`027`, `028` et `029` ont d'abord été appliquées en préproduction (`apimanga_preprod` :
la `027` au lot 1 d'E4, la `028` et la `029` au lot 2b, en un passage), puis à la
production au lot de livraison continue, avant la livraison sur `main` : `make
verify-poste` exige que la production soit égale au dépôt. Une migration écrite pour un
lot et pas encore appliquée à la production se **déclare en attente** dans
`verification/migrations_en_attente.tsv` : l'état d'`apimanga` (`make verify-poste`)
l'admet, et refuserait toute autre migration absente (cf. `CONTRIBUTING.md`, « L'état
d'`apimanga` »). Entre deux lots, la liste est vide : **0 migration en attente** depuis
le 2026-11-11.

Depuis le 2026-12-09, **`030` est en attente** (corpus v3, spec 01), et **`031`** depuis le
2026-12-10 (corpus v3, spec 02) : écrites et testées sur les bases jetables du harnais,
elles ne sont appliquées ni à `apimanga`, ni à `apimanga_preprod`, ni au serveur, et le
restent jusqu'à la spec de mise en production du corpus v3. **32 migrations** au dépôt
(`000` à `031`), dont deux en attente.

Depuis `021`, `bench` porte deux corpus clos, `v1` et `v2`, et trois encodages
(1 et 2 sur le v1, 3 sur le v2). Le journal des promotions a deux lignes : la reprise
de la décision du 2026-10-07 (encodage 2), puis la **promotion de l'encodage 3,
corpus v2, le 2026-10-10**, décidée par Max selon la règle. La vue
`v_encodage_en_service` désigne l'encodage 3. Le retour arrière est une commande du
module 10 (`journal_promotions revenir`, voir son README).

`applied_at` de `000` est plus **récent** que celui de `001`/`002` alors que sa
version est plus ancienne : la baseline date le constat, pas la construction.

Aucune de ces migrations ne charge de données — elles ne créent que des
structures. Le chargement du snapshot est le travail du chargeur (cf. plus bas).
Les fichiers `000` à `007` sont désormais immuables.

### Preuve de fidélité

La baseline ne vaut que si elle ne ment pas. Contrôle rejoué le 2026-07-16 :
`pg_dump --schema-only` (schémas `manga`, `bench`, `staging`) d'une base jetable
reconstruite par `up` **000→007**, comparé au même dump d'`apimanga`. Diff
normalisé (hors commentaires, préambule `SET`, OWNER/GRANT) : **vide**, 1 237
lignes de part et d'autre, y compris après tri. La base reconstruite depuis le
dépôt est identique à la base réelle.

À rejouer après toute migration touchant le schéma :

```bash
bash outils/fidelite.sh   # rejeu 000→NNN sur base jetable, diff contre apimanga
```

Depuis `020`, le contrôle compare aussi la **liste des extensions et leurs
versions** (`pg_extension`) : elles vivent dans `public` ou `pg_catalog`, hors des
schémas que lit `pg_dump -n`. Jusque-là, une base reconstruite **sans** `vector`
passait le diff, alors qu'`apimanga` la portait.

**Les migrations en attente ne sont pas rejouées** (depuis le 2026-12-10). `apimanga`
ne les porte pas, volontairement. Le script lit la même liste que l'état d'`apimanga`
(`verification/migrations_en_attente.tsv`), par le même moyen
(`verification/migrations_en_attente.py`, chargé par `CONTROLE_ATTENTES`). Il rejoue
jusqu'à la dernière migration qui n'est pas en attente et l'affiche : `rejeu jusqu'à
029 ; en attente en production, non rejouées : 030, 031`. Les attentes doivent former la
fin de la liste du dépôt, sinon le script refuse avant toute base jetable. Une migration
absente de la référence **sans** être listée est rejouée ; le diff la montre si elle
touche les schémas comparés (`manga`, `bench`, `staging`), pas sinon (rôles, schéma
`application`).
`tests/test_fidelite.py` (3 tests) joue le vrai script contre une base de référence
jetable, jamais `apimanga`.

## Règles

**Une migration appliquée est immuable.** Le runner enregistre un checksum
SHA-256 ; si un fichier déjà joué change, il refuse d'avancer plutôt que de
rejouer silencieusement. Pour corriger, on ajoute `NNN+1`.

**Pas de `down`.** Un rollback automatique donne une fausse sécurité : il ne sait
pas restaurer les données détruites par le `up`, et l'écrire coûte à chaque
migration pour un cas qui ne se présente presque jamais. On avance par
**migrations correctives**, testées comme les autres. En cas de vrai besoin de
retour arrière : restauration depuis sauvegarde, décision humaine.

**Une transaction par fichier.** Un échec annule le fichier entier et arrête le
runner ; les migrations déjà appliquées restent en place. C'est ce que garantit
la connexion en autocommit — sans elle, tout le run tiendrait dans une seule
transaction et un échec tardif annulerait aussi les migrations précédentes.

**Le staging est en TEXT partout**, sans contraintes ni FK : un fichier source
ne doit jamais faire échouer un chargement sur une question de type. Le typage
et les filtres (dont le `subtype` Kitsu) se font à la **promotion**.

## Application réelle sur `apimanga` — 2026-07-15

```console
$ DATABASE_URL='postgresql://postgres@localhost:5432/apimanga' uv run python migrate.py status
 version  état         fichier
------------------------------------------------------------
     001  en attente   001_socle_identite.sql
     002  en attente   002_staging_referentiels.sql
------------------------------------------------------------
0 appliquée(s), 2 en attente

$ DATABASE_URL='postgresql://postgres@localhost:5432/apimanga' uv run python migrate.py up
→ application de 001_socle_identite.sql ...
  ✓ 001 appliquée
→ application de 002_staging_referentiels.sql ...
  ✓ 002 appliquée
2 migration(s) appliquée(s).

$ DATABASE_URL='postgresql://postgres@localhost:5432/apimanga' uv run python migrate.py status
 version  état         fichier
------------------------------------------------------------
     001  appliquée    001_socle_identite.sql
     002  appliquée    002_staging_referentiels.sql
------------------------------------------------------------
2 appliquée(s), 0 en attente
```

Objets créés : `manga.match_decision`, `manga.volume_identity`,
`manga.work_identity` (+ `manga.v_match_current`) ; `staging.kitsu_formes`,
`staging.mi_series` (37 col.), `staging.mi_sorties` (34 col.),
`staging.wd_auteurs`, `staging.wd_entities`, `staging.wd_formes`,
`staging.wd_pivot`.

### Marquage de `000` — 2026-07-15

`000` a été ajoutée après coup, et **enregistrée sans être exécutée** : ses objets
étaient déjà là depuis le module 05. Aucun DDL n'a tourné, aucune donnée n'a
bougé (l'état d'alors : 13 208 séries / 89 129 volumes / 6 749 critiques).

```console
$ DATABASE_URL='postgresql://postgres@localhost:5432/apimanga' uv run python migrate.py mark-applied 000
→ 000 (000_baseline.sql) marquée appliquée.
  Le SQL n'a PAS été exécuté : ses objets sont supposés déjà en base.

$ DATABASE_URL='postgresql://postgres@localhost:5432/apimanga' uv run python migrate.py status
 version  état         fichier
------------------------------------------------------------
     000  appliquée    000_baseline.sql
     001  appliquée    001_socle_identite.sql
     002  appliquée    002_staging_referentiels.sql
------------------------------------------------------------
3 appliquée(s), 0 en attente
```

## Accès en consultation

Les données sont mises à disposition par **deux moyens** : l'API REST du module
`02_api_manga/`, et l'**accès direct à la base** décrit ici. Les deux passent par
le même rôle, sans aucun droit d'écriture.

### Deux rôles, et pourquoi ils sont deux

| Rôle | Nature | Créé par | Porte un secret |
| --- | --- | --- | --- |
| `manga_ro` | groupe, `NOLOGIN` | migration `012_roles_lecture.sql` | non |
| `manga_api` | connexion, `LOGIN`, membre de `manga_ro` | `outils/creer_role_lecture.sh` | oui |

La séparation n'est pas décorative. Un rôle PostgreSQL est un objet de
**cluster** : il vit dans `pg_authid`, partagé par toutes les bases, et survit à
un `DROP DATABASE`. Les **privilèges**, eux, sont des objets de base, inscrits
dans les `relacl` de `manga`. Seuls les seconds se reconstruisent avec la base —
donc seuls eux appartiennent à une migration.

`manga_ro` y est quand même créé, parce qu'il ne porte aucun secret et que sa
création est déterministe. `manga_api` n'y est pas : son mot de passe n'a pas sa
place dans un fichier de migration, qui est **immuable** et dont le checksum est
vérifié à chaque `up` — un secret y entrerait pour de bon.

`manga_api` n'a **aucun privilège propre** : il hérite tout de `manga_ro`. Faire
évoluer les droits de consultation, c'est donc écrire une migration ; on ne
touche jamais au rôle de connexion.

### Ce qui est accordé, et ce qui ne l'est pas

| | Accordé à `manga_ro` |
| --- | --- |
| `CONNECT` sur la base | oui |
| `USAGE` sur le schéma `manga` | oui |
| `SELECT` sur les 40 relations de `manga` (32 tables + 8 vues) | oui, y compris les objets créés plus tard — `genre_ref` et `genre_mapping`, créées par `013` après `012`, l'ont reçu **sans intervention** : 40 / 40 relations lisibles au 2026-08-25 |
| `INSERT`, `UPDATE`, `DELETE`, `TRUNCATE`, `REFERENCES`, `TRIGGER` | **non**, sur aucune relation |
| droits sur les 13 séquences de `manga` | **non** — sans `USAGE`, `nextval` est fermé, ce qui coupe la dernière voie d'écriture indirecte |
| `USAGE` sur le schéma `staging` | **non** — `staging` est jetable, rechargé à chaque ELT, et ne fait pas partie de la mise à disposition |
| schéma `bench` | **non** — hors périmètre ; la lecture de vérification passe par `verif_ro` (plus bas) |

Le contrôle n'est pas laissé à cette table : `tests/test_roles_lecture.py` le
vérifie relation par relation, et un **témoin positif**
(`02_api_manga/tests/db_temoin_lecture_seule.py`) exige que six tentatives
d'écriture sous `manga_api` échouent en `SQLSTATE 42501`. Constater que la
lecture fonctionne encore ne prouverait rien.

### Obtenir un accès

Deux commandes. La première crée le groupe et ses droits, la seconde le rôle de
connexion :

```bash
DATABASE_URL='postgresql://postgres@localhost:5432/apimanga' \
  uv run python migrate.py up

# Réutilise une valeur déjà choisie, ou en génère une fois et la conserve.
MANGA_API_PASSWORD="${MANGA_API_PASSWORD:-$(openssl rand -hex 24)}"
export MANGA_API_PASSWORD
sh outils/creer_role_lecture.sh 'postgresql://postgres@localhost:5432/apimanga'
```

Le script est **la** procédure — pas cette prose. Il est idempotent : rejoué, il
met à jour le mot de passe d'un `manga_api` existant, ce qui est aussi la façon
de le faire tourner. Il refuse de démarrer si `MANGA_API_PASSWORD` est absente
ou si `manga_ro` n'existe pas encore, et le mot de passe ne transite ni par la
ligne de commande (lisible par `ps`), ni par un fichier, ni par un affichage.

Il est écrit en **POSIX `sh`** et non en bash : le harnais d'intégration du
module `02` l'exécute dans l'image `postgres:16-alpine`, dont le shell est
busybox. La procédure documentée est donc exactement celle que les tests
exercent, à chaque exécution du harnais.

La variable reste disponible dans le shell après le script : c'est cette même
valeur qu'il faut écrire dans `~/.pgpass` ou dans `02_api_manga/.env` sous
`DB_PASSWORD`. La procédure complète, depuis la création de la base, est dans
[`../INSTALLATION.md`](../INSTALLATION.md).

### Côté client : `~/.pgpass`

Le mot de passe ne se met pas dans un `DATABASE_URL` — il finirait dans
l'historique du shell et dans la table des processus. PostgreSQL lit un fichier
d'identifiants, une ligne par accès, `host:port:base:role:mot_de_passe` :

```bash
printf '%s\n' 'localhost:5432:apimanga:manga_api:<mot_de_passe>' >> ~/.pgpass
chmod 600 ~/.pgpass      # PostgreSQL ignore le fichier s'il est plus permissif
```

La consultation se fait alors sans secret sur la ligne de commande :

```bash
psql 'postgresql://manga_api@localhost:5432/apimanga'
```

Côté API, le module `02` lit `DB_USER` / `DB_PASSWORD` dans son environnement ;
son `.env` n'est pas versionné.

### La lecture de vérification : `verif_ro` (`022`)

L'étape « état d'apimanga » de `make verify-poste` relit `manga`, `bench` et le suivi
des migrations. `manga_ro` ne peut pas la porter : `bench` est hors de son périmètre
par décision, et l'API en hérite. Un second couple de rôles porte donc cette lecture,
sur le même modèle :

| Rôle | Nature | Créé par | Porte un secret |
| --- | --- | --- | --- |
| `verif_ro` | groupe, `NOLOGIN` ; `SELECT` sur `manga`, `bench`, `public.schema_migrations` | migration `022_role_verification.sql` | non |
| `verif_lecture` | connexion, `LOGIN`, membre de `verif_ro`, sessions en lecture seule | `outils/creer_role_verification.sh` | oui |

Aucune écriture, ni droit sur les séquences, ni `staging` ; `manga_ro` reste hors de
`bench`. `tests/test_role_verification.py` le vérifie relation par relation, crée le
rôle de connexion par le script et prouve les deux verrous : la session refuse
d'écrire, et, la lecture seule levée, les droits refusent encore.

```bash
VERIF_LECTURE_PASSWORD="$(openssl rand -hex 24)" \
  sh outils/creer_role_verification.sh 'postgresql://postgres@localhost:5432/apimanga'
# puis ~/.pgpass : localhost:5432:apimanga:verif_lecture:<mot de passe>
# et verification/.env, depuis verification/.env.example
```

### La lecture de l'API du modèle : `modele_ro` (`023`)

L'API du modèle (module 11) lit, pour une question, les vecteurs de l'encodage en
service, les fragments, leur rattachement au catalogue et le titre des séries — et
rien d'autre. Ni `manga_ro` (hors de `bench`) ni `verif_ro` (tout `bench`, mesures et
journal compris) ne conviennent : un troisième couple de rôles, au périmètre
**énuméré**.

| Rôle | Nature | Créé par | Porte un secret |
| --- | --- | --- | --- |
| `modele_ro` | groupe, `NOLOGIN` ; `SELECT` sur six relations de `bench`, quatre colonnes de `manga` et deux vues de `manga` | migrations `023`, `024`, `025` | non |
| `modele_api` | connexion, `LOGIN`, membre de `modele_ro`, sessions en lecture seule, 10 connexions au plus | `outils/creer_role_modele.sh` | oui |

| Objet | Accordé à `modele_ro` |
| --- | --- |
| `bench.corpus`, `corpus_docs`, `corpus_chunks`, `encodages`, `vecteurs_embeddinggemma`, `v_encodage_en_service` | `SELECT` |
| `manga.work_identity` | `SELECT (series_id, kitsu_id)` — le rattachement d'un synopsis Kitsu |
| `manga.ms_series_enriched` | `SELECT (series_id, series_title)` — le titre |
| `manga.v_pseudonymes` (`024`) | `SELECT` — les pseudonymes distincts, jamais la table des critiques |
| `manga.v_metadonnees_serie` (`025`, `026`) | `SELECT` — sept valeurs par série, jamais les volumes ni le reste de la fiche |
| `bench.promotions`, `eval_*`, `vecteurs_bge_m3`, le reste de `bench` et de `manga`, `staging`, `public.schema_migrations`, les séquences | **non** |
| objets créés plus tard | **non** — aucun `ALTER DEFAULT PRIVILEGES` : une migration les accorde, ou personne |

**Élévation déclarée** : la vue `bench.v_encodage_en_service` (021) n'est pas
`security_invoker` ; elle lit `bench.promotions` avec les droits de son propriétaire.
`modele_ro` y voit la dernière décision `promu` ou `retour_arriere`, jamais la table. Même
construction pour les deux vues de `manga` : par elles seules, il voit ce qu'elles rendent.
`tests/test_vue_pseudonymes.py` et `tests/test_vue_metadonnees.py` prouvent, pour chacune, un
seul droit gagné et les refus sur les tables lues.

`tests/test_role_modele.py` (31 tests) le vérifie relation par relation et colonne par
colonne, sur un inventaire dérivé du catalogue sous sentinelles ; prouve que `023` ne
change ni `verif_ro` ni `manga_ro` (base migrée jusqu'à `022`, puis `023`) ; crée le
rôle de connexion par le script ; joue sous lui les lectures de l'API, dont le
rattachement du module 05 lu dans son fichier ; et prouve six refus, la session forcée
en écriture : `INSERT`, `UPDATE`, `DELETE` sur chaque table accordée, lecture de
`promotions`, d'`eval_mesures`, de `vecteurs_bge_m3`.

```bash
MODELE_API_PASSWORD="$(openssl rand -hex 24)" \
  sh outils/creer_role_modele.sh 'postgresql://postgres@localhost:5432/apimanga'
# puis ~/.pgpass : localhost:5432:apimanga:modele_api:<mot de passe>
```

### L'écriture de l'application : `app_rw` (`027`)

L'application du libraire (module 12) garde ses données — comptes, critiques signées,
listes, journal des actions, coûts du modèle de langage, réglages — dans un schéma à elle,
`application`, sous un rôle qui n'écrit que là. Même construction que `012`, `022`, `023` :

| Rôle | Nature | Créé par | Porte un secret |
| --- | --- | --- | --- |
| `app_rw` | groupe, `NOLOGIN` ; droits sur le schéma `application` seul | migration `027` | non |
| `app_conseiller` | connexion, `LOGIN`, membre de `app_rw`, 10 connexions au plus, rien d'autre | `outils/creer_role_application.sh` | oui |

| Objet | Accordé à `app_rw` |
| --- | --- |
| schéma `application` | `USAGE` (et `CONNECT` sur la base courante, comme `012`, `022`, `023`) |
| `comptes`, `listes` | `SELECT`, `INSERT`, `UPDATE`, `DELETE` |
| `critiques` | `SELECT`, `INSERT`, `UPDATE` — **pas de `DELETE`** : un retrait est un statut |
| `journal_actions` | `SELECT`, `INSERT` — **ni `UPDATE` ni `DELETE`** : ajout seul, garanti par les droits |
| `couts_jour`, `reglages` | `SELECT`, `INSERT`, `UPDATE` |
| `questions_jour` (`029`) | `SELECT`, `INSERT`, `UPDATE` — pas de `DELETE` : la suppression d'un compte emporte ses compteurs, par la cascade |
| séquences des colonnes d'identité | **rien** : l'insertion n'en demande aucun droit (éprouvé) |
| `manga`, `bench`, `staging`, `public` | **rien**, pas même en lecture : aucune table, aucune colonne, aucune séquence (restent, comme pour tout rôle, ce que `PUBLIC` a par défaut : l'usage du schéma `public` et `TEMP` sur la base) |
| objets créés plus tard | **rien** — aucun `ALTER DEFAULT PRIVILEGES` |

**La vue `application.v_critiques_publiees` (`030`)** n'accorde rien : propriétaire
`postgres`, liste de droits vide. `app_rw` lit les tables, **pas la vue** (refus `42501`) ;
seuls la lisent le superutilisateur et le rôle prédéfini `pg_read_all_data`, qui lit déjà
les deux tables qu'elle joint. `tests/test_vue_critiques_publiees.py` le prouve (droits de
la base identiques de `029` à `030`, aucun rôle ne gagne une lecture), avec le filtre des
critiques publiées et les colonnes exactement.

`application.reglages` : une ligne par réglage que l'administrateur change, sa clé dans une
liste fermée du code de l'application. E4, lot 5 : **`profil_actif`** — le nom du profil IA
qui part avec chaque question (lu à chaque question, appliqué s'il est disponible et non
exclu dans `/v1/info`) ; chaque changement écrit `profil_actif_change` au journal des actions
(`objet_type = 'reglage'`, `details = {"profil": …}`). Pas de `DELETE` : un réglage se
remplace.

- **Aucune clé étrangère vers le catalogue** : `series_id` est l'identifiant du catalogue,
  validé par l'API data du module 02 au moment de l'écriture ; le schéma `application` ne
  dépend pas des instantanés du catalogue, qui se rechargent.
- **Le journal ne porte jamais de texte libre ni de secret** dans `details` (ni mot de
  passe, ni empreinte, ni pseudo, ni texte saisi) : des identifiants et des codes.
- Un compte qui a des critiques ne se supprime pas (`ON DELETE RESTRICT`) ; les listes
  partent avec leur compte (`CASCADE`) ; le journal garde ses lignes, l'auteur mis à nul
  (`SET NULL`, fait par la base : `app_rw` n'a pas `UPDATE` sur le journal).
- Le modèle de données complet (colonnes, contraintes) est dans
  `12_application/schema/README.md`.

**Le rôle déjà présent** (décision de Max du 8 novembre 2026). Un rôle est un objet du
**serveur** : `apimanga` et `apimanga_preprod` sont sur le même, et le harnais rejoue les
migrations dans un conteneur où les rôles existent déjà. Absent, `app_rw` est créé ;
présent, ses attributs sont **vérifiés** (`NOLOGIN`, ni superutilisateur, ni `CREATEDB`, ni
`CREATEROLE`, ni réplication, ni `BYPASSRLS`, membre d'aucun rôle) — un écart arrête la
migration en nommant l'attribut, et le rôle conforme est repris **sans aucun `ALTER ROLE`**.

**Conséquence pour la production.** Le rôle de connexion `app_conseiller`, créé en
préproduction, **existe aussi pour la production** (même serveur). Au lot de livraison
continue, il ne sera **pas recréé** : seule une ligne `~/.pgpass` pour `apimanga`
s'ajoutera, avec le même mot de passe (le rôle est unique). L'outil garde son refus si le
rôle existe.

**L'outil** demande le mot de passe **au clavier, deux fois, sans écho** : c'est
`\password` de psql, qui n'envoie au serveur que l'empreinte SCRAM — le mot de passe
n'entre ni dans un argument, ni dans une variable, ni dans l'historique, ni dans un ordre
SQL, ni dans un journal du serveur. Il ne vise que `apimanga` ou `apimanga_preprod`, exige
le groupe `app_rw` et le schéma `application` dans la base visée, et refuse un
`app_conseiller` existant (aucune réinitialisation silencieuse) :

```bash
sh outils/creer_role_application.sh 'postgresql://postgres@localhost:5432/apimanga_preprod'
# puis ~/.pgpass : localhost:5432:apimanga_preprod:app_conseiller:<mot de passe>
```

`tests/test_schema_application.py` prouve la table des droits exactement, chaque refus
`42501` sous un rôle de test membre de `app_rw` (journal, critiques, lecture de toute
relation et écriture — `INSERT`, `UPDATE`, `DELETE`, `TRUNCATE` — de toute table de
`manga`, `bench`, `staging`, `public`), les droits effectifs nuls hors du schéma (ceux de
`PUBLIC` et par colonne compris), le refus d'un rôle hors de `app_rw` sur le schéma, les
droits qui marchent, chaque contrainte, et les trois cas du rôle (absent, sur un serveur
neuf ; présent et conforme, intact — un commentaire témoin survit au rejeu ; présent et
fautif, refus nommé, un par attribut).
`tests/test_role_application.py` joue l'outil dans un pseudo-terminal : gardes (argument,
terminal, nom de base, groupe, schéma), création conforme sans que le mot de passe
paraisse, saisies différentes sans trace, rôle existant intact.

### Ce qui n'est volontairement pas fait

- **`REVOKE CONNECT ON DATABASE … FROM PUBLIC`** n'est pas exécuté. Par défaut,
  `PUBLIC` a `CONNECT`, donc tout rôle du cluster — dont `max` et `maxime` — peut
  ouvrir une session sur `apimanga`. Ils n'y voient rien (`USAGE` sur `manga` est
  refusé, vérifié), mais la porte reste entrouverte. Le `REVOKE` toucherait des
  rôles qui ne relèvent pas de ce dépôt : la décision est laissée à
  l'administrateur du cluster.
- **Les composants qui écrivent restent en `postgres`** : `migrate.py`,
  `outils/fidelite.sh` et les CLI de chargement de `05`. Un rôle de lecture ne
  peut pas jouer une migration ; les basculer n'aurait aucun sens.
- **`demo/` et `docs/modeles/extraire_schema.py`**, qui ne lisent que, pourraient
  passer sous `manga_api`. Ce n'est pas fait ici : ces deux composants sont
  pilotés par `DATABASE_URL`, leur bascule est un changement de configuration
  d'exploitation, pas de code, et elle mérite d'être décidée pour elle-même.

## Tests

`uv run --extra dev pytest tests/` — 517 tests (2026-12-10). Le harnais lance un
PostgreSQL **jetable** en conteneur — `pgvector/pgvector:0.6.0-pg16`, épinglée par
digest (PostgreSQL 16 et pgvector 0.6.0, la version d'`apimanga`) : depuis `020`,
la chaîne crée l'extension `vector`, que `postgres:16-alpine` n'embarque pas. La
même image sert `outils/fidelite.sh`, le harnais du module 05 et l'intégration du
module 02 et crée une base neuve par test. Si Docker est absent,
les tests **skippent avec un message** : ils ne se rabattent jamais sur une base
réelle, et `apimanga` n'est jamais atteignable depuis la suite.

Couverture : application sur base vide (le rejeu part de `000`), idempotence,
`--target`, ordre lexicographique, dérive de checksum, rollback d'un fichier en
échec, survie des migrations précédentes ; `mark-applied` (enregistre sans
exécuter, refus si version inconnue ou déjà enregistrée, checksum du fichier,
`up` qui ne rejoue pas une migration marquée) ; la reconstruction de l'héritage
par `000` et sa frontière avec `001` ; les CHECK/index livrés par `001` et la
forme des tables de `002` ; les colonnes, contraintes et index de `003`, dont
l'usabilité réelle de l'index trigramme (l'opérateur `%` est exercé).

Les garde-fous ont été vérifiés **par mutation** : la garde retirée, le test
correspondant doit virer au rouge — 4/4 pour `mark-applied`, 5/5 pour les
contraintes de `003`. Un test qui reste vert sur du code cassé ne prouve rien.

`tests/test_roles_lecture.py` (15 tests) couvre `012` : `manga_ro` lit les
38 relations de `manga` et n'écrit sur aucune, `staging` reste hors de portée,
les séquences aussi, les objets créés **après** la migration sont couverts par
les privilèges par défaut, le rejeu du fichier ne change aucune ACL, et aucune
migration ne contient le mot `PASSWORD`. L'inventaire est dérivé du catalogue,
gardé par deux sentinelles en dur — sans elles, un catalogue vide validerait
tout.

`tests/test_vecteurs.py` (16 tests) couvre `020` : extension `vector` en 0.6.0,
colonnes `vector(1024)` / `vector(768)`, clé vers les fragments en `NO ACTION`,
aucun index autre que btree ; refus d'un vecteur de mauvaise dimension, non
unitaire, rattaché à un fragment inconnu ou à l'encodage d'un autre modèle ; un
fragment vectorisé ne se supprime ni directement ni par la cascade
`corpus_docs → corpus_chunks` ; un encodage par le service nomme son image ; mêmes
paramètres, même encodage. Vérifié par mutation, 4/4 : CHECK de norme retiré,
`ON DELETE CASCADE` ajouté, clé composite réduite à `encodage_id`, contrainte
d'image retirée — chaque fois, au moins un test vire au rouge.

## Notes sur `031` — l'encodage dérivé

Une version du corpus recopie les fragments de sa parente (module 05,
`corpus.construire_version`). Son encodage **reprend** les vecteurs de l'encodage
parent pour les fragments inchangés, et n'encode que les autres (module 09, `--parent`).
La ligne de `bench.encodages` décrit ce qui a encodé les ajouts. Deux colonnes disent
le reste :

- `encodage_parent_id` : l'encodage dont les vecteurs ont été repris. La clé
  `encodages_parent_fkey`, `(encodage_parent_id, modele)` vers `(encodage_id, modele)`
  (la cible `encodages_id_modele_key` de `020`), impose un parent existant, du même
  modèle ;
- `nb_vecteurs_repris` : combien, posé à la clôture avec `nb_fragments`, jamais négatif
  (`encodages_nb_vecteurs_repris_check`), au plus `nb_fragments`
  (`encodages_repris_check`).

**La règle, tenue par la base** (`encodages_derive_check`) : le nombre repris est
présent si, et seulement si, l'encodage a un parent **et** est terminé. Un encodage
ordinaire a les deux colonnes nulles. Un dérivé en cours a son parent, sans nombre :
c'est ce qui permet à l'encodeur de refuser une relance qui changerait de parent.
Terminé, il porte les deux. Les autres conditions d'un parent (terminé, même révision,
dimension, précision et préfixes, autre corpus) sont celles de l'encodeur, vérifiées
avant toute écriture.

Les lignes existantes ont les deux colonnes nulles et restent valides ; `modele_ro`
(`023`), qui lit la table entière, lit aussi les deux colonnes. L'encodeur ordinaire
n'en écrit aucune et ne lit que le parent inscrit, par `to_jsonb` (nul sans la `031`) :
il passe aussi sur une base qui n'a pas la `031` (la préproduction, copie de la
production, tant que la `031` attend).

`tests/test_encodages_derives.py` (13 tests) couvre `031` : forme du fichier (ni droit,
ni élévation, en attente), base vide, colonnes et commentaires, lignes existantes
validées, les trois refus de la règle (un nombre sans parent, un dérivé terminé sans
nombre, un nombre avant la clôture), un dérivé en cours puis clos, la borne, le nombre
négatif, un parent inexistant, un parent d'un autre modèle. Vérifié par mutation, 5/5.

## Notes sur `021` — plusieurs corpus, plusieurs encodages, un encodage en service

- **Le corpus existant devient `v1` sans qu'une ligne change** : `corpus_id` est
  ajouté avec une valeur par défaut constante, donc sans réécriture (vérifié :
  même fichier de données avant et après, `tests/test_corpus_cohabitation.py`).
- **Le défaut `'v1'` est une dette** : il laisse écrire comme avant le chargeur du
  v1 et les tests antérieurs. Le code n'écrit jamais sans nommer son corpus (règle
  de `CONTRIBUTING.md`, « Écrire dans le corpus ou les vecteurs »).
- **Une base qui porte déjà un corpus** (`apimanga`) : la migration clôt le v1 à ses
  comptes, et inscrit au journal l'encodage EmbeddingGemma du v1 comme encodage en
  service (reprise de la décision du 7 octobre 2026). Une base neuve laisse le v1
  ouvert et le journal vide.
- **Le journal** (`bench.promotions`) refuse UPDATE, DELETE et TRUNCATE, et
  contrôle chaque ligne : encodage terminé, « encodage précédent » égal à celui en
  service, retour arrière vers un encodage déjà en service. La lecture de référence
  est `bench.v_encodage_en_service`.
- **Un corpus clos** refuse toute écriture de document ou de fragment. L'ajout à un
  corpus en service passe par `SELECT bench.autoriser_extension('<corpus>')`, dans
  la transaction qui ajoute ; modifier ou retirer demandera une opération explicite
  de retrait, à concevoir. Conséquence : `corpus.construire --a-blanc` ne tourne plus
  sur une base dont le v1 est clos.
- **Empreintes de contrôle** : `outils/empreintes_corpus.sql` (`psql -X -q -A -t -v
  corpus=v1 -f …`) calcule les empreintes d'un corpus, de ses vecteurs et des
  mesures, avant comme après `021`.

`tests/test_corpus_cohabitation.py` (32 tests) couvre `021`. Vérifié par mutation,
3/3 : déclencheur de clôture retiré, ajout seul du journal retiré, clé composite
fragment–corpus retirée — chaque fois, au moins un test vire au rouge.

## Notes sur `020` — pgvector, et les vecteurs de l'encodage E2

**L'élévation.** `CREATE EXTENSION vector` exige un superutilisateur : pgvector
0.6.0 n'est pas « trusted ». C'est la première migration à le déclarer — elle se
joue sous `postgres`, comme les autres, et le dit en tête de fichier. C'est aussi
la première extension qui demande un **paquet à part** sur le serveur
(`postgresql-16-pgvector` sous Debian / Ubuntu) : `pg_trgm` (003) est livré avec
PostgreSQL. `INSTALLATION.md` le vérifie avant la création de la base.

**Pourquoi la chaîne la crée.** `apimanga` portait `vector` 0.6.0 depuis
décembre, installée à la main, sans qu'aucune colonne l'utilise : la base
reconstruite par la chaîne ne l'avait pas, et rien ne le signalait. Sur
`apimanga`, `IF NOT EXISTS` n'a rien fait (appliquée le 2026-10-07) ; c'est la
chaîne qui la décrit désormais, et `fidelite.sh` compare les versions.

**Une table par modèle.** La dimension est dans le type : la base refuse un
vecteur de la mauvaise taille. Une colonne `modele`, contrainte à une seule
valeur par table, porte la clé étrangère composite `(encodage_id, modele)` vers
`bench.encodages` : une ligne de `vecteurs_bge_m3` vient d'un encodage de BGE-M3,
et de rien d'autre.

**Sans cascade.** `chunk_id` référence `bench.corpus_chunks` en `NO ACTION`. Le
corpus se reconstruit par `DELETE` sur `corpus_docs`, qui cascade sur
`corpus_chunks` (héritage de décembre) : avec des vecteurs en base, cette
reconstruction échoue désormais. C'est voulu — 154 jugements de décembre ont
disparu en silence par cette cascade le 2026-09-28 (cf. `016`) ; des vecteurs ne
suivront pas le même chemin. Reconstruire le corpus demandera de décider d'abord
du sort des encodages.

**Recherche exacte.** Aucun index `ivfflat` ni `hnsw` : un index approximatif
changerait les résultats qu'on cherche à mesurer.

## Notes sur `002`

Les colonnes sont calquées sur les **fichiers réels**, pas sur leur
documentation :

- `wd_*` : en-têtes exacts des CSV de `wikidata_dump.py` (module 05).
- **Manga Insight** : un seul parquet (59 062 × 43) contenant **deux
  populations**, séparées sur `Original Url` — vide ⇒ **A**, grain
  sortie/volume (48 900 lignes) ; rempli ⇒ **B**, grain série (10 162 lignes).
  Chaque table ne porte que les colonnes alimentées pour sa population. `Ean`
  est à 96,5 % en A et 0 % en B : l'EAN appartient au grain sortie. A utilise
  `Titre`, B utilise `Title`. `Unnamed: 19`, vide à 100 %, est la seule des 43
  colonnes écartée. La correspondance nom parquet → nom SQL est documentée en
  commentaire dans la migration.

## Notes sur `003`

Le DDL est calqué sur le schéma **réel**, inspecté avant écriture. Quatre
colonnes de la spécification initiale existaient déjà et n'ont donc **pas** été
recréées : `ms_reviews_all.volume_number` (`integer`), `ms_reviews_all.review_type`
(`text`), `ms_series_enriched.series_genres` et `series_tags` (déjà en `jsonb`).

Deux points structurants, décidés à partir du profilage du snapshot :

- **`volume_ean` est TEXT et brut.** 61,90 % des 103 811 volumes en portent un,
  dont 99,02 % sont des EAN-13 valides — le ~1 % restant doit pouvoir entrer pour
  être vu. L'ISBN-13 typé et son contrôle de clé vivent dans `volume_identity`
  (001) : cette colonne est la matière première, pas sa lecture.
- **`ms_formes.langue` reste NULL côté Manga Sanctuary.** La source
  (`series_other_titles`) est une liste plate de chaînes **sans langue**. On
  aurait pu inférer la langue de l'écriture (53,92 % des alias en CJK, 45,26 % en
  latin), mais une inférence rangée dans une colonne « langue » devient une donnée
  source aux yeux du lecteur suivant. La colonne existe pour les sources qui la
  déclarent (Wikidata, Kitsu).

`review_grain` est aujourd'hui constante (`'volume'` : les 11 052 critiques du
snapshot sont toutes ancrées sur un tome). Elle est créée quand même, avec
`'serie'` autorisé par le CHECK : le jour où un avis au grain série arrivera, la
structure l'accueillera sans migration.

## Notes sur `004` / `005`

`004` calque `staging.ms_*` sur les clés **réelles** des fichiers. Deux points :

- **Une colonne dérivée par table** (`volume_publication_date_iso`,
  `review_date_iso`), calculée par le chargeur et non lue du fichier. Le staging
  reste tout-TEXT — une date ISO est du texte — mais la promotion peut la caster
  par un simple `::date`. Le parsing des mois français appartient à Python
  (`identity.dates`), pour la même raison que la normalisation des titres :
  `to_date('27 nov. 2012', 'DD mon YYYY')` dépend du `lc_time` du serveur et
  rendrait le résultat dépendant de la machine.
- **`volume_members_rating` est chargée mais non promue** : `ms_volumes_enriched`
  n'a pas de colonne pour elle, alors que `volume_experts_rating` existe. Écart du
  schéma historique, pas du snapshot. La valeur reste dans le staging et dans le
  raw ; lui ouvrir une colonne est une décision d'évolution à part.

`005` ajoute l'unicité de `review_url`. Sans elle, la promotion des critiques ne
peut pas être un upsert : `ms_reviews_all` a pour PK `review_id`, une séquence —
un identifiant technique qui ne dit rien de l'identité d'une critique.

## Chargement du snapshot Manga Sanctuary

Le chargeur vit dans le module 05, auprès de `normaliser()` :

```bash
cd 05_nettoyage_agregation_bdd
export DATABASE_URL='postgresql://postgres@localhost:5432/apimanga'
uv run python -m identity.charger_ms                       # snapshot 2026-07
uv run python -m identity.charger_ms --snapshot chemin/    # un autre
```

**Upsert, jamais de DELETE.** Une fiche absente du snapshot du mois reste en base :
disparaître de Manga Sanctuary n'est pas une preuve d'inexistence. Le chargement
2026-07 a laissé 296 volumes, 22 critiques et 18 séries de 2025-12 intacts.

Chargement réel du 2026-07 sur `apimanga` (2026-07-16, 21 s) : 14 652 séries /
103 811 volumes / 11 052 critiques promues ; 14 652 `title` + 17 252 alias dans
`ms_formes` ; 104 107 lignes dans `volume_identity`, dont 63 627 `isbn13` valides.
Rejouer le chargement ne change aucun compte.

## Notes sur `006` — les référentiels de la cascade

002 a posé un staging tout-TEXT pour Wikidata et Kitsu, et c'était le bon geste.
Mais le staging est **TRONQUÉ à chaque chargement** : la cascade, qui joint ces
référentiels à chaque décision, ne peut pas s'appuyer dessus. D'où le miroir
typé et durable dans `manga` — staging = ce que le fichier dit, `manga` = ce sur
quoi on décide.

Il manquait par ailleurs **toute table pour les mappings Kitsu**. Vérifié avant
d'écrire : ni le dépôt ni l'héritage n'en avaient. C'est l'étage `kitsu_bridge`
de la cascade (cf. le CHECK de `match_decision` en 001) qui n'existait pas — sans
lui, le pivot Wikidata, qui ne connaît que `mal_id` et `anilist_id`, ne peut pas
rejoindre Kitsu.

**Une seule normalisation, des deux côtés.** `forme_norm` vient de
`identity.normaliser()` pour `ms_formes` (B2) comme pour `wd_formes` et
`kitsu_formes`. Une jointure d'égalité entre deux colonnes normalisées par deux
implémentations différentes renverrait « pas de match » là où les titres sont les
mêmes — en silence. Les trois tables portent le même outillage : index btree +
GIN trigramme sur `forme_norm`.

`006` ne double pas `manga.kitsu_series_core` (héritage) : celle-ci reste la
fiche Kitsu, `kitsu_formes` ne porte que des cibles de matching. Attention, ses
`title_norm_*` viennent de l'ancien code du module 05 et ne sont pas garantis
identiques à `forme_norm` — la cascade doit lire `kitsu_formes`.

## Chargement des référentiels

```bash
cd 05_nettoyage_agregation_bdd
export DATABASE_URL='postgresql://postgres@localhost:5432/apimanga'
uv run python -m identity.charger_wikidata   # CSV -> manga.wd_*
uv run python -m identity.charger_kitsu      # ndjson -> manga.kitsu_*
```

Chargement réel du 2026-07-16 : **8 214** `wd_pivot`, **26 103** `wd_formes`
(28 668 lues, 2 565 collisions normalisées), **5 453** `wd_auteurs` en 2,1 s ;
**155 003** `kitsu_formes` couvrant les **41 249** entrées de la cible et
**74 866** `kitsu_mappings` retenus sur 104 726 bruts en 15,1 s. Rejouer ne
change aucun compte.

Résultat qui compte : **5 963 qid Wikidata rejoignent désormais 5 973 kitsu_id**
par les mappings. C'est le pont que la cascade attendait.

## Notes sur `007` — Manga Insight, et une décision révisée

`007` complète `006` : il restait Manga Insight, dont le parquet était
introuvable au moment de l'écriture de `006`.

**« Upsert clé EAN » a été abandonné, mesures à l'appui.** La décision reposait
sur l'idée que l'EAN identifie une sortie. Le fichier réel dit le contraire :
3,52 % des lignes n'ont aucun EAN, et 534 EAN portent plusieurs sorties. Un
upsert de clé EAN aurait gardé 46 492 des 48 900 lignes — **2 408 perdues
(4,92 %), en silence**. Certains doublons sont de vraies rééditions (trois
éditions de « NonNonBa » partagent un EAN, comme les coffrets dans
`volume_identity`), d'autres sont des **erreurs de la source** : l'EAN
`9782368773512` porte « Comment lui avouer !? » et « Egregor - Collector Vol.1 ».
Aucune clé naturelle n'existe : seule la ligne entière est unique.

D'où **PK technique + rechargement complet**. La table EST le snapshot du mois ;
l'historique vit dans le raw daté et immuable. Ce n'est pas le `DELETE` interdit
par le cycle mensuel : `mi_*` n'a aucune FK entrante, n'est pas un référentiel,
et rien n'y est irrécupérable. Le rechargement est protégé par un **plancher de
volumétrie** : un snapshot sous 90 % du compte en base annule tout.

La vue `v_mi_ean_multiples` rend visibles les 534 EAN partagés, dont 47 portent
des titres divergents. Ce drapeau dit « probable », et pas plus : parmi ces 47,
il y a de vraies erreurs (deux œuvres distinctes) et de simples variantes de
libellé (« Coffret 4 - Water Seven » / « Coffret vide Water Seven Vol.4 »).

## Acquisition et chargement de Manga Insight

```bash
cd 05_nettoyage_agregation_bdd
uv run python -m identity.acquerir_mi            # HF -> data/raw/mi/<mois>/ + MANIFEST
export DATABASE_URL='postgresql://postgres@localhost:5432/apimanga'
uv run python -m identity.charger_mi             # raw daté -> manga.mi_*
```

L'acquisition **refuse d'écraser** un raw daté existant : pour rafraîchir, on
change de date. Le chargeur **refuse un raw sans MANIFEST** — des données sans
provenance n'entrent pas en base.

Chargement réel du 2026-07-16 : **48 900** sorties + **10 162** séries en 2,5 s ;
47 028 EAN valides, 151 faux, 1 721 absents. Rejouer ne change aucun compte.

**Recouvrement EAN Manga Insight ↔ `volume_identity.isbn13`** (métrique
récurrente, première mesure) : **38 561 EAN communs**, soit 83,20 % des 46 348
EAN valides de MI et 60,72 % des 63 511 ISBN-13 de Manga Sanctuary.

## Étape C — la cascade d'identité

**Étage 0 (pont Kitsu) — fait.** `05_.../src/identity/pont_kitsu.py` sème
`manga.work_identity` (14 670 séries : l'identité précède le rattachement),
remplit `ms_series_enriched.work_uid`, puis joint `ms_kitsu_map` ×
`kitsu_mappings` × `wd_pivot` en une seule transaction. C'est un étage de PURES
jointures d'identifiants — aucune lecture de titre. Résultat 2026-07 :

- entonnoir : **5 608** séries avec `kitsu_id` → **4 922** candidates (moins 264
  ambiguës et 519 needs_review, ∩ 97) → **4 465** avec mapping externe →
  **1 689** avec QID. Le déficit confirme, chiffré, que Wikidata couvre la tête
  du catalogue, pas la longue traîne ;
- **1 689 décisions `kitsu_bridge` auto** (score 1.0), 0 divergence, 0 collision ;
- `match_decision` append-only ; idempotence par `v_match_current` (re-run : 0
  écriture) ; les collisions d'unicité et les QID divergents partent en
  `needs_review`, jamais résolus par ordre d'arrivée.

**Étages 1-3 (matching par titre) — à venir**, sur les 3 233 hors-pont, les 686
exclues et les séries sans `kitsu_id`, via `ms_formes` / `wd_formes` /
`kitsu_formes` (même normalisation, même outillage d'index). Deux préalables à
**figer en conception avant toute exécution** :

- les règles de désambiguïsation **auteur / année** (l'étage 1 départage les
  homonymes de titre par l'année ±2 puis l'auteur) ;
- **`wd_auteurs` ne porte pas encore les noms** : ses 5 453 lignes ont un
  `auteur_qid` mais `auteur`/`auteur_norm` sont vides. Une **hydratation
  préalable** (résolution des labels d'auteurs depuis Wikidata) est à trancher
  avant de pouvoir désambiguïser par auteur.

## Données de référence — les listes du corpus RAG

Deux listes versionnées disent au chargeur du corpus
(`05_.../src/corpus/construire.py`) ce que le test mécanique de non-fuite ne
sait pas distinguer : un chroniqueur cité, ou un personnage qui porte le même
nom que lui.

| Fichier | Contenu |
|---|---|
| `donnees/corpus_references_masquees.csv` | **20** vraies références à un membre dans 19 critiques (remerciement, signature d'un tiers, collègue cité…) — le pseudonyme y est remplacé par `[membre]` |
| `donnees/corpus_homonymes_admis.csv` | **119** homonymes tolérés par le test de non-fuite : 27 dans des critiques (personnages, mangakas), 92 dans des synopsis Kitsu |

Aucune ne porte de pseudonyme en clair, seulement une empreinte (SHA-256 tronqué
à 16 caractères). Une entrée qui ne correspond plus à rien arrête le chargement :
une liste qui dériverait en silence finirait par tolérer ce qu'elle ne décrit
plus.

## Données de référence — les têtes du catalogue sans `kitsu_id`

`donnees/tetes_sans_kitsu_id.csv` (`series_id,raison,documente_le`) : les
séries parmi les **50 plus populaires** du catalogue qui n'ont pas de
`kitsu_id`, chacune avec sa raison. Le contrôle permanent
(`05_.../src/identity/controle_tetes.py`, et son test sur la base réelle quand
`APIMANGA_DSN` est défini) échoue sur une tête sans `kitsu_id` ni raison, et sur
une raison **périmée** — série rattachée depuis, ou sortie des têtes.

**Vide au 2026-09-30** : après la propagation du `kitsu_id` par identifiant
(`018`), les 50 têtes en ont un. Avant, 19 n'en avaient pas — dont Death Note,
Naruto et One Piece, les trois premières.

## Données de référence — le référentiel de genres (`013`)

`donnees/` porte le CONTENU des tables de référence, en CSV versionnés. La
séparation avec `migrations/` n'est pas cosmétique : une migration est jouée une
fois et son checksum est vérifié — elle ne peut plus bouger. Un référentiel, si.
Un libellé nouveau apparaît chez une source, un arbitrage est rendu : le CSV
change, le chargeur est rejoué, et le diff se relit ligne à ligne.

| Fichier | Contenu |
|---|---|
| `donnees/genre_ref.csv` | **73 codes** — 65 genres + 8 formats (`format_*`, `ordre` ≥ 900), avec `label_fr` obligatoire, `label_en` / `label_ja` facultatifs, `type` et `parent` (014) |
| `donnees/genre_mapping.csv` | **154 lignes** — une par libellé brut distinct observé : 99 pour `ms`, 55 pour `kitsu` |

```bash
cd 05_nettoyage_agregation_bdd
export DATABASE_URL='postgresql://postgres@localhost:5432/apimanga'
uv run python -m identity.charger_genres --dry-run   # contrôles, puis ROLLBACK
uv run python -m identity.charger_genres
```

**Pourquoi des codes et pas des libellés.** `ms_series_enriched.series_genres`
porte 99 libellés français à la casse incohérente (`romance` mais `Tranche de
vie`), `series_genres_enriched` en porte 55 en anglais venus de Kitsu, et les
deux vocabulaires ne partagent que **cinq** libellés exacts — `Ecchi`,
`Fantasy`, `Mecha`, `Samurai`, `Vampire`. Fusionner les colonnes telles quelles
produirait un vocabulaire bilingue où `romance` et `Romance` seraient deux
genres sans lien.

**L'invariant de `genre_mapping`** : `CHECK ((statut = 'mappe') = (code IS NOT
NULL))`. Un libellé est mappé si et seulement s'il porte un code. Il ferme les
deux dérives symétriques — un `mappe` sans code (décision annoncée, pas prise)
et un `exclu`/`inconnu` qui porterait un code (décision prise en douce sous un
statut qui prétend le contraire).

**`inconnu` est une décision.** 22 libellés attendent un arbitrage humain
plutôt que d'être rangés de force sous un code : une correspondance fausse ne se
signale plus une fois écrite. (`Suspense`, 628 séries, a été tranché en 4c et
rejoint `thriller`.)

**Un seul code n'a aucune correspondance : `adulte`**, parent commun de
`ecchi` / `erotique` / `hentai`, introduit par 014. Il appartient au vocabulaire
cible sans être le reflet d'un libellé observé. La règle qui en découle — *un
code sans correspondance doit être le parent d'au moins un code mappé* — est
tenue par un test : elle porte sur deux tables, qu'aucune contrainte ne peut
lier.

**Le recalcul des colonnes dérivées** est le travail d'`identity.enrichir`, pas
de ce chargeur :

```bash
uv run python -m identity.enrichir --dry-run   # mesure le delta, n'écrit rien
uv run python -m identity.enrichir             # UPDATE ciblé, aucun DELETE
```

Chargement réel du 2026-08-21 : **73** codes et **154** correspondances (124
`mappe`, 8 `exclu`, 22 `inconnu`) en 0,0 s. Rejeu : **+0 nouveau, 0 modifié** —
le `DO UPDATE` porte un `WHERE ... IS DISTINCT FROM`, une ligne identique n'est
pas réécrite. Aucune écriture sur `ms_series_enriched` : appliquer la
correspondance aux données est une étape distincte, qui attend l'arbitrage.

Toute évolution doit être ajoutée comme nouveau fichier : **ne jamais modifier une
migration déjà appliquée**.
