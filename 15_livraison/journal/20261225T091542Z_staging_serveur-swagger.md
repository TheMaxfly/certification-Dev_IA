# Déploiement — cible staging, étiquette `serveur-swagger`

| Champ | Valeur |
|---|---|
| Cible | `staging` |
| Hôte | `serveur` — compose.cpu.yml, serveur.compose.yaml |
| Documentation de l'API | ouverte (127.0.0.1:8010) |
| Geste | déploiement |
| Étiquette | `serveur-swagger` (commit `12265fc24574`) |
| Début (UTC) | 2026-12-25 09:15:42 |
| Pile prête | 18 s |
| Durée | 28 s |
| Utilisateur du poste | `maxime` |
| Verdict | **santé verte** |

## Images

| Image | Empreinte | Statut | Empreinte au registre |
|---|---|---|---|
| `api-modele:1.5.2` | `sha256:25fcdda44c23452d9458ac5b3e1744f56f7c769b3a33be3d491b1caba2088834` | inchangée | `sha256:25fcdda44c23452d9458ac5b3e1744f56f7c769b3a33be3d491b1caba2088834` |
| `api-catalogue:0.7.3` | `sha256:dd0ea758c26da223696ccb17c70a3206c19d053927b864873c0fd9c9a8d2ac6a` | inchangée | `sha256:dd0ea758c26da223696ccb17c70a3206c19d053927b864873c0fd9c9a8d2ac6a` |
| `application-conseiller:0.9.4` | `sha256:c622b93ffe39ba6d94d8d3ef3dff6e83051653387c620d0749fdb1cf01187ae3` | inchangée | `sha256:c622b93ffe39ba6d94d8d3ef3dff6e83051653387c620d0749fdb1cf01187ae3` |
| `monitorage-sonde:0.5.1` | `sha256:e80f74342cf6425bd01c41e474fc06a75fb65efe6234b98421f03b7ff7e2a61d` | inchangée | `sha256:e80f74342cf6425bd01c41e474fc06a75fb65efe6234b98421f03b7ff7e2a61d` |

## Migrations de la base

- avant : 32 appliquées, 0 en attente (apimanga_preprod)
- après : 32 appliquées, 0 en attente (apimanga_preprod)

## Santé

| Service | Contrôle | Attendu | Constaté | Verdict |
|---|---|---|---|---|
| api | image servie | api-modele:1.5.2 | api-modele:1.5.2 | tenu |
| catalogue | image servie | api-catalogue:0.7.3 | api-catalogue:0.7.3 | tenu |
| application | image servie | application-conseiller:0.9.4 | application-conseiller:0.9.4 | tenu |
| sonde | image servie | monitorage-sonde:0.5.1 | monitorage-sonde:0.5.1 | tenu |
| embedding | image servie | ghcr.io/huggingface/text-embeddings-inference:cpu-1.9.4@sha256:2538ea1c9640d3763b15af668039d24172d063b42337b0c27796fc2be180c78d | ghcr.io/huggingface/text-embeddings-inference:cpu-1.9.4 | tenu |
| pile | politique de redémarrage | unless-stopped | 8/8 conformes | tenu |
| application | /sante | 200 | 200 | tenu |
| application | version | 0.9.4 | 0.9.4 | tenu |
| application | api | ok | ok | tenu |
| application | base | ok | ok | tenu |
| application | cles_api | deux ou une | deux | tenu |
| application | profil_actif | lu | defaut | tenu |
| application | catalogue | ok | ok | tenu |
| catalogue | /health | 200 | 200 | tenu |
| catalogue | db | ok | ok | tenu |
| catalogue | normalisation | fonction | fonction | tenu |
| api | /v1/sante | ok | ok | tenu |
| api | /v1/info | 200 | 200 | tenu |
| api | version_api | 1.5.2 | 1.5.2 | tenu |
| api | encodage servi = encodage en service | 4 | 4 | tenu |
| base | migrations en attente (apimanga_preprod) | 0 | 0 | tenu |
| prometheus | cibles up | toutes | 5/5 up | tenu |
| api | /v1/docs (port publié) | 200 | 200 | tenu |
| api | port publié | 127.0.0.1:8010 | 127.0.0.1:8010 | tenu |
| api | /v1/info sans clé (port publié) | 401 | 401 | tenu |
| api | /metrics (port publié) | 404 | 404 | tenu |

## Appels facturés (compteurs de l'API, depuis son démarrage)

- avant : 3 appels, 0.006261 $
- après : 0 appels, 0.000000 $

## Notes

- La cible tournait (8 conteneurs) : servies avant — api api-modele:1.5.2, application application-conseiller:0.9.4, catalogue api-catalogue:0.7.3, embedding ghcr.io/huggingface/text-embeddings-inference:cpu-1.9.4, grafana grafana/grafana:13.3.0, node-exporter prom/node-exporter:v1.12.1, prometheus prom/prometheus:v3.15.1, sonde monitorage-sonde:0.5.1.
- Prometheus : 8 s d'attente d'un relevé postérieur au lever (borne 30 s, cibles de Prometheus)
