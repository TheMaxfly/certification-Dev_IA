# Rapport de livraison — critiques_libraires_v3 — 20261211T211927Z_critiques_libraires_v3

**Code de sortie : 0 (PROMOTION_PROPOSEE)** — toutes les étapes tenues, règle tenue ; arrêt avant la promotion.

## Ce qui a été jugé

| Objet | Valeur |
|---|---|
| Environnement | préproduction, base `apimanga_preprod` |
| Dossier des échantillons | `09_service_embedding/mesures/equivalence_preprod` |
| Candidat | `14_chaine/candidats/critiques_libraires_v3.toml` — la version dérivée du corpus : le v2 hérité à l'identique, les critiques des libraires ajoutées, les vecteurs du parent repris |
| Commit | `1937ee288181ed8e4736956ee0035d7cbb26047c` |
| Corpus | v3 |
| Encodage | 4 |
| Mesure | n° 8 ; run `9528659c13d94e3c8688b2795986dd2a` (E3-chaine-preprod) |
| Résultat | global 31 / 59 ; reconnaissance 21 / 23 ; proposition 10 / 36 ; nDCG@10 0,3740 |
| Règle | `10_mesures_recherche/config/promotion_corpus_v3.toml`, commit `9b0be7d333948a205f7a2e557c258ea235925b08` du 2026-12-10T14:30:42+01:00 |
| Verdict | promotion proposée |
| Conditions manquantes | — |
| Image de l'API | `sha256:2b5434e59d507db3c7ae79c42dbbc6f885a8d5b61633a6ec6a1a8f2e4f739492` |

## La version dérivée

| Objet | Valeur |
|---|---|
| Corpus parent | v2 |
| Encodage parent | 3 |
| Vecteurs | 77 006 repris, 8 encodés |
| Équivalence, les ajouts | 8 fragments, cosinus minimal 1,00000, equivalent ; 2 porteur(s) d'un homonyme admis |
| Équivalence, les repris (mesure de la cohabitation des deux origines) | 200 fragments, cosinus minimal 1,00000, equivalent |
| Démonstration | tenue (3 / 3) |

| Rang | Document | Tenue |
|---|---|---|
| 1 | `critique_libraire:3` | oui |
| 2 | `critique_libraire:4` | oui |
| 3 | `critique_libraire:8` | oui |

## Les étapes

| N° | Étape | Statut | Durée (s) | Détail |
|---|---|---|---|---|
| 0 | Préalables | tenue | 0,2 | base : apimanga_preprod ; dossier : `09_service_embedding/mesures/equivalence_preprod` ; commit : `1937ee28…` ; instance : embeddinggemma ; encodage en service : 3 |
| 1 | Tester les données | tenue | 1 551,9 | jeu : `31712b0d…` ; reconstruction à blanc : documents ajoutés (critique_libraire 8, kitsu_synopsis 37 049, ms_review 11 041, ms_synopsis 8 685), fragments ajoutés (critique_libraire 8, kitsu 38 179, ms_review 27 934, ms_synopsis 10 893), critiques publiées 8 |
| 2 | Construire | tenue | 1 502,0 | construction : faite ; documents ajoutés : critique_libraire 8, kitsu_synopsis 37 049, ms_review 11 041, ms_synopsis 8 685 ; fragments ajoutés : critique_libraire 8, kitsu 38 179, ms_review 27 934, ms_synopsis 10 893 ; critiques publiées : 8 |
| 3 | Encoder | tenue | 42,8 | encodage : 4 ; encodage parent : 3 ; vecteurs repris : 77 006 ; vecteurs encodés : 8 ; vecteurs : 77 014 ; fragments : 77 014 ; durée de l'encodage : 3,1 s ; mémoire vidéo de la carte au plus haut : 0,09 Go ; mémoire vive au plus haut (cache de fichiers compris) : 3,11 Go |
| 4 | Tester le modèle | tenue | 112,2 | échantillon : `09_service_embedding/mesures/equivalence_preprod/encodage_4.json` ; verdict : equivalent ; cosinus minimal : 0,99999889 ; fragments comparés : 208 ; sous 0,999 : 0 |
| 5 | Évaluer | tenue | 28,4 | run : `9528659c…` ; expérience : E3-chaine-preprod ; global (atteignables) : hit_rate@5 0,4407, hit_rate@10 0,5254, mrr@10 0,3653, ndcg@10 0,3740 ; global (toutes) : hit_rate@5 0,4407, hit_rate@10 0,5254, mrr@10 0,3653, ndcg@10 0,3740 |
| 6 | Valider | tenue | 19,2 | promotion proposée : global 31 / 59 ; reconnaissance 21 / 23 ; proposition 10 / 36 ; nDCG@10 0,3740 |
| 7 | Packaging | tenue | 0,7 | image : api-modele:1.5.2-preprod ; empreinte : `sha256:2b5434e5…` ; cache : toutes les étapes reprises du cache (18), même contenu (l'empreinte peut changer : métadonnées) |

## Ensuite

commiter le rapport (14_chaine/livraisons/20261211T211927Z_critiques_libraires_v3.md et .json) — docs(chaine): rapport de livraison 20261211T211927Z_critiques_libraires_v3 — et le pousser ; puis, si Max promeut : make chaine-promouvoir LIVRAISON=20261211T211927Z_critiques_libraires_v3 MOTIF="…"
