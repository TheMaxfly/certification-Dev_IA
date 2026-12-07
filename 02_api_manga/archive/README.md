# Archive du module 02

Ce dossier conserve des éléments pour l'historique. Ils ne sont **plus maintenus et
ne s'exécutent pas tels quels** : leurs chemins internes (`demo_soutenance/…`) sont
ceux de leur emplacement d'origine. Ils ne servent ni à construire la base
`apimanga` ni à l'API en service. Ils ont été archivés le 2026-12-07 ;
`git log --follow` retrouve l'historique de chaque fichier malgré le déplacement.

## `demo_soutenance/` : la démonstration d'oral du 2026-09-09

Il s'agit d'une suite de commandes chronométrée, de 3 à 4 minutes, qui montre l'API
en local :
- le contrat `/docs` ;
- le refus d'une requête sans clé ;
- le rôle de lecture seule, sous `psql` ;
- deux fiches série ;
- la recherche d'une série par son titre ;
- `/coverage`.

| Fichier | Rôle |
|---|---|
| `commandes.sh` | les gestes `g1` à `g7`, à charger avec `source` |
| `titre.sh` | le geste 6 : trouver une série à partir de son titre |
| `README.md` | la mise en route et le déroulé |
| `repli_2026-09-09.txt` | les sorties enregistrées le 2026-09-09, en cas de panne |

État au moment de l'archivage :
- les routes appelées existent toujours ;
- la démonstration annonce 13 routes, dont 11 protégées par une clé ; le contrat
  0.7.3 en compte 14, dont 12 ;
- son README cite le fichier de repli sous le nom `repli_2026-09-08.txt`.

Le fichier `.env` qu'elle attend (la clé de démonstration et le mot de passe de
lecture) n'a jamais été versionné.
