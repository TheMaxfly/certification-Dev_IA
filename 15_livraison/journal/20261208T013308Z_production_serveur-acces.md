# Déploiement — cible production, étiquette `serveur-acces`

| Champ | Valeur |
|---|---|
| Cible | `production` |
| Hôte | `serveur` — compose.cpu.yml, serveur.compose.yaml |
| Geste | déploiement |
| Étiquette | `serveur-acces` (commit `e71fb64dc320`) |
| Début (UTC) | 2026-12-08 01:33:08 |
| Pile prête | 6 s |
| Durée | 18 s |
| Utilisateur du poste | `max` |
| Verdict | **santé verte** |

## Images

| Image | Empreinte | Statut |
|---|---|---|
| `api-modele:1.5.1` | `sha256:6627e848b944354a6a2b4941114d030b25e1ac7c290fdb00985b504051094edf` | présente |
| `api-catalogue:0.7.3` | `sha256:487b510b7cbfa28307c7adc7c075e938070fc08a8c15a3c791bbb4916d6eb17b` | présente |
| `application-conseiller:0.9.4` | `sha256:8f6e5a83b065832bf3e192864050bff76250f98919064667bffef7e00246ea95` | présente |
| `monitorage-sonde:0.5.0` | `sha256:365730e1e93ee0f18fc6983ce413ccca23f5ecd5bd88cb1e38bde9e9b3994f54` | présente |

## Migrations de la base

- avant : 30 appliquées, 0 en attente (apimanga)
- après : 30 appliquées, 0 en attente (apimanga)

## Santé

| Service | Contrôle | Attendu | Constaté | Verdict |
|---|---|---|---|---|
| api | image servie | api-modele:1.5.1 | api-modele:1.5.1 | tenu |
| catalogue | image servie | api-catalogue:0.7.3 | api-catalogue:0.7.3 | tenu |
| application | image servie | application-conseiller:0.9.4 | application-conseiller:0.9.4 | tenu |
| sonde | image servie | monitorage-sonde:0.5.0 | monitorage-sonde:0.5.0 | tenu |
| embedding | image servie | ghcr.io/huggingface/text-embeddings-inference:cpu-1.9.4@sha256:2538ea1c9640d3763b15af668039d24172d063b42337b0c27796fc2be180c78d | ghcr.io/huggingface/text-embeddings-inference:cpu-1.9.4 | tenu |
| pile | politique de redémarrage | unless-stopped | 8/8 conformes | tenu |
| application | /sante | 200 | 200 | tenu |
| application | version | 0.9.4 | 0.9.4 | tenu |
| application | api | ok | ok | tenu |
| application | base | ok | ok | tenu |
| application | cles_api | deux | deux | tenu |
| application | profil_actif | lu | defaut | tenu |
| application | catalogue | ok | ok | tenu |
| catalogue | /health | 200 | 200 | tenu |
| catalogue | db | ok | ok | tenu |
| catalogue | normalisation | fonction | fonction | tenu |
| api | /v1/sante | ok | ok | tenu |
| api | /v1/info | 200 | 200 | tenu |
| api | version_api | 1.5.1 | 1.5.1 | tenu |
| api | encodage servi = encodage en service | 3 | 3 | tenu |
| base | migrations en attente (apimanga) | 0 | 0 | tenu |
| prometheus | cibles up | toutes | 5/5 up | tenu |

## Appels facturés (compteurs de l'API, depuis son démarrage)

- avant : 2 appels, 0.004128 $
- après : 2 appels, 0.004128 $

## Notes

- La cible tournait (8 conteneurs) : servies avant — api api-modele:1.5.1, application application-conseiller:0.9.3, catalogue api-catalogue:0.7.3, embedding ghcr.io/huggingface/text-embeddings-inference:cpu-1.9.4, grafana grafana/grafana:13.3.0, node-exporter prom/node-exporter:v1.12.1, prometheus prom/prometheus:v3.15.1, sonde monitorage-sonde:0.1.0.
- Prometheus : 10 s d'attente d'un relevé postérieur au lever (borne 30 s, cibles de Prometheus)
