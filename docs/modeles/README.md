# Modèles de données — MCD / MPD du référentiel manga

Livrable documentaire du bloc C4. Les planches sont **dérivées du schéma réel**
de la base `apimanga` : aucune table, aucune colonne, aucune clé étrangère n'y
est saisie à la main.

**Extraction du 2026-11-11** (E4, lot 8) sur la **production** (`apimanga`, 30 migrations,
`027` à `029` appliquées le jour même), sous `verif_lecture` en lecture seule. Elle couvre
trois schémas — `manga`, `staging` et **`application`**, l'application du libraire (`027`,
`029`) — plus les **fonctions** des migrations (`manga.normaliser`, `028`), les **droits
par rôle** et les **commentaires** de la base : 58 tables (36 `manga`, 15 `staging`,
7 `application`), 10 vues, 781 colonnes, 28 FK, 133 index dont les quatre index de
trigrammes de la `028`, 1 fonction, 106 droits accordés. Rejouée le 2026-11-28 : identique
à l'octet (`schema.json`, SHA-256 `c12bfdde…640a`), la base n'a pas bougé ; `schema.json`,
`schema_reel.md` et `application.md` ne sont donc pas régénérés. Le schéma `application`
a sa page, avec son diagramme : **`application.md`**.

**Variantes d'impression du MCD, le 2026-11-29** : deux figures pour le rapport, produites
par les mêmes déclarations que la planche 3 — voir « Variantes d'impression ». Les
planches ne changent pas.

**Planches corrigées le 2026-11-29**, d'après les vérifications du 2026-11-28 (lecture
seule, `verif_lecture`) — planche 1 :

- l'étiquette d'une clé étrangère **lit la nullabilité** dans `schema.json` : `(0,n→1,1)`
  quand toutes ses colonnes sont `NOT NULL`, `(0,n→0,1)` sinon — 18 liens réels, 11 en
  `1,1`, 7 en `0,1`. Jusque-là, `1,1` était une constante, fausse pour sept colonnes, dont
  trois contiennent des vides (`genre_ref.parent` 59 sur 73, `genre_mapping.code` 30 sur
  154, `volume_identity.work_uid` 104 107 sur 104 107). **La structure du catalogue
  décide, pas la mesure** ; le Mermaid suit (`||--o{` ou `|o--o{`) ;
- les **rattachements sans contrainte** sont dits par une note dans la boîte, avec leur
  mesure datée : `match_decision.details` (`avis_id`, `kitsu_id`), les quatre tables Kitsu
  jointes à `kitsu_series_core` à 70-75 %, `wd_auteurs_formes`, `mi_sorties`, `mi_series`,
  `volume_identity.work_uid`. Aucun nouveau tracé ;
- `ms_series_enriched` affiche `series_genres_enriched` (codes de `genre_ref`, sans FK) ;
  le pointillé de `character_work` dit sa famille (`manga_sanctuary`) ; l'encadré « hors
  périmètre » dit que Manga-News est collectée et n'a aucune table dans la base ;
- la légende explique la notation `(0,n→1,1)` et définit `U`.

Planche 3, le même jour — 13 entités, **15 associations**, 30 cardinalités :

- la **critique** est reliée au **tome** (« commente ») ; son lien direct vers la série
  (« reçoit ») est retiré : il se déduit du tome (0 critique sans tome, 0 dont la série
  diffère de celle de son tome, sur 11 074) ;
- le **tome** est relié à la **série** (« appartient à ») ; son lien vers l'œuvre
  (« regroupe ») est retiré du MCD : la colonne qui le porterait est vide sur les
  104 107 tomes ;
- une **décision** touche deux fois SÉRIE-SOURCE : « concerne » la série à rapprocher
  (l'ancienne « tranche »), « retient » la fiche retenue, Wikidata ou Kitsu ;
- un **personnage** peut avoir plusieurs descriptions (`0,n`) : la contrainte en borne une
  **par source** ;
- Manga Insight et Manga-News sont **hors du modèle**, et la note de la planche dit
  pourquoi.

La forme, sur les trois planches :

- les **libellés portent leurs accents** — titres, légendes, notes, noms d'entités et
  d'associations (SÉRIE-SOURCE, ŒUVRE, « désigne ») ; les noms de tables, de colonnes et de
  fichiers ne changent pas. La planche 2 garde sa géométrie : seuls ses libellés changent ;
- le SVG et les PNG dessinent les **pointes de flèche** du `.drawio` : pleine pour une clé
  étrangère, ouverte pour un lien applicatif, aucune sur une patte du MCD. La pointe est
  comptée parmi les obstacles des étiquettes ;
- l'**encadré de notes** est au même endroit dans le SVG et dans le `.drawio` (une seule
  constante, `CADRE_NOTES`) ; il était à 1880 dans l'un, à 2180 dans l'autre ;
- la légende de la planche 1 montre une **pastille de couleur** devant chaque famille de
  tables.

**Planches régénérées le 2026-11-28** :

- planche 1 : les **quatre tables des personnages** (module 08) en cinquième famille de
  source ; le **périmètre déclaré** (`EXCLUES_PLANCHE1`) ; Manga Insight déplacée en bas à
  droite pour leur faire place ;
- planche 3 : le **MCD au formalisme Merise** — 13 entités, 14 associations ce jour-la, une
  cardinalité par patte, les identifiants soulignés ;
- les tracés écrits (SVG, PNG, `.drawio`) sont **ceux que le contrôle mesure**, ancres et
  décalages compris. Jusque-la, le SVG et le `.drawio` retraçaient chaque lien sans eux :
  la planche 1 dessinait une traversée (`llm_avis -> ms_series_enriched` à travers
  `v_match_current`) que le rapport de contrôle disait absente, et deux étiquettes du MCD
  étaient écrites au même point. Les étiquettes sont désormais placées et contrôlées ;
- les clés (planche 1) et les identifiants (planche 3) sont **soulignés par un trait** : le
  moteur des PNG ignore `text-decoration`, et la planche 1 montrait ses clés en gras
  seulement, malgré sa légende.

La planche 2 (staging) était inchangée le 2026-11-28 : `mpd_staging.svg` et
`mpd_staging.png` identiques à l'octet.

## Fichiers

| Fichier | Rôle |
| --- | --- |
| `modele_donnees.drawio` | **La référence.** 3 onglets, éditable dans draw.io / diagrams.net / l'extension VS Code. |
| `mpd_coeur.png` · `mpd_staging.png` · `mcd.png` | Exports pour insertion directe au rapport (2800 x 1980, A3 paysage). |
| `mpd_coeur.svg` · `mpd_staging.svg` · `mcd.svg` | Sources vectorielles des PNG. |
| `schema_reel.md` | **La preuve de fidélité** : inventaire complet extrait de la base (58 tables, 781 colonnes, 28 FK, fonctions, droits par rôle, 2026-11-11), plus la confrontation avec les migrations. |
| `application.md` | **Le modèle de données de l'application** (schéma `application`) : tables, colonnes, clés, contraintes, cascades, droits par rôle, et le diagramme Mermaid (`erDiagram`, rendu par GitHub). |
| `modele_donnees.mmd` | Version Mermaid du MPD cœur (secondaire, rendu automatique sur GitHub). |
| `schema.json` | Extraction brute, source des générateurs. |
| `extraire_schema.py` · `generer_schema_reel.py` · `generer_application.py` · `generer_diagrammes.py` · `layout.py` | La chaîne de production, rejouable. |
| `impression/figure2_mcd_noyau.svg` · `.png` · `impression/annexe_mcd_complet.svg` · `.png` | **Les variantes d'impression du MCD**, pour le rapport : dimensions en millimètres, PNG à 300 points par pouce (voir « Variantes d'impression »). |
| `generer_impression.py` | Le générateur des variantes d'impression : il lit les déclarations du MCD de `generer_diagrammes.py`. |
| `tester_modeles.py` | **Le contrôle**, sans base, joué par `make verify` (tâche `statique`). |

## Régénérer

L'extraction est jouée sous **`verif_lecture`** (rôle `verif_ro`, migration `022`), en
session `default_transaction_read_only = on` : le livrable se produit avec des droits de
lecture, pas avec ceux du propriétaire. Ce rôle n'a de droit ni sur `staging` ni sur
`application` : leurs comptes sont indisponibles, leur structure et leurs droits se lisent
dans `pg_catalog`. La base et le rôle lus sont écrits dans `schema.json` (`source`) et en
tête de `schema_reel.md` et d'`application.md`.

L'extraction relève les droits accordés **sur les objets** (schémas, tables, vues,
séquences, fonctions), pas ceux accordés **colonne par colonne** : ceux de la migration
`023` (`modele_ro`) se lisent dans la migration.

```bash
export DATABASE_URL='postgresql://verif_lecture@localhost:5432/apimanga?options=-c%20default_transaction_read_only%3Don'
cd docs/modeles
uv run --with 'psycopg[binary]' python extraire_schema.py > schema.json   # lecture seule
uv run python generer_schema_reel.py                                      # schema_reel.md
uv run python generer_application.py                                      # application.md
uv run python generer_diagrammes.py                                       # .drawio + .svg + .mmd
uv run --with cairosvg python -c "
import cairosvg
for b in ['mpd_coeur','mpd_staging','mcd']:
    cairosvg.svg2png(url=f'{b}.svg', write_to=f'{b}.png')"
uv run python generer_impression.py                                       # impression/*.svg
uv run --with cairosvg python -c "
import cairosvg
for b in ['figure2_mcd_noyau','annexe_mcd_complet']:
    cairosvg.svg2png(url=f'impression/{b}.svg', write_to=f'impression/{b}.png', dpi=300)"
uv run --no-project python -I tester_modeles.py                           # le controle, sans base
```

`generer_diagrammes.py` **refuse d'écrire** si une table de `manga` n'est ni dessinée ni
exclue (voir « Périmètre exclu »). Il sort un rapport JSON de contrôle : positions hors
grille, chevauchements, gouttières trop courtes, débordements, **croisements de liens**,
**traversées de boîte** et **étiquettes** (une étiquette ne touche ni une autre
étiquette, ni une boîte, ni un cadre, ni une pointe de flèche, ni un trait qu'elle ne nomme
pas ; boîte englobante estimée : 7 px par caractère, 18 px de haut). L'état visé et atteint est **0 partout**,
sur les trois planches.

`tester_modeles.py` rejoue, sans base, ce que les planches doivent tenir :

1. **périmètre** : les tables de `manga` sont exactement celles de la planche 1 et celles
   d'`EXCLUES_PLANCHE1`, sans recouvrement ;
2. **planches à jour** : les tables nommées dans le SVG, l'onglet 1 du `.drawio` et le
   `.mmd` sont celles de la planche 1, tout `staging` est sur la planche 2, et chaque
   fichier généré est celui que le générateur produit aujourd'hui ;
3. **README** : les nombres de ce fichier relus contre `schema.json` et le générateur ;
4. **routes** : les tracés écrits sont ceux que le contrôle calcule, et le zéro se mesure
   sur ce qui est écrit ;
5. **étiquettes** : mesurées sur le SVG ;
6. **Merise** : chaque entité du MCD a un identifiant souligné, chaque association deux
   pattes, chacune avec sa cardinalité, près de son entité ;
7. **nullabilité** : l'étiquette d'un lien réel de la planche 1 porte `1,1` côté référencé
   si toutes les colonnes de sa clé sont `NOT NULL`, `0,1` sinon — relu dans `schema.json` ;
8. **cadres** : la légende et l'encadré de notes sont au même endroit, de la même taille,
   dans le SVG et dans le `.drawio` ;
9. **pointes** : chaque lien de la planche 1 porte sa pointe dans le SVG, aucune patte du
   MCD n'en porte, aucune étiquette n'en touche une — et le contrôle sait le voir ;
10. **impression** : les figures d'impression sont celles que le générateur produit ; leur
    contenu est celui de `mcd.svg` ; leur format est tenu ; aucun texte sous 7 points, ni
    attribut ni cardinalité sous 8, à la largeur d'impression — calculé depuis le SVG écrit.

## Ce que montre chaque planche

### Planche 1 — MPD cœur

`manga.work_identity` au centre ; les cinq familles de sources en couronnes (Manga
Sanctuary à gauche, Wikidata en haut à droite, Kitsu à droite, Manga Insight en bas à
droite, les personnages en bas à gauche) ; le bloc journal — `match_decision`,
`v_match_current`, `llm_avis` — sous le centre, avec `volume_identity` ; et, en haut à
gauche, l'îlot du **référentiel de genres**, qui n'est pas une source mais le vocabulaire
cible (cf. plus bas).

Ce qu'il faut y lire :

- **six index UNIQUE partiels** sur `work_identity` (`series_id`,
  `wikidata_qid`, `kitsu_id`, `mal_id`, `anilist_id`, `madb_id`, chacun
  `WHERE … IS NOT NULL`). C'est la mécanique qui empêche deux œuvres de
  revendiquer le même identifiant externe, tout en tolérant les inconnus ;
- **le journal est append-only** : `match_decision` accumule, `v_match_current`
  n'est qu'une lecture de la décision courante — d'ou le trait pointillé ;
- **`match_decision` n'a aucune contrainte FK.** Ses rattachements à
  `ms_series_enriched` et `wd_pivot` sont applicatifs, donc en pointillé. Les
  dessiner en trait plein aurait été un mensonge sur le schéma ;
- **les personnages** (module 08, migration `015`) : `characters` est le pivot, ses neuf
  colonnes se lisent toutes ; `character_forms`, `character_descriptions` et
  `character_work` lui sont rattachées par **trois clés étrangères** (traits pleins). Un
  personnage est la fiche d'**une** source : il n'y a pas de moyeu d'identité des
  personnages, comme il y en a un pour les œuvres ;
- **`character_work` désigne une série d'une source sans contrainte**, par le couple
  (`oeuvre_source`, `oeuvre_id`). Mesure du 2026-11-28 : `manga_sanctuary` ->
  `ms_series_enriched.series_id`, 13 703 lignes, **100 %** jointes — le trait pointillé ;
  `kitsu` -> `kitsu_series_core.kitsu_id`, 39 161 lignes, 38 844 jointes (**99,19 %**),
  317 orphelines — trait **non tracé**, parce qu'il croiserait le corridor central ; la
  note de la boîte le dit ;
- la colonne `position` de `character_work`, envisagée en septembre, est **abandonnée**
  (décision du 2026-11-20) : elle n'a jamais été créée.

### Le référentiel de genres, et pourquoi il est à part

`genre_ref` / `genre_mapping` forment un **îlot** : aucune FK ne les relie au
reste du schéma. Ce n'est pas un oubli, c'est leur nature. Les autres familles
décrivent des **sources** ; celle-ci décrit le **vocabulaire cible** vers lequel
les libellés bruts des sources sont ramenés. 73 codes, dont 14 ont un parent.

Deux choses doivent se lire sur la planche.

**1. `genre_ref.parent` est la seule FK du schéma qui pointe sur sa propre
table** — 23 clés étrangères dans `manga`, une seule réflexive. Elle est dessinée
comme telle : une **boucle** qui sort du bord droit de la boîte et rentre par son bord
supérieur.

Ce qu'elle sert : une série cataloguée `yaoi` est *mieux* documentée qu'une
série cataloguée `lgbt`, parce que la source à été plus précise. Sans
hiérarchie, un filtre sur le code générique ne la trouve pas — le filtre
grossier rate les séries les mieux décrites, soit l'inverse de ce qu'on attend.
`parent` répare cela : au recalcul, une série portant un code fin reçoit aussi
ses ancêtres. Dix codes portent des enfants (`lgbt` -> `gender_bender`, `yaoi`,
`yuri` ; `adulte` -> `ecchi`, `erotique`, `hentai` ; `drame` -> `tragedie` …).

La contrainte est **DEFERRABLE**, et c'est la boucle qui l'explique : le
chargeur écrit les 73 codes en **un seul** `INSERT ... SELECT unnest(...)`, et
rien n'ordonne les lignes d'un `unnest`. Si `yaoi` est inséré avant `lgbt`, une
FK immédiate refuse la ligne. Différer la vérification à la fin de la
transaction est la seule des trois issues possibles qui décrive le vrai
invariant : ce n'est pas l'**ordre d'écriture** qui doit être correct, c'est
l'**état à la validation**.

**2. La colonne `type` (`genre` | `format`)** distingue le vocabulaire cible du
reflet des sources. La migration `013` marquait les formats par un préfixe
`format_` : lisible, et vrai même dans un export ou la table n'est pas jointe —
mais **un préfixe ne se contrôle pas**. Rien n'empêche un code `format_x` d'être
créé sans intention, ni un format d'arriver sans préfixe. `type` rend la nature
**déclarative et vérifiable par un CHECK** ; le préfixe est conservé, et les deux
se validant mutuellement, un test le vérifie.

Répartition réelle : **65 codes `genre`** (51 racines, 14 enfants) et **8 codes
`format`**, tous racines — un format ne se spécialise pas.

`genre_mapping` est le journal de la réduction : `libelle_brut` tel qu'il arrive
de la source, `code` vers lequel il est ramené, `statut` de la décision. Les 8
codes `format_*` ne sont pas hors des sources : chacun est atteint depuis un
libellé brut réel (`Histoires courtes` -> `format_histoires_courtes`). Le seul
code du référentiel sans aucune correspondance est **`adulte`**, introduit par
`014` comme parent commun d'`ecchi` / `erotique` / `hentai` : lui seul appartient
au vocabulaire cible sans être le reflet d'un libellé observé. D'où la règle —
tenue par un test, non par une contrainte, puisqu'elle porte sur deux tables
chargées l'une après l'autre : **un code sans correspondance doit être le parent
d'au moins un code mappé**, sinon c'est du vocabulaire mort.

### Planche 2 — MPD staging (annexe)

Les 15 tables `staging.*`, en représentation **simplifiée** : nom, mention
« toutes colonnes en text », colonnes techniques de traçabilité et nombre total
de colonnes. Le détail n'apporte rien parce que ces tables sont **jetables** :
elles reçoivent le fichier brut sans typage ni rejet, et le typage a lieu
ensuite, en SQL, vers `manga.*`. C'est le L et le T de l'ELT.

### Planche 3 — MCD (Merise)

13 entités métier — ŒUVRE, VOLUME, SÉRIE-SOURCE, FORME, AUTEUR, CRITIQUE,
DÉCISION-DE-RAPPROCHEMENT, AVIS-LLM, PERSONNAGE, FORME-DE-PERSONNAGE,
DESCRIPTION-DE-PERSONNAGE, GENRE, LIBELLÉ-DE-SOURCE — et 15 associations. **Ni type, ni
clé technique** : un MCD dit ce que le domaine contient, pas comment PostgreSQL le stocke.

Le formalisme est celui de **Merise** :

- une **entité** est un rectangle : son nom en tête, ses attributs dessous, son
  **identifiant souligné** (chaque composant, quand il est composé) ;
- une **association** est une forme arrondie, nommée par un verbe ; ses attributs propres
  sont écrits dedans (le **rôle**, pour « est signée par » et « apparaît dans ») ;
- chaque **patte** porte sa **cardinalité** `min,max`, écrite **près de son entité** : elle
  dit combien de fois **une occurrence de cette entité** participe à l'association. C'est
  l'inverse de la lecture de la planche précédente, qui écrivait les deux cardinalités au
  milieu du trait, chacune du côté de l'autre entité.

L'association centrale se lit : **SÉRIE-SOURCE 0,1 — désigne — 1,n ŒUVRE** : une série
d'une source désigne **au plus une** œuvre ; une œuvre est désignée par **une série au
moins**, et par plusieurs, de sources différentes. C'est le verrou du projet exprimé en
conceptuel : **aucune plateforme ne partage d'identifiant**, donc l'œuvre est une
construction, pas une donnée reçue.

La chaîne **critique → tome → série → œuvre** se lit de gauche à droite : une critique
commente **un** tome (`1,1`), qui appartient à **une** série (`1,1`), qui désigne **au
plus une** œuvre (`0,1`). Le lien d'une critique à sa série et celui d'un tome à son œuvre
ne sont pas dessinés : le premier se déduit de la chaîne, le second est prévu par une
colonne, `volume_identity.work_uid`, **vide sur les 104 107 tomes** (2026-11-28).

Une décision de rapprochement est reliée **deux fois** à SÉRIE-SOURCE, chaque patte avec
son rôle : elle **concerne** la série à rapprocher (une série Manga Sanctuary) et elle
**retient** une fiche — Wikidata (`match_decision.wikidata_qid`), Kitsu
(`match_decision.details`), les deux, ou aucune quand elle est « à revoir ».

Deux décisions se lisent sur la planche, en note :

- **le nom est séparé du personnage** : une forme par écriture, par langue et par source
  (FORME-DE-PERSONNAGE) ; c'est un parti pris sur ce qu'est un nom ;
- **pas d'identité consolidée du personnage** : un personnage est la fiche d'**une**
  source ; il n'existe pas de moyeu pour les personnages comme il en existe un pour les
  œuvres.

La même note dit ce qui est **hors du modèle** : **Manga Insight**, chargée (`mi_series`,
`mi_sorties`) mais sans aucun rattachement au référentiel — 38 561 EAN communs avec les
tomes, mesurés, matérialisés nulle part ; **Manga-News**, collectée par le module 01 et
chargée dans aucune table de la base.

Deux associations sont **stockées sans contrainte**, et la planche 1 le note dans les
boîtes :

- « est classée dans » (SÉRIE-SOURCE — GENRE) est **portée par une colonne, pas par une
  table** : `ms_series_enriched.series_genres_enriched` (`jsonb`, tableau de codes de
  `genre_ref`, sans FK). Le 2026-11-28, ses 41 603 codes sont **tous** au référentiel
  (73 codes distincts) ; seules les séries Manga Sanctuary sont classées ;
- « éclaire » (AVIS-LLM — DÉCISION-DE-RAPPROCHEMENT) est portée par une clé de
  `match_decision.details`, `avis_id` (`jsonb`, sans FK) : 980 décisions, toutes vers un
  avis existant.

**Les identifiants**, lus dans la clé primaire des tables (`schema.json`) :

| Entité | Identifiant | Ce qui le fonde |
| --- | --- | --- |
| ŒUVRE | numéro d'œuvre | PK `work_identity (work_uid)` |
| VOLUME | url du volume | PK `volume_identity (volume_url)`, la même que `ms_volumes_enriched` |
| SÉRIE-SOURCE | plateforme d'origine + identifiant dans la source | une table par plateforme, chacune avec sa PK : `ms_series_enriched (series_id)`, `kitsu_series_core (kitsu_id)`, `wd_pivot (qid)` ; la plateforme n'est portée par aucune contrainte : c'est la table. Manga Insight (`mi_series`) est hors du modèle |
| FORME | numéro de forme | PK `(forme_id)` de `ms_formes`, `wd_formes`, `kitsu_formes` |
| AUTEUR | identifiant de l'auteur | **partiel** : `auteur_qid`, composant de la PK `wd_auteurs (qid, auteur_qid)` ; Kitsu n'a pas d'identifiant de personne, seulement le nom normalisé (`kitsu_staff`, UNIQUE `(kitsu_id, personne_norm, role)`) |
| CRITIQUE | numéro de critique | PK `ms_reviews_all (review_id)` |
| DÉCISION-DE-RAPPROCHEMENT | numéro de décision | PK `match_decision (decision_id)` |
| AVIS-LLM | numéro d'avis | PK `llm_avis (avis_id)` |
| PERSONNAGE | numéro de personnage | PK `characters (character_uid)` ; UNIQUE `(source, source_id)` |
| FORME-DE-PERSONNAGE | numéro de forme | PK `character_forms (forme_id)` |
| DESCRIPTION-DE-PERSONNAGE | numéro de description | PK `character_descriptions (description_id)` |
| GENRE | code | PK `genre_ref (code)` |
| LIBELLÉ-DE-SOURCE | source + libellé brut | PK `genre_mapping (source, libelle_brut)` |

**Les cardinalités, patte par patte**, et ce qui les fonde : une **contrainte** quand elle
existe (`NOT NULL`, `UNIQUE`, clé étrangère, une seule colonne), **à défaut une mesure**
(`SELECT` du minimum et du maximum observés, sous `verif_lecture`, le 2026-11-28 ; le
2026-11-29 pour « commente », « appartient à » et « retient »). Chaque ligne dit laquelle.

| Association | Patte | Cardinalité | Ce qui la fonde |
| --- | --- | --- | --- |
| désigne | SÉRIE-SOURCE | 0,1 | max : les index UNIQUE partiels de `work_identity` (une colonne par plateforme) — un identifiant de série figure dans une œuvre au plus ; min : mesure — 36 371 séries Kitsu sur 43 085 et 5 078 séries Wikidata sur 8 214 ne désignent aucune œuvre ; chaque série Manga Sanctuary en désigne une |
| désigne | ŒUVRE | 1,n | mesure : 1 à 3 séries par œuvre (14 670 œuvres, chacune avec sa série Manga Sanctuary ; 7 233 en ont plusieurs) ; « de sources différentes » : une colonne UNIQUE par plateforme |
| commente | CRITIQUE | 1,1 | max : une seule colonne, `ms_reviews_all.volume_url` (FK) ; min : la colonne accepte le vide, **mesure** — vide sur 0 des 11 074 critiques, toutes au grain du tome |
| commente | VOLUME | 0,n | aucune contrainte ; mesure : 0 à 2 critiques par tome (93 040 tomes sur 104 107 sans critique) |
| appartient à | VOLUME | 1,1 | max : une seule colonne, `ms_volumes_enriched.series_id` (FK) ; min : la colonne accepte le vide, **mesure** — vide sur 0 des 104 107 tomes |
| appartient à | SÉRIE-SOURCE | 0,n | aucune contrainte ; mesure : 0 à 279 tomes par série Manga Sanctuary (1 série sur 14 670 sans tome) ; aucun tome hors Manga Sanctuary |
| se nomme | SÉRIE-SOURCE | 0,n | mesure : 0 à 11 formes (Manga Sanctuary, 18 séries sans), 0 à 36 (Kitsu), 0 à 28 (Wikidata) |
| se nomme | FORME | 1,1 | une colonne NOT NULL : `ms_formes.series_id` et `wd_formes.qid` (FK) ; `kitsu_formes.kitsu_id` sans FK — 44 534 formes sur 155 003 désignent un `kitsu_id` absent de `kitsu_series_core` |
| est signée par (rôle) | SÉRIE-SOURCE | 0,n | mesure : 0 à 16 auteurs (Wikidata, 2 864 séries sans), 0 à 55 personnes (Kitsu, 25 201 séries sans) |
| est signée par (rôle) | AUTEUR | 1,n | min : un auteur n'existe que par ce lien — aucune table d'auteurs (`wd_auteurs` à pour clé `(qid, auteur_qid)`) ; max : mesure — 44 séries (Wikidata), 106 (Kitsu) |
| concerne | DÉCISION-DE-RAPPROCHEMENT | 1,1 | une colonne `match_decision.series_id` NOT NULL, sans FK ; mesure : 0 décision hors `ms_series_enriched` |
| concerne | SÉRIE-SOURCE (série à rapprocher) | 0,n | mesure : 0 à 3 décisions (5 304 séries Manga Sanctuary sans) |
| retient | DÉCISION-DE-RAPPROCHEMENT | 0,n | aucune contrainte ; min : mesure — 1 932 décisions sur 11 516 ne retiennent aucune fiche (toutes « à revoir ») ; max : mesure — **1 232 décisions retiennent deux fiches**, Wikidata (`wikidata_qid`) et Kitsu (`details`) ; 3 075 Wikidata seule, 5 277 Kitsu seule |
| retient | SÉRIE-SOURCE (fiche retenue) | 0,n | aucune contrainte (ni `wikidata_qid` ni `details` n'ont de FK) ; mesure : 0 à 2 décisions par fiche Wikidata (3 137 fiches retenues sur 8 214), 0 ou 1 par fiche Kitsu (6 509 sur 43 085) |
| porte sur | AVIS-LLM | 1,1 | `llm_avis.series_id` NOT NULL + FK |
| porte sur | SÉRIE-SOURCE | 0,n | mesure : 0 à 11 avis (12 579 séries Manga Sanctuary sans) |
| éclaire | AVIS-LLM | 0,1 | stocké dans `match_decision.details.avis_id`, sans FK : aucune contrainte ; mesure : 0 ou 1 décision par avis (1 779 avis sur 2 759 n'en éclairent aucune) |
| éclaire | DÉCISION-DE-RAPPROCHEMENT | 0,1 | max : une seule clé `avis_id` dans `match_decision.details` (`jsonb`, sans FK) ; min : mesure — seules les 980 décisions `llm_review` en portent une, chacune vers un avis existant de la même série |
| se nomme | PERSONNAGE | 1,n | aucune contrainte ; mesure : 1 à 13 formes (aucun des 47 394 personnages sans forme) |
| se nomme | FORME-DE-PERSONNAGE | 1,1 | `character_forms.character_uid` NOT NULL + FK |
| est décrit par | PERSONNAGE | 0,n | max : la contrainte UNIQUE `(character_uid, source)` borne à une description **par source**, pas à une en tout — d'où `n` ; les données n'en contiennent qu'une au plus (39 569 personnages à une description, aucun à deux) ; min : mesure — 7 825 personnages sans |
| est décrit par | DESCRIPTION-DE-PERSONNAGE | 1,1 | `character_descriptions.character_uid` NOT NULL + FK |
| apparaît dans (rôle) | PERSONNAGE | 1,n | mesure : 1 à 12 séries (aucun personnage sans lien) |
| apparaît dans (rôle) | SÉRIE-SOURCE | 0,n | aucune contrainte (la série est désignée sans FK) ; mesure : 0 à 896 personnages (Manga Sanctuary, 13 797 séries sans), 0 à 635 (Kitsu, 40 084 sans) |
| spécialise | GENRE (enfant) | 0,1 | une seule colonne, `genre_ref.parent`, nullable (FK réflexive DEFERRABLE) ; 14 codes sur 73 ont un parent |
| spécialise | GENRE (parent) | 0,n | mesure : 0 à 3 enfants (10 codes en ont) |
| se ramène à | LIBELLÉ-DE-SOURCE | 0,1 | une seule colonne, `genre_mapping.code`, nullable + FK ; 30 libellés sur 154 sans code (22 `inconnu`, 8 `exclu`) |
| se ramène à | GENRE | 0,n | mesure : 0 à 7 libellés ; un code sans libellé, `adulte` |
| est classée dans | SÉRIE-SOURCE | 0,n | stocké dans `ms_series_enriched.series_genres_enriched` (`jsonb`, sans FK) : aucune contrainte ; mesure : 0 à 13 codes (1 718 séries Manga Sanctuary sans) ; seules les séries Manga Sanctuary sont classées |
| est classée dans | GENRE | 1,n | **par mesure**, aucune contrainte : 1 à 4 532 séries, aucun code sans série ; `adulte`, que ne vise aucun libellé de source, n'est atteint que par la remontée des ancêtres (`genre_ref.parent`) |

**Prévue et vide** : `volume_identity.work_uid` (FK vers `work_identity`, qui accepte le
vide) relierait un tome à son œuvre ; elle est vide sur les 104 107 lignes (2026-11-28).
Aucune association du MCD ne la représente ; la planche 1 la dessine, avec `(0,n→0,1)` et
une note dans la boîte.

## Variantes d'impression

Deux figures du MCD sont faites pour être **imprimées dans le rapport**. Elles sortent des
mêmes déclarations que la planche 3 (`ENTITES_MCD`, `ASSOCIATIONS_MCD`) : une figure est
une **liste de noms d'entités**, et la règle « toutes ses entités sont présentes » choisit
ses associations. Rien n'est redéclaré : seuls les positions, le style et le format sont
propres à l'impression (`generer_impression.py`).

| Fichier (`impression/`) | Largeur d'impression | Hauteur | Plus petit texte | Entités | Associations | Cardinalités |
| --- | --- | --- | --- | --- | --- | --- |
| `figure2_mcd_noyau.svg` · `.png` | 160 mm | 142,45 mm | 8,05 points | 8 | 9 | 18 |
| `annexe_mcd_complet.svg` · `.png` | 247 mm | 159,01 mm | 8,02 points | 13 | 15 | 30 |

- **La figure 2**, pour le corps du rapport, est le **noyau** : ŒUVRE, SÉRIE-SOURCE, VOLUME,
  CRITIQUE, FORME, AUTEUR, DÉCISION-DE-RAPPROCHEMENT, AVIS-LLM, et les neuf associations
  qui ne relient que ces entités, avec les deux rôles de la décision (« série à
  rapprocher », « fiche retenue ») ;
- **l'annexe** est le MCD complet, sur une page en paysage.

Le SVG porte ses dimensions en **millimètres** (`width`, `height`, `viewBox`) ; le PNG
est rendu à 300 points par pouce. Tout le texte a la même taille : 8 points à la largeur
d'impression. Un nom d'entité trop long tient sur deux lignes, coupé à un trait d'union.

Le style est celui des figures du rapport, sans couleur de famille : entités à angles
droits, bandeau du nom en encre, nom en blanc et gras ; associations arrondies à fond
blanc, verbe en italique ; ni titre, ni légende, ni notes — le rapport porte la légende.
Les trois associations du **rapprochement** — « désigne », « concerne », « retient » —
sont en couleur d'accent, contour, verbe et pattes, et d'un trait **deux fois plus
épais** : l'accent se lit aussi en noir et blanc.

Le contrôle est le même que celui des planches : aucune traversée, aucun croisement,
aucune superposition de tracés ni d'étiquettes ; et la fidélité au MCD de la planche est
relue dans les fichiers écrits.

## Conventions de lecture (rappelées en légende sur chaque planche)

Planches 1 et 2 (MPD) :

| Notation | Sens |
| --- | --- |
| **`PK nom : type`** (gras souligné) | clé primaire |
| *`FK nom : type`* (italique) | clé étrangère |
| `U nom : type` | colonne membre d'un index UNIQUE |
| `nom : type *` | colonne NOT NULL |
| `nom (0,n→1,1)` sur un trait | à gauche le côté de la table qui porte la clé, à droite le côté de la table référencée ; `0,1` quand la colonne accepte le vide |
| ligne en italique au bas d'une boîte | ce que le tracé ne montre pas : un rattachement sans contrainte, avec sa mesure datée |
| trait plein, pointe pleine | contrainte FK réelle du catalogue ; la pointe désigne la table référencée |
| trait pointillé, pointe ouverte | lien applicatif, **sans** contrainte FK |
| boucle sur la boîte | FK d'une table **vers elle-même** (`genre_ref.parent`) |
| couleur | famille : cœur / journal / Manga Sanctuary / Wikidata / Kitsu / Manga Insight / Référentiel de genres / Personnages — une pastille par famille dans la légende de la planche 1 |

Le nombre de colonnes affichées a **trois plafonds** : 12 au centre (cœur et journal), 10
pour les pivots de famille, 6 en périphérie ; au-delà, la mention `… (n autres colonnes)`.
La lisibilité prime ; le détail complet est dans `schema_reel.md`. Une colonne peut être
affichée d'office (`COLONNES_IMPOSEES`) : `series_genres_enriched`, qui porte le lien
entre une série et ses genres.

Planche 3 (MCD) : rectangle = entité, identifiant souligné ; forme arrondie = association,
nommée par un verbe ; `min,max` près d'une entité = sa participation à l'association.

## Périmètre exclu, et pourquoi

7 tables `manga` ne figurent pas sur la planche 1. Elles sont **déclarées** dans
`EXCLUES_PLANCHE1` (`generer_diagrammes.py`), chacune avec son motif, qui nourrit la note
« HORS PÉRIMÈTRE » de la planche ; le générateur refuse d'écrire, et le contrôle échoue,
si une table de `manga` n'est ni dessinée ni exclue :

- `rag_kitsu_docs`, `rag_reviews_docs` et **`ms_reviews`** — héritage du corpus
  RAG. Attention au piège : `ms_reviews` contient **3 187 documents RAG**, ce
  n'est pas le référentiel des critiques ; le référentiel est
  **`ms_reviews_all`** (11 074 lignes), qui, lui, est sur la planche ;
- `kitsu_series_core_stg`, `kitsu_series_core_stage`,
  `kitsu_series_authors_stg`, `kitsu_weekly_snapshot_stg` — du staging hérité
  resté dans le schéma `manga`, sans rôle applicatif.

Le schéma `bench` n'est pas dessiné. Il porte la **recherche** : les corpus versionnés et
leurs fragments, les vecteurs (pgvector), le registre des encodages, le jeu d'évaluation
et les mesures. Il est lu par les modules 05 (corpus), 10 (banc de mesure) et 11 (API du
modèle). Il n'est pas sur ces planches parce qu'elles décrivent le **référentiel du
bloc 1** — les schémas `manga` et `staging` —, et il n'est pas dans l'extraction.

## Note sur la génération des PNG

Les PNG sont produits par le **même générateur** et la **même géométrie** que le
`.drawio` (mêmes objets `Boite` et `Lien`, mêmes tracés : ancres, points de passage et
position des étiquettes écrits dans le `.drawio`), via un rendu SVG puis `cairosvg` — et
non par le moteur de rendu de draw.io, dont l'outil en ligne de commande n'est pas
disponible dans cet environnement. Le contrôle vérifie que le SVG et le `.drawio`
tracent les routes qu'il à mesurées ; un export refait depuis draw.io peut différer à la
marge sur le rendu typographique.

`cairosvg` ignore `text-decoration` : le soulignement des clés et des identifiants est
un trait, dont la longueur est estimée par les chasses de Helvetica (police rendue :
Helvetica ou une police aux mêmes métriques).
