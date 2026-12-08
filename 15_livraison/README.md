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
(02, 11, 12 et, depuis la 0.5.0, 13 pour l'image de la sonde), et le Compose de
l'étiquette doit désigner les mêmes. Seule exception : aux étiquettes d'avant, le Compose
du 13 désignait `monitorage-sonde:0.1.0` (son `historique`) ; l'image y reste hors de
`livrer`, levée telle qu'elle est sur l'hôte, pour que `revenir` vers elles ne refuse pas. **Une étiquette = une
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
| `serveur` | `11_api_modele/compose.cpu.yml`, puis `15_livraison/hotes/serveur.compose.yaml` | le service d'embedding en image processeur, sans réservation de carte (README du 11) ; les 8 services de la pile en `restart: unless-stopped` ; la sonde d'équivalence toutes les 24 h, reprise à 5 min (0.5.0) |

Avec l'hôte `serveur`, la commande porte **cinq fichiers `-f`, dans cet ordre** — pour
Compose, le dernier l'emporte :

1. `11_api_modele/docker-compose.yml` ;
2. `12_application/compose.yaml` ;
3. `13_monitorage/compose.yaml` ;
4. `11_api_modele/compose.cpu.yml` ;
5. `15_livraison/hotes/serveur.compose.yaml`.

Les fichiers d'hôte viennent **après** ceux du 12 et du 13 : placée avant, une surcharge
de leurs services n'aurait aucun effet. Le fichier du serveur ne porte que la politique
de redémarrage — ni image, ni port, ni volume — et, depuis la 0.5.0, une exception : la
cadence de la sonde d'équivalence (`SONDE_PERIODE_S: "86400"`, `SONDE_REPRISE_S: "300"`).
Sur le serveur, un passage dure ≈ 3 min 10 s et rend une recherche sur deux lente ou en
503 (spec 06) : la sonde y passe au démarrage, à chaque déploiement qui recrée le service
d'embedding, puis une fois par 24 heures ; un passage bas est confirmé 5 minutes plus tard
(une confirmation, trois reprises au plus après un échec : README du 13). Le poste garde
900 s, sans reprise. Le test du fichier d'hôte refuse toute autre clé ou variable.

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

## Installer le serveur (0.3.0)

`serveur/installer_hote.sh` fait d'une machine **Ubuntu 24.04 vide** l'hôte de la pile.
Il ne porte aucun secret. Il se joue **sur le serveur, sous `sudo`**, dans la version
**commitée** :

```bash
git show <commit>:15_livraison/serveur/installer_hote.sh >installer_hote.sh
sha256sum installer_hote.sh                       # à comparer à celle du serveur
scp installer_hote.sh <serveur>:installation/
ssh <serveur> 'sha256sum installation/installer_hote.sh'
ssh <serveur> 'sudo bash installation/installer_hote.sh >installation/passage.log 2>&1; echo "code $?"'
```

Le journal est la sortie standard. Chaque ligne est horodatée en UTC et dit ce qui a été
**fait** ou trouvé **déjà** fait. La première ligne porte l'empreinte SHA-256 du script
joué, la dernière `changements : N`. Entre les deux, neuf étapes, dans cet ordre :

1. **Le système** : fuseau UTC, paquets à jour, outils de base, locale `fr_FR.UTF-8`
   générée avant PostgreSQL.
2. **L'échange** : un fichier de 2 Go, `vm.swappiness` à 10.
3. **Les journaux** : `journald` plafonné à 500 Mo ; ceux des conteneurs en `json-file`,
   trois fichiers de 10 Mo.
4. **Docker** : il vient du dépôt officiel (empreinte de la clé vérifiée), **aux
   versions du poste, retenues** (`apt-mark hold`). L'utilisateur `max` est mis dans le
   groupe `docker`.
5. **PostgreSQL 16 et pgvector 0.6.0** : paquets d'Ubuntu, pgvector retenu.
   - Le cluster `16/main` est en `fr_FR.UTF-8`, avec `TimeZone` à `Europe/Paris` comme
     sur le poste et `log_timezone` en UTC.
   - L'écoute se fait sur `localhost` et sur l'adresse de `docker0` (172.17.0.1), rien
     d'autre.
   - `pg_hba.conf` admet le bouclage. Il admet aussi une ligne par sous-réseau fixe des
     Compose : un rôle, la base `apimanga`, `scram-sha-256`.
   - Une surcharge systemd fait démarrer PostgreSQL **après Docker**, sans quoi
     l'adresse de `docker0` n'existe pas encore.
6. **Le pare-feu** :
   - `ufw` refuse toute entrée, sauf le port 22, limité.
   - Le port 5432 est admis depuis les quatre sous-réseaux du projet seulement
     (172.30.11.0/24, 172.30.2.0/24, 172.30.12.0/24, 172.30.14.0/24), vers `docker0`.
     Un conteneur qui joint `host.docker.internal` passe par la machine, donc par `ufw`.
   - Aucune règle pour 80 ni 443.
   - `fail2ban` surveille SSH.
7. **Les mises à jour de sécurité** sont automatiques, **sans redémarrage
   automatique**.
8. **`uv`** est installé pour l'utilisateur ; version, installeur et binaires sont
   vérifiés par leur empreinte.
9. **Le clone du dépôt** :
   - il est fait dans `/home/max/certification-Dev_IA`, en https, sans identifiant ;
   - `main` est posée sur l'étiquette annotée la plus récente ;
   - l'**envoi est rendu impossible**.

**Le rejouer.** Le script est idempotent : chaque étape compare avant d'écrire. Joué sur
une machine déjà installée, il rend 0 et finit par `changements : 0`.

Il s'arrête en code 1, la raison au journal, plutôt que de corriger autour, quand il
trouve :
- une distribution autre que 24.04 ;
- une clé Docker ou un binaire `uv` d'une autre empreinte ;
- une écoute de PostgreSQL autre que le bouclage que rend `localhost`, plus `docker0` ;
- un clone qui pourrait pousser ou qui n'est à aucune étiquette.

**Il ne supprime jamais un cluster qui porte une base.** Trouvé dans une autre locale,
`16/main` n'est recréé que s'il ne contient que `postgres`, `template0` et `template1`.
Le clone n'est jamais déplacé par le script : c'est un déploiement qui le met à son
étiquette.

**Ce qu'il ne fait pas** :
- aucune base, aucun rôle applicatif, aucun mot de passe ;
- aucun fichier d'environnement ni de mots de passe ;
- aucun cache du modèle, aucun fichier de la sonde, aucune image du projet ;
- aucun `livrer deployer` ;
- ni proxy, ni TLS, ni ports 80 et 443.

**La suite**, hors du script, vient en deux temps :
1. le transfert : la base `apimanga` et ses rôles, les fichiers d'environnement et de
   mots de passe, les images (« Transférer vers le serveur ») ;
2. le premier déploiement par `livrer`, sur le serveur (« La cible serveur »).

**Joué le 2026-12-07** sur le serveur, en trois passages :
- le premier s'est arrêté au contrôle d'écoute, que la version suivante corrige ;
- le deuxième a fait le reste ;
- le troisième n'a rien changé.

Après un redémarrage complet, tout est revenu seul : Docker, PostgreSQL après lui, `ufw`,
`fail2ban`, l'échange. Le port 5432 est fermé depuis Internet, et ouvert depuis un
conteneur du sous-réseau de l'API.

## Transférer vers le serveur (0.4.0)

`serveur/transferer.sh` copie vers le serveur installé ce que la pile exige et que le
dépôt ne porte pas : les images du projet, les rôles et la base `apimanga`, les fichiers
d'environnement et de mots de passe, le cache du modèle, les fichiers de la sonde. Il ne
porte aucun secret. Il se joue **sur le poste**, depuis un clone à sa version
**commitée**, une ou plusieurs étapes à la fois :

```bash
export TRANSFERT_SOURCE=<clone qui porte les fichiers hors dépôt>   # défaut : ce clone
bash 15_livraison/serveur/transferer.sh verifier temoin
bash 15_livraison/serveur/transferer.sh images publiques
bash 15_livraison/serveur/transferer.sh pgpass roles
bash 15_livraison/serveur/transferer.sh base
bash 15_livraison/serveur/transferer.sh fichiers adapter modele sonde
bash 15_livraison/serveur/transferer.sh preuve nettoyer
```

`TRANSFERT_HOTE` nomme l'hôte SSH (défaut `senpai`). `TRANSFERT_SSH_CONTROLE` nomme la
socket d'une connexion maîtresse déjà ouverte ; sans elle, le script ouvre la sienne et
la ferme. Dans les deux cas, **une seule connexion SSH**, multiplexée.

| Étape | Ce qu'elle fait |
|---|---|
| `verifier` | rien ne tourne au poste ; au serveur, ni la base ni un rôle retenu, aucun conteneur ; les Compose du clone du serveur sont ceux de cet arbre |
| `temoin` | les empreintes de `verification/etat_apimanga.tsv`, jouées sur la base du poste |
| `images` | les images que les Compose construisent : `docker save` vers `docker load`, un seul flux, sans fichier ; empreintes égales des deux côtés |
| `publiques` | les images publiques des Compose, tirées au serveur par leur empreinte (mode processeur) |
| `pgpass` | `~/.pgpass` du serveur : les seules entrées de `postgres` et de `verif_lecture` sur `localhost`, mode 600 |
| `roles` | les neuf rôles retenus, filtrés de `pg_dumpall --roles-only`, chargés dans une seule transaction |
| `base` | `pg_dump -Fc` en flux (empreinte calculée en route, relue à l'arrivée), `createdb` depuis `template0`, `pg_restore --exit-on-error`, `ANALYZE`, puis les droits, réglages, limite et commentaire de la base, lus sur le poste |
| `fichiers` | les fichiers d'environnement et de mots de passe des Compose, modes conservés |
| `adapter` | `HOTE_UID` et `HOTE_GID` du serveur, par leur nom |
| `modele` | la seule révision du modèle épinglée par le module 09 |
| `sonde` | l'échantillon de la sonde ; son journal, créé vide |
| `preuve` | la base du serveur contre celle du poste |
| `nettoyer` | le dump supprimé du serveur |

**Ses refus.** Il s'arrête en code 1, la raison au journal, quand :
- la production ou le staging du poste tourne, ou qu'une autre session est ouverte sur
  `apimanga` ;
- la base ou un rôle retenu existe déjà au serveur. **Il ne supprime jamais une base ni
  un rôle** ;
- une empreinte d'image, de dump ou de fichier diffère à l'arrivée ;
- un fichier déjà présent au serveur diffère de celui du poste : il n'est pas réécrit ;
- la place libre du serveur passerait sous 8 Go.

**Les secrets.** Ils sont copiés par leur chemin et comparés par empreinte ; le journal ne
dit que « identique » ou « différent ». La sortie d'erreur des commandes qui les
manipulent est tue : l'étape et le code de sortie seulement. Le dump des rôles ne vit que
dans un dossier privé du poste, supprimé aussitôt, et sur l'entrée de `psql` au serveur.
La seule commande sous `sudo` est `sudo -n -u postgres psql`, au serveur. Au poste, aucune,
et toutes les sessions sur la base sont en lecture seule.

**Le rejouer.** Les étapes des fichiers, des images, du modèle et de la sonde comparent
avant d'écrire : rejouées, elles disent « déjà ». Celles des rôles et de la base refusent,
puisqu'ils existent.

**La preuve** compare le poste et le serveur, et s'arrête sur le premier contrôle
différent :
- les empreintes de l'état de référence, au serveur, et de nouveau au poste ;
- le `count(*)` de chaque table, et les séquences ;
- le schéma (`pg_dump --schema-only`, propriétaires et droits compris) ;
- les extensions et les migrations ;
- les rôles : attributs, mot de passe (comparé, jamais affiché), appartenances, réglages ;
- les droits et réglages de la base ;
- la connexion de chaque rôle avec son fichier de mots de passe ;
- les comptes, les critiques, l'encodage et la locale.

**Joué le 2026-12-07** du poste vers le serveur :
- 4 images, en un flux de 161 588 736 octets ;
- un dump de 1 081 540 996 octets, envoyé en 144 s et restauré en 77 s ;
- le modèle : 18 fichiers, 1 269 614 817 octets ;
- la preuve : identique sur tous ses contrôles ;
- 15,7 Go libres après le transfert.

Sur le serveur, `make livrer ACTION=deployer CIBLE=production HOTE=serveur A_BLANC=1`
tient ses cinq préalables. Le script ne lève rien : le premier déploiement est un autre
geste (« La cible serveur »). Le script transfère l'image de la sonde avec les trois
autres ; `livrer` la construit et la contrôle depuis la 0.5.0 (« Le chemin d'un commit »).

## La cible serveur — jouée le 7 décembre 2026

La même commande, **lancée sur le serveur**, depuis son clone du dépôt à l'étiquette,
avec l'hôte `serveur` (`HOTE=serveur`, ou `LIVRER_HOTE=serveur` dans l'environnement de
la session). Jamais depuis le poste vers un démon distant : la santé interroge
`127.0.0.1`, `psql` et `migrate.py` visent `localhost`, et les montages des Compose
seraient cherchés sur la machine distante.

**Jouée le 7 décembre 2026**, à l'étiquette `serveur-profil-hote` : santé verte au
premier jugement, pile prête en 82 s
([journal](journal/20261207T155151Z_production_serveur-profil-hote.md)). Après un arrêt
puis un démarrage de la machine, les huit services sont revenus seuls et `livrer sante`
a été verte au premier appel.

**Rejouée le 8 décembre 2026**, à l'étiquette `serveur-acces` : santé verte au premier
jugement, pile prête en 6 s
([journal](journal/20261208T013308Z_production_serveur-acces.md)) ; seules l'application
et la sonde, dont les images changent, sont recréées.

**Depuis le poste, par un shell de connexion.** Sur le serveur, `uv` n'est sur le `PATH`
que des shells de connexion : chaque commande passe par `bash -lc` et porte
`HOTE=serveur`.

```bash
ssh <serveur> "bash -lc 'cd ~/certification-Dev_IA && make livrer-etat HOTE=serveur'"
ssh <serveur> "bash -lc 'cd ~/certification-Dev_IA && make livrer ACTION=deployer CIBLE=production HOTE=serveur A_BLANC=1'"
ssh <serveur> "bash -lc 'cd ~/certification-Dev_IA && make livrer ACTION=deployer CIBLE=production HOTE=serveur'"
ssh <serveur> "bash -lc 'cd ~/certification-Dev_IA && make livrer ACTION=sante CIBLE=production HOTE=serveur'"
```

Ce qui change par rapport au poste :

1. **Les fichiers d'environnement et de mots de passe** sont posés sur le serveur par
   `transferer.sh` (« Transférer vers le serveur ») ; rien ne passe par le dépôt. Les
   fichiers de mots de passe des conteneurs visent le PostgreSQL du serveur ;
   `pg_hba.conf` y admet les sous-réseaux fixes, rôle par rôle et base par base.
2. **Les ports** restent publiés sur `127.0.0.1` : aucun n'est joignable de l'extérieur.
   Depuis la 0.5.0, un proxy inverse, hors de la pile, publie l'application seule en
   HTTPS, derrière un identifiant et un mot de passe (« L'accès des testeurs ») ; Grafana
   reste sur l'adresse locale, joint par un tunnel SSH. Un signal de vie prévient le
   mainteneur si la machine ou l'application tombe (« Le signal de vie »).
3. **Deux machines** : le staging reste sur le poste, la production est sur le serveur ;
   la limite « une cible à la fois » ne vaut plus entre elles.
4. **Le mode processeur et le redémarrage** : l'hôte `serveur` (« Le profil d'hôte »).
   Le réglage `COMPOSE_FILE` du module 11 ne vaut pas pour `livrer`, qui nomme ses
   fichiers par `-f`. Au démarrage de la machine, Docker relance les conteneurs sans
   l'ordre de `depends_on` : l'API refuse de démarrer (code 3) tant que le service
   d'embedding charge son modèle, puis démarre seule (sept refus le 7 décembre comme au
   matin du 8, quatre au démarrage suivant).

**Le journal, rapatrié.** Le clone du serveur ne pousse pas. Le journal que `livrer` y
écrit et sa ligne de `journal/index.md` sont copiés sur le poste, relus et commités
**tels quels**, sur une branche de travail créée depuis `origin/develop` :

```bash
F=<horodatage>_<cible>_<étiquette>.md
ssh <serveur> "cat ~/certification-Dev_IA/15_livraison/journal/$F" >15_livraison/journal/$F
ssh <serveur> "sha256sum ~/certification-Dev_IA/15_livraison/journal/$F"
sha256sum 15_livraison/journal/$F                       # la même empreinte
ssh <serveur> "cd ~/certification-Dev_IA && git diff -U0 15_livraison/journal/index.md" \
  | grep '^+|' | cut -c2- >>15_livraison/journal/index.md
```

La ligne d'index s'ajoute à la fin de l'index du dépôt, qui peut porter des lignes que
l'étiquette du serveur n'a pas (celles du staging du poste). Le clone du serveur garde
ses deux écarts — le journal non suivi, `index.md` modifié —, que `livrer` admet ; mais
`git checkout` d'une étiquette qui porte ce journal refuse tant qu'il est là.

L'hébergeur (une machine virtuelle louée, Ubuntu 24.04, 4 processeurs virtuels et 8 Go)
est hors de ce module.

## L'accès des testeurs (0.5.0)

L'application est publiée **en HTTPS, derrière un identifiant et un mot de passe
communs**, par un proxy inverse installé sur la machine, hors de la pile Compose :
Caddy 2.11.9 (dépôt officiel, clé vérifiée, paquet retenu), configuré par
[`serveur/Caddyfile`](serveur/Caddyfile) et installé par
[`serveur/installer_proxy.sh`](serveur/installer_proxy.sh). Grafana, Prometheus, les API
et PostgreSQL restent sur `127.0.0.1` ; rien d'autre n'est joignable que 22, 80 et 443.

| Adresse | Certificat | Pour qui |
|---|---|---|
| `https://34-1-15-62.sslip.io` | Let's Encrypt, 90 jours, renouvelé seul | les testeurs et les correcteurs |
| `https://34.1.15.62` | Let's Encrypt, adresse IP, profil `shortlived` (160 h), renouvelé seul | le repli, si le premier n'a pas de certificat (le domaine `sslip.io` partage ses limites d'émission entre tous ses utilisateurs) |

- **Avant toute réponse**, l'identifiant et le mot de passe (401 sinon, statiques, `/sante`
  et `/metrics` compris) ; la paire vit dans `/etc/caddy/senpai_acces.caddy` (600,
  `caddy:caddy`), hors dépôt, posée par le mainteneur : l'identifiant et l'**empreinte
  bcrypt** du mot de passe (`caddy hash-password`), jamais le mot de passe. Fichier
  absent : Caddy refuse de démarrer, rien n'est servi.
- Seule l'application (`127.0.0.1:8020`) est derrière le proxy ; son `/metrics` y rend 404.
  HTTP redirige vers HTTPS ; pas de HTTP/3 (443/udp fermé). Toutes les réponses portent
  `X-Robots-Tag: noindex, nofollow, noarchive`.
- **Le journal d'accès** (`/var/log/caddy/senpai_acces.log`) garde l'adresse IP, l'heure,
  la méthode, le chemin, le statut et l'identifiant commun ; **ni la requête** (ce qui suit
  « ? » : le texte d'une recherche du catalogue, ou le morceau de question que porte le
  lien vers le catalogue), **ni aucun en-tête**, ni corps. 10 Mio × 5 fichiers, 30 jours.
- **Au démarrage de la machine**, Caddy relit ses certificats et redemande seul, en tâche
  de fond, celui qui a expiré pendant l'arrêt (le certificat de l'adresse IP ne dure que
  160 h) : aucun geste.

**Installer**, depuis le clone du serveur à l'étiquette, en deux phases :

```bash
sudo bash 15_livraison/serveur/installer_proxy.sh paquet   # Caddy installé, service masqué : rien n'écoute
# le mainteneur pose l'identifiant et l'empreinte (ci-dessous), et ouvre 80 et 443 au pare-feu de l'hébergeur
sudo bash 15_livraison/serveur/installer_proxy.sh acces    # Caddyfile, caddy validate, ufw 80/tcp et 443/tcp, démarrage
```

Le fichier de l'accès, posé par le mainteneur sur le serveur (le mot de passe est demandé
deux fois, sans écho ; seule son empreinte est écrite) :

```bash
read -r -p 'Identifiant : ' u; h=$(caddy hash-password) && printf 'basic_auth {\n\t%s %s\n}\n' "$u" "$h" | sudo sh -c 'umask 077; cat > /etc/caddy/senpai_acces.caddy && chown caddy:caddy /etc/caddy/senpai_acces.caddy'; unset h
```

Les deux phases sont idempotentes (« changements : 0 » au second passage) ; `acces`
refuse si le fichier de l'accès manque, n'est pas en 600 ou pas à `caddy:caddy`, et ne
démarre rien si `caddy validate` refuse le Caddyfile.

**Joué le 8 décembre 2026**, à l'étiquette `serveur-acces` : les deux certificats obtenus
moins de 30 s après le premier démarrage de Caddy ; sans identifiant, 401 sur toutes les
pages essayées (statiques, `/sante`, `/metrics`, une page inexistante, `POST /connexion`),
sur les deux adresses ; avec, l'application entière (connexion, session, questions) ;
d'un balayage des 65 535 ports TCP depuis l'extérieur, seuls 22, 80 et 443 répondent.
Après un arrêt de 7 minutes puis un démarrage de la machine, les deux adresses
répondaient en HTTPS, certificat valide, 15 s après le démarrage.

## Le signal de vie (0.5.0)

Si le serveur ou l'application tombe, **Healthchecks.io prévient le mainteneur par
courriel** ; un arrêt voulu de la machine ne prévient personne.
[`serveur/signal_vie.sh`](serveur/signal_vie.sh) et cinq unités systemd
([`serveur/systemd/`](serveur/systemd/)), installés par
[`serveur/installer_signal_vie.sh`](serveur/installer_signal_vie.sh), hors de la pile.

| Contrôle | Signal | Période / grâce (réglées chez Healthchecks.io) |
|---|---|---|
| `senpai-machine` | toutes les 5 min, tant que la machine tourne | 5 min / 5 min |
| `senpai-application` | chaque minute, **seulement si** `/sante` (`127.0.0.1:8020`) dit l'application, l'API, la base et le catalogue `ok` | 1 min / 5 min |

- **À l'arrêt propre** de la machine (arrêt dans la console de l'hébergeur, `shutdown`),
  `senpai-signal-arret.service` met les deux contrôles en pause, après l'arrêt des
  minuteries et avant celui du réseau : aucun courriel. **Un arrêt brutal ou un blocage
  n'exécute rien** : les signaux cessent, Healthchecks.io prévient après la grâce.
- **Au démarrage**, la même unité envoie un signal à `senpai-application` (il sort de la
  pause : un `/start` seul ne le ferait pas) puis `/start` : sans application saine dans
  les 5 minutes de grâce, le contrôle tombe et le courriel part. La minuterie de
  `senpai-machine` le sort de la pause à son premier signal.
- **Les secrets** — les deux adresses de signal et une clé d'API lecture-écriture du
  projet Healthchecks.io (pour la pause) — vivent dans `/etc/senpai/signal_vie.env`
  (dossier 700, fichier 600, `root`), posés par le mainteneur ; le script les passe à
  `curl` par son entrée standard, jamais en argument (visible par `ps`) ni au journal.
  Les adresses de signal se copient **sous leur forme à identifiant**
  (`https://hc-ping.com/` suivi des 36 caractères de l'identifiant du contrôle), pas sous
  la forme à nom (`https://hc-ping.com/<clé de ping>/<nom>`) : la pause retrouve le
  contrôle par le dernier segment de l'adresse.
- **Un `livrer arreter` voulu, la machine allumée, déclenche l'alerte « application »**
  après la grâce (≈ 6 min) : l'application ne répond plus, la minuterie n'envoie plus
  rien. Le mettre en pause **avant** :

  ```bash
  sudo /usr/local/lib/senpai/signal_vie.sh pause application   # ou « Pause » dans l'interface
  ```

  Au `livrer deployer` suivant, le premier signal de l'application saine le sort seul de
  la pause.

**Installer**, après que le mainteneur a posé les secrets :

```bash
read -rs -p 'Signal machine : ' a; echo; read -rs -p 'Signal application : ' b; echo; read -rs -p 'Clé API : ' k; echo; printf 'HC_PING_MACHINE=%s\nHC_PING_APPLICATION=%s\nHC_CLE_API=%s\n' "$a" "$b" "$k" | sudo sh -c 'umask 077; install -d -m 700 /etc/senpai; cat > /etc/senpai/signal_vie.env'; unset a b k
sudo bash 15_livraison/serveur/installer_signal_vie.sh
```

**Joué le 8 décembre 2026** : le conteneur de l'application arrêté à la main, le courriel
« down » est parti environ 5 minutes après le dernier signal, et « up » à la minute du
retour ; la machine arrêtée depuis la console, les deux contrôles se sont mis en pause
avant la mise hors tension, sans courriel ; au démarrage, l'application était saine et
signalée 2 minutes après.

**Limite** : rien ne contrôle l'adresse publique depuis l'extérieur (un certificat expiré,
un proxy arrêté alors que l'application répond sur `127.0.0.1` ne préviennent pas).

## Allumer, vérifier, éteindre le serveur (0.5.0)

Le geste ordinaire, depuis la console de l'hébergeur ; rien d'autre n'est à lancer.

1. **Allumer** : démarrer la machine virtuelle.
2. **Attendre 5 minutes.** La pile revient seule (l'API attend que le service
   d'embedding ait chargé son modèle). Mesuré le 8 décembre 2026 : HTTPS valide sur les
   deux adresses à + 15 s, santé verte à + 1 min 39 s, signal « application » à + 2 min.
3. **Vérifier** : `https://34-1-15-62.sslip.io` demande l'identifiant commun, puis montre
   l'application ; chez Healthchecks.io, les deux contrôles sont au vert. Au besoin,
   `livrer sante` (« La cible serveur »).
4. **Éteindre** : arrêter la machine virtuelle. Les deux contrôles se mettent en pause
   d'eux-mêmes avant la mise hors tension : aucun courriel.

| Courriel de Healthchecks.io | Ce qu'il veut dire |
|---|---|
| `senpai-machine` en panne (« down ») | la machine ne signale plus sans s'être arrêtée proprement : arrêt brutal, blocage, réseau coupé |
| `senpai-application` en panne | la machine tourne, mais l'application, l'API, la base ou le catalogue ne sont pas sains depuis plus de 5 minutes — ou un `livrer arreter` sans pause préalable |
| retour (« up ») | le contrôle signale de nouveau |

Les règles d'alerte de Grafana (module 13) envoient leurs propres courriels, plus
détaillés, sur la qualité et l'application.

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
(`tests/test_arbre_reel.py`), `!reset` de `compose.cpu.yml` compris.

Le script d'installation ne tourne jamais dans un test. `tests/test_installer_hote.py` le
vérifie de deux façons :
- il relit le vrai fichier : syntaxe (`bash -n`), règles `ufw`, écoute, `pg_hba.conf`,
  clone, redémarrage, motifs des hooks ;
- il joue dans `bash` deux de ses fonctions, la préparation du cluster et le contrôle
  d'écoute, avec les commandes de PostgreSQL, `getent` et `ss` doublées.

`shellcheck` le relit dans la tâche `statique` de `make verify`.

Le script de transfert ne tourne pas non plus dans un test. `tests/test_transferer.py`
le vérifie de deux façons :
- il relit le vrai fichier. Le script ne lève rien et ne supprime ni base ni rôle. Son
  seul `sudo` est `psql` sous `postgres`. Au poste, il n'ouvre que des sessions en
  lecture seule. Il tait les erreurs des commandes qui manipulent un secret. Ses
  listes de fichiers et d'images sont celles des Compose et de `livrer` ;
- il joue dans `bash` des étapes et des filtres, avec `ssh`, `psql`, `pg_dump` et
  `pg_dumpall` doublés : le refus d'une base ou d'un rôle présents, les filtres des rôles
  et du fichier de mots de passe sur des valeurs factices, les droits de la base.

`shellcheck` l'a relu (0 remarque). Il n'est pas encore dans la liste de la tâche
`statique`.

Mutations `E4V-01` à `E4V-06`, `E5V-01` à `E5V-05`, `SRV-01` à `SRV-24`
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
- un hôte inconnu pris pour le poste, sans le dire ;
- le script d'installation qui ne s'arrêterait pas à la première erreur ;
- une règle `ufw` pour 443 ;
- 5432 admis de toute source ;
- PostgreSQL à l'écoute partout ;
- une ligne de `pg_hba.conf` ouverte à toute adresse ;
- un clone qui pourrait pousser ;
- le redémarrage automatique après une mise à jour ;
- un cluster qui porte une base, recréé ;
- un contrôle d'écoute qui accepterait toute écoute ;
- une adresse de `localhost` hors du bouclage, acceptée ;
- une base déjà présente au serveur, recouverte ;
- un compte d'existence vide, pris pour « aucune base » ;
- le rôle `postgres` recréé ;
- une entrée de mots de passe d'un autre hôte, gardée ;
- les mots de passe au journal ;
- la sortie d'erreur du chargement des rôles, affichée ;
- la production levée par le script de transfert ;
- un droit retiré à `PUBLIC` au poste, resté au serveur ;
- une session du poste qui pourrait écrire dans sa base.
