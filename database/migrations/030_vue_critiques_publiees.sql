-- 030 — les critiques publiées des libraires, lisibles par la construction du corpus :
-- la vue `application.v_critiques_publiees` (corpus v3).
--
-- POURQUOI UNE VUE
--
-- La construction d'une version du corpus (module 05, `corpus.construire_version`) fait
-- un document par critique publiée d'un libraire. Elle a besoin du texte, de la note,
-- du label, du tome, des dates et du nom affiché de celui qui signe — et de rien
-- d'autre. La vue est la seule porte par laquelle elle lit le schéma `application` :
-- les critiques au statut `publiee` seulement (une critique retirée n'en sort pas), et,
-- du compte, le seul nom affiché. Ni l'identifiant du compte, ni le pseudonyme de
-- connexion, ni l'empreinte du mot de passe, ni aucune autre colonne des comptes.
--
-- PÉRIMÈTRE — une vue, aucun droit : aucun `GRANT`, aucun rôle créé, aucune table,
-- aucune colonne, aucune donnée. Les composants qui écrivent le corpus tournent sous
-- `postgres` (préproduction, chaîne de livraison du modèle), qui la lit sans droit.
--
-- ÉLÉVATION DÉCLARÉE. Le module 05 lit pour la première fois une donnée du schéma
-- `application`, par cette vue et par elle seule. La vue n'est pas `security_invoker` :
-- elle lit `application.critiques` et `application.comptes` avec les droits de son
-- propriétaire (même construction que `manga.v_pseudonymes`, 024). Comme aucun droit
-- n'est accordé sur elle, seul son propriétaire et les superutilisateurs la lisent.
--
-- DROITS RÉELS, relevés sur base jetable après la migration, le 9 décembre 2026
-- (19 rôles dans le conteneur, droits par défaut compris) : la vue a pour propriétaire
-- `postgres` et une liste de droits vide ; la lisent `postgres` (superutilisateur) et le
-- rôle prédéfini `pg_read_all_data`, qui lit déjà les deux tables jointes ; `app_rw` lit
-- les tables, pas la vue ; les seuls droits par défaut de la base visent `manga` et
-- `bench`, aucun le schéma `application` ni tous les schémas. Aucun rôle n'y gagne une
-- lecture qu'il n'avait pas déjà sur les tables (`test_vue_critiques_publiees.py`).
--
-- CE QUE 030 NE CHANGE PAS. `app_rw` (027) garde exactement ses droits sur les tables
-- et n'en gagne aucun sur la vue ; `manga_ro` (012), `verif_ro` (022) et `modele_ro`
-- (023) n'ont rien dans `application` et n'y gagnent rien.
--
-- EN ATTENTE. Absente de la production jusqu'à la spec de mise en production du
-- corpus v3 : déclarée dans `verification/migrations_en_attente.tsv`.

CREATE VIEW application.v_critiques_publiees AS
SELECT c.id,
       c.series_id,
       c.volume_libelle,
       c.texte,
       c.note,
       c.label,
       c.publie_le,
       c.modifie_le,
       k.nom_affiche
  FROM application.critiques c
  JOIN application.comptes k ON k.id = c.compte_id
 WHERE c.statut = 'publiee';

COMMENT ON VIEW application.v_critiques_publiees IS
    'Les critiques publiées des libraires (statut publiee), avec le seul nom affiché '
    'du compte : la porte de lecture de la construction du corpus (module 05, '
    'corpus.construire_version). Ni identifiant de compte, ni pseudonyme, ni empreinte. '
    'Aucun droit accordé. Migration 030.';
