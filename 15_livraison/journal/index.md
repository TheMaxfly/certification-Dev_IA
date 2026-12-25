# Journal des déploiements

Une ligne par déploiement, retour arrière ou arrêt, écrite par `livrer`
(`15_livraison/README.md`, « Le journal »).

| Horodatage (UTC) | Cible | Geste | Étiquette | Verdict | Journal |
|---|---|---|---|---|---|
| 2026-11-11 16:36:10 | staging | déploiement | `e4-livraison` | échec : compose.staging.up : la pile ne se lève pas | [20261111T163610Z_staging_e4-livraison.md](20261111T163610Z_staging_e4-livraison.md) |
| 2026-11-11 18:13:53 | staging | déploiement | `e4-livraison-1` | santé verte | [20261111T181353Z_staging_e4-livraison-1.md](20261111T181353Z_staging_e4-livraison-1.md) |
| 2026-11-11 18:23:21 | production | déploiement | `e4-livraison-1` | santé rouge | [20261111T182321Z_production_e4-livraison-1.md](20261111T182321Z_production_e4-livraison-1.md) |
| 2026-11-11 22:11:16 | production | retour arrière | `chaine-livraison` | santé rouge | [20261111T221116Z_production_chaine-livraison.md](20261111T221116Z_production_chaine-livraison.md) |
| 2026-11-11 22:19:27 | production | déploiement | `e4-livraison-1` | santé rouge | [20261111T221927Z_production_e4-livraison-1.md](20261111T221927Z_production_e4-livraison-1.md) |
| 2026-11-11 22:27:58 | production | déploiement | `e4-livraison-1` | santé rouge | [20261111T222758Z_production_e4-livraison-1.md](20261111T222758Z_production_e4-livraison-1.md) |
| 2026-11-12 22:37:02 | production | déploiement | `e4-livraison-journal` | santé rouge | [20261112T223702Z_production_e4-livraison-journal.md](20261112T223702Z_production_e4-livraison-journal.md) |
| 2026-11-13 14:24:02 | staging | déploiement | `e5-monitorage` | santé verte | [20261113T142402Z_staging_e5-monitorage.md](20261113T142402Z_staging_e5-monitorage.md) |
| 2026-11-13 16:44:54 | production | déploiement | `e5-monitorage` | santé verte | [20261113T164454Z_production_e5-monitorage.md](20261113T164454Z_production_e5-monitorage.md) |
| 2026-11-17 01:53:18 | staging | déploiement | `e5-incident` | santé verte | [20261117T015318Z_staging_e5-incident.md](20261117T015318Z_staging_e5-incident.md) |
| 2026-11-17 02:50:03 | production | déploiement | `e5-incident` | santé verte | [20261117T025003Z_production_e5-incident.md](20261117T025003Z_production_e5-incident.md) |
| 2026-12-03 16:56:11 | production | retour arrière | `e5-incident` | santé verte | [20261203T165611Z_production_e5-incident.md](20261203T165611Z_production_e5-incident.md) |
| 2026-12-05 15:55:25 | production | retour arrière | `e5-incident` | santé verte | [20261205T155525Z_production_e5-incident.md](20261205T155525Z_production_e5-incident.md) |
| 2026-12-07 03:46:44 | staging | déploiement | `serveur-profil-hote` | santé verte | [20261207T034644Z_staging_serveur-profil-hote.md](20261207T034644Z_staging_serveur-profil-hote.md) |
| 2026-12-07 15:51:51 | production | déploiement | `serveur-profil-hote` | santé verte | [20261207T155151Z_production_serveur-profil-hote.md](20261207T155151Z_production_serveur-profil-hote.md) |
| 2026-12-08 01:09:26 | staging | déploiement | `serveur-acces` | santé verte | [20261208T010926Z_staging_serveur-acces.md](20261208T010926Z_staging_serveur-acces.md) |
| 2026-12-08 01:33:08 | production | déploiement | `serveur-acces` | santé verte | [20261208T013308Z_production_serveur-acces.md](20261208T013308Z_production_serveur-acces.md) |
| 2026-12-15 08:56:57 | staging | déploiement | `corpus-v3-1` | santé verte | [20261215T085657Z_staging_corpus-v3-1.md](20261215T085657Z_staging_corpus-v3-1.md) |
| 2026-12-25 08:48:16 | staging | déploiement | `serveur-swagger` | santé verte | [20261225T084816Z_staging_serveur-swagger.md](20261225T084816Z_staging_serveur-swagger.md) |
| 2026-12-25 09:15:42 | staging | déploiement | `serveur-swagger` | santé verte | [20261225T091542Z_staging_serveur-swagger.md](20261225T091542Z_staging_serveur-swagger.md) |
| 2026-12-25 09:23:10 | staging | déploiement | `serveur-swagger` | santé verte | [20261225T092310Z_staging_serveur-swagger.md](20261225T092310Z_staging_serveur-swagger.md) |
