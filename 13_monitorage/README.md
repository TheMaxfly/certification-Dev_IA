# 13_monitorage

Le monitorage du modèle et de l'application (0.5.1) : **Prometheus collecte, Grafana restitue
et alerte, MLflow garde la qualité**. Une sonde d'équivalence et un exporteur de qualité publient un indicateur du
modèle comme métrique, pour qu'une alerte puisse porter sur le modèle et pas seulement sur
la machine. Les traces par requête du modèle de langage vivent à part, dans Langfuse
(« Les traces »). Tout tourne sur le poste, par Compose ; aucun serveur distant.

## Lancer

```bash
make monitorage        # l'application, l'API, le service d'embedding, et le monitorage
make monitorage-etat   # les conteneurs, les cibles de Prometheus
make monitorage-arret  # tout s'arrête ; les données de Prometheus restent sur leur volume
```

- **Avant `make verify-poste` ou une sauvegarde : `make monitorage-arret`.** Elles refusent une
  instance `tei-*` en marche.
- Grafana : `http://127.0.0.1:3000`, utilisateur `admin` ; Prometheus :
  `http://127.0.0.1:9090`. Sur l'adresse locale seule.
- **Trois fichiers de secrets hors dépôt**, mode 600, requis au lancement, dans
  `13_monitorage/.secrets/` : `grafana_mot_de_passe`, `smtp_mot_de_passe`, `pgpass_lecture`. Leurs
  chemins se changent par `GRAFANA_MOT_DE_PASSE_FICHIER`, `GRAFANA_SMTP_MOT_DE_PASSE_FICHIER`,
  `MONITORAGE_PGPASS_FICHIER`. Les données de Grafana ne durent pas (`tmpfs`) : tout ce qu'il
  montre est provisionné, et un nouveau mot de passe vaut au redémarrage suivant.
- Besoin : environ 5,3 Go de mémoire vive avec l'application, 1,5 Go de mémoire vidéo.
- **Par `livrer`, dans les deux cibles** (`15_livraison/README.md`) : la production
  (`api-modele`) et, depuis le module 15 en 0.1.3, le staging (`senpai-staging`), aux mêmes ports
  — elles ne tournent jamais ensemble. En staging, la sonde ne lit pas la base et n'écrit pas dans
  le journal de la production (`MONITORAGE_LECTURE_BASE=0`, `MONITORAGE_JOURNAL_SONDE=/dev/null`,
  posés par le fichier de cible ; défauts inchangés ici). L'encodage que la sonde juge et son
  échantillon se règlent ensemble par `MONITORAGE_ENCODAGE_SONDE` et
  `MONITORAGE_ECHANTILLON_SONDE` (par défaut : l'encodage 3 et
  `09_service_embedding/mesures/equivalence/encodage_3.json`) ; le staging juge l'encodage 4 de
  la préproduction.
- **L'image de la sonde est `monitorage-sonde:0.5.1`** : ses sources changent en 0.5.1 (le
  module 09 qu'elle embarque juge aussi l'équivalence d'un encodage dérivé, corpus v3) ; en
  0.5.0, la cadence.
  De 0.2.0 à 0.4.0, elle était restée `monitorage-sonde:0.1.0`, son code n'ayant pas changé —
  les tableaux et les règles sont des fichiers montés, pas dans l'image. **Depuis le module 15 en
  0.5.0, `livrer construire` la construit à l'étiquette**, à la version de ce module, comme les
  images de l'API et de l'application ; aux étiquettes d'avant, l'image `0.1.0` reste hors de
  `livrer`. Limite : `make monitorage` (`--build`) la reconstruit sous la même étiquette depuis
  l'arbre courant, chaîne de version du module comprise.

## Les cibles

| `job` | Cible | Ce qu'elle publie |
|---|---|---|
| `embedding` | `embedding:8082` | le service d'embedding : requêtes, durées, file, refus |
| `api` | `api:8010` | l'API du modèle : requêtes, erreurs, modèle de langage |
| `application` | `application:8020` | l'application : requêtes, erreurs de l'API, état de l'API |
| `machine` | `node-exporter:9100` | la machine ; aucun port publié |
| `qualite` | `sonde:9108` | la sonde d'équivalence, la mesure de la dernière promotion |

Scrutation 15 s, rétention 15 jours. **Seul le réseau `collecte` (`172.30.13.0/24`) lit
`/metrics` de l'API et de l'application** : deux variables du fichier de fusion, aucune ligne de
code. Le service d'embedding n'est joignable que de l'API et de la collecte ; l'application reste
hors de son réseau.

## La sonde d'équivalence

Un échantillon fixe de l'encodage en service (10 tranches de longueur × 20 fragments) est
réencodé par le service, puis confronté aux vecteurs inscrits. Le calcul est celui
de `make verify-poste` : le paquet du module 09 est chargé par son chemin, aucune copie. **Aucun
accès à la base, aucun appel à un fournisseur : gratuit.** 13 requêtes au service à chaque passage,
visibles sur le tableau « Service ».

| Métrique | Ce qu'elle dit |
|---|---|
| `modele_sonde_equivalence_cosinus_min`, `_mediane` | le cosinus du dernier passage réussi |
| `modele_sonde_tranches_sous_seuil` | les tranches sous le seuil, lu dans la configuration du 09 |
| `modele_sonde_derniere_execution_timestamp`, `modele_sonde_duree_secondes` | quand, combien de temps |
| `modele_sonde_erreurs_total{cause}` | `service_injoignable`, `echantillon_absent`, `autre` |
| `modele_sonde_encodage{encodage}` | l'encodage sondé |

**Ces jauges n'existent qu'après la première mesure** : une jauge sans valeur vaudrait 0, et
l'alerte d'équivalence partirait au démarrage. **La série est gardée** :
`09_service_embedding/mesures/equivalence/journal_sonde.jsonl`, hors dépôt : date, cosinus,
identifiants des fragments sous le seuil, durée ; aucun texte. `make verify-poste` écrase son
propre fichier de résultat, pas celui-ci.

```bash
docker exec api-modele-sonde-1 python -m monitorage mesurer   # un passage à la main, journalisé
```

**La cadence, par hôte (0.5.0).** Un premier passage 60 s après le démarrage de la sonde
(`SONDE_DELAI_INITIAL_S`), puis un par période (`SONDE_PERIODE_S`) :

| Hôte | Période | Reprise (`SONDE_REPRISE_S`) | Où c'est écrit |
|---|---|---|---|
| poste | 900 s | aucune (0) | `compose.yaml` |
| serveur | 86 400 s (24 h) | 300 s | `15_livraison/hotes/serveur.compose.yaml`, passé en dernier |

Avec une reprise, **après un passage sous le seuil, un seul passage de confirmation**, 300 s
plus tard (origine `confirmation` au journal), puis la période quel que soit son résultat : un
passage dure ≈ 190 s sur le serveur, la confirmation est finie ≈ 490 s après le passage bas,
sous les 20 min de l'alerte D, qui ne change pas. Un seul passage bas ne notifie donc pas ; deux
de suite, D notifie, et la sonde n'insiste pas. **Après un passage en échec** (service pas
encore prêt au démarrage, par exemple), trois reprises de suite au plus (origine `reprise`),
puis la période. Jamais de boucle de reprises (`suite_du_passage`, ses tests, deux mutations).
La sonde passe aussi **à chaque déploiement qui recrée le service d'embedding** :
`depends_on.embedding.restart: true` la relance (Compose ≥ 2.17), sur les deux hôtes. Sur le
serveur, un passage rend une recherche sur deux lente ou en 503 (spec 06) : d'où les 24 h.
L'événement `demarrage` du journal des conteneurs dit `periode_s` et `reprise_s`.

## L'exporteur de qualité

`modele_derniere_mesure_hit_rate_10` et `modele_derniere_mesure_timestamp` : la mesure qui a fait
promouvoir l'encodage en service — celle du run cité par sa dernière promotion (`bench.promotions`,
`decision = 'promu'`), lue dans `bench.eval_mesures` (taux de réussite à 10, global, jeu v2, toutes
les questions), toutes les 5 minutes. Un run plus récent du même encodage (un rejeu, une autre
configuration) ne la change pas. Une promotion sans run (l'encodage 2, promu par la migration 021
le 2026-10-09) lit la référence connue de son encodage (`28aa0e60`, la mesure 8 sur le corpus v1).
Sans mesure à publier, les deux jauges disparaissent ; une base injoignable laisse la dernière
valeur. **Un chiffre qui ne bouge qu'à une promotion ou un retour arrière, pas un signal vivant.**

**Éteint sans sa configuration** (`modele_exporteur_base_activee` à 0, et les deux jauges absentes).
Pour le lire, trois choses, toutes hors dépôt ou sur le serveur :

1. une ligne `host apimanga verif_lecture 172.30.14.0/24 scram-sha-256` à `pg_hba.conf` :
   `172.30.14.0/24` est `publication_monitorage`, le seul réseau de la sonde à sortir ;
2. `MONITORAGE_LECTURE_BASE=1` et
   `MONITORAGE_DSN_LECTURE=postgresql://verif_lecture@host.docker.internal:5432/apimanga` au fichier
   d'environnement du module : **un DSN qui porte un mot de passe empêche de démarrer** ;
3. le pgpass, `13_monitorage/.secrets/pgpass_lecture`, mode 600, requis au lancement, sa ligne
   commençant par `host.docker.internal:5432:`.

La session est en lecture seule et membre de `verif_ro`, ou la lecture est refusée.

## Les tableaux de bord

`grafana/tableaux/modele.json`, `service.json` et `application.json`, chargés par
provisionnement : **ce qu'on montre
est ce qui est versionné**. L'écran ne les modifie pas (`allowUiUpdates: false`). Pour changer un
tableau : modifier le JSON et attendre 30 s ; ou, pour le faire à l'écran, ouvrir « Modèle JSON »
dans les réglages du tableau, travailler sur une copie, et recopier le JSON dans le dépôt.

Chaque panneau dit dans sa description ce qu'il montre, sa valeur normale, ce qu'on fait si elle
bouge. Les seuils sont des séries tracées et nommées ; les états sont en toutes lettres.

**Le tableau « Application »** (E5) : l'application vue d'elle-même, douze panneaux — sa cible ;
l'état courant de ses dépendances (la base des comptes, le catalogue, l'API du modèle) ; les
réponses 503 par route ; les questions au conseiller par mode et issue ; les refus par borne ; le
coût du jour, **son plafond et le seuil de l'alerte H tracés et nommés, dérivés de
`cout_jour_max_usd`** (`12_application/config/reglages.toml`, un test les compare) ; la latence de
`POST /question`, p50 et p95 ; les appels au catalogue et à l'API du modèle ; les gestes des
comptes ; le profil actif et les tests des clés ; **l'âge de la dernière passe de la sonde de
l'application**. **Les jauges des dépendances sont relues par la sonde de l'application toutes
les 15 s, sans attendre un visiteur** (`12_application`, 0.9.2) ; les panneaux d'état lisent
l'instant — une seule valeur par dépendance, plus jamais « ok » et « indisponible » ensemble ;
les compteurs tracés partent de zéro au démarrage. Le 13 novembre, avant ce correctif, elles
gardaient l'état de la dernière requête. Aucune étiquette ne porte une donnée personnelle : les listes sont
fermées (`metriques.py` du 12), et l'apparence n'est pas affichée.

## Les alertes

Grafana évalue dix règles toutes les 30 s, en deux groupes, le modèle (A à D) et
l'application (E à J), dans le dossier « Monitorage » (`grafana/provisioning/alerting/regles.yml`) ;
aucun Alertmanager externe. Les seuils et les durées sont écrits une fois, dans ce fichier.

| Règle | Requête | Condition | Durée | Sans donnée | Pourquoi ce seuil |
|---|---|---|---|---|---|
| **A — service ou API indisponible** | `up{job=~"embedding\|api"}` | `< 1` | 1 min | Alerting | plus long qu'un redémarrage volontaire ; une cible disparue est une panne |
| **B — sorties invalides** | `sum(increase(api_modele_sortie_invalide_total[15m]))` | `> 3` | 0 | OK | quelques refus isolés sont le contrôle qui travaille ; au-delà, le modèle dérive |
| **C — coût** | `sum(increase(api_modele_llm_cout_usd_total[1h]))` | `> 0,50 $` | 0 | OK | le plafond d'un run de mesure ; **elle prévient, rien ne bloque côté API** |
| **D — équivalence** | `modele_sonde_equivalence_cosinus_min` | `< 0,999` | 20 min | OK | deux sondes de suite : un écart isolé vers 0,9988 revient sans panne |
| **E — application absente** | `up{job="application"}` | `< 1` | 1 min | Alerting | la règle de A, pour la cible que A ne regarde pas |
| **F — base des comptes indisponible** | `application_base_etat{etat="indisponible"}` | `> 0` | 1 min | OK | les comptes et l'administration rendent 503 ; serveur PostgreSQL arrêté, seul l'accueil reste servi ; E couvre l'absence |
| **G — catalogue indisponible** | `application_catalogue_etat{etat="indisponible"}` | `> 0` | 1 min | OK | la recherche et les fiches ne répondent plus |
| **H — coût du jour** | `application_cout_jour_usd` | `> 0,40 $` | 0 | OK | 80 % du plafond du jour (0,50 $) : prévenir avant le refus ; un test le dérive du plafond |
| **I — API du modèle dégradée vue de l'application** | `application_api_sante_ok` | `< 1` | 1 min | OK | l'API peut rester relevée (A muette) sans pouvoir chercher : le 13 novembre, serveur arrêté |
| **J — la sonde de l'application ne tourne plus** | `time() - application_sonde_derniere_passe_timestamp` | `> 60 s` | 0 | OK | quatre périodes de la sonde (15 s) ; un test le dérive de `[sonde] periode_s` ; E couvre l'absence |

- **La durée de F et G, une minute, est confirmée** par la séance de pannes du 13 novembre
  (notification 105 à 136 s après la jauge) ; celle de E n'y a pas été mesurée.
- **F, G, H et I lisent des jauges que la sonde de l'application relit toutes les 15 s** : une base
  ou un catalogue tombés sans trafic se voient en une période. Le 13 novembre, avant la sonde, il
  fallait une requête : 4 min 08 s sans signe, serveur arrêté. **J** dit si la sonde elle-même
  s'arrête.
- **L'objet du courriel et le titre du webhook d'essai commencent par l'environnement** —
  `[production] …`, `[preproduction] …` : `MONITORAGE_ENVIRONNEMENT`, prise par le Compose dans
  `APPLICATION_ENVIRONNEMENT`, celle du fichier de cible (défaut `developpement`). Grafana
  interpole les variables dans les points de contact, gabarits compris : le gabarit de l'objet ne
  porte aucun dollar. Les annotations des règles, elles, ne sont pas interpolées (Grafana 13.3) :
  leurs `{{ $labels.job }}` restent des gabarits.

- **A ne filtre pas sur `== 0`** : en marche normale, le résultat serait vide, et la règle
  passerait en « No Data ». Le seuil est porté par Grafana.
- **Les essais, sans coût** : A, arrêter puis relancer le service `api` ; C, seuil abaissé une fois
  qu'un coût existe ; D, seuil porté au-dessus de 1, durée réduite, le temps de l'essai, puis remis.
  **B n'a pas de geste de démonstration** : la doublure du fournisseur ne rend que des sorties
  conformes. Sa règle est lue par un test ; son déclenchement réel n'est pas éprouvé.
- **Le canal : un courriel**, par Gmail en SMTP (`smtp.gmail.com:587`, STARTTLS obligatoire). Deux
  choses hors dépôt : l'adresse, `MONITORAGE_COURRIEL`, dans le fichier d'environnement du module ;
  le mot de passe d'application, dans `13_monitorage/.secrets/smtp_mot_de_passe`, mode 600, lu par
  `GF_SMTP_PASSWORD__FILE`. **Les hooks refusent sa valeur dans un fichier suivi.** Un second
  point de contact, `webhook-essai`, servi par la sonde, reste pour les essais sans sortie : un
  compteur et une ligne de journal, le titre seul ; une ligne de `politiques.yml` le désigne.
- **L'état connu de D** : **intermittent, 16 sur 111 (≈ 14 %) au 2026-11-06, deux fragments,
  valeur identique, cause non établie** (`487295` et `491847`, 0,998797) ; la série complète est
  dans le journal de la sonde. `make verify-poste` reste vert
  dans cet état, le test passe entre 0,99 et 0,999. Une alerte D sur ces deux fragments est donc
  cet état, pas une panne nouvelle ; sur d'autres fragments, c'en est une.
- **Si A tombe** : lire `make monitorage-etat` et `/v1/sante` ; relancer le service ; si c'est le
  fournisseur, changer de profil. Une panne se voit sur le tableau « Service », panneau « Cibles ».

## Les traces (Langfuse)

Les traces par requête de la route `/v1/reponse` de l'API du modèle : pour une question, la
recherche, les passages retrouvés, l'invite, la sortie du modèle et le verdict des contrôles —
ce qu'un compteur de Prometheus ne dit pas. **Langfuse**, auto-hébergé, dans un projet Compose
à lui (`traces`, dossier `traces/`), jamais fusionné avec la pile de l'API : `APP_COMPOSE`,
`DEMO_COMPOSE`, `MONITORAGE_COMPOSE` et le module 15 ne le lisent pas. Aucune cible
(production, staging) ne trace. Le dossier `traces/` et les quatre cibles `traces`,
`traces-etat`, `traces-arret` et `traces-effacer` du `Makefile` sont arrivés sous la 0.3.0 ;
la 0.4.0 en porte la version, sans autre changement.

```bash
make traces          # secrets générés au premier lancement ; lève Langfuse ; attend l'interface
make traces-etat     # l'interface répond-elle ; état et mémoire de chaque conteneur
make traces-arret    # arrête ; les volumes, et les traces, restent
make traces-effacer  # supprime les volumes, après une confirmation tapée au clavier
```

- **Interface : `http://127.0.0.1:3100`**, seul port publié, sur l'adresse locale ; projet
  `senpai-traces` ; utilisateur `traces@exemple.invalid`, dont le mot de passe est la valeur de
  `LANGFUSE_INIT_USER_PASSWORD` dans `13_monitorage/traces/.env` — à lire dans l'éditeur, pas
  dans un terminal partagé.
- **Secrets** : générés par `traces.sh secrets` (que `make traces` appelle s'ils manquent) dans
  `13_monitorage/traces/.env`, ignoré par git, mode 600 : la paire de clés du projet, dans la
  forme de Langfuse (`pk-lf-…`, `sk-lf-…`), le mot de passe de l'utilisateur, `NEXTAUTH_SECRET`,
  `SALT`, `ENCRYPTION_KEY` (64 caractères hexadécimaux), les mots de passe de PostgreSQL,
  ClickHouse, Redis et MinIO — `openssl rand -hex` et les identifiants du noyau. Jamais
  affichés, jamais écrasés : les volumes en dépendent. Les noms sont dans
  `traces/.env.example`. Sans eux, Compose refuse de démarrer. Le secret de la clé de projet est
  gardé par les hooks (`CONTRIBUTING.md`, « Les secrets »). **Dans une trace, aucun secret** :
  seule la clé publique du projet y entre, posée par le client Python dans les métadonnées de
  chaque observation ; elle ne lit rien (lecture des observations : 401 ou 403 à la clé
  publique seule, 200 à la paire, mesuré le 2026-12-01 ; README du module 11, « Ce qu'une
  trace contient »).
- **Ce qui peut sortir** : rien du worker ni des bases (PostgreSQL, ClickHouse, Redis, MinIO),
  sur un réseau interne, sans sortie, jamais publiés. Le web y est aussi, et seul sur un second
  réseau, pour publier 3100 : depuis le 2026-12-01, ce réseau est **sans masquage d'adresse**
  (`com.docker.network.bridge.enable_ip_masquerade: "false"`). Le port publié répond sur
  127.0.0.1, mais une connexion du web vers l'extérieur part sous l'adresse privée du conteneur
  et reste sans réponse : essayé ce jour-là, `1.1.1.1:80` et `9.9.9.9:443` sans réponse en 8 s
  depuis le web, alors que l'hôte joint le premier. Ses envois connus restent coupés en plus —
  la télémétrie (`TELEMETRY_ENABLED` à `false`, posée aussi sur le worker), et la vérification
  de version de l'interface, qui interroge `langfuse.com` sans réglage pour l'éteindre : ce nom
  est renvoyé sur le conteneur lui-même. Inscription coupée ; images tirées de `docker.io`.
  **Ce qui n'est pas coupé** : la résolution de noms (le DNS de Docker répond depuis l'hôte :
  un nom se résout, la connexion échoue) ; et le navigateur qui ouvre l'interface charge, lui,
  quelques ressources ailleurs (un badge, les vidéos d'accueil).
- **Versions**, toutes épinglées par étiquette et empreinte : Langfuse `4.90.0` (web, worker),
  ClickHouse `26.3.62.3`, MinIO (image Chainguard, publiée sous `latest` seulement :
  l'empreinte fixe l'image), Redis `7.4.12`, PostgreSQL `17.12`. Client Python compatible :
  `langfuse` 5.x, qui demande un serveur 4.59.0 au moins (documentation de Langfuse, « SDK
  overview », lue le 2026-11-30).
- **Conservation** : le traitement est **en place depuis le 2026-12-01** (premières traces
  réelles, la mesure de l'étape 7 : 29 traces, dont 3 d'essai). Les traces restent sur les
  volumes du projet `traces`, hors sauvegardes, jusqu'à l'oral de janvier 2027 et la clôture
  du projet, puis `make traces-effacer`. La purge par durée de Langfuse est sous licence : elle
  n'est pas employée.
- **La mesure du 2026-12-01** (préproduction, profil `mistral-large-2512`, 26 questions du jeu
  gelé ; passage A traces éteintes, B allumées ; 0,098411 $ en tout) : B a laissé 26 traces, une
  par question, jetons et coût égaux à ceux du banc ; A, aucune. Le traçage ajoute 1,5 ms à la
  médiane de la latence hors fournisseur par requête (108,3 → 109,8 ms) ; Langfuse passe
  d'environ 2,39 à 2,63 Gio de mémoire et ses volumes de 148 à 267 Mo ; les 26 traces sont
  écrites 0,17 s avant la fin du banc. N'a pas de trace : une requête refusée avant la route
  (401, 413, 422 de forme, 429). Les résultats complets, la trace qui a servi au diagnostic et
  les commandes pour rejouer la mesure (le passage B par `traces.sh avec-traces`, ci-dessous)
  sont dans le README du module 11, « La mesure du 2026-12-01 ».
- **Avant `make verify-poste`** : `make traces-arret`. Il exige 6,9 Go de mémoire disponible pour
  le service d'embedding et l'API ; Langfuse levé en prend sa part.
- **Mémoire et place, mesurées le 2026-12-01** sur le poste (16 cœurs, 15 Gio de mémoire vive),
  Langfuse 4.90.0, images épinglées ci-dessus :

  | Relevé | Valeur |
  |---|---|
  | Images à tirer | 954 Mo compressés, 47 s ; environ 4,2 Go sur disque |
  | Premier démarrage (`make traces`, secrets générés compris) | 41 s jusqu'à l'interface |
  | Au repos, 5 minutes après le démarrage | web 751 Mio, worker 881 Mio, ClickHouse 408 Mio, MinIO 64 Mio, PostgreSQL 50 Mio, Redis 7 Mio — environ 2,2 Gio |
  | Deux minutes après une trace | environ 2,4 Gio (ClickHouse 588 Mio) |
  | Mémoire disponible prise, au repos | environ 1,4 Go |
  | Le service d'embedding et l'API à côté (`python -m api_modele.memoire`, Langfuse levé) | tenu : 7,6 Go disponibles pour 6,9 exigés — poste débarrassé de ses applications inutiles ; 6,7 Go disponibles avant même Langfuse quelques heures plus tôt |
  | Volumes après une trace | environ 174 Mo |
  | Client Python, Langfuse arrêté | rend la main en 3 s : deux avertissements de connexion, aucune erreur |
- **Essai d'installation** : `bash 13_monitorage/traces/traces.sh essai`. Une trace
  `essai-installation` au contenu inventé, une étape de recherche et une de génération, envoyée
  par le client Python (`langfuse` 5.2.0, dans un environnement temporaire) vers
  `http://127.0.0.1:3100`, puis relue par l'API publique (`/api/public/v2/observations`, toutes
  les observations du projet) ; une ligne JSON de comptes. Code 0 quand **sa** trace, reconnue par
  son identifiant, est relue complète (sa racine et ses deux étapes), quel que soit le nombre
  d'autres traces du projet, que la ligne rend comme un compte ; l'essai attend cette trace-là,
  deux minutes au plus, puis code 1. Les clés du projet sont lues dans le `.env` par le script,
  exportées vers le seul script d'essai, jamais affichées ; une adresse non locale est refusée.
  `--sans-relecture` envoie seulement : Langfuse arrêté, le client doit rendre la main.
- **Allumer les traces pour une commande** : `bash 13_monitorage/traces/traces.sh avec-traces
  <commande…>`. La commande reçoit, pour elle seule, `API_MODELE_TRACES=1`,
  `LANGFUSE_BASE_URL=http://127.0.0.1:3100` et la paire de clés du projet sous les noms du client
  (`LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`), lue dans le `.env` des traces — rien d'autre de
  ce fichier, rien d'exporté dans le shell appelant (sous-shell), rien d'affiché ;
  `LANGFUSE_DEBUG` est retirée ; le code de sortie est celui de la commande. Refus (code 1) sans
  le `.env` des traces ou sans la paire de clés, (code 2) sans commande. **L'interrupteur et les
  clés ne s'écrivent jamais dans `11_api_modele/.env`** : ce fichier sert aussi à la production,
  où les traces ne sont jamais allumées. Pour le banc de la réponse, depuis `11_api_modele/` :
  `bash ../13_monitorage/traces/traces.sh avec-traces uv run --env-file .env --extra traces
  python -m api_modele.banc_reponse …` — `uv run --env-file` n'écrase pas une variable déjà
  présente dans le processus.

## Licences

Prometheus et l'exporteur de machine : Apache 2.0. Grafana : AGPL v3, usage interne, non
redistribué. Pour les traces : Langfuse, MIT (le cœur ; les dossiers `ee/`, sous licence propre,
ne sont pas employés) ; ClickHouse, Apache 2.0 ; MinIO, AGPL v3 ; Redis 7.4, RSALv2 / SSPLv1 ;
PostgreSQL, licence PostgreSQL — usage interne, non redistribués.
