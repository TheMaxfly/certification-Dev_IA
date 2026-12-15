# Contribuer — méthode de travail

Ce dépôt est public. Le travail y entre par trois niveaux de branches et par des
demandes de fusion sur GitHub, sous le contrôle de deux hooks versionnés dans
`.githooks/`, d'une vérification unique (`make verify`) et d'une chaîne d'intégration
continue qui la lance.

## Les branches

| Branche | Rôle | Comment on y écrit |
|---|---|---|
| `main` | l'état stable, celui qu'on démontre ; branche par défaut, protégée | par demande de fusion de `develop`, sur demande explicite du mainteneur, suivie d'une étiquette annotée |
| `develop` | l'intégration : ce qui est vérifié ; protégée | par demande de fusion d'une branche de travail, après accord du mainteneur |
| branches de travail | une étape, une spec | commit par commit, push par push |

**Alignées** : après une livraison (`develop` fusionnée dans `main`),
`git diff origin/main origin/develop` est vide. Une demande de fusion `main → develop`
reste possible, jamais obligatoire.

## « Tests verts » : `make verify`

**Tests verts = `make verify` sans échec, les tests sautés affichés.** C'est la même
commande sur le poste et sur GitHub.

| Commande | Ce qu'elle fait |
|---|---|
| `make verify` | les modules concernés par les changements depuis `origin/develop`, et ceux qui en dépendent (`verification/dependances.tsv`) : Ruff, format, tests ; plus la tâche `statique`, toujours |
| `make verify TOUT=1` | tous les modules |
| `make verify MODULE=<nom>` | un seul module : `01` … `05`, `07` … `15`, `database`, `demo`, `statique` |
| `make verify-indicatif` | Bandit et pip-audit sur les modules existants — jamais exigé ; réussit dès que les rapports sont produits, quel que soit le nombre de constats |
| `make verify-poste` | la mémoire d'abord (5 Go disponibles et 4 Go de mémoire vidéo libre pour le service ; 6,9 Go disponibles avec l'API du modèle) ; `make verify` complet, sauf si l'arbre, propre, a déjà un verdict complet vert (`FORCER=1` pour le rejouer) ; puis les harnais du poste seul : accessibilité de l'application (axe-core dans Chromium, `rapport_axe` réécrit), fidélité du schéma, équivalence sur une instance EmbeddingGemma lancée puis arrêtée — du service d'embedding (échantillons exportés), puis de l'API du modèle (les 69 questions du jeu gelé, dix premières séries égales au run de référence) ; **sans échantillon ou sans DSN, échec** : une vérification qui ne tourne pas est un échec —, état d'`apimanga` en lecture seule (pseudonymes des passages que l'API vient de rendre et des fichiers suivis compris), cohérence des contrôles obligatoires de l'ensemble de règles de GitHub avec les tâches de `verify.yml` (relevés par `gh`) |

- Chaque module tourne avec son verrou (`uv run --locked`), dans un environnement
  vidé. **Jamais de DSN réel pour les tests, sauf deux étapes de `verify-poste`, en
  lecture seule** (plus bas) : l'état d'`apimanga`, sous `verif_ro` ; l'équivalence de
  l'API du modèle, sous `modele_ro`.
- **Les exigences d'un module neuf sont bloquantes**, dès son premier commit : Pyright
  strict sur `src/`, Bandit sur `src/`, pip-audit sur le verrou, après ses tests, dans
  `make verify` ; un constat est un échec, et la couverture est mesurée. Elles se
  déclarent dans le 9e champ de sa ligne de `MODULES` (`verification/verifier.sh`) ;
  le module 11 (API du modèle), le module 12 (application), le module 13 (monitorage), le module 14 (chaîne de livraison) et le module 15 (livraison) les portent. Pour les modules d'avant, Bandit et
  pip-audit restent indicatifs.
- La tâche `statique` vérifie ce qui ne s'exécute dans aucun module : Ruff du 06 et de
  `docs/modeles/`, actionlint, shellcheck des scripts de `.githooks/`, de
  `verification/` et de `sauvegarde/`, les essais des hooks (`tester.sh`), du
  périmètre (`verification/tester_perimetre.sh`), du moteur de vérification
  (`verification/tester_verifier.sh` : environnement vidé, arrêt, plafond, volumes…),
  du contrôle des pseudonymes des passages de l'API
  (`verification/tester_pseudonymes_passages.py`), des migrations attendues en attente
  (`verification/tester_migrations_en_attente.py`) et de la sauvegarde
  (`sauvegarde/tester_sauvegarde.sh`), la cohérence `MODULES` ↔
  graphe ↔ matrice de `verify.yml` ↔ modules à base jetable, et les règles des
  workflows (`verification/controler_workflows.sh` : actions épinglées par empreinte,
  exécuteurs figés, lecture seule — une seule exception, `packages: write` sur la tâche
  qui publie d'`images.yml` —, jeton non persistant, aucun échec avalé).
- L'intégration Compose du 02 (PostgreSQL jetable, migrations, rôle de lecture, API
  réelle, contrôles HTTP) fait partie de la vérification du 02. Celle du 11 lève le
  Compose du module avec `compose.integration.yml` : base jetable, migrations, rôle
  `modele_api` par sa procédure, jeu d'essai promu, doublure du service d'embedding
  (le modèle, à accès contrôlé, ne tourne pas sur GitHub), API réelle, essai HTTP ;
  elle fait partie de la vérification du 11. Celle du 12 lève l'image de l'application
  contre la doublure de l'API, conteneurisée, sur un réseau sans sortie, et lit le
  fichier de fusion sur le Compose du 11 ; elle fait partie de la vérification du 12.
- Arrêt au premier échec, avec le module et la commande ; une ligne par module :
  passés, sautés, en échec, durée.
- **Un test sauté n'est pas un test passé** : il est compté. Au-delà du plafond écrit,
  avec sa raison, dans `verification/sauts_attendus.tsv`, c'est un échec. L'audit
  d'accessibilité du 12 demande un navigateur : il saute partout, et `make verify-poste`
  le joue (`AUDIT_AXE=1`) ; il y réécrit `rapport_axe`, et un diff est à commiter.
- Les volumes Docker créés par la vérification, et eux seuls, sont supprimés.

Avant une demande de fusion vers `develop` : `make verify` (les modules touchés). Vers
`main`, ce qu'il faut dépend de ce que la fusion change :

- **du code servi** — ce qui entre dans une image ou dans la pile, tel que les fichiers
  Compose de la cible le désignent (leurs constructions et leurs volumes ;
  `15_livraison/README.md`, « Les deux cibles ») —, **le harnais** (`verification/`,
  `Makefile`, workflows, hooks, harnais de tests de la base) ou **la base**
  (migrations) : `make verify TOUT=1` si le harnais a changé, puis `make verify-poste`,
  `make verify-mutations`, et une sauvegarde de ce qui vit hors du dépôt ;
- **aucun des trois** (journaux de déploiement, documentation, modèles générés, tests) :
  `make verify` et la chaîne verte suffisent ;
- **dans les deux cas, une étiquette annotée** sur `main` : `livrer` ne déploie que
  depuis elle, et son push lance le workflow `images` (« La publication des images »).

Deux cas se lisent par critère (décision du mainteneur du 19 novembre 2026, appliquée à
la livraison `e5-cloture`) :

- **un fichier de documentation copié dans une image** (cas : `12_application/README.md`,
  que copie le `Dockerfile` de l'application ; de même les README du 11 et du 09, dans
  l'image de l'API, et celui du 13, dans l'image de la sonde) : tant que la livraison ne
  construit pas l'image, sa modification seule compte
  comme de la documentation. La **première livraison qui construit cette image** passe
  par le chemin complet : `make verify-poste`, `make verify-mutations`, sauvegarde ;
- **une liste de données lue par un hook** (cas : `.githooks/docs-versionnes`) : sa
  modification seule admet la livraison légère (`make verify` et la chaîne verte), à
  condition que `make verify TOUT=1` soit vert sur `develop` à jour avant la demande vers
  `main`. Toute modification du code d'un hook reste du harnais.

`make verify-poste` et une sauvegarde exigent la pile arrêtée : la production livrée
s'arrête par `make livrer ACTION=arreter CIBLE=production` et se relance, depuis `main`
à l'étiquette, par `make livrer ACTION=deployer CIBLE=production` ; les deux gestes
laissent leur journal.

**La pile du monitorage s'arrête avant `make verify-poste` et avant une sauvegarde** :
levée seule par `make monitorage`, elle s'arrête par `make monitorage-arret` ; levée avec une
cible (staging ou production, qui portent leur monitorage depuis la 0.1.3 du module 15),
elle s'arrête avec elle, par `make livrer ACTION=arreter CIBLE=<cible>`. Elle fait tourner
une instance du service d'embedding, et toutes deux en refusent une déjà en marche.

### Les mutations versionnées

Une mutation casse le code exprès pour prouver qu'un test le voit. Chacune est un
fichier de `verification/mutations/` (TOML) : le fichier visé, le texte exact à
remplacer (présent une seule fois), son remplaçant, et la commande qui doit échouer
une fois la mutation posée. `make verify-mutations` les rejoue dans un arbre jetable
(`git worktree`, au commit courant : l'arbre de travail doit être propre), après un
passage témoin sans mutation où la commande doit passer sans test sauté. La tâche
`statique` contrôle, à chaque vérification, que chaque mutation se lit et vise un
texte toujours présent une fois : un code qui bouge sans sa mutation se voit tout
de suite. Une mutation écrite pour un correctif s'ajoute dans le même commit.

### La sauvegarde

`sauvegarde/sauvegarder.sh` sauvegarde ce qui vit hors du dépôt (bases, magasin
MLflow, raw, rapports) : préparation locale avec manifeste, envoi chiffré
(`duplicity`, phrase secrète au clavier, jamais en variable), relecture contre le
manifeste, essai de restauration dans un PostgreSQL jetable. **Ce qui dépend du poste
n'est pas dans le dépôt** : la liste des objets et les chemins se lisent dans
`sauvegarde/.env`, ignoré par git (modèle : `sauvegarde/.env.example`, chemins relatifs
au dossier personnel). Ses refus — configuration absente ou fautive, échec d'une
commande, chaîne d'aspect jeton, instance du service en cours, phrase secrète en
variable — sont éprouvés par `sauvegarde/tester_sauvegarde.sh`, sur une arborescence
jetable et des doublures de PostgreSQL, Docker et duplicity.

### L'état d'`apimanga`, en lecture seule

La seule étape qui lit la base réelle : `verification/etat_apimanga.sh`, dans
`verify-poste`.

- **Sous `verif_ro`** (migration `022`) : `SELECT` sur `manga`, `bench` et le suivi des
  migrations, rien d'autre. Le rôle de connexion `verif_lecture` est créé par
  `database/outils/creer_role_verification.sh` ; ses sessions sont en lecture seule. Le
  mot de passe est dans `~/.pgpass`, le DSN dans `verification/.env` (modèle :
  `verification/.env.example`), lu par cette étape seule.
- **Ce qu'elle vérifie**, contre `verification/etat_apimanga.tsv` : les empreintes des
  corpus v1 et v2, des mesures, des runs et des promotions ; le jeu v2 ; l'encodage en
  service ; les migrations appliquées, égales aux fichiers. Puis le contrôle du module
  09, et les tests qui ne peuvent tourner que sur la base réelle (05, 08, `demo`) :
  ils doivent passer, aucun ne doit sauter.
- **Les migrations attendues en attente** : une migration appliquée d'abord en
  préproduction et livrée plus tard est déclarée dans
  `verification/migrations_en_attente.tsv` (version, motif, lot qui l'appliquera).
  Dans la référence, `migrations_egales_aux_fichiers` à `oui` signifie « égales aux
  fichiers, hors attentes déclarées » : les migrations appliquées en production sont les
  fichiers du dépôt moins la liste, avec les mêmes sommes de contrôle. Une migration
  absente de la production sans être listée, ou listée mais appliquée (liste périmée),
  est un échec. La liste se vide quand le déploiement applique les migrations en attente.
- **Les pseudonymes des passages rendus par l'API du modèle** : l'étape d'équivalence,
  jouée juste avant, écrit les identifiants des fragments que l'API a rendus ;
  `verification/pseudonymes_passages.py` relit leur texte et y cherche les
  pseudonymes, par la méthode du corpus v2. Hors des occurrences connues
  (`database/donnees/corpus_references_masquees.csv`, `corpus_homonymes_admis.csv`),
  aucune n'est admise ; un témoin retrouve d'abord chaque référence connue dans son
  document. Une critique de libraire (corpus v3) : le pseudonyme présent dans la
  signature de son document (le nom du libraire, `metadata_json ->> 'libraire'`) est
  admis pour ce document seulement, comme à la sortie de l'API. Sans passages rendus,
  refus. La sortie ne porte que des nombres, des
  identifiants et des empreintes.
- **Les pseudonymes des fichiers suivis** : `verification/pseudonymes_fichiers.py`
  relit chaque fichier suivi, chemin et contenu, contre les 54 noms, par la même
  méthode. Un homonyme admis est inscrit dans
  `verification/pseudonymes_fichiers_admis.tsv`, par fichier, empreinte et nombre ;
  une entrée qui ne tient plus est une erreur, tout autre nom aussi. La sortie ne
  porte aucun nom.
- **Une mesure, une promotion ou une migration change l'état** : relever la référence
  (`bash verification/etat_apimanga.sh --relever`) et la commiter avec ce qui l'a
  changée.

### L'équivalence de l'API du modèle, en lecture seule

Seconde exception à « jamais de DSN réel », accordée par le mainteneur le 2026-10-20
(E3, étape 2) : ce que l'API sert doit être ce que le banc a mesuré, et seule la base
réelle porte les vecteurs du corpus en service.

- **Une étape de `verify-poste`** : l'équivalence de l'API, après celle du service, sur
  la même et unique instance EmbeddingGemma. Les questions du jeu gelé, rejouées par
  l'API, doivent rendre les mêmes dix premières séries que le run de référence du
  banc. Sautée partout ailleurs, et comptée comme telle (`sauts_attendus.tsv`).
- **Le run de référence suit l'encodage en service** : l'encodage 3, son run et
  l'empreinte de sa pièce, en dur ; un autre encodage, le run que l'appelant donne
  (`API_MODELE_EGALITE_RUN`), dont la pièce doit désigner l'encodage et le corpus que
  l'API sert et la mesure 8 au catalogue ; pour une version dérivée, la chaîne du module
  14 donne le run de son rapport de livraison. Le test ne lit aucune table hors de son rôle ;
  il ne lit pas le journal des promotions.
- **Sous `modele_ro`** (migration `023`) : `SELECT` sur le corpus, les fragments, les
  vecteurs EmbeddingGemma, le registre des encodages et l'encodage en service, le
  rattachement et le titre des séries — rien d'autre. Le rôle de connexion
  `modele_api` est créé par `database/outils/creer_role_modele.sh` ; ses sessions sont
  en lecture seule.
- **Le DSN n'est visible que de cette étape** : lu dans `verification/.env`, sans mot
  de passe (il est dans `~/.pgpass`), et passé au seul test qu'elle nomme.

**Documentation seule.** Pour un changement qui ne touche que des fichiers de
documentation (`.md`), `make verify` complet n'est pas exigé sur le poste avant le
push : les hooks suffisent, et la chaîne de GitHub garde la fusion. Dès qu'un fichier
de code, de configuration, de test ou de workflow est touché, `make verify` complet
reste obligatoire.

## La chaîne d'intégration continue — `.github/workflows/verify.yml`

- **Déclencheurs** : toute demande de fusion, le push sur `develop` (le commit de
  fusion), le lancement manuel. **Pas de push sur `main`** : l'arbre livré dans `main`
  est celui de `develop`, déjà vérifié.
- **Périmètre** : la tâche `perimetre` lit les fichiers changés et le graphe
  `verification/dependances.tsv`. Une tâche de module non concernée réussit sans rien
  faire — ses étapes sont sautées —, et compte comme réussie pour les contrôles
  obligatoires. Un lancement manuel vérifie tout.
- **Une tâche par module** (`verify <module>`), qui lance `make verify MODULE=<nom>`
  après une seule synchronisation (`uv sync --locked`) ; l'image PostgreSQL des bases
  jetables est tirée par son empreinte, Java 8 est installé pour le 07. **La tâche
  `statique`** tourne toujours.
- **Caches** : celui d'`uv`, propre à chaque tâche (Ruff compris) ; le jar Delta (Ivy)
  et l'extension DuckDB du 07.
- **`indicatif`** (Bandit, pip-audit) vit dans `.github/workflows/indicatif.yml` :
  chaque lundi et à la main, jamais exigé. Il réussit dès que les deux outils ont
  tourné et produit leurs rapports, quel que soit le nombre de constats ; il n'échoue
  que si un outil plante ou si un rapport manque.
- JUnit, couverture et journaux sont publiés comme pièces de chaque exécution, même en
  échec ; le résumé reprend la ligne de chaque module.
- Actions épinglées par l'empreinte de leur commit, exécuteur à version fixe,
  permissions en lecture seule.

**Tout module neuf entre dans la matrice ET dans les contrôles obligatoires, dans la
même étape** : sa ligne dans `verification/verifier.sh`, avec ses exigences, ses
dépendances dans `verification/dependances.tsv`, son plafond de tests sautés dans
`verification/sauts_attendus.tsv` (0 s'il n'en saute aucun), son entrée dans la
matrice de `verify.yml`, et son contrôle `verify <module>` dans l'ensemble de
règles.

## La publication des images — `.github/workflows/images.yml`

- **Déclencheurs** : le push d'une étiquette, et le lancement manuel avec l'étiquette en
  entrée (le rejeu). Une étiquette légère, ou dont le commit n'appartient pas à `main`,
  est refusée en rouge, sans rien publier.
- **Ce qu'il fait** : il joue les commandes de `livrer` (`construire --registre`,
  `relire`, `publier`), jamais une recette recopiée ; il publie sur le registre de GitHub
  (`ghcr.io`), paquets privés. Il ne déploie pas : le poste et le serveur tirent les
  images (`make livrer ACTION=tirer`), puis le mainteneur déploie
  (`15_livraison/README.md`, « Les images, par le registre »).
- **Une version au registre ne se réécrit pas**, par aucun chemin : une image
  `<nom>:<version>` présente n'est ni reconstruite ni poussée de nouveau. Des sources
  changées sans montée de version refusent : on monte la version du module.
- **L'API du modèle a deux versions** : celle du paquet (`pyproject.toml`), qui est
  `version_api` et l'étiquette de son image, monte à chaque changement de ses sources ;
  celle du contrat (`VERSION_CONTRAT`, `info.version` du document OpenAPI, celui que
  lisent les clients et la doublure de l'API du module 12) ne monte que lorsque le
  document change, et le paquet avec elle
  (`11_api_modele/README.md`, « Ajouter une route sans casser `/v1/` »).
- **Une étiquette ne se déplace pas** : un workflow rouge se corrige, puis une étiquette
  suivante (`<étiquette>-1`).
- **La liste des constats admis par la relecture** (`15_livraison/relecture_admises.tsv`)
  fait partie du harnais : la modifier passe par une demande de fusion, et relance la
  vérification de tous les modules.
- `images` n'est pas un contrôle obligatoire : il ne tourne qu'aux étiquettes.

## Les protections de `main` et `develop`

Un ensemble de règles GitHub s'applique aux deux branches, **sans exemption, pas même
pour l'administrateur** :

- pas de push direct : une demande de fusion est obligatoire ;
- les tâches `verify <module>` de la matrice et `statique` doivent être vertes : **17
  contrôles obligatoires** au 8 décembre 2026 (16 modules et `statique`) ;
- commit de fusion seul (ni écrasement, ni rebase) ; aucune approbation d'un tiers : le
  mainteneur valide en fusionnant ;
- ni push forcé, ni suppression.

La branche de travail est supprimée automatiquement après sa fusion.

**Sortie de secours** : si la chaîne est cassée pour une raison extérieure au dépôt
(service tiers, exécuteur, registre), le propriétaire désactive l'ensemble de règles,
répare, le réactive, et le note au journal.

## Les hooks — à activer une fois par clone

```bash
ln -sf ../../.githooks/pre-push .git/hooks/pre-push
ln -sf ../../.githooks/pre-commit .git/hooks/pre-commit
bash .githooks/tester.sh   # 111 scénarios sur 111 ; joués aussi par la tâche statique
```

- `pre-commit`, avant que le commit existe : mentions interdites, fichiers sous
  l'exclusion locale, clés et jetons des fournisseurs.
- `pre-push`, avant que le distant change : auteur et validateur `TheMaxfly` pour
  chaque commit, mêmes mentions, fichiers interdits dans l'arbre poussé, clés et
  jetons dans les lignes ajoutées, nom des branches et des étiquettes poussées,
  message des étiquettes annotées. Seule exception, le commit de fusion créé par
  GitHub : exactement deux parents, validateur `GitHub <noreply@github.com>`, auteur
  `TheMaxfly` ou le nom de profil GitHub du mainteneur. Les autres contrôles
  s'appliquent aussi à ce commit.
- Sur GitHub, la tâche `statique` contrôle le titre et le corps de chaque demande de
  fusion (`.githooks/controler-texte`, mêmes motifs), à l'ouverture et à chaque
  modification.
- Les lignes sont lues en texte : une ligne qui porte un octet hors UTF-8 n'échappe
  à aucun contrôle.

Ils s'appliquent à l'identique sur toutes les branches et ne lancent aucun test.
**Jamais de `--no-verify`.**

## Les secrets

Aucun secret n'entre dans un fichier suivi. Un secret se pose dans l'environnement
ou dans un fichier `.env` hors dépôt, ignoré par git. Les hooks lisent les deux et
comparent la valeur à ce qui part, sans jamais l'afficher. Ils refusent aussi une
chaîne qui a l'aspect d'un secret. Le refus nomme le fournisseur et le fichier.

| Secret | Où il se pose | Ce que les hooks refusent |
|---|---|---|
| jeton Hugging Face | `HF_TOKEN`, ou le fichier `$HF_HOME/token` | `pre-commit` et `pre-push` : sa valeur ; `hf_` suivi de 34 caractères |
| clé Mistral | `MISTRAL_API_KEY`, dans le `.env` du module de l'API du modèle | `pre-commit` et `pre-push` : sa valeur ; une affectation littérale à `MISTRAL_API_KEY` |
| clé OpenAI | `OPENAI_API_KEY`, dans le `.env` du module qui l'emploie | `pre-commit` et `pre-push` : sa valeur ; `sk-` suivi d'au moins 40 caractères |
| trousseau de l'API du modèle | `API_MODELE_CLES`, `nom:secret,nom:secret`, dans le `.env` du module de l'API | `pre-commit` et `pre-push` : la valeur de chaque secret ; une affectation littérale d'un secret de 32 caractères au moins, à toute place |
| clé de l'application | `APPLICATION_CLE_API`, le secret seul, dans le `.env` du module de l'application | `pre-commit` et `pre-push` : sa valeur ; une affectation littérale de 32 caractères au moins (une référence `${…}` n'en est pas une) |
| mot de passe du canal d'alerte | le fichier `13_monitorage/.secrets/smtp_mot_de_passe`, hors dépôt, lu par `GF_SMTP_PASSWORD__FILE` | `pre-commit` et `pre-push` : sa valeur, avec et sans ses espaces ; une affectation littérale à `GF_SMTP_PASSWORD` ; le chemin passe |
| clé de session de l'application | `APPLICATION_CLE_SESSION`, dans le `.env` du module de l'application | `pre-commit` et `pre-push` : sa valeur ; une affectation littérale de 32 caractères au moins (une référence `${…}` passe) |
| mot de passe du rôle de connexion de l'application | une ligne `app_conseiller` du fichier de mots de passe de PostgreSQL (`PGPASSFILE`, sinon `~/.pgpass`) | `pre-commit` et `pre-push` : sa valeur (12 caractères au moins), lue sur les seules lignes de ce rôle ; une telle ligne recopiée (la forme documentée, `<mot de passe>`, passe) |
| clé du catalogue de l'application | `APPLICATION_CLE_CATALOGUE`, dans le `.env` du module de l'application | `pre-commit` et `pre-push` : sa valeur ; une affectation littérale de 32 caractères au moins (une référence `${…}` ou une forme entre chevrons passe) |
| clé des comptes de l'application | `APPLICATION_CLE_API_COMPTES`, facultative, dans le `.env` du module de l'application (absente : la clé de l'application sert aussi aux comptes) | `pre-commit` et `pre-push` : sa valeur ; une affectation littérale de 32 caractères au moins (une référence `${…}` ou une forme entre chevrons passe) |
| trousseau de l'API data | `API_KEYS`, `nom:clé,nom:clé`, dans le `.env` du module 02 | `pre-commit` et `pre-push` : la valeur de chaque clé ; une affectation littérale dont une entrée porte une clé de 32 caractères au moins, à toute place (la forme entre chevrons passe ; la clé jetable du harnais du 02 passe tant que sa ligne ne change pas) |
| secret de la clé de projet des traces | `LANGFUSE_INIT_PROJECT_SECRET_KEY`, dans le `.env` des traces (`13_monitorage/traces/`) ; le même secret s'appelle `LANGFUSE_SECRET_KEY` dans le `.env` du module qui trace | `pre-commit` et `pre-push` : sa valeur, sous ses deux noms ; `sk-lf-` suivi de 32 caractères au moins ; une affectation littérale de 32 caractères au moins à l'un des deux noms (une référence `${…}` ou une forme entre chevrons passe) |
| tout mot de passe dans un DSN | — | `pre-commit` et `pre-push` : un DSN de forme d'adresse qui porte un mot de passe (`rôle:valeur@`) ; une valeur entre chevrons ou une référence (`${…}`, `$…`) passe. Un DSN d'essai (base jetable) s'écrit donc sans mot de passe ou par référence ; ceux d'avant cette règle passent tant que leur ligne ne change pas |

- Les `.env` lus sont ceux de la racine et des dossiers jusqu'à deux niveaux sous
  elle. Une variable absente ou vide ne compare rien.
- **Une clé Mistral ou OpenAI ne se pose sur un poste qu'après ces contrôles** :
  fusionnés dans `develop`, hooks activés dans le clone.
- La forme d'une clé Mistral n'est pas documentée. Seule sa valeur réelle la garde
  partout ; le motif ne voit qu'une affectation.

## Nommer

### Commits

Conventional Commits : `<type>(<portée>): <description>`.

- Types : `feat`, `fix`, `perf`, `refactor`, `test`, `docs`, `style`, `ci`, `chore`.
- Portée : le domaine touché (`mesures`, `identity`, `database`, `corpus`…).
- Description en français, à l'infinitif, en minuscules, sans point final ; le
  détail après « — ».
- Corps : ce qui a été fait, en puces ; le nombre de tests.

### Branches de travail

`<préfixe>/<étape>-<sujet>` : minuscules, chiffres et tirets, sans accent,
50 caractères au plus. Pour une spec sans numéro d'étape : `<préfixe>/<sujet>`.

Le préfixe suit le type du commit principal de l'étape, celui qu'elle porterait si
elle tenait en un seul commit.

| Type | Préfixe |
|---|---|
| `feat` | `feature/` |
| `fix` | `fix/` |
| `perf` | `perf/` |
| `refactor` | `refactor/` |
| `test` | `test/` |
| `docs` | `docs/` |
| `style` | `style/` |
| `ci` | `ci/` |
| `chore` | `chore/` |

Exemples : `feature/e3-etape1-corpus-v2`, `docs/methode-branches`. Forme contrôlable
par `^(feature|fix|perf|refactor|test|docs|ci|chore|style)/[a-z0-9]+(-[a-z0-9]+)*$`.

### Demandes de fusion et commits de fusion

GitHub reprend **le titre et le corps de la demande** comme titre et corps du commit
de fusion. La demande s'écrit donc dans la forme de la nomenclature :

```text
chore(git): fusionner feature/e3-etape1-corpus-v2 dans develop

E3 étape 1 — <titre de la spec>. Rapport : <nom du rapport>.

- <sha> feat(corpus): …
- <sha> docs(corpus): …
```

```text
chore(git): fusionner develop dans main — e3-etape1
```

Le type `chore` ne compte pas une seconde fois les `feat` et les `fix` que la
branche apporte : chacun porte déjà son propre commit. Titre et corps se relisent
avant de fusionner : aucune mention d'assistant, aucune signature d'outil, aucun
secret. La tâche `statique` refuse une demande dont le titre ou le corps porte une
mention ; le message du commit de fusion passe ensuite par le `pre-push`.

### Étiquettes

Annotées, posées sur `main`, une par livraison de `develop` dans `main` :
`e3-etape1`, `e3-etape2`… ; pour une étape sans numéro, le nom de sa spec
(`methode-branches`). Si plusieurs étapes passent ensemble, l'étiquette prend le nom
de la dernière. Message : `<étiquette> — <titre>`, puis la liste des étapes apportées.

Le `pre-push` relit le nom de l'étiquette et son message : une mention d'assistant
ou de co-auteur refuse le push. Le message se relit quand même avant le push.

## Trois règles imposées par les hooks

1. **Les fusions se font par demande de fusion sur GitHub, par commit de fusion.**
   *Motif : le `pre-push` admet le commit de fusion créé par GitHub (deux parents,
   validateur GitHub exact) ; tout autre commit doit avoir `TheMaxfly` pour auteur et
   validateur.*
2. **Une branche de travail se crée depuis `origin/develop`, avec son amont** :
   `git fetch origin`, puis `git switch -c <branche> origin/develop`. Le premier
   push se fait par `git push -u origin <branche>`. *Motif : sans amont, le
   `pre-commit` ne juge que l'écart au dernier commit et voit moins.*
3. **Les listes d'exceptions des hooks** (`.githooks/mentions-techniques`,
   `.githooks/docs-versionnes`) **sont lues dans le commit poussé** : une branche
   qui a besoin d'une exception la porte dans **sa** version de la liste, et la
   fusion l'amène dans `develop`.

## La règle de travail

1. Une étape = une spec = une branche de travail.
2. Chaque bloc = un commit vérifié = un push sur cette branche : tests verts,
   périmètre vérifié, documents de pilotage à jour avant le commit.
3. **On commite d'abord, on mesure ensuite** : une mesure enregistrée (MLflow,
   base) se lance sur un arbre propre et commité ; le rapport cite la branche et le
   commit.
4. Fin d'étape : `make verify`, rapport, demande de fusion vers `develop`, chaîne
   verte, puis **le mainteneur fusionne** dans l'interface.
5. `develop` vers `main` : **seulement sur demande explicite du mainteneur** : les
   vérifications que demande ce que la fusion change (« Avant une demande de fusion »,
   plus haut) — pile arrêtée, `make verify-poste`, `make verify-mutations` et une
   sauvegarde si elle change du code servi, le harnais ou la base ; sinon `make verify`
   —, demande de fusion, chaîne verte, fusion par le mainteneur, puis, dans les deux
   cas, une étiquette annotée sur `main`, poussée.
6. La branche de travail fusionnée est supprimée sur le distant par GitHub, en local
   à la main ; ses commits restent atteignables.

L'historique n'est jamais réécrit : pas de push forcé, pas de rebase d'une branche
poussée, pas de fusion par écrasement.

**Ce qui vit hors du dépôt ne suit pas les branches.** La base `apimanga`, le
magasin MLflow, les données brutes, le journal et les rapports sont communs à toutes
les branches. Une migration appliquée depuis une branche de travail modifie la base
commune : elle est précédée d'une sauvegarde.

## Écrire dans le corpus ou les vecteurs

Depuis la migration `021`, plusieurs versions du corpus (`bench.corpus`) et
plusieurs encodages d'un même modèle coexistent. La base donne encore `'v1'` par
défaut à `corpus_id`, pour que le chargeur du corpus v1 et les tests antérieurs
écrivent comme avant : c'est une dette. Le code, lui, ne s'y fie jamais.

1. **Une seule fonction d'écriture par module écrivain.** Toute écriture d'un
   document (`bench.corpus_docs`), d'un fragment (`bench.corpus_chunks`) ou d'un
   vecteur (`bench.vecteurs_*`) passe par elle : ajouts, modifications et
   suppressions. Aujourd'hui : `corpus.ecriture.ecrire_corpus` (module 05) et
   `service_embedding.encodage.ecrire_vecteurs` (module 09). Un vecteur repris d'un
   encodage parent (encodage dérivé, `--parent`) passe par la même porte qu'un
   vecteur encodé.
2. **Le corpus y est un argument nommé, obligatoire, sans valeur par défaut** :
   `corpus_id=…`. Toute inscription d'un encodage (`bench.encodages`) nomme aussi
   son corpus.
3. **Un test par module le vérifie** sur le code source :
   - aucune autre écriture de ces tables n'existe dans le module ;
   - aucune écriture dont la table n'est connue qu'à l'exécution ;
   - le corpus de la fonction n'a pas de défaut.

   Un module qui se met à écrire dans ces tables arrive avec sa fonction et son
   test, dans la même étape.
4. **Lire, c'est désigner.** Une lecture de vecteurs nomme son encodage. Une
   lecture du corpus nomme le sien ; sinon, c'est celui de l'encodage en service
   (`bench.v_encodage_en_service`), sinon le seul corpus de la base. Plusieurs
   corpus et aucun en service : la lecture refuse de deviner.

*Motif : un corpus omis tombe dans `v1` sans bruit. La base refuse déjà de mêler
deux corpus (clés composites) et d'écrire dans un corpus clos ; la règle ferme la
voie au défaut côté code.*

## La chaîne de livraison du modèle — module 14

Un candidat (une nouvelle version du corpus, un autre modèle d'embedding) se juge par la
chaîne, en préproduction ; la décision reste un geste du mainteneur
([README du module 14](14_chaine/README.md)).

- **Trois environnements.** Développement : les bases jetables des tests. Préproduction :
  la base `apimanga_preprod` du poste, copie de la production (l'`apimanga` du poste, ou
  celle du serveur, lue par une seule connexion SSH en lecture seule), avec ses propres
  fichiers (dossier `09_service_embedding/mesures/equivalence_preprod/`, image de l'API
  `api-modele:<version>-preprod`). Production : `apimanga`, **jamais touchée par un essai**
  ; la chaîne refuse de la viser.
- **Les onze déclencheurs** (le commit, le push, la demande de fusion, `develop`, GitHub à
  la main, le lundi, la préproduction, la chaîne, la promotion, le retour arrière,
  `verify-poste` et `verify-mutations`) sont recensés et datés dans le README du module 14 ;
  un test vérifie que ce tableau dit vrai.
- **Un passage = un rapport commité.** Chaque passage réel de `make chaine` (pas le passage
  à blanc) écrit un rapport de livraison (`14_chaine/livraisons/`, `.md` et `.json`) ; il se commite et se pousse avant
  le passage suivant (`docs(chaine): rapport de livraison <horodatage>_<candidat>`) : la
  chaîne refuse un arbre qui n'est pas propre.
- **La promotion et le retour arrière sont des gestes du mainteneur**, en préproduction,
  par `make chaine-promouvoir` et `make chaine-revenir`, avec un motif qu'il écrit.

## Un cycle complet

Les fichiers de corps (`--body-file`, `-F`) s'écrivent hors du dépôt.

```bash
# ouvrir l'étape
git fetch origin
git switch -c feature/e3-etape1-corpus-v2 origin/develop
# … un bloc = un commit vérifié ; premier push :
git push -u origin feature/e3-etape1-corpus-v2

# fin d'étape : vérifier, demander la fusion vers develop
make verify
gh pr create --base develop \
  --title "chore(git): fusionner feature/e3-etape1-corpus-v2 dans develop" \
  --body-file ../demande.md
# chaîne verte → le mainteneur fusionne dans l'interface (commit de fusion)
git switch develop && git pull --ff-only
git branch -d feature/e3-etape1-corpus-v2 && git fetch --prune

# sur demande : livrer develop dans main, étiqueter
# code servi, harnais ou base changés : la pile arrêtée, puis les vérifications du poste
make livrer ACTION=arreter CIBLE=production
make verify-poste && make verify-mutations      # et une sauvegarde
# rien de tout cela : make verify, et la chaîne verte
gh pr create --base main --head develop \
  --title "chore(git): fusionner develop dans main — e3-etape1" --body-file ../livraison.md
# chaîne verte → le mainteneur fusionne
git fetch origin
git tag -a e3-etape1 -F ../etiquette.txt origin/main
git push origin e3-etape1       # lance le workflow images : les images au registre
git diff --quiet origin/main origin/develop && echo "main et develop alignées"
# la pile arrêtée se relance depuis main, à l'étiquette, avec les images du registre
git switch main && git pull --ff-only
make livrer ACTION=tirer
make livrer ACTION=deployer CIBLE=production
```
