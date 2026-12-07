# 15_livraison — la livraison continue

`livrer` construit les images de la pile **à une étiquette**, les déploie sur une
**cible** (`staging` ou `production`), vérifie la **santé** de ce qui tourne, écrit un
**journal de déploiement** versionné, et sait **revenir en arrière** vers une étiquette
précédente. Une seule commande, paramétrée par sa cible et par son **hôte** : `poste`
(le défaut) ou `serveur`, le mode processeur (« Le profil d'hôte »).

```bash
make livrer ACTION=construire                      # RECONSTRUIRE=1, A_BLANC=1
make livrer ACTION=deployer CIBLE=staging          # A_BLANC=1 : ce qui serait fait
make livrer ACTION=deployer CIBLE=staging HOTE=serveur   # le profil d'hôte du serveur
make livrer ACTION=sante    CIBLE=production       # ETIQUETTE=… : la référence jugée
make livrer ACTION=retour   CIBLE=production VERS=chaine-livraison MOTIF="…"
make livrer ACTION=arreter  CIBLE=staging
make livrer-etat                                   # les deux cibles : en marche ; arrêtée et retirée ;
                                                   # arrêtée, non retirée (le geste qui la retire)
```

Codes de sortie : `0` fait et vert ; `1` déployé mais un contrôle de santé manque ; `20`
un préalable manque ; `40` une construction échoue ; `80` la pile ne se lève pas ou ne
répond pas ; `90` erreur inattendue, ou un journal qui porterait un secret.

## Le chemin d'un commit jusqu'à la production

| # | Étape | Commande ou geste | Preuve laissée |
|---|---|---|---|
| 1 | Un commit sur une branche `feature/…` | `git commit` ; les hooks `.githooks/` refusent auteur, mention, fichier exclu, clé | l'historique de la branche |
| 2 | Une demande vers `develop` | `gh pr create` ; la chaîne `verify` joue une tâche par module et la tâche `statique` | les contrôles de la demande sur GitHub |
| 3 | La fusion vers `develop` | par le mainteneur, dans l'interface (branches protégées, aucune exemption) | le commit de fusion |
| 4 | La livraison vers `main` | demande `develop → main`, après les vérifications que demande ce qu'elle change (`CONTRIBUTING.md`) : du code servi, le harnais ou la base → pile arrêtée par `ACTION=arreter`, `make verify-poste`, `make verify-mutations`, sauvegarde ; sinon `make verify` et la chaîne verte ; fusion par le mainteneur ; **étiquette annotée** poussée dans les deux cas | l'étiquette, `main` et `develop` alignées ; le journal de l'arrêt, s'il y en a un |
| 5 | Le staging | depuis `main` à l'étiquette : `make livrer ACTION=construire`, puis `ACTION=deployer CIBLE=staging` ; vérification par l'interface ; `ACTION=arreter CIBLE=staging` | `journal/<horodatage>_staging_<étiquette>.md` |
| 6 | La production | les migrations en attente, appliquées par le mainteneur après sa sauvegarde (`database/README.md`) ; `make livrer ACTION=deployer CIBLE=production` | `journal/<horodatage>_production_<étiquette>.md`, et Grafana |

**Construire** exige un arbre propre, sur `main`, exactement à une étiquette annotée
(`git describe --exact-match`). **L'arbre doit être propre, les journaux exceptés : ils
sont ce que la commande écrit** — `git status --porcelain` est jugé hors de
`15_livraison/journal/` (journaux non suivis et `index.md` modifié admis là, et là
seulement) ; tout autre écart refuse, et le refus nomme le premier fichier en cause. Les
journaux ne participent à aucune image ni à aucun Compose : ce que l'étiquette décrit
reste ce qui tourne. Les versions viennent des `pyproject.toml` de l'étiquette
(02, 11, 12), et le Compose de l'étiquette doit désigner les mêmes. **Une étiquette = une
construction** : chaque image est construite sous une étiquette provisoire
(`<version>-candidat`), puis son empreinte est comparée à celle de l'étiquette d'image
existante. Si elles sont égales, rien ne change ; si elle est absente, l'image est
étiquetée ; si elles diffèrent, **refus avant toute réécriture**, sauf `RECONSTRUIRE=1`.
La réécriture est alors notée avec l'ancienne empreinte, et le journal du déploiement
suivant la reprend.

**Dette — constructions reproductibles.** Deux constructions de la même étiquette
donnent deux empreintes (horodatages des couches) : toute construction d'une étiquette
d'image déjà présente refuse, et `RECONSTRUIRE=1` est de règle, journalisé avec
l'ancienne et la nouvelle empreinte. La règle « une étiquette = une construction » est
donc tenue **par le journal**, pas par l'empreinte. La rendre vraie par l'empreinte
demande des images reproductibles (`SOURCE_DATE_EPOCH`, couches sans horodatage) :
étape du serveur privé virtuel.

**Déployer** vérifie d'abord, sans rien écrire :

- l'étiquette ;
- les images présentes ;
- **l'autre cible arrêtée** ;
- les fichiers d'environnement présents (jamais ouverts) ;
- pour une cible avec monitorage, **les deux fichiers que monte la sonde du 13**
  (0.2.0) : `09_service_embedding/mesures/equivalence/encodage_3.json` et le journal de
  la sonde (`MONITORAGE_JOURNAL_SONDE` du fichier de cible, relatif à `11_api_modele/`,
  sinon le défaut du 13). Des fichiers, ni absents ni dossiers : absent, Docker créerait
  un dossier à sa place, sans erreur. Ils ne sont pas ouverts ;
- **zéro migration en attente** sur la base de la cible : `livrer` ne migre jamais.

Puis il lance `docker compose … up -d --no-build`, attend `/sante` (180 s : l'API charge
le corpus), vérifie la santé et écrit le journal. **Une santé rouge n'arrête pas la
pile** : on la regarde. Le code de sortie vaut 1, le journal porte le verdict, et la suite
est un retour arrière proposé au mainteneur.

**La santé** (`ACTION=sante`) donne une ligne par contrôle, et le code 1 si l'un manque :

- les images servies, une par service, à la version de l'étiquette ;
- l'image servie du service d'embedding (0.2.0) : la dernière valeur des fichiers
  Compose de la cible, à l'étiquette (l'image processeur avec l'hôte `serveur`) ;
  comparée sur `dépôt:étiquette`, et sur l'empreinte si l'image lue en porte une
  (`docker ps` la montre sans) ;
- **la politique de redémarrage** de chaque conteneur du projet (0.2.0) : `no` sur le
  poste, `unless-stopped` sur le serveur ; un seul contrôle, qui nomme les services en
  écart. C'est lui qui prouve que le fichier d'hôte s'applique. Les valeurs attendues se
  lisent dans les fichiers Compose, en texte, jamais par `docker compose config` (sa
  sortie porte les clés en clair) ;
- `/sante` de l'application : version, API, base, catalogue, `cles_api` (`deux` en
  production ; `une` admise en staging), profil actif ;
- `/health` du catalogue : base, `normalisation` égale à `fonction` ;
- `/v1/sante` et `/v1/info` de l'API, lus **dans son conteneur** (l'API n'est pas
  publiée) : la clé reste dans le conteneur, `livrer` ne reçoit que quatre champs ;
- l'encodage servi, égal à l'encodage en service de la base ;
- `migrate.py status` : 0 en attente ;
- en production, toutes les cibles de Prometheus `up`, **sur un relevé postérieur au
  lever**.

**Prometheus juge sur un relevé postérieur au lever.** Juste après un `up`,
`/api/v1/targets` porte encore, un temps, le relevé d'avant — celui du conteneur quitté,
`down` comme `up`. Après un déploiement ou un retour, une cible n'est donc jugée que sur un
relevé commencé après l'instant où `/sante` a répondu (`lastScrape`, heure murale UTC) ;
tant qu'il en manque un, la santé relit `/api/v1/targets`. La borne de cette attente se
dérive de Prometheus, elle ne se recopie pas : le plus grand `scrapeInterval +
scrapeTimeout` de ses cibles, plus une marge de 5 s (aujourd'hui 15 + 10 + 5 s) ; sans ces
champs, l'intervalle écrit dans `13_monitorage/prometheus/prometheus.yml` à l'étiquette ;
sinon, la santé juge sans attendre et le dit. Une cible `down` sur un relevé postérieur est
un manque réel ; une cible sans relevé postérieur à la borne est « non relevée depuis le
lever ». `livrer sante`, seul, n'a pas d'instant de référence : une lecture.

**La référence de `livrer sante`** est ce qui a été déployé, pas l'arbre de travail :
l'étiquette du **dernier journal de la cible**, quel que soit son verdict — après un retour
arrière, l'étiquette visée. `ETIQUETTE=…` (`--etiquette`) l'impose ; sans journal pour la
cible, l'étiquette de HEAD ; sans l'une ni l'autre, refus (code 20) qui demande
`--etiquette`. L'étiquette retenue doit être annotée et connue. La dernière ligne dit la
référence et d'où elle vient :

```text
Santé production (e4-livraison-journal — dernier journal de la cible) : verte.
```

Les deux autres provenances : `— demandée`, `— étiquette de HEAD, aucun journal pour la
cible`.

## Revenir en arrière

```bash
make livrer ACTION=retour CIBLE=production VERS=chaine-livraison MOTIF="…"
make livrer ACTION=deployer CIBLE=production     # puis le retour à l'étiquette courante
```

- **Quand** : une santé rouge après un déploiement, ou une régression vue en production
  — sur décision du mainteneur, jamais d'office.
- **Comment** : la cible est arrêtée, puis relevée avec **les fichiers Compose et les
  images de l'étiquette visée**. Les fichiers sont lus par `git show` dans un dossier
  temporaire ; les chemins relatifs restent ceux du dépôt, par `--project-directory`. Une
  image absente du poste est construite depuis un arbre de travail temporaire à cette
  étiquette, retiré ensuite, et c'est journalisé. La santé est jugée **aux versions de
  l'étiquette visée** : pour `chaine-livraison`, l'API 1.4.0 et l'application 0.1.0, sans
  catalogue ni comptes.
- **Sur le serveur**, le retour garde l'hôte : les fichiers de l'hôte `serveur` sont
  lus à l'étiquette visée, comme les autres. Un retour vers une étiquette **antérieure au
  profil d'hôte** (sans `15_livraison/hotes/serveur.compose.yaml`) est donc refusé
  (code 20), avant tout arrêt, et le refus nomme le fichier absent à l'étiquette.
- **Ce qui ne revient pas** : les migrations de la base. Il n'y a pas de `down` : une
  migration se corrige en avant, ou la base se restaure depuis une sauvegarde, sur
  décision humaine. Le journal du retour le dit, avec le nombre de migrations appliquées.
  Les migrations d'E4 sont additives : la version précédente fonctionne sur la base
  migrée.
- **Images de l'oral d'E3** : `api-modele:1.4.0` et `application-conseiller:0.1.0`.
  `livrer` ne supprime jamais une image ; il ne retire que ses étiquettes provisoires
  `…-candidat` (tests : la construction, et l'enchaînement déployer, arrêter, revenir,
  redéployer).
- **Joué en production le 2026-11-11**, le mainteneur présent : le retour vers
  `chaine-livraison` en **42 s** (l'application d'E3 de nouveau sur 8020, la base restée
  à 30 migrations), puis le redéploiement d'`e4-livraison-1` en **23 s** ; comptes,
  critiques et coûts intacts. Les deux journaux sont dans `journal/`.

## Les deux cibles sur un poste

| | `staging` | `production` |
|---|---|---|
| Projet Compose | `senpai-staging` | `api-modele` (la pile du monitorage) |
| Base | `apimanga_preprod` | `apimanga` |
| Fichiers Compose | 11 + 12 + 13 (depuis la 0.1.3) | 11 + 12 + 13 |
| Application, catalogue | `127.0.0.1:8021`, `127.0.0.1:8001` | `127.0.0.1:8020`, `127.0.0.1:8000` |
| Prometheus, Grafana | `127.0.0.1:9090`, `127.0.0.1:3000` — les mêmes ; données de Prometheus dans un volume du projet, propres au staging | `127.0.0.1:9090`, `127.0.0.1:3000` |
| Objet des alertes | `[preproduction] …` | `[production] …` |
| Sonde du 13 | ne lit pas la base ; journal à `/dev/null` | lit la mesure de la promotion si configurée ; journal `09_service_embedding/mesures/equivalence/journal_sonde.jsonl` |
| Clé de session | `12_application/.env.staging` (exigé) | `12_application/.env` |
| Fichier de mots de passe de l'API | `PREPROD_PGPASS_CONTENEUR` (celui de la chaîne) | celui du module 11 |

**Une cible à la fois** : les deux partagent la carte graphique, le conteneur
`tei-api-modele` (nom fixe), les sous-réseaux fixes qu'admet `pg_hba.conf` et, depuis que le
monitorage est levé dans les deux, les ports de Prometheus et de Grafana. Déployer l'une est
refusé tant que l'autre tourne — **et tant qu'elle a encore des conteneurs, même arrêtés, ou
des réseaux** (0.1.3) : leurs sous-réseaux sont les mêmes. C'est une limite du poste ; sur le
serveur, deux machines.

**Le geste du matin.** Le poste s'éteint la nuit : la production s'arrête avec lui et ne
repart pas seule, et ses conteneurs restent, arrêtés, avec leurs réseaux. Avant de lever le
staging, la retirer : `make livrer ACTION=arreter CIBLE=production` (un `down` : conteneurs
et réseaux retirés, comptés au dernier journal de la production) ; `deployer` le demande
sinon, et nomme ce geste. Pour relever la production, `ACTION=deployer` depuis `main` à
l'étiquette.

**Le fichier de cible** (`cibles/<nom>.env`) ne porte que ce qui diffère : nom de projet,
base (dans `DB_NAME` et dans les DSN des conteneurs, sans mot de passe), ports,
environnement de l'application, monitorage ; en staging, aucun contrôle des modèles au
démarrage (`API_MODELE_VERIFIER_MODELES=false`, comme le 13 en production), et la sonde du
13 tenue à l'écart de la production (`MONITORAGE_LECTURE_BASE=0`, `MONITORAGE_DSN_LECTURE`
vide, `MONITORAGE_JOURNAL_SONDE=/dev/null` ; variables facultatives, la production ne les
pose pas, les défauts du 13 valent). Il est passé **en dernier** à `docker compose
--env-file`, après ceux des modules (11, 12, 02 ; 13 s'il existe) et
`12_application/.env.<cible>` s'il existe. **Aucun secret** :
un test y cherche les noms de secrets des fichiers d'exemple des modules, et les motifs du
hook y sont rejoués.

**Ce que le fichier de cible ne peut pas surcharger** : le contenu d'un fichier de mots de
passe monté. Le staging passe donc le chemin du fichier de la préproduction par
l'environnement du processus (`API_MODELE_PGPASS`, depuis `PREPROD_PGPASS_CONTENEUR`).
Celui de l'application (`12_application/.pgpass.conteneur`) porte une ligne par base.

Les variables de l'application, telles que `12_application/src/application/config.py`
les lit — la liste contre laquelle relire les fichiers d'exemple :
`APPLICATION_CLE_API`, `APPLICATION_CLE_API_COMPTES`, `APPLICATION_ENVIRONNEMENT`,
`APPLICATION_BASE_DSN`, `APPLICATION_CLE_SESSION`, `APPLICATION_CLE_CATALOGUE`,
`CATALOGUE_ADRESSE`, `API_MODELE_ADRESSE`, `APPLICATION_ECOUTE`,
`APPLICATION_METRIQUES_RESEAUX`. Le Compose lit en plus : `APPLICATION_PORT_PUBLIE`,
`CATALOGUE_PORT_PUBLIE`, `APPLICATION_BASE_DSN_CONTENEUR`, `APPLICATION_PGPASS`,
`CATALOGUE_PGPASS`.

## Le profil d'hôte (0.2.0)

**La cible dit quoi déployer** (`staging`, `production`) ; **l'hôte dit sur quel
matériel**. Les fichiers de cible sont communs au poste et au serveur ; ce qui tient au
matériel vit dans un profil d'hôte **versionné** — ce que l'étiquette décrit reste ce qui
tourne.

| Hôte | Fichiers ajoutés, après les Compose des modules 11, 12 et 13 | Ce qui change |
|---|---|---|
| `poste` (défaut) | aucun | rien : la commande Compose est celle d'avant le profil d'hôte, à l'octet près |
| `serveur` | `11_api_modele/compose.cpu.yml`, puis `15_livraison/hotes/serveur.compose.yaml` | le service d'embedding en image processeur, sans réservation de carte (README du 11) ; les 8 services de la pile en `restart: unless-stopped` |

Avec l'hôte `serveur`, la commande porte **cinq fichiers `-f`, dans cet ordre** — pour
Compose, le dernier l'emporte :

1. `11_api_modele/docker-compose.yml` ;
2. `12_application/compose.yaml` ;
3. `13_monitorage/compose.yaml` ;
4. `11_api_modele/compose.cpu.yml` ;
5. `15_livraison/hotes/serveur.compose.yaml`.

Les fichiers d'hôte viennent **après** ceux du 12 et du 13 : placée avant, une surcharge
de leurs services n'aurait aucun effet. Le fichier du serveur ne porte que la politique
de redémarrage — ni image, ni variable, ni port, ni volume.

- **Le choix de l'hôte** : `HOTE=serveur` (`--hote serveur`) sur `deployer`, `sante`,
  `retour`, `arreter` et `etat` (`make livrer-etat HOTE=serveur` aussi, depuis la 0.2.1) ;
  sinon la variable d'environnement `LIVRER_HOTE` ; sinon `poste`. `construire` n'a pas
  d'hôte (les images construites sont les mêmes) : `HOTE=` y est ignoré (0.2.1 ; en
  0.2.0, `argparse` le refusait). La valeur est jugée par `livrer` lui-même, quelle que soit sa provenance : un
  hôte inconnu est refusé (code 20), et le refus nomme les hôtes admis.
- **Le monitorage est exigé** avec l'hôte `serveur` (refus, code 20, sinon) : le fichier
  d'hôte nomme les services du 13, que Compose ne trouverait pas. Un test relit les trois
  Compose du dépôt : le fichier d'hôte doit nommer exactement leurs 8 services — un
  service ajouté à un module sans l'être là fait rougir le test.
- **L'autre cible** est lue avec le même hôte (« une cible à la fois »).
- **La santé** juge l'image d'embedding et la politique de redémarrage (« La santé ») :
  sur le serveur, l'image processeur et `unless-stopped` ; sur le poste, l'image de la
  carte et `no`.
- **Le journal** porte une ligne « Hôte », après « Cible » : `poste`, ou `serveur` et
  ses deux fichiers. Les journaux d'avant la 0.2.0 ne sont pas réécrits.
- **Essayer l'hôte `serveur` sur le poste** : `make livrer ACTION=arreter CIBLE=…
  HOTE=serveur` est **obligatoire** après l'essai. Sinon `unless-stopped` relance la pile
  au démarrage du poste — et la santé du poste, ensuite, est rouge sur la politique de
  redémarrage.

Les règles `app-compose` et `monitorage` du `Makefile` ne passent pas par `livrer` : elles
nomment leurs fichiers par `-f`, sans profil d'hôte, et restent en mode carte graphique.

## La cible serveur — procédure écrite, non jouée

La même commande, **lancée sur le serveur**, depuis un clone du dépôt à l'étiquette,
avec l'hôte `serveur` (`HOTE=serveur`, ou `LIVRER_HOTE=serveur` dans l'environnement de
la session). Jamais depuis le poste vers un démon distant : la santé interroge
`127.0.0.1`, `psql` et `migrate.py` visent `localhost`, et les montages des Compose
seraient cherchés sur la machine distante. Ce qui change :

1. **Les fichiers d'environnement** des modules sont ceux du serveur, créés sur lui à
   partir des fichiers d'exemple, avec ses propres clés. Rien ne passe par le dépôt.
2. **Les fichiers de mots de passe** des conteneurs (API, catalogue, application) visent
   le PostgreSQL du serveur. `pg_hba.conf` y admet les trois sous-réseaux fixes, rôle par
   rôle et base par base.
3. **Les ports** restent publiés sur `127.0.0.1` ; un proxy inverse TLS (Caddy ou nginx)
   publie l'application seule en HTTPS, et Grafana derrière une authentification.
4. **Deux machines** (physiques ou virtuelles) pour staging et production : la limite
   « une cible à la fois » disparaît, chaque fichier de cible garde ses ports.
5. **Le mode processeur et le redémarrage** : l'hôte `serveur` (« Le profil d'hôte »).
   Le réglage `COMPOSE_FILE` du module 11 ne vaut pas pour `livrer`, qui nomme ses
   fichiers par `-f`.

Le choix de l'hébergeur (un serveur privé virtuel, prévu en janvier) est hors de ce
module.

## Le journal

`journal/<horodatage UTC>_<cible>_<étiquette>.md`, un fichier par déploiement ou retour,
et `journal/index.md` (une ligne chacun). Un arrêt s'ajoute au dernier journal de la
cible. Chaque journal porte :

- qui (l'utilisateur du poste) et quand ;
- l'étiquette et son commit ;
- les images et leurs **empreintes** (et une réécriture, avec l'ancienne) ;
- l'état des migrations avant et après ;
- le tableau de santé, et l'attente d'un relevé de Prometheus postérieur au lever ;
- deux durées : **« Pile prête »**, du lancement des commandes Compose à `/sante` 200, et
  **« Durée »**, le geste entier, santé et attente de Prometheus comprises (les durées des
  journaux d'avant la 0.1.2 — 37 s, 42 s, 23 s — sont des « Durée ») ;
- les appels facturés comptés par l'API, avant et après. **Après un lever, le compteur ne
  vient que du conteneur levé** : `/metrics` lu dans son conteneur (hors production) ; en
  production, où `/metrics` n'admet que le réseau de collecte (404 dans le conteneur), la
  valeur de Prometheus n'est acceptée que si l'API y a un relevé réussi postérieur au lever
  — sinon « non relevé », jamais un chiffre de l'ancien conteneur. Si la pile n'a jamais
  répondu, l'instant de référence est la fin des commandes Compose ;
- pour un retour : le motif, ce qui a été quitté, et la phrase sur les migrations.

**Les étiquettes de livraison d'E4.** `e4-livraison` est la première étiquette de
livraison, module 15 en 0.1.0 : le staging ne s'y est pas levé, et le premier journal
rendait l'arbre « sale » pour le geste suivant (le journal dans l'arbre, la propreté
exigée). `e4-livraison-1` porte le correctif 0.1.1 ; c'est l'étiquette de la production.
Une étiquette ne se déplace pas : `e4-livraison` reste, l'histoire se lit.

**Versionné**, parce que c'est la preuve d'un déploiement effectif : on le relit dans
l'historique, on le commite après le déploiement. **Aucun secret, aucune adresse autre
que `127.0.0.1`** : avant d'écrire, `livrer` relit le texte avec les motifs du hook
lui-même (`.githooks/cles-fournisseurs`, `.githooks/controler-texte`). Un motif trouvé, et
le journal n'est pas écrit.

## Limites connues

- **`main` doit être à une étiquette pour déployer.** Les journaux commités après une
  livraison avancent `main` au-delà de l'étiquette : un nouveau déploiement demande une
  étiquette annotée sur ce commit.

**Corrigé en 0.1.2.** Les cinq journaux de production « santé rouge » — quatre le
2026-11-11 (trois déploiements, un retour arrière), un le 2026-11-12 — le sont sur le seul
contrôle « cibles up » : la santé lisait Prometheus avant son relevé suivant, pour une pile
saine au relevé d'après (le 12, `livrer sante` rejoué 30 s plus tard : vert). La 0.1.2 juge sur un relevé postérieur au lever (« La santé »),
prend pour référence de `livrer sante` le dernier journal de la cible, et ne prend plus le
compteur « après » du conteneur quitté. **La preuve réelle sera le premier déploiement de
production en 0.1.2**, à la livraison `e5-monitorage`. Les journaux écrits ne se réécrivent
pas.

## Vérifier

```bash
make verify MODULE=15    # Ruff, tests sur doubles, Pyright strict, Bandit, pip-audit
```

Les tests remplacent `git`, `docker`, Compose, `psql`, `uv` et le bouclage par des doubles.
Aucune commande réelle ne tourne, sauf la relecture par le hook, jouée dans un dépôt
jetable — et `git`, réel, dans `tests/test_arbre_reel.py` : un outil qui écrit dans
l'arbre se teste sur un dépôt réel, deux gestes à la suite. Les doublures reprennent ce que
le poste rend réellement : `/api/v1/targets` et `/api/v1/query` de Prometheus dans la forme
relevée le 2026-11-12, `/metrics` à 404 dans le conteneur de l'API en production,
l'image d'embedding de `docker ps` sans empreinte. Le fichier d'hôte et les valeurs
attendues de la santé sont aussi relus sur les vrais fichiers du dépôt
(`tests/test_arbre_reel.py`), `!reset` de `compose.cpu.yml` compris. Mutations
`E4V-01` à `E4V-06`, `E5V-01` à `E5V-05`, `SRV-01` à `SRV-05`
(`verification/mutations/`) :

- la santé qui passerait avec un service manquant ;
- `construire` sur un arbre sale ;
- `deployer` qui ignorerait l'autre cible ;
- un journal sans empreintes ;
- un retour qui toucherait aux migrations ;
- le filtre des journaux qui admettrait tout fichier de l'arbre ;
- la santé qui jugerait une cible de Prometheus sans relevé postérieur au lever ;
- une cible `down` sur un relevé postérieur qui passerait pour tenue ;
- `livrer sante` qui ignorerait le dernier journal et jugerait à l'étiquette de HEAD ;
- le compteur « après » qui accepterait une valeur de Prometheus sans relevé postérieur
  de l'API ;
- `deployer` qui lèverait une cible alors que l'autre a encore des conteneurs arrêtés
  ou des réseaux ;
- l'hôte `serveur` sans `compose.cpu.yml` ;
- les fichiers d'hôte placés avant ceux du 12 et du 13 ;
- la santé sans le contrôle de l'image d'embedding ;
- la santé sans le contrôle de la politique de redémarrage ;
- un hôte inconnu pris pour le poste, sans le dire.
