-- 031 — l'encodage dérivé : un encodage cite son parent et le nombre de vecteurs qu'il
-- en a repris (corpus v3).
--
-- POURQUOI
--
-- Une version du corpus recopie les fragments de sa parente et en ajoute quelques-uns
-- (module 05, `corpus.construire_version`). Les vecteurs des fragments inchangés sont
-- REPRIS de l'encodage parent, à l'identique ; seuls les autres sont encodés par le
-- service (module 09, `service_embedding.encodage --parent`). La ligne du registre décrit
-- ce qui a encodé les ajouts (outil, version, image : ceux de l'instance en marche) ;
-- deux colonnes disent le reste :
--
--   encodage_parent_id   l'encodage dont les vecteurs ont été repris ;
--   nb_vecteurs_repris   combien, posé à la clôture avec `nb_fragments`.
--
-- LA RÈGLE, tenue par la base (décision de Max du 9 décembre 2026, arrêt 1 de la
-- spec 02) : le nombre de vecteurs repris est présent si, et seulement si, l'encodage a
-- un parent ET est terminé. Un encodage ordinaire : les deux colonnes nulles. Un
-- encodage dérivé en cours : son parent, sans nombre — c'est ce qui permet à l'encodeur
-- de refuser une relance qui changerait de parent. Terminé : les deux. Le nombre repris
-- ne dépasse pas le nombre de fragments.
--
-- LA CLÉ vers le parent porte aussi le modèle (cible : `encodages_id_modele_key`, 020) :
-- le parent existe et est un encodage du même modèle. Les autres conditions d'un parent
-- (terminé, même révision, même dimension, même précision, mêmes préfixes, autre corpus)
-- sont celles de l'encodeur, vérifiées avant toute écriture.
--
-- PÉRIMÈTRE — deux colonnes nullables et leurs contraintes sur `bench.encodages` ;
-- aucune table, aucune vue, aucune donnée, aucun droit, aucune élévation. Les lignes
-- existantes ont les deux colonnes nulles et restent valides. `modele_ro` (023) lit la
-- table entière : il lit aussi les deux colonnes.
--
-- EN ATTENTE. Absente de la production jusqu'à la spec de mise en production du
-- corpus v3 : déclarée dans `verification/migrations_en_attente.tsv`.

ALTER TABLE bench.encodages
    ADD COLUMN encodage_parent_id bigint,
    ADD COLUMN nb_vecteurs_repris integer
        CONSTRAINT encodages_nb_vecteurs_repris_check CHECK (nb_vecteurs_repris >= 0),
    ADD CONSTRAINT encodages_parent_fkey FOREIGN KEY (encodage_parent_id, modele)
        REFERENCES bench.encodages (encodage_id, modele),
    ADD CONSTRAINT encodages_derive_check CHECK (
        (nb_vecteurs_repris IS NOT NULL)
        = (encodage_parent_id IS NOT NULL AND termine_le IS NOT NULL)
    ),
    ADD CONSTRAINT encodages_repris_check CHECK (nb_vecteurs_repris <= nb_fragments);

COMMENT ON COLUMN bench.encodages.encodage_parent_id IS
    'L''encodage dont les vecteurs des fragments inchangés ont été repris (encodage '
    'dérivé). Nul pour un encodage ordinaire. Même modèle (clé). Migration 031.';
COMMENT ON COLUMN bench.encodages.nb_vecteurs_repris IS
    'Les vecteurs repris du parent, posé à la clôture : présent si, et seulement si, '
    'l''encodage a un parent et est terminé. Au plus nb_fragments. Migration 031.';
