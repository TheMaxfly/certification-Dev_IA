# Modeles de donnees — MCD / MPD du referentiel manga

Livrable documentaire du bloc C4. Les planches sont **derivees du schema reel**
de la base `apimanga` : aucune table, aucune colonne, aucune cle etrangere n'y
est saisie a la main.

**Extraction du 2026-11-11** (E4, lot 8) sur la **production** (`apimanga`, 30 migrations,
`027` a `029` appliquees le jour meme), sous `verif_lecture` en lecture seule. Elle couvre
trois schemas — `manga`, `staging` et **`application`**, l'application du libraire (`027`,
`029`) — plus les **fonctions** des migrations (`manga.normaliser`, `028`), les **droits
par role** et les **commentaires** de la base : 58 tables (36 `manga`, 15 `staging`,
7 `application`), 10 vues, 781 colonnes, 28 FK, 133 index dont les quatre index de
trigrammes de la `028`, 1 fonction, 106 droits accordes. Rejouee le 2026-11-28 : identique
a l'octet (`schema.json`, SHA-256 `c12bfdde…640a`), la base n'a pas bouge ; `schema.json`,
`schema_reel.md` et `application.md` ne sont donc pas regeneres. Le schema `application`
a sa page, avec son diagramme : **`application.md`**.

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
  (« recoit ») est retiré : il se déduit du tome (0 critique sans tome, 0 dont la série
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

Ce fichier garde, hors des noms repris des planches, sa rédaction sans accents.

**Planches regenerees le 2026-11-28** :

- planche 1 : les **quatre tables des personnages** (module 08) en cinquieme famille de
  source ; le **perimetre declare** (`EXCLUES_PLANCHE1`) ; Manga Insight deplacee en bas a
  droite pour leur faire place ;
- planche 3 : le **MCD au formalisme Merise** — 13 entites, 14 associations ce jour-la, une
  cardinalite par patte, les identifiants soulignes ;
- les traces ecrits (SVG, PNG, `.drawio`) sont **ceux que le controle mesure**, ancres et
  decalages compris. Jusque-la, le SVG et le `.drawio` retracaient chaque lien sans eux :
  la planche 1 dessinait une traversee (`llm_avis -> ms_series_enriched` a travers
  `v_match_current`) que le rapport de controle disait absente, et deux etiquettes du MCD
  etaient ecrites au meme point. Les etiquettes sont desormais placees et controlees ;
- les cles (planche 1) et les identifiants (planche 3) sont **soulignes par un trait** : le
  moteur des PNG ignore `text-decoration`, et la planche 1 montrait ses cles en gras
  seulement, malgre sa legende.

La planche 2 (staging) etait inchangee le 2026-11-28 : `mpd_staging.svg` et
`mpd_staging.png` identiques a l'octet.

## Fichiers

| Fichier | Role |
| --- | --- |
| `modele_donnees.drawio` | **La reference.** 3 onglets, editable dans draw.io / diagrams.net / l'extension VS Code. |
| `mpd_coeur.png` · `mpd_staging.png` · `mcd.png` | Exports pour insertion directe au rapport (2800 x 1980, A3 paysage). |
| `mpd_coeur.svg` · `mpd_staging.svg` · `mcd.svg` | Sources vectorielles des PNG. |
| `schema_reel.md` | **La preuve de fidelite** : inventaire complet extrait de la base (58 tables, 781 colonnes, 28 FK, fonctions, droits par role, 2026-11-11), plus la confrontation avec les migrations. |
| `application.md` | **Le modele de donnees de l'application** (schema `application`) : tables, colonnes, cles, contraintes, cascades, droits par role, et le diagramme Mermaid (`erDiagram`, rendu par GitHub). |
| `modele_donnees.mmd` | Version Mermaid du MPD coeur (secondaire, rendu automatique sur GitHub). |
| `schema.json` | Extraction brute, source des generateurs. |
| `extraire_schema.py` · `generer_schema_reel.py` · `generer_application.py` · `generer_diagrammes.py` · `layout.py` | La chaine de production, rejouable. |
| `tester_modeles.py` | **Le controle**, sans base, joue par `make verify` (tache `statique`). |

## Regenerer

L'extraction est jouee sous **`verif_lecture`** (role `verif_ro`, migration `022`), en
session `default_transaction_read_only = on` : le livrable se produit avec des droits de
lecture, pas avec ceux du proprietaire. Ce role n'a de droit ni sur `staging` ni sur
`application` : leurs comptes sont indisponibles, leur structure et leurs droits se lisent
dans `pg_catalog`. La base et le role lus sont ecrits dans `schema.json` (`source`) et en
tete de `schema_reel.md` et d'`application.md`.

L'extraction releve les droits accordes **sur les objets** (schemas, tables, vues,
sequences, fonctions), pas ceux accordes **colonne par colonne** : ceux de la migration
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
uv run --no-project python -I tester_modeles.py                           # le controle, sans base
```

`generer_diagrammes.py` **refuse d'ecrire** si une table de `manga` n'est ni dessinee ni
exclue (voir « Périmètre exclu »). Il sort un rapport JSON de controle : positions hors
grille, chevauchements, gouttieres trop courtes, debordements, **croisements de liens**,
**traversees de boite** et **etiquettes** (une etiquette ne touche ni une autre
etiquette, ni une boite, ni un cadre, ni une pointe de flèche, ni un trait qu'elle ne nomme
pas ; boite englobante estimee : 7 px par caractere, 18 px de haut). L'etat vise et atteint est **0 partout**,
sur les trois planches.

`tester_modeles.py` rejoue, sans base, ce que les planches doivent tenir :

1. **perimetre** : les tables de `manga` sont exactement celles de la planche 1 et celles
   d'`EXCLUES_PLANCHE1`, sans recouvrement ;
2. **planches a jour** : les tables nommees dans le SVG, l'onglet 1 du `.drawio` et le
   `.mmd` sont celles de la planche 1, tout `staging` est sur la planche 2, et chaque
   fichier genere est celui que le generateur produit aujourd'hui ;
3. **README** : les nombres de ce fichier relus contre `schema.json` et le generateur ;
4. **routes** : les traces ecrits sont ceux que le controle calcule, et le zero se mesure
   sur ce qui est ecrit ;
5. **etiquettes** : mesurees sur le SVG ;
6. **Merise** : chaque entite du MCD a un identifiant souligne, chaque association deux
   pattes, chacune avec sa cardinalite, pres de son entite ;
7. **nullabilité** : l'étiquette d'un lien réel de la planche 1 porte `1,1` côté référencé
   si toutes les colonnes de sa clé sont `NOT NULL`, `0,1` sinon — relu dans `schema.json` ;
8. **cadres** : la légende et l'encadré de notes sont au même endroit, de la même taille,
   dans le SVG et dans le `.drawio` ;
9. **pointes** : chaque lien de la planche 1 porte sa pointe dans le SVG, aucune patte du
   MCD n'en porte, aucune étiquette n'en touche une — et le contrôle sait le voir.

## Ce que montre chaque planche

### Planche 1 — MPD coeur

`manga.work_identity` au centre ; les cinq familles de sources en couronnes (Manga
Sanctuary a gauche, Wikidata en haut a droite, Kitsu a droite, Manga Insight en bas a
droite, les personnages en bas a gauche) ; le bloc journal — `match_decision`,
`v_match_current`, `llm_avis` — sous le centre, avec `volume_identity` ; et, en haut a
gauche, l'ilot du **referentiel de genres**, qui n'est pas une source mais le vocabulaire
cible (cf. plus bas).

Ce qu'il faut y lire :

- **six index UNIQUE partiels** sur `work_identity` (`series_id`,
  `wikidata_qid`, `kitsu_id`, `mal_id`, `anilist_id`, `madb_id`, chacun
  `WHERE … IS NOT NULL`). C'est la mecanique qui empeche deux oeuvres de
  revendiquer le meme identifiant externe, tout en tolerant les inconnus ;
- **le journal est append-only** : `match_decision` accumule, `v_match_current`
  n'est qu'une lecture de la decision courante — d'ou le trait pointille ;
- **`match_decision` n'a aucune contrainte FK.** Ses rattachements a
  `ms_series_enriched` et `wd_pivot` sont applicatifs, donc en pointille. Les
  dessiner en trait plein aurait ete un mensonge sur le schema ;
- **les personnages** (module 08, migration `015`) : `characters` est le pivot, ses neuf
  colonnes se lisent toutes ; `character_forms`, `character_descriptions` et
  `character_work` lui sont rattachees par **trois cles etrangeres** (traits pleins). Un
  personnage est la fiche d'**une** source : il n'y a pas de moyeu d'identite des
  personnages, comme il y en a un pour les oeuvres ;
- **`character_work` designe une serie d'une source sans contrainte**, par le couple
  (`oeuvre_source`, `oeuvre_id`). Mesure du 2026-11-28 : `manga_sanctuary` ->
  `ms_series_enriched.series_id`, 13 703 lignes, **100 %** jointes — le trait pointille ;
  `kitsu` -> `kitsu_series_core.kitsu_id`, 39 161 lignes, 38 844 jointes (**99,19 %**),
  317 orphelines — trait **non trace**, parce qu'il croiserait le corridor central ; la
  note de la boite le dit ;
- la colonne `position` de `character_work`, envisagee en septembre, est **abandonnee**
  (decision du 2026-11-20) : elle n'a jamais ete creee.

### Le referentiel de genres, et pourquoi il est a part

`genre_ref` / `genre_mapping` forment un **ilot** : aucune FK ne les relie au
reste du schema. Ce n'est pas un oubli, c'est leur nature. Les autres familles
decrivent des **sources** ; celle-ci decrit le **vocabulaire cible** vers lequel
les libelles bruts des sources sont ramenes. 73 codes, dont 14 ont un parent.

Deux choses doivent se lire sur la planche.

**1. `genre_ref.parent` est la seule FK du schema qui pointe sur sa propre
table** — 23 clés étrangères dans `manga`, une seule réflexive. Elle est dessinee
comme telle : une **boucle** qui sort du bord droit de la boite et rentre par son bord
superieur.

Ce qu'elle sert : une serie cataloguee `yaoi` est *mieux* documentee qu'une
serie cataloguee `lgbt`, parce que la source a ete plus precise. Sans
hierarchie, un filtre sur le code generique ne la trouve pas — le filtre
grossier rate les series les mieux decrites, soit l'inverse de ce qu'on attend.
`parent` repare cela : au recalcul, une serie portant un code fin recoit aussi
ses ancetres. Dix codes portent des enfants (`lgbt` -> `gender_bender`, `yaoi`,
`yuri` ; `adulte` -> `ecchi`, `erotique`, `hentai` ; `drame` -> `tragedie` …).

La contrainte est **DEFERRABLE**, et c'est la boucle qui l'explique : le
chargeur ecrit les 73 codes en **un seul** `INSERT ... SELECT unnest(...)`, et
rien n'ordonne les lignes d'un `unnest`. Si `yaoi` est insere avant `lgbt`, une
FK immediate refuse la ligne. Differer la verification a la fin de la
transaction est la seule des trois issues possibles qui decrive le vrai
invariant : ce n'est pas l'**ordre d'ecriture** qui doit etre correct, c'est
l'**etat a la validation**.

**2. La colonne `type` (`genre` | `format`)** distingue le vocabulaire cible du
reflet des sources. La migration `013` marquait les formats par un prefixe
`format_` : lisible, et vrai meme dans un export ou la table n'est pas jointe —
mais **un prefixe ne se controle pas**. Rien n'empeche un code `format_x` d'etre
cree sans intention, ni un format d'arriver sans prefixe. `type` rend la nature
**declarative et verifiable par un CHECK** ; le prefixe est conserve, et les deux
se validant mutuellement, un test le verifie.

Repartition reelle : **65 codes `genre`** (51 racines, 14 enfants) et **8 codes
`format`**, tous racines — un format ne se specialise pas.

`genre_mapping` est le journal de la reduction : `libelle_brut` tel qu'il arrive
de la source, `code` vers lequel il est ramene, `statut` de la decision. Les 8
codes `format_*` ne sont pas hors des sources : chacun est atteint depuis un
libelle brut reel (`Histoires courtes` -> `format_histoires_courtes`). Le seul
code du referentiel sans aucune correspondance est **`adulte`**, introduit par
`014` comme parent commun d'`ecchi` / `erotique` / `hentai` : lui seul appartient
au vocabulaire cible sans etre le reflet d'un libelle observe. D'ou la regle —
tenue par un test, non par une contrainte, puisqu'elle porte sur deux tables
chargees l'une apres l'autre : **un code sans correspondance doit etre le parent
d'au moins un code mappe**, sinon c'est du vocabulaire mort.

### Planche 2 — MPD staging (annexe)

Les 15 tables `staging.*`, en representation **simplifiee** : nom, mention
« toutes colonnes en text », colonnes techniques de tracabilite et nombre total
de colonnes. Le detail n'apporte rien parce que ces tables sont **jetables** :
elles recoivent le fichier brut sans typage ni rejet, et le typage a lieu
ensuite, en SQL, vers `manga.*`. C'est le L et le T de l'ELT.

### Planche 3 — MCD (Merise)

13 entités métier — ŒUVRE, VOLUME, SÉRIE-SOURCE, FORME, AUTEUR, CRITIQUE,
DÉCISION-DE-RAPPROCHEMENT, AVIS-LLM, PERSONNAGE, FORME-DE-PERSONNAGE,
DESCRIPTION-DE-PERSONNAGE, GENRE, LIBELLÉ-DE-SOURCE — et 15 associations. **Ni type, ni
cle technique** : un MCD dit ce que le domaine contient, pas comment PostgreSQL le stocke.

Le formalisme est celui de **Merise** :

- une **entite** est un rectangle : son nom en tete, ses attributs dessous, son
  **identifiant souligne** (chaque composant, quand il est compose) ;
- une **association** est une forme arrondie, nommee par un verbe ; ses attributs propres
  sont ecrits dedans (le **rôle**, pour « est signée par » et « apparaît dans ») ;
- chaque **patte** porte sa **cardinalite** `min,max`, ecrite **pres de son entite** : elle
  dit combien de fois **une occurrence de cette entite** participe a l'association. C'est
  l'inverse de la lecture de la planche precedente, qui ecrivait les deux cardinalites au
  milieu du trait, chacune du cote de l'autre entite.

L'association centrale se lit : **SÉRIE-SOURCE 0,1 — désigne — 1,n ŒUVRE** : une serie
d'une source designe **au plus une** oeuvre ; une oeuvre est designee par **une serie au
moins**, et par plusieurs, de sources differentes. C'est le verrou du projet exprime en
conceptuel : **aucune plateforme ne partage d'identifiant**, donc l'oeuvre est une
construction, pas une donnee recue.

La chaîne **critique → tome → série → œuvre** se lit de gauche à droite : une critique
commente **un** tome (`1,1`), qui appartient à **une** série (`1,1`), qui désigne **au
plus une** œuvre (`0,1`). Le lien d'une critique à sa série et celui d'un tome à son œuvre
ne sont pas dessinés : le premier se déduit de la chaîne, le second est prévu par une
colonne, `volume_identity.work_uid`, **vide sur les 104 107 tomes** (2026-11-28).

Une décision de rapprochement est reliée **deux fois** à SÉRIE-SOURCE, chaque patte avec
son rôle : elle **concerne** la série à rapprocher (une série Manga Sanctuary) et elle
**retient** une fiche — Wikidata (`match_decision.wikidata_qid`), Kitsu
(`match_decision.details`), les deux, ou aucune quand elle est « à revoir ».

Deux decisions se lisent sur la planche, en note :

- **le nom est separe du personnage** : une forme par ecriture, par langue et par source
  (FORME-DE-PERSONNAGE) ; c'est un parti pris sur ce qu'est un nom ;
- **pas d'identite consolidee du personnage** : un personnage est la fiche d'**une**
  source ; il n'existe pas de moyeu pour les personnages comme il en existe un pour les
  oeuvres.

La même note dit ce qui est **hors du modèle** : **Manga Insight**, chargée (`mi_series`,
`mi_sorties`) mais sans aucun rattachement au référentiel — 38 561 EAN communs avec les
tomes, mesurés, matérialisés nulle part ; **Manga-News**, collectée par le module 01 et
chargée dans aucune table de la base.

Deux associations sont **stockées sans contrainte**, et la planche 1 le note dans les
boîtes :

- « est classée dans » (SÉRIE-SOURCE — GENRE) est **portee par une colonne, pas par une
  table** : `ms_series_enriched.series_genres_enriched` (`jsonb`, tableau de codes de
  `genre_ref`, sans FK). Le 2026-11-28, ses 41 603 codes sont **tous** au referentiel
  (73 codes distincts) ; seules les series Manga Sanctuary sont classees ;
- « éclaire » (AVIS-LLM — DÉCISION-DE-RAPPROCHEMENT) est portée par une clé de
  `match_decision.details`, `avis_id` (`jsonb`, sans FK) : 980 décisions, toutes vers un
  avis existant.

**Les identifiants**, lus dans la cle primaire des tables (`schema.json`) :

| Entité | Identifiant | Ce qui le fonde |
| --- | --- | --- |
| ŒUVRE | numéro d'œuvre | PK `work_identity (work_uid)` |
| VOLUME | url du volume | PK `volume_identity (volume_url)`, la meme que `ms_volumes_enriched` |
| SÉRIE-SOURCE | plateforme d'origine + identifiant dans la source | une table par plateforme, chacune avec sa PK : `ms_series_enriched (series_id)`, `kitsu_series_core (kitsu_id)`, `wd_pivot (qid)` ; la plateforme n'est portee par aucune contrainte : c'est la table. Manga Insight (`mi_series`) est hors du modèle |
| FORME | numéro de forme | PK `(forme_id)` de `ms_formes`, `wd_formes`, `kitsu_formes` |
| AUTEUR | identifiant de l'auteur | **partiel** : `auteur_qid`, composant de la PK `wd_auteurs (qid, auteur_qid)` ; Kitsu n'a pas d'identifiant de personne, seulement le nom normalise (`kitsu_staff`, UNIQUE `(kitsu_id, personne_norm, role)`) |
| CRITIQUE | numéro de critique | PK `ms_reviews_all (review_id)` |
| DÉCISION-DE-RAPPROCHEMENT | numéro de décision | PK `match_decision (decision_id)` |
| AVIS-LLM | numéro d'avis | PK `llm_avis (avis_id)` |
| PERSONNAGE | numéro de personnage | PK `characters (character_uid)` ; UNIQUE `(source, source_id)` |
| FORME-DE-PERSONNAGE | numéro de forme | PK `character_forms (forme_id)` |
| DESCRIPTION-DE-PERSONNAGE | numéro de description | PK `character_descriptions (description_id)` |
| GENRE | code | PK `genre_ref (code)` |
| LIBELLÉ-DE-SOURCE | source + libellé brut | PK `genre_mapping (source, libelle_brut)` |

**Les cardinalites, patte par patte**, et ce qui les fonde : une **contrainte** quand elle
existe (`NOT NULL`, `UNIQUE`, cle etrangere, une seule colonne), **à défaut une mesure**
(`SELECT` du minimum et du maximum observes, sous `verif_lecture`, le 2026-11-28 ; le
2026-11-29 pour « commente », « appartient à » et « retient »). Chaque ligne dit laquelle.

| Association | Patte | Cardinalite | Ce qui la fonde |
| --- | --- | --- | --- |
| désigne | SÉRIE-SOURCE | 0,1 | max : les index UNIQUE partiels de `work_identity` (une colonne par plateforme) — un identifiant de serie figure dans une oeuvre au plus ; min : mesure — 36 371 series Kitsu sur 43 085 et 5 078 series Wikidata sur 8 214 ne designent aucune oeuvre ; chaque serie Manga Sanctuary en designe une |
| désigne | ŒUVRE | 1,n | mesure : 1 a 3 series par oeuvre (14 670 oeuvres, chacune avec sa serie Manga Sanctuary ; 7 233 en ont plusieurs) ; « de sources differentes » : une colonne UNIQUE par plateforme |
| commente | CRITIQUE | 1,1 | max : une seule colonne, `ms_reviews_all.volume_url` (FK) ; min : la colonne accepte le vide, **mesure** — vide sur 0 des 11 074 critiques, toutes au grain du tome |
| commente | VOLUME | 0,n | aucune contrainte ; mesure : 0 a 2 critiques par tome (93 040 tomes sur 104 107 sans critique) |
| appartient à | VOLUME | 1,1 | max : une seule colonne, `ms_volumes_enriched.series_id` (FK) ; min : la colonne accepte le vide, **mesure** — vide sur 0 des 104 107 tomes |
| appartient à | SÉRIE-SOURCE | 0,n | aucune contrainte ; mesure : 0 a 279 tomes par serie Manga Sanctuary (1 serie sur 14 670 sans tome) ; aucun tome hors Manga Sanctuary |
| se nomme | SÉRIE-SOURCE | 0,n | mesure : 0 a 11 formes (Manga Sanctuary, 18 series sans), 0 a 36 (Kitsu), 0 a 28 (Wikidata) |
| se nomme | FORME | 1,1 | une colonne NOT NULL : `ms_formes.series_id` et `wd_formes.qid` (FK) ; `kitsu_formes.kitsu_id` sans FK — 44 534 formes sur 155 003 designent un `kitsu_id` absent de `kitsu_series_core` |
| est signée par (rôle) | SÉRIE-SOURCE | 0,n | mesure : 0 a 16 auteurs (Wikidata, 2 864 series sans), 0 a 55 personnes (Kitsu, 25 201 series sans) |
| est signée par (rôle) | AUTEUR | 1,n | min : un auteur n'existe que par ce lien — aucune table d'auteurs (`wd_auteurs` a pour cle `(qid, auteur_qid)`) ; max : mesure — 44 series (Wikidata), 106 (Kitsu) |
| concerne | DÉCISION-DE-RAPPROCHEMENT | 1,1 | une colonne `match_decision.series_id` NOT NULL, sans FK ; mesure : 0 decision hors `ms_series_enriched` |
| concerne | SÉRIE-SOURCE (série à rapprocher) | 0,n | mesure : 0 a 3 decisions (5 304 series Manga Sanctuary sans) |
| retient | DÉCISION-DE-RAPPROCHEMENT | 0,n | aucune contrainte ; min : mesure — 1 932 décisions sur 11 516 ne retiennent aucune fiche (toutes « à revoir ») ; max : mesure — **1 232 décisions retiennent deux fiches**, Wikidata (`wikidata_qid`) et Kitsu (`details`) ; 3 075 Wikidata seule, 5 277 Kitsu seule |
| retient | SÉRIE-SOURCE (fiche retenue) | 0,n | aucune contrainte (ni `wikidata_qid` ni `details` n'ont de FK) ; mesure : 0 a 2 décisions par fiche Wikidata (3 137 fiches retenues sur 8 214), 0 ou 1 par fiche Kitsu (6 509 sur 43 085) |
| porte sur | AVIS-LLM | 1,1 | `llm_avis.series_id` NOT NULL + FK |
| porte sur | SÉRIE-SOURCE | 0,n | mesure : 0 a 11 avis (12 579 series Manga Sanctuary sans) |
| éclaire | AVIS-LLM | 0,1 | stocké dans `match_decision.details.avis_id`, sans FK : aucune contrainte ; mesure : 0 ou 1 decision par avis (1 779 avis sur 2 759 n'en eclairent aucune) |
| éclaire | DÉCISION-DE-RAPPROCHEMENT | 0,1 | max : une seule cle `avis_id` dans `match_decision.details` (`jsonb`, sans FK) ; min : mesure — seules les 980 decisions `llm_review` en portent une, chacune vers un avis existant de la meme serie |
| se nomme | PERSONNAGE | 1,n | aucune contrainte ; mesure : 1 a 13 formes (aucun des 47 394 personnages sans forme) |
| se nomme | FORME-DE-PERSONNAGE | 1,1 | `character_forms.character_uid` NOT NULL + FK |
| est décrit par | PERSONNAGE | 0,n | max : la contrainte UNIQUE `(character_uid, source)` borne à une description **par source**, pas à une en tout — d'où `n` ; les données n'en contiennent qu'une au plus (39 569 personnages à une description, aucun à deux) ; min : mesure — 7 825 personnages sans |
| est décrit par | DESCRIPTION-DE-PERSONNAGE | 1,1 | `character_descriptions.character_uid` NOT NULL + FK |
| apparaît dans (rôle) | PERSONNAGE | 1,n | mesure : 1 a 12 series (aucun personnage sans lien) |
| apparaît dans (rôle) | SÉRIE-SOURCE | 0,n | aucune contrainte (la serie est designee sans FK) ; mesure : 0 a 896 personnages (Manga Sanctuary, 13 797 series sans), 0 a 635 (Kitsu, 40 084 sans) |
| spécialise | GENRE (enfant) | 0,1 | une seule colonne, `genre_ref.parent`, nullable (FK reflexive DEFERRABLE) ; 14 codes sur 73 ont un parent |
| spécialise | GENRE (parent) | 0,n | mesure : 0 a 3 enfants (10 codes en ont) |
| se ramène à | LIBELLÉ-DE-SOURCE | 0,1 | une seule colonne, `genre_mapping.code`, nullable + FK ; 30 libelles sur 154 sans code (22 `inconnu`, 8 `exclu`) |
| se ramène à | GENRE | 0,n | mesure : 0 a 7 libelles ; un code sans libelle, `adulte` |
| est classée dans | SÉRIE-SOURCE | 0,n | stocké dans `ms_series_enriched.series_genres_enriched` (`jsonb`, sans FK) : aucune contrainte ; mesure : 0 a 13 codes (1 718 series Manga Sanctuary sans) ; seules les series Manga Sanctuary sont classees |
| est classée dans | GENRE | 1,n | **par mesure**, aucune contrainte : 1 a 4 532 series, aucun code sans serie ; `adulte`, que ne vise aucun libellé de source, n'est atteint que par la remontée des ancêtres (`genre_ref.parent`) |

**Prévue et vide** : `volume_identity.work_uid` (FK vers `work_identity`, qui accepte le
vide) relierait un tome à son œuvre ; elle est vide sur les 104 107 lignes (2026-11-28).
Aucune association du MCD ne la représente ; la planche 1 la dessine, avec `(0,n→0,1)` et
une note dans la boîte.

## Conventions de lecture (rappelees en legende sur chaque planche)

Planches 1 et 2 (MPD) :

| Notation | Sens |
| --- | --- |
| **`PK nom : type`** (gras souligne) | cle primaire |
| *`FK nom : type`* (italique) | cle etrangere |
| `U nom : type` | colonne membre d'un index UNIQUE |
| `nom : type *` | colonne NOT NULL |
| `nom (0,n→1,1)` sur un trait | à gauche le côté de la table qui porte la clé, à droite le côté de la table référencée ; `0,1` quand la colonne accepte le vide |
| ligne en italique au bas d'une boîte | ce que le tracé ne montre pas : un rattachement sans contrainte, avec sa mesure datée |
| trait plein, pointe pleine | contrainte FK reelle du catalogue ; la pointe désigne la table référencée |
| trait pointille, pointe ouverte | lien applicatif, **sans** contrainte FK |
| boucle sur la boite | FK d'une table **vers elle-meme** (`genre_ref.parent`) |
| couleur | famille : coeur / journal / Manga Sanctuary / Wikidata / Kitsu / Manga Insight / Referentiel de genres / Personnages — une pastille par famille dans la légende de la planche 1 |

Le nombre de colonnes affichees a **trois plafonds** : 12 au centre (coeur et journal), 10
pour les pivots de famille, 6 en peripherie ; au-dela, la mention `… (n autres colonnes)`.
La lisibilite prime ; le detail complet est dans `schema_reel.md`. Une colonne peut être
affichée d'office (`COLONNES_IMPOSEES`) : `series_genres_enriched`, qui porte le lien
entre une série et ses genres.

Planche 3 (MCD) : rectangle = entite, identifiant souligne ; forme arrondie = association,
nommee par un verbe ; `min,max` pres d'une entite = sa participation a l'association.

## Périmètre exclu, et pourquoi

7 tables `manga` ne figurent pas sur la planche 1. Elles sont **declarees** dans
`EXCLUES_PLANCHE1` (`generer_diagrammes.py`), chacune avec son motif, qui nourrit la note
« HORS PÉRIMÈTRE » de la planche ; le generateur refuse d'ecrire, et le controle echoue,
si une table de `manga` n'est ni dessinee ni exclue :

- `rag_kitsu_docs`, `rag_reviews_docs` et **`ms_reviews`** — heritage du corpus
  RAG. Attention au piege : `ms_reviews` contient **3 187 documents RAG**, ce
  n'est pas le referentiel des critiques ; le referentiel est
  **`ms_reviews_all`** (11 074 lignes), qui, lui, est sur la planche ;
- `kitsu_series_core_stg`, `kitsu_series_core_stage`,
  `kitsu_series_authors_stg`, `kitsu_weekly_snapshot_stg` — du staging heritage
  reste dans le schema `manga`, sans role applicatif.

Le schema `bench` n'est pas dessine. Il porte la **recherche** : les corpus versionnes et
leurs fragments, les vecteurs (pgvector), le registre des encodages, le jeu d'evaluation
et les mesures. Il est lu par les modules 05 (corpus), 10 (banc de mesure) et 11 (API du
modele). Il n'est pas sur ces planches parce qu'elles decrivent le **referentiel du
bloc 1** — les schemas `manga` et `staging` —, et il n'est pas dans l'extraction.

## Note sur la generation des PNG

Les PNG sont produits par le **meme generateur** et la **meme geometrie** que le
`.drawio` (memes objets `Boite` et `Lien`, memes traces : ancres, points de passage et
position des etiquettes ecrits dans le `.drawio`), via un rendu SVG puis `cairosvg` — et
non par le moteur de rendu de draw.io, dont l'outil en ligne de commande n'est pas
disponible dans cet environnement. Le controle verifie que le SVG et le `.drawio`
tracent les routes qu'il a mesurees ; un export refait depuis draw.io peut differer a la
marge sur le rendu typographique.

`cairosvg` ignore `text-decoration` : le soulignement des cles et des identifiants est
un trait, dont la longueur est estimee par les chasses de Helvetica (police rendue :
Helvetica ou une police aux memes metriques).
