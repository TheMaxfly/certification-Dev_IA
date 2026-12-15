# La chaîne de livraison du modèle (module 14)

La chaîne enchaîne, en une commande, les gestes qui existent déjà un par un dans les
modules 05, 09, 10 et 11 : tester les données, encoder le corpus, tester l'encodage,
mesurer, appliquer la règle de promotion, construire l'image de l'API. Elle tourne en
préproduction, sur une copie de la base, et ne touche jamais la production. Elle s'arrête
**avant** la promotion, avec un rapport de livraison versionné : un humain décide.

- **Le modèle qu'elle porte** : le modèle d'embedding, celui qui transforme les textes du
  corpus en vecteurs. Un nouvel encodage du corpus, c'est l'« entraînement » de ce projet.
  Le modèle de langage n'est pas livré par la chaîne : c'est une dépendance surveillée.
- **Ce qu'elle ne fait jamais** : promouvoir un encodage, ni viser la base de production.
  La promotion et le retour arrière sont des gestes de Max, en préproduction.

## Le vocabulaire

| Mot | Ce qu'il veut dire ici |
|---|---|
| corpus | l'ensemble des textes (critiques, synopsis, résumés) découpés en fragments, dans la base ; il a des versions (v1, v2, v3) |
| encodage | les vecteurs de tous les fragments d'un corpus, calculés par un modèle d'embedding ; chaque encodage a un numéro |
| version dérivée, parent | une version du corpus qui hérite d'une autre, son parent, à l'identique, et y ajoute des documents (le v3 : le v2 et les critiques des libraires) ; son encodage reprend les vecteurs de l'encodage parent et n'encode que les ajouts |
| instance | le service d'embedding qui tourne sur la carte graphique, pour un modèle (EmbeddingGemma, BGE-M3) ; pour une version dérivée, l'instance EmbeddingGemma tourne sur l'image processeur du serveur |
| préproduction | une copie de la base de production — l'`apimanga` du poste, ou celle du serveur —, dans le PostgreSQL du poste, où la chaîne a le droit d'écrire |
| promotion, retour arrière | une ligne au journal des promotions, qui choisit l'encodage en service ; jamais d'effacement |
| run MLflow | une mesure enregistrée dans MLflow, l'outil qui garde les paramètres et les chiffres de chaque mesure |
| image, empreinte | l'image Docker de l'API (ce qui se lance dans un conteneur) et son identifiant unique (`sha256:…`) |
| Docker Compose | l'outil qui décrit et lance plusieurs conteneurs ensemble, à partir d'un fichier |
| candidat | un fichier qui dit ce que la chaîne doit juger : un corpus, un encodage, une mesure, une règle |
| jeu d'évaluation gelé | les 69 questions de référence, avec leurs réponses attendues ; il ne change plus |
| test d'équivalence, cosinus minimal | on réencode 200 fragments et on compare aux vecteurs en base ; le cosinus minimal est l'accord le plus faible (1 = identique) |
| reconnaissance, proposition, nDCG@10 | deux familles de questions du jeu (retrouver une œuvre décrite, proposer des œuvres) et une mesure de la qualité du classement des 10 premiers |
| rejeu, run de référence | rejouer une mesure et la comparer, chiffre par chiffre, à un run déjà enregistré |
| contrôle de démonstration | une à trois questions écrites avant la mesure, pour une version : le document visé remonte-t-il dans sa série ? Rapporté, il ne change pas le verdict de la règle |
| sonde, pile du monitorage | la pile lance l'API, l'application et le monitorage ; la sonde y vérifie l'équivalence toutes les 15 minutes |
| E3, E4 | deux épreuves de la certification ; la chaîne a été construite à l'étape 6 d'E3 (à ne pas confondre avec l'étape 6 de la chaîne, « Valider ») |

## Les trois environnements

Un environnement, c'est une base et les fichiers qui vont avec.

| Environnement | Où | Sert à | La chaîne y écrit |
|---|---|---|---|
| développement | bases jetables des tests (`make verify`) | les tests de tous les modules | non : les tests de la chaîne tournent avec des étapes factices, sans base |
| préproduction | la base `apimanga_preprod` du poste, copie de la production (l'`apimanga` du poste, ou celle du serveur), et le dossier `09_service_embedding/mesures/equivalence_preprod/` | les passages réels de la chaîne, les promotions, les retours arrière | oui |
| production | la base `apimanga` et le dossier `09_service_embedding/mesures/equivalence/` | l'API et l'application en service | **jamais** : elle n'est que lue |

**On ne touche jamais la production.** On n'y fait aucun essai. La chaîne ne vise que
`apimanga_preprod` : toute autre base, la production comprise, est refusée (code 20 ; la
base se règle par la variable `CHAINE_BASE`). Elle refuse aussi de démarrer sans la variable
du dossier de la préproduction, ou avec le dossier de la production. Une mise en production
future suivra une [procédure écrite à part](#mettre-en-production-un-futur-candidat).

**La préproduction a sa base et ses propres fichiers.** Un passage de préproduction écrit
ses échantillons d'équivalence dans le dossier de la préproduction, et construit l'image de
l'API sous son propre nom (`api-modele:<version>-preprod`). Il n'écrit jamais dans le
dossier que lisent la sonde du monitorage et `make verify-poste`, et ne touche jamais
l'image de la production.

## Les étapes

Une étape est un geste de la chaîne. Les étapes 0 à 8 tournent d'un trait, dans cet
ordre ; la chaîne s'arrête à la première qui échoue, et écrit quand même son rapport.

```mermaid
flowchart TD
    E0[0 Préalables] --> E1[1 Tester les données]
    E1 --> E2{Nouvelle version du corpus ?}
    E2 -- oui --> C2[2 Construire le corpus]
    E2 -- non --> E3
    C2 --> E3{Nouvel encodage ?}
    E3 -- oui --> C3[3 Encoder le corpus]
    E3 -- non --> E4
    C3 --> E4[4 Tester le modèle]
    E4 --> E5[5 Évaluer]
    E5 --> E6{6 Valider : la règle est-elle tenue ?}
    E6 -- oui --> E7[7 Construire l'image de l'API]
    E6 -- non --> E8
    E7 --> E8[8 Écrire le rapport, s'arrêter]
    E8 -. geste de Max .-> E9[9 Promouvoir et déployer]
    E9 --> E10[10 Vérifier]
    E8 -. geste de Max .-> ER[R Revenir en arrière]
    ER --> E10
```

La même suite, en texte : 0, les préalables ; 1, tester les données ; 2, construire le
corpus, seulement si le candidat déclare une nouvelle version ; 3, encoder, seulement s'il
demande un nouvel encodage ; 4, tester le modèle ; 5, évaluer ; 6, valider par la règle ;
7, construire l'image de l'API, seulement si la règle est tenue ; 8, écrire le rapport et
s'arrêter. Ensuite, deux gestes de Max, hors de la chaîne : 9, promouvoir puis déployer,
et R, revenir en arrière ; chacun est suivi de 10, vérifier.

| N° | Étape | Tâche | Commande appelée | S'exécute si | Code d'arrêt | Produit |
|---|---|---|---|---|---|---|
| 0 | Préalables | cible = préproduction ; dossier d'export de la préproduction ; arbre propre et poussé ; candidat commité et conforme ; les deux fichiers de sa version (construction, règle) suivis et inchangés ; pile du monitorage arrêtée ; instance d'embedding en marche, `/info` conforme ; état de départ de la préproduction. Pour une version dérivée, en plus : toutes les migrations du dépôt appliquées à la préproduction ; l'encodage parent terminé, du corpus parent, servi par l'instance ; l'instance sur l'image processeur | git, docker, `/info`, psql | toujours | 20, 21 | — |
| 1 | Tester les données | jeu d'évaluation gelé ; empreintes du corpus ; corpus reconstruit à blanc contre sa règle, pseudonymes compris. Pour une version dérivée, qui n'existe pas encore : les empreintes de son parent ; la version construite à blanc, sans rien retirer ni modifier de ce qu'elle hérite | `corpus.construire_v2 --dry-run` (05) ; version dérivée : `corpus.construire_version --dry-run` (05) | toujours | 30 | lignes du rapport |
| 2 | Construire | la nouvelle version du corpus, dérivée de son parent : son héritage intact, ce qu'elle ajoute, par type | `corpus.construire_version` (05) | le candidat déclare une nouvelle version | 40 | la version du corpus |
| 3 | Encoder | un nouvel encodage du corpus, sur la carte graphique ; pour une version dérivée, sur l'image processeur, en reprenant les vecteurs de l'encodage parent (repris + encodés = écrits) | `service_embedding.encodage` (09), avec `--parent` pour une version dérivée | le candidat demande un nouvel encodage | 50 | un encodage inscrit, non promu |
| 4 | Tester le modèle | échantillon exporté dans le dossier de la préproduction, puis test d'équivalence ; pour un encodage dérivé, deux groupes (tous les ajouts, un échantillon des repris), le verdict au plus bas des deux | `service_embedding.equivalence exporter`, `comparer` (09) | toujours | 60 | le cosinus minimal, un verdict |
| 5 | Évaluer | mesure sur le jeu gelé ; rejeu d'une référence si le candidat en déclare une | `mesures_recherche.executer` (10) | toujours | 70 | un run MLflow, une ligne `eval_runs`, des `eval_mesures` (préproduction) |
| 6 | Valider | la règle de promotion de la version, commitée avant la mesure ; puis le contrôle de démonstration, si le candidat en déclare un (au rapport, sans changer le code) | `mesures_recherche.promotion` (10), avec `--regle` hors de la règle du v2 ; `mesures_recherche.demonstration` (10) | toujours | 10, 11 | un verdict |
| 7 | Packaging | l'image de l'API de préproduction (`api-modele:<version>-preprod`), construite au commit ; son empreinte ; ce qui sort du cache | `docker compose build api` (11, avec `compose.preprod.yml`) | verdict « promotion proposée » | 80 | l'empreinte de l'image |
| 8 | Rapport et arrêt | le rapport de livraison, attaché au run MLflow ; la chaîne s'arrête là | `mlflow artifacts log-artifact` (10) | toujours, même après un arrêt | — | le rapport `.md` et `.json`, un code de sortie |
| 9 | Déployer (Max) | la vérification choisie avant toute écriture ; une démonstration non tenue refusée ; la promotion au journal de la préproduction, avec la règle du rapport ; l'API de préproduction levée ; `/v1/info` désigne l'encodage promu | `journal_promotions promouvoir` (10) ; Compose du 11 | geste de Max, sur « promotion proposée » | 20, 80 | une ligne au journal ; l'API vérifiée |
| 10 | Vérifier | encodage 3 : équivalence de l'API, 69 questions sur 69 ; encodage 2 : la mesure 8 rejouée, 104 métriques sur 104 ; un autre encodage : la mesure de son rapport de livraison rejouée sur lui, identique à son run (une version dérivée : sur l'instance de l'image processeur, puis, sur la même instance, l'égalité de l'API avec le banc, sur ce run) | `tests/test_egalite_banc.py` (11) ; `mesures_recherche.executer --rejeu-de` (10) | après 9 et après R | 70 | le résultat, au journal d'exécution |
| R | Revenir (Max) | l'encodage à remettre en service et sa vérification, connus avant toute écriture ; le retour arrière au journal de la préproduction ; l'API levée ; la vérification | `journal_promotions revenir` (10) | geste de Max | 20, 70, 80 | une ligne au journal ; la vérification |

Aucune logique des modules appelés n'est recopiée : chaque étape lance leur commande, dans
leur environnement (`uv run` dans le module), et lit leur sortie.

## Les déclencheurs

Un déclencheur est ce qui lance quelque chose : un geste, un événement, une heure. Ils ont
été définis et datés le 7 novembre 2026, avant le code ; un test de ce module vérifie que ce
tableau dit vrai.

| N° | Déclencheur | Où il est configuré | Ce qu'il lance | Ce qu'il produit |
|---|---|---|---|---|
| 1 | chaque commit | `.githooks/pre-commit` | mentions interdites, fichiers exclus, clés et jetons | le commit, ou un refus |
| 2 | chaque push | `.githooks/pre-push` | auteur et validateur, mentions, fichiers interdits, clés, noms des branches et des étiquettes | le push, ou un refus |
| 3 | une demande de fusion (ouverte, mise à jour, rouverte, modifiée) | `verify.yml` (`pull_request`) | `perimetre`, une tâche `verify <module>` par module concerné, `statique` | les contrôles obligatoires ; fusion bloquée si l'un est rouge |
| 4 | un push sur `develop` | `verify.yml` (`push`, `develop`) | les mêmes tâches | le statut de `develop` |
| 5 | à la main, sur GitHub | `verify.yml` (`workflow_dispatch`), `indicatif.yml` (`workflow_dispatch`) | les mêmes tâches, ou Bandit et pip-audit | un statut |
| 6 | chaque lundi, à 06:00 UTC | `indicatif.yml` (`schedule`, `0 6 * * 1`) | Bandit et pip-audit sur tous les modules | des rapports indicatifs |
| 7 | à la main, sur le poste | `Makefile` (`preprod-creer`) | la copie de la production vers `apimanga_preprod` (l'`apimanga` du poste ; avec `SOURCE=serveur`, celle du serveur), et ses contrôles | la préproduction, prête ou recréée |
| 8 | à la main, sur le poste, quand une règle de corpus ou une configuration du modèle change | `Makefile` (`chaine`), `14_chaine/candidats/*.toml` | les étapes 0 à 8, en préproduction | un rapport de livraison, un run MLflow, une ligne `eval_runs` de préproduction, un code de sortie ; jamais de promotion |
| 9 | Max : la promotion | `Makefile` (`chaine-promouvoir`) | les étapes 9 et 10 | une ligne au journal de la préproduction ; l'API vérifiée |
| 10 | Max : le retour arrière | `Makefile` (`chaine-revenir`) | l'étape R | une ligne au journal de la préproduction ; la vérification |
| 11 | à la main, avant une demande vers `main` | `Makefile` (`verify-poste`, `verify-mutations`) | l'état de la production (en lecture seule), les équivalences, les pseudonymes, les mutations | un feu vert, ou un arrêt |

**Ce qui n'est pas un déclencheur, mais peut motiver le 8** : une alerte du monitorage
(l'équivalence du service d'embedding, des sorties refusées), une règle de corpus modifiée,
un modèle à essayer. C'est la boucle de retour : le monitorage signale, un humain lance la
chaîne. Le déclenchement est manuel par choix : un déclencheur planifié réencoderait un
corpus qui n'a pas bougé, et un exécuteur GitHub sur le poste ferait tourner du code
extérieur, le dépôt étant public.

Les deux passages de l'étape 6 d'E3 sont lancés pour démontrer la chaîne, pas parce qu'une
règle a changé.

## Installation

1. **Les outils** : `uv`, Docker avec Docker Compose, la carte graphique et son pilote (le
   service d'embedding tourne dessus), le client PostgreSQL (`psql`, `pg_dump`,
   `pg_restore`, `createdb`, `dropdb`) ; pour copier la production du serveur, `ssh`.
2. **L'environnement du module** : `cd 14_chaine && uv sync --locked --extra dev`. La
   chaîne n'a aucune dépendance à l'exécution : la bibliothèque standard de Python suffit.
3. **Les mots de passe**, dans `~/.pgpass`. Un mot de passe appartient au rôle, pas à la
   base : chaque ligne nouvelle copie la ligne `apimanga` du même rôle — même hôte et même
   port que cette ligne —, et seul le nom de la base change. La chaîne vérifie ces lignes
   par une connexion ; elle n'ouvre jamais le fichier. Leur forme, sans le mot de passe,
   `<hôte>:<port>` étant ceux de la ligne `apimanga` du rôle :

   ```text
   <hôte>:<port>:apimanga_preprod:postgres:<mot de passe du rôle postgres>
   <hôte>:<port>:apimanga_preprod:verif_lecture:<mot de passe du rôle verif_lecture>
   <hôte>:<port>:apimanga_preprod:modele_api:<mot de passe du rôle modele_api>
   <hôte>:<port>:postgres:postgres:<mot de passe du rôle postgres>
   ```

   La dernière ligne ouvre la base d'entretien du serveur, celle où l'on se connecte pour
   créer ou supprimer une base.
4. **Le fichier de mots de passe du conteneur de l'API de préproduction** : une copie à
   part de celui de l'API de production, où seul le nom de la base change
   (`host.docker.internal:5432:apimanga_preprod:modele_api:<mot de passe>`). Son chemin se
   donne par la variable `PREPROD_PGPASS_CONTENEUR`, jamais dans le dépôt. Le serveur
   PostgreSQL doit admettre `modele_api` dans `apimanga_preprod` depuis le réseau de l'API
   (`172.30.11.0/24`) : une ligne de `pg_hba.conf` (le fichier du serveur qui dit qui peut
   se connecter, à quelle base, d'où), au modèle de celle d'`apimanga`
   (`host  apimanga_preprod  modele_api  172.30.11.0/24  scram-sha-256`), puis un
   rechargement du serveur.
5. **Le dossier d'export de la préproduction** : `make` le donne lui-même, par la variable
   `EQUIVALENCE_DOSSIER` (`09_service_embedding/mesures/equivalence_preprod/`, ignoré par
   git). La chaîne refuse de démarrer sans lui, ou avec le dossier de la production.
6. **La préproduction** : `make preprod-creer`. La commande copie `apimanga` dans
   `apimanga_preprod` (`pg_dump` puis `pg_restore`, sous `postgres`), puis contrôle la copie
   et la production contre `verification/etat_apimanga.tsv` : les empreintes des corpus, des
   vecteurs et des mesures ; le nombre de lignes du journal des promotions et d'`eval_runs` ;
   l'encodage en service ; le nombre de migrations. Le 7 novembre 2026, la copie a pris
   186,9 s pour 2 011 Mo. Si la préproduction existe, elle
   est supprimée et recréée : c'est une réinstallation de l'environnement. Aucun autre nom
   de base n'est admis.

   **Depuis la production du serveur** : `make preprod-creer SOURCE=serveur`. Le serveur
   est lu par une seule commande `ssh senpai`, sans question ni mot de passe demandé
   (`BatchMode`), qui joue un script fixé : des sessions en lecture seule ; un relevé en
   nombres (comptes par rôle, critiques par statut, migrations), qui vaut vérification de
   la connexion ; le dump, envoyé sur la sortie standard vers un dossier temporaire du
   poste ; le même relevé. Rien n'est écrit au serveur, ni en base ni dans un fichier.
   C'est une lecture de la base entière sous son rôle propriétaire, `postgres`, par TCP,
   sans `sudo`. Son mot de passe vient du `~/.pgpass` du serveur (la ligne
   `localhost:5432:apimanga:postgres`, posée par `15_livraison/serveur/transferer.sh
   pgpass`), que la chaîne n'ouvre pas : sans cette ligne, le relevé échoue et la commande
   dit la ligne à poser. Avant de supprimer l'ancienne préproduction : la commande a
   abouti, le dump n'est pas vide, `pg_restore --list` le lit et il vient d'`apimanga`, et
   les deux relevés sont égaux ; sinon, refus (code 20), et rien n'est supprimé. Après la
   restauration : les contrôles ci-dessus, et le relevé de la copie égal à celui du
   serveur. Préalables : l'alias `senpai` dans la configuration SSH du poste, avec une clé
   acceptée sans question (l'agent SSH du poste est transmis), et PostgreSQL 16 des deux
   côtés, pour que le `pg_restore` du poste lise l'archive du serveur.

   La copie porte les migrations de la production, et elles seules : une version dérivée
   exige toutes celles du dépôt (aujourd'hui, la 030 et la 031 manquent à la production).
   Elles s'appliquent ensuite à la préproduction seule : `migrate.py up` dans
   `database/`, `DATABASE_URL` désignant `apimanga_preprod`, après avoir affiché la base
   visée. Une préproduction abîmée ne se restaure pas : elle se recrée.
7. **L'image de l'API de préproduction** : la chaîne la construit sous le nom
   `api-modele:<version>-preprod` (la version est lue dans le Compose du module 11), grâce à
   `14_chaine/compose.preprod.yml`, posé sur ce Compose. L'image de la production garde son
   nom et n'est jamais reconstruite par la chaîne. Cette image est un préalable de la
   promotion et du retour arrière : sur un poste neuf, un premier passage jusqu'à l'étape 7
   la construit (sinon, les deux gestes refusent, sans rien écrire). Chaque passage qui
   arrive à l'étape 7 la reconstruit : seul le rapport du dernier passage peut être promu.
8. **L'instance d'une version dérivée** : EmbeddingGemma sur l'image processeur du
   serveur, levée dans `09_service_embedding/` par
   `docker compose -f compose.yml -f compose.processeur.yml --profile embeddinggemma up -d`
   (le README du module 09 le décrit). L'image attendue est lue dans
   `11_api_modele/compose.cpu.yml`, jamais recopiée. Même conteneur et même port que
   l'instance de la carte : les deux ne tournent jamais ensemble.

## Configuration : le fichier de candidat

Un candidat est un fichier TOML (un format de configuration lisible) de
`14_chaine/candidats/`. Il dit ce que la chaîne doit
juger. Son schéma est fermé : une clé inconnue, une clé manquante ou un type faux arrête
la chaîne (code 21). Il doit être commité et identique à `HEAD` (sinon, code 20).

| Clé | Type | Sens |
|---|---|---|
| `nom` | texte | le nom du candidat, égal au nom du fichier |
| `motif` | texte | pourquoi on le lance |
| `[corpus] version` | texte | la version du corpus jugée (`v2`, `v3`) |
| `[corpus] nouvelle_version` | booléen | `true` : l'étape 2 construit cette version, dérivée de son parent |
| `[corpus] parent` | texte, facultatif | le corpus parent, celui que nomme le fichier de construction de la version ; exigé pour une nouvelle version, refusé sinon |
| `[encodage] nouveau` | booléen | `true` : l'étape 3 encode ; `false` : un encodage existant est réutilisé |
| `[encodage] instance` | texte | l'instance du service d'embedding (`bge-m3`, `embeddinggemma`) |
| `[encodage] numero` | entier | l'encodage existant (seulement si `nouveau = false`) |
| `[encodage] modele`, `revision`, `precision` | texte | ce que l'instance doit servir (seulement si `nouveau = true`) |
| `[encodage] parent` | entier, facultatif | l'encodage dont le nouvel encodage reprend les vecteurs : terminé, du corpus parent (seulement si `nouveau = true`) |
| `[mesure] numero` | entier | le numéro de la configuration dans `10_mesures_recherche/config/mesures.toml` |
| `[mesure] reference_run` | texte, facultatif | un run MLflow que la mesure doit reproduire à l'identique |
| `[regle] fichier` | texte | la règle de la version : `10_mesures_recherche/config/promotion_corpus_<version>.toml` |
| `[regle] demonstration` | texte, facultatif | le fichier de questions du contrôle de démonstration (module 10, sous `config/`) |
| `[preproduction] encodage_en_service` | entier | l'encodage que la préproduction doit servir au départ |

**Les versions admises** ne sont pas une liste : une version est admise par ses
deux fichiers, son fichier de construction
(`05_nettoyage_agregation_bdd/config/corpus_<version>.toml`) et sa règle, qui doit
porter sur ce corpus et que le candidat désigne ; sinon, code 21. À l'étape 0, les deux
fichiers sont suivis par git et identiques à `HEAD`, pour tout candidat (sinon, code 20).

**Une version dérivée** déclare son parent (`[corpus] parent`) et, pour un nouvel
encodage, l'encodage dont il reprend les vecteurs (`[encodage] parent`). Sont
refusés à la lecture du fichier (code 21) : une nouvelle version sans parent ; un
parent autre que celui du fichier de construction ; un parent de corpus sans nouvelle
version ; un encodage parent sans nouvel encodage. **Reconstruire le v2 comme une
nouvelle version est donc refusé** (code 21) : le v2 n'a pas de parent. Ce qui se
constate dans la préproduction (l'encodage parent terminé et du corpus parent, les
migrations, l'image de l'instance) est un préalable de l'étape 0 : code 20.

**La règle du v2** est `10_mesures_recherche/config/promotion_corpus_v2.toml`, commitée le
10 octobre 2026 (commit `b6c081c`), avant toute mesure de la chaîne : au moins 31 questions
sur 59 au global et 20 sur 23 en reconnaissance. Le seuil de 31 est le score de la
référence : aucune perte nette n'est admise au global. En reconnaissance, la référence fait
21 sur 23 et le seuil est de 20 : une question de marge, parce qu'une question seule ne
prouve rien. La règle et les résultats comptent sur 59 questions, et non sur les 69 du jeu :
les 10 autres n'attendent aucune série du catalogue — 5 questions de refus sur des œuvres
inventées et 5 œuvres reconnues mais hors catalogue — ; elles jugent le modèle de langage,
qui doit refuser, pas le classement (d'où aussi 23 questions de reconnaissance, et non 28).
Elle ne juge que le corpus v2, et jamais
l'encodage en service. Elle est réutilisée telle quelle : aucune règle
n'a été écrite pour la chaîne.

**La règle du v3** est `10_mesures_recherche/config/promotion_corpus_v3.toml`,
commitée le 10 décembre 2026 (commit `9b0be7d`), avant toute mesure du v3 : les mêmes
seuils, 31 sur 59 au global et 20 sur 23 en reconnaissance, et une hypothèse écrite à
part, qui n'est pas un seuil. La chaîne la passe au module 10 par `--regle`, à l'étape 6
comme à la promotion. La règle du v2, que le module 10 lit sans désignation, se juge
sans `--regle`, comme avant : les commandes des deux candidats du v2 n'ont pas changé
(un test les compare à celles d'avant la version dérivée ; seules s'y ajoutent, à
l'étape 0, les lectures git des deux fichiers de la version).

**Les candidats réels** (les deux du v2, faits pendant l'étape 6 d'E3 ; celui du v3, écrit à la spec 04 du corpus v3) :

| Candidat | Ce qu'il fait | Attendu |
|---|---|---|
| `refus_bgem3_v2` | encode le corpus v2 avec BGE-M3, l'autre modèle du banc, et le mesure (configuration 7) | un refus (code 10) : sur le corpus v1, ce modèle rendait 22 sur 59 et 16 sur 23 |
| `requalification_v2` | réutilise l'encodage 3, retiré du service en préproduction, et rejoue sa mesure (configuration 8) | une promotion proposée (code 0) : 31 sur 59, 21 sur 23, identique au run de référence |
| `critiques_libraires_v3` | la version dérivée : construit le corpus v3 (le v2 hérité à l'identique, les critiques des libraires ajoutées), encode les ajouts en reprenant les vecteurs de l'encodage 3, sur l'image processeur, mesure la configuration 8, sans rejeu, et joue le contrôle de démonstration | une promotion proposée (code 0), selon la règle du v3 : le 11 décembre 2026, 31 sur 59, 21 sur 23, démonstration 3 sur 3 (voir « Juger une version dérivée ») |

## Tester la chaîne

- **Les tests** : `make verify MODULE=14`. Ils tournent avec des étapes factices : aucun
  service, aucune base. Ils prouvent l'ordre des étapes, l'arrêt au premier échec, les
  refus, le refus de la production, que `lancer` ne promeut jamais, et la lecture des
  vraies sorties des modules (dossier `tests/sorties_reelles/`). Une version dérivée y
  est conduite de bout en bout, sur les sorties d'un essai fait hors dépôt, sur une base
  jetable.
- **Le passage à blanc** : `make chaine CANDIDAT=14_chaine/candidats/refus_bgem3_v2.toml A_BLANC=1`.
  Il affiche les commandes, leurs arguments, la base visée et ce que chaque commande
  écrirait, sans rien lancer. Ces commandes sont celles du passage réel : les deux
  passages les tiennent d'une même source (`executer.plan`). Pour une version dérivée,
  ce sont ses préalables, `corpus.construire_version`, sa règle désignée et sa
  démonstration. Un test compare les deux suites en entier, pour les deux candidats du v2
  et pour une version dérivée. Le plan doit se retrouver dans l'ordre, argument pour
  argument, parmi les commandes du passage réel. Hors du plan, seules sont admises des
  lectures d'une liste fermée, qui n'écrivent rien : arbre et candidat suivis (`git`),
  pile arrêtée, registre et encodage en service, jeu gelé et empreintes du corpus. Le
  passage à blanc les résume en une ligne. Le commit de la règle, lu pour le rapport, en
  fait aussi partie.
- **Sur GitHub** : la tâche `verify 14` joue les mêmes tests, avec Ruff (le style), Pyright
  (les types), Bandit (la sécurité du code) et pip-audit (les failles connues des
  dépendances). Elle tourne à chaque demande de fusion qui touche la chaîne, un module dont
  elle lance les commandes (05, 09, 10, 11) ou un fichier commun (`verification/`, le
  `Makefile`, les workflows) ; c'est le déclencheur 3.

## Lancer un passage et lire le rapport

```bash
make chaine CANDIDAT=14_chaine/candidats/requalification_v2.toml A_BLANC=1   # à blanc
make chaine CANDIDAT=14_chaine/candidats/requalification_v2.toml             # le passage
```

- Le passage se lance depuis la racine du dépôt. La pile du monitorage est arrêtée
  (`make monitorage-arret`). L'instance du service d'embedding du candidat tourne :
  `docker compose --profile <profil> up -d` dans `09_service_embedding/`, avec le profil de
  l'instance du candidat (`[encodage] instance`) — `embeddinggemma`, ou `bge-m3` pour
  BGE-M3.
- **Rejouer un candidat** demande son état de départ. La requalification attend l'encodage 2
  en service : après la promotion du 7 novembre, il faut d'abord un retour arrière. Le refus
  de BGE-M3, rejoué tel quel, s'arrêterait au code 50 : son encodage existe déjà. Pour
  repartir de zéro : `make preprod-creer`, qui recrée la préproduction.
- Il écrit son rapport dans `14_chaine/livraisons/` : un `.md` pour un humain, un `.json`
  pour la commande de promotion. **Un passage = un rapport commité** avant le suivant : la
  chaîne refuse un arbre qui n'est pas propre.
- Le `.md` se lit. Les nombres sont à la française : quatre décimales pour les mesures,
  huit pour le cosinus minimal, une pour les durées, la mémoire en Go. La reconnaissance et
  la proposition ont leur dénominateur. Chaque étape de 0 à 7 a sa ligne ; une étape « non
  lancée » dit pourquoi. Le motif d'un arrêt reste un texte libre : seuls ses réels longs et
  ses dictionnaires y sont réécrits. Le `.json` garde les valeurs brutes.
- Si la chaîne s'arrête en erreur, `make` affiche « Erreur N » et sort avec le statut 2 :
  le code de la chaîne est N, et se lit aussi dans sa ligne « Code de sortie ». Un geste de
  Max ou un passage à blanc refusés affichent « Refus — code N ».

### Lire un rapport : l'exemple réel de la requalification

Le [rapport de livraison de la requalification, le 7 novembre 2026](livraisons/20261107T121319Z_requalification_v2.md)
(code 0), champ par champ :

| Champ | Valeur réelle | Ce qu'il dit |
|---|---|---|
| Code de sortie | 0 (`PROMOTION_PROPOSEE`) | toutes les étapes ont tenu, la règle aussi ; la chaîne s'est arrêtée avant la promotion |
| Environnement | préproduction, base `apimanga_preprod` | la base visée ; jamais la production |
| Dossier des échantillons | `09_service_embedding/mesures/equivalence_preprod` | où l'échantillon d'équivalence a été écrit |
| Candidat | `14_chaine/candidats/requalification_v2.toml` et son motif | ce qui a été jugé, et pourquoi |
| Commit | `597146c…` | l'état exact du code et du candidat |
| Corpus, encodage | v2, encodage 3 | la version du corpus et l'encodage jugés |
| Mesure | configuration 8, run MLflow `2516e8fa…` (expérience `E3-chaine-preprod`) | le run qui porte les chiffres ; le rapport y est attaché |
| Résultat | global 31 / 59 ; reconnaissance 21 / 23 ; proposition 10 / 36 ; nDCG@10 0,3740 | les chiffres du passage ; la règle juge le global et la reconnaissance |
| Règle | `promotion_corpus_v2.toml`, commit `b6c081c` du 2026-10-10 | la règle, écrite avant la mesure |
| Verdict, conditions manquantes | promotion proposée ; aucune | la décision de la règle ; en cas de refus, les conditions qui manquent |
| Image de l'API | son empreinte (`sha256:…`) | l'image que la promotion devra lever, et pas une autre |
| Les étapes | 0 à 7 : statut, durée, détail (à l'étape 4, le cosinus minimal 0,99999940 ; à l'étape 5, le rejeu contre `a3b7f0e0`, identique) | ce que chaque étape a fait ou pourquoi elle n'a pas été lancée |
| Ensuite | commiter et pousser le rapport, puis la commande de promotion | le geste suivant |

## Juger une version dérivée

Le candidat `critiques_libraires_v3` en est une : le corpus v3, dérivé du v2, encodé
depuis l'encodage 3. Ce qui suit est ce que la chaîne fait, et ce que ses tests
prouvent ; son passage réel est décrit à la fin de la section.

- **Avant de lancer** (étape 0 ; sinon code 20, et rien n'est écrit) : toutes les
  migrations du dépôt appliquées à la préproduction (voir l'installation, point 6) ;
  l'encodage parent terminé, du corpus parent, et servi par l'instance en marche ; cette
  instance levée sur l'image processeur du serveur (installation, point 8). Un candidat
  du v2 ne demande rien de cela : il passe comme avant, même sur une préproduction sans
  la 030 ni la 031.
- **Tester les données, construire** : la version n'existe pas encore ; l'étape 1
  confronte donc les empreintes de son parent à la référence, puis construit la version
  à blanc (tout est exécuté, contrôles compris, puis annulé). Elle exige que la
  construction ne retire ni ne modifie rien de ce que la version hérite, et rapporte
  ce qu'elle ajoute, par type. L'étape 2 construit pour de bon et exige la même
  issue, validée.
- **Encoder** : l'encodeur reprend, à l'octet près, les vecteurs de l'encodage parent
  pour les fragments hérités, et n'encode que les ajouts. La chaîne exige que le bilan
  nomme le parent déclaré et que repris + encodés = écrits.
- **Les deux groupes** : à l'étape 4, le test d'équivalence juge tous les ajouts, sans
  tirage, et un échantillon des fragments repris ; le verdict est le plus bas des deux.
  Le rapport écrit le second groupe comme ce qu'il est : la mesure de la cohabitation
  des deux origines, des vecteurs calculés ailleurs avec l'instance en marche. Une sortie
  sans ses deux groupes arrête la chaîne (code 90).
- **La démonstration** : si le candidat en déclare une (`[regle] demonstration`), elle
  tourne à l'étape 6, après la règle, et va au rapport question par question : rang,
  document, tenue ; jamais un texte. Elle ne change pas le code du passage. Mais la
  promotion par la chaîne refuse une démonstration non tenue (code 20) : une dérogation
  passe par le module 10, pas par la chaîne.
- **Le rapport** gagne une section « La version dérivée » : parent du corpus, encodage
  parent, vecteurs repris et encodés, les deux groupes, la démonstration.

**Un passage interrompu.** Deux cas, deux gestes de Max :

1. **L'encodage s'est interrompu** (ou sa clôture a été refusée) : il reste non terminé,
   et un nouveau passage s'arrête au code 50 : il demande un encodage nouveau, pas la
   reprise d'un encodage commencé. Max retire cet encodage par la commande du module 09
   (`service_embedding.retrait`, à quatre conditions : non terminé, jamais nommé au
   journal des promotions, parent d'aucun autre, cité par aucune mesure), puis relance
   le passage.
2. **La chaîne s'est arrêtée après l'étape 3** (la version et son encodage existent) :
   la préproduction se recrée, `make preprod-creer`, puis on y applique la 030 et la
   031 (installation, point 6), et le passage repart de zéro.

**Exemple réel.** Le 11 décembre 2026, la préproduction a été recréée depuis la
production du serveur : 8 critiques de libraires publiées, 30 migrations, auxquelles on
a ajouté la 030 et la 031. Deux critiques portaient un mot qui est aussi un pseudonyme de
membre. Max l'a qualifié de nom de personnage, et les deux couples sont entrés à la liste
des homonymes admis. Il a ensuite écrit trois questions de démonstration avant toute
mesure. Le passage réel a duré 54 minutes, dont environ 25 pour chacune des deux
constructions de la version (étapes 1 et 2). Résultat :

- code 0, promotion proposée ;
- corpus v3 : 56 783 documents, 77 014 fragments, l'héritage identique au v2 ;
- encodage 4 : 77 006 vecteurs repris de l'encodage 3 à l'octet près, 8 encodés ;
- équivalence : les 8 ajouts, minimum 0,99999999999952 ; 200 repris, minimum
  0,99999889 ;
- règle du v3 : 31 sur 59, 21 sur 23, 10 sur 36 ;
- démonstration : 3 sur 3, chaque critique visée au premier rang des passages de sa
  série.

Max a promu le v3. La vérification a tenu : la mesure rejouée était identique à son run,
et l'égalité de l'API avec le banc a tenu sur ce run. Il est ensuite revenu à l'encodage
3, avec l'équivalence de l'API à 69 sur 69. Puis il a promu le v3 une seconde fois, de
nouveau vérifié. Le journal de la préproduction lit depuis : 3, promotion du 4, retour au
3, promotion du 4. La production n'a pas été écrite.

## Déployer en préproduction : la promotion

```bash
export PREPROD_PGPASS_CONTENEUR=<chemin absolu de la copie du fichier de mots de passe>
make chaine-promouvoir LIVRAISON=<horodatage>_<candidat> MOTIF="…"
```

La promotion est un geste de Max, jamais de la chaîne. La commande exige un rapport commité
et poussé, d'un passage au code 0, au verdict « promotion proposée ». Elle exige aussi un
motif écrit par Max. Ce motif n'a pas de valeur par défaut et ne porte pas de guillemet droit.
Il est refusé (code 20, avant toute commande) s'il est vide, s'il porte un chevron (un texte
d'exemple, `<…>`) ou s'il compte moins de dix caractères sans ses blancs. Le retour arrière
applique le même contrôle.
La commande le complète par le rapport et son commit. Puis, dans l'ordre :

1. avant toute écriture, les préalables : rapport commité et poussé, verdict, la
   vérification connue pour l'encodage (sinon, refus, code 20), la démonstration du
   rapport tenue s'il en porte une, mots de passe, pile arrêtée, et l'image de
   préproduction présente et égale à celle du rapport (une autre empreinte : refus, rien
   n'est écrit) ;
2. une ligne `promu` au journal des promotions de la préproduction (en ajout seul), avec
   la règle du rapport (`--regle`, quand ce n'est pas celle du v2), puis l'instance du
   service d'embedding du module 09 arrêtée ;
3. l'API de préproduction levée avec cette image, sur le port 8011 ; `/v1/sante` doit
   répondre 200 et `/v1/info` désigner l'encodage promu ; puis l'API arrêtée ;
4. la vérification (étape 10) : pour l'encodage 3, l'équivalence de l'API avec le banc,
   69 questions sur 69. Elle joue le code du module 11 contre la base de préproduction et
   l'instance du module 09, pas le conteneur qui vient d'être arrêté. Pour un autre
   encodage, la mesure de son rapport de livraison rejouée sur lui, identique à son run ;
   pour une version dérivée, sur l'instance levée par l'image processeur, puis, sur la
   même instance, l'égalité de l'API avec le banc, avec le run du rapport
   (`API_MODELE_EGALITE_RUN`) : la pièce de ce run doit désigner l'encodage, le corpus et
   la mesure servis. Un rejeu non identique arrête avant l'égalité ; une égalité non
   tenue rend 70.

Exemple réel : le 7 novembre 2026 à 13:07 UTC, Max a promu l'encodage 3 en préproduction,
d'après le rapport de la requalification ; `/v1/info` désignait l'encodage 3, et
l'équivalence de l'API a tenu, 69 sur 69 (code 0). Ce jour-là, l'image avait encore été
construite sous l'étiquette de la production : l'image de la production a dû être
reconstruite (mêmes couches, autre empreinte). C'est ce qui a conduit au nom propre à la
préproduction.

## Revenir en arrière

```bash
export PREPROD_PGPASS_CONTENEUR=<chemin absolu de la copie du fichier de mots de passe>
make chaine-revenir MOTIF="…"
```

Le retour arrière est un geste de Max. Avant toute écriture, il lit l'encodage qu'il
remettrait en service (le précédent de la décision en service) et sa vérification : le 2
et le 3 ont la leur ; un autre encodage, celle du rapport de livraison qui porte son run.
Sans encodage précédent ou sans vérification connue : refus, code 20, rien n'est écrit.
Après ses autres préalables (mots de passe, pile arrêtée, image de préproduction
présente), il écrit une ligne `retour_arriere` au journal de la préproduction, qui remet
en service l'encodage précédent ; aucun vecteur n'est effacé. Puis
l'API de préproduction est levée, `/v1/info` doit désigner l'encodage revenu, et la
vérification tourne : pour l'encodage 2, la mesure 8 rejouée contre le run `28aa0e60`,
104 métriques sur 104 ; pour l'encodage 3, l'équivalence de l'API, 69 sur 69 ; pour une
version dérivée, la mesure de son rapport rejouée, puis l'égalité de l'API avec son run.

Exemple réel : le 7 novembre 2026 à 11:58 UTC, Max a ramené la préproduction de
l'encodage 3 à l'encodage 2 ; `/v1/info` désignait l'encodage 2, la mesure 8 rejouée était
identique, 104 sur 104 (code 0, en une minute). Ce retour arrière précédait la
requalification : la règle refuse de juger l'encodage en service (code 11), il fallait donc
d'abord retirer l'encodage 3 du service. Ce jour-là, l'API a été levée avec l'image de la
production : le nom propre à la préproduction est venu après, et c'est lui qu'il faut
aujourd'hui. Le journal de la préproduction lit depuis : 2, 3, retour au 2, promotion du 3
(`make chaine-etat`). La base de production n'a pas bougé.

**Un défaut corrigé** (décembre 2026). Le retour arrière écrivait sa ligne au journal
avant de constater qu'il ne savait pas vérifier l'encodage remis en service : la
préproduction changeait d'encodage, l'API était redéployée, puis la commande
s'arrêtait sans vérification (code 70).
Il refuse désormais avant toute écriture (code 20), comme la promotion.

## Les codes de sortie, et que faire

| Code | Nom | Sens | Que faire |
|---|---|---|---|
| 0 | `PROMOTION_PROPOSEE` | toutes les étapes tenues, règle tenue | commiter le rapport ; Max lit, et promeut ou non |
| 10 | `REFUS_REGLE` | la règle n'est pas tenue | commiter le rapport ; aucune promotion : le rapport nomme les conditions qui manquent |
| 11 | `PAS_DE_VERDICT` | la règle refuse de juger (encodage en service, autre corpus) | changer l'état de départ (retour arrière en préproduction) ou le candidat |
| 20 | `PREREQUIS` | un préalable manque | lire le motif : cible, dossier, arbre, candidat et fichiers de sa version, pile, instance, état de départ, mot de passe, image de préproduction ; pour une version dérivée, migrations, encodage parent, image processeur ; pour un geste de Max, le motif, la vérification ou la démonstration |
| 21 | `CANDIDAT_INVALIDE` | le candidat ne suit pas son schéma, ou sa version n'est pas admise | corriger le fichier, le commiter |
| 30 | `DONNEES` | le test des données a échoué | ne pas passer outre : lire le rapport du module 05 |
| 40 | `CONSTRUCTION` | la construction du corpus a échoué | lire le rapport du module 05 |
| 50 | `ENCODAGE` | l'encodage a échoué, ou n'a rien créé | lire le bilan de l'encodeur (dossier de travail du passage) |
| 60 | `TEST_MODELE` | équivalence de l'encodage sous 0,99 | ne pas mesurer : comparer l'instance au registre |
| 70 | `MESURE` | la mesure a échoué, ou le rejeu n'est pas identique | lire la sortie de la mesure ; un rejeu différent est un résultat à comprendre |
| 80 | `PACKAGING` | l'image, ou l'API de préproduction, a échoué | lire la sortie de Docker Compose |
| 90 | `INTERNE` | erreur inattendue de la chaîne | lire le motif ; c'est un défaut de la chaîne |

Un refus de la règle n'est pas une panne : toutes les étapes ont tourné, la dernière a dit
non.

### Un exemple réel : le refus de BGE-M3

Le candidat `refus_bgem3_v2` a fait encoder le corpus v2 par BGE-M3, l'autre modèle du
banc. L'encodage 4 compte 77 006 vecteurs, calculés en 2 254 s, en préproduction. Le test
d'équivalence a tenu (cosinus minimal 0,99999155). La mesure a rendu 23 questions sur 59 au
global, et 17 sur 23 en reconnaissance. La règle a dit non : `global 23 < 31`,
`reconnaissance 17 < 20`. Code 10 : pas d'image, pas de promotion proposée, et un rapport
qui nomme les deux conditions manquantes. Ce qu'il fallait faire : commiter le rapport, et
rien d'autre. Voir le
[rapport de livraison du refus de BGE-M3, le 7 novembre 2026](livraisons/20261107T015815Z_refus_bgem3_v2.md) ;
il est antérieur au format lisible décrit plus haut (nombres bruts, pas de ligne pour
l'étape 7).

## Mettre en production un futur candidat

Cette procédure est **écrite, pas implémentée** dans E3 : la production sert déjà le modèle
validé, et la chaîne refuse de la viser. Pour un futur candidat (un corpus v3, par exemple) :

1. le juger d'abord en préproduction, jusqu'au verdict et à une promotion vérifiée ;
2. une sauvegarde de la production, faite par Max et relue ;
3. la même commande sur la production, après une décision écrite de Max (aujourd'hui, la
   garde la refuse : la lever sera un changement relu de la chaîne) ;
4. l'encodage recopié de la préproduction, ou refait sur la production ;
5. l'ancienne version reste à une ligne de journal : une fois la garde levée pour la
   production (point 3), `make chaine-revenir` la remet en service, sans effacer de
   vecteur.

Pourquoi pas maintenant : le v3 est jugé et promu en préproduction (décembre 2026), mais
sa mise en production est une étape à part, décidée par Max ; et la séparation des
machines (préproduction et production sur deux serveurs) est prévue en E4.

## Les rôles et les secrets

Chaque étape qui écrit le fait **en préproduction, sous le rôle `postgres`** : la
construction d'une version (module 05), l'encodeur (module 09 : l'encodage et ses
vecteurs), le banc (module 10 : `eval_runs`, `eval_mesures`), le journal des
promotions (module 10). Le contrôle de démonstration n'écrit rien (session en lecture
seule). Le retrait d'un encodage non terminé (module 09) est un geste de Max, hors de
la chaîne. Les lectures de contrôle se font
sous `verif_lecture`, en lecture seule ; la vérification de l'API sous `modele_api`. MLflow
écrit dans son magasin local (`10_mesures_recherche/mlflow/`), expérience
`E3-chaine-preprod`. Un rôle limité à l'insertion dans `eval_runs` et `eval_mesures` est
prévu (dette, migration 027).

Aucun secret n'entre dans un rapport : un test le vérifie, et les extraits de sortie d'une
étape arrêtée sont masqués (mots de passe, formes de clés, pseudonymes). Un candidat n'a pas
de clé pour en porter : son schéma est fermé.

Les mots de passe des rôles sont dans `~/.pgpass`. Celui de l'API de préproduction est dans
une copie à part du fichier du conteneur, désignée par `PREPROD_PGPASS_CONTENEUR`. La chaîne
n'ouvre jamais ces fichiers : elle vérifie leur effet par une connexion. La clé de l'API est
lue par `chaine-promouvoir` et `chaine-revenir` dans le `.env` du module 11 ; elle n'est
jamais affichée ni écrite.

## Limites

- Le déclenchement est manuel, par choix (voir les déclencheurs).
- La préproduction est une base du poste. La production du serveur n'est que lue, pour la
  copie, par un alias SSH du poste et une ligne du `~/.pgpass` du serveur : sans eux, la
  copie refuse, et rien n'est supprimé.
- Une seule instance d'embedding à la fois sur la carte : la pile du monitorage est arrêtée
  pendant un passage.
- Pas de registre d'images distant : l'image de l'API est locale, et son empreinte fait foi.
  Une construction reprise du cache peut changer d'empreinte sans changer de contenu (mêmes
  couches) : le rapport dit ce qui sort du cache.
- Chaque version a sa règle, écrite avant sa mesure : celle du v2 (10 octobre 2026),
  réutilisée ; celle du v3 (10 décembre 2026).
- Les deux passages réels (le refus de BGE-M3, la requalification), faits pendant
  l'étape 6 d'E3, ont été lancés pour démontrer la chaîne, pas parce qu'une règle avait
  changé.
- La vérification a deux références écrites : le 3 (équivalence de l'API, contre le run
  `a3b7f0e0`) et le 2 (mesure 8 rejouée, contre le run `28aa0e60`). Un autre encodage
  se vérifie par la mesure de son rapport de livraison, rejouée ; sans rapport qui la
  porte, promouvoir ou ramener cet encodage est refusé, avant toute écriture.
- L'égalité de l'API d'une version dérivée se joue sur le run de son rapport : elle lit
  la pièce de ce run dans le magasin MLflow du poste.
- Dans la requalification, l'encodage est sauté par conception : le candidat réutilise
  l'encodage 3. L'encodage a tourné pour de vrai dans le passage de BGE-M3.
- La mise en production d'un candidat n'est pas faite par la chaîne (voir
  [la procédure écrite](#mettre-en-production-un-futur-candidat)).
