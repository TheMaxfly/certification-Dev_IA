"""Migration 031 — l'encodage dérivé : le parent d'un encodage et le nombre de vecteurs
qu'il en a repris (corpus v3, spec 02), sur base JETABLE.

La règle, tenue par la base (décision de Max du 2026-12-09, arrêt 1, point 2) : le
nombre de vecteurs repris est présent si, et seulement si, l'encodage a un parent ET est
terminé ; il ne dépasse pas le nombre de fragments et n'est pas négatif. La clé vers le
parent porte le modèle : le parent existe et encode avec le même modèle. Les autres
conditions d'un parent sont celles de l'encodeur (module 09), pas de la base.

Les encodages d'essai sont factices ; aucun test ne lit la base réelle.
"""

from __future__ import annotations

import psycopg
import pytest
from conftest import harnais, migrate

FICHIER = migrate.MIGRATIONS_DIR / "031_encodages_derives.sql"
REVISION = "5617a9f61b028005a4858fdac845db406aefb181"


def digest(lettre: str) -> str:
    return "sha256:" + lettre * 64


def encodage(cx, modele="BAAI/bge-m3", dimension=1024, **champs) -> int:
    """Un encodage d'essai ; un autre `image_digest` suffit à en faire un autre."""
    valeurs = {
        "modele": modele,
        "revision": REVISION,
        "dimension": dimension,
        "precision_calcul": "float32",
        "prefixe_document": "",
        "prefixe_requete": "",
        "outil": "text-embeddings-inference",
        "outil_version": "1.9.4",
        "image": "ghcr.io/huggingface/text-embeddings-inference:86-1.9.4",
        "image_digest": digest("b"),
        "taille_lot": 16,
    } | champs
    colonnes = ", ".join(valeurs)
    marques = ", ".join(["%s"] * len(valeurs))
    return cx.execute(
        f"INSERT INTO bench.encodages ({colonnes}) VALUES ({marques})"  # nosec B608 — noms de colonnes fixes
        " RETURNING encodage_id",
        list(valeurs.values()),
    ).fetchone()[0]


def parent_termine(cx) -> int:
    eid = encodage(cx)
    cx.execute(
        "UPDATE bench.encodages SET termine_le = now(), nb_fragments = 3"
        " WHERE encodage_id = %s",
        (eid,),
    )
    return eid


def clore(cx, eid: int, *, fragments: int, repris: int | None) -> None:
    cx.execute(
        "UPDATE bench.encodages SET termine_le = now(), nb_fragments = %s,"
        " nb_vecteurs_repris = %s WHERE encodage_id = %s",
        (fragments, repris, eid),
    )


# --------------------------------------------------------------------------- #
#  Le fichier
# --------------------------------------------------------------------------- #
def test_031_n_ajoute_que_deux_colonnes_et_leurs_contraintes():
    texte = FICHIER.read_text(encoding="utf-8")
    lignes = [
        ligne
        for ligne in texte.splitlines()
        if ligne.strip() and not ligne.lstrip().startswith("--")
    ]
    code = "\n".join(lignes).upper()
    ordres = [
        " ".join(instruction.split()[:3])
        for instruction in code.split(";")
        if instruction.strip()
    ]

    assert ordres == [
        "ALTER TABLE BENCH.ENCODAGES",
        "COMMENT ON COLUMN",
        "COMMENT ON COLUMN",
    ]
    for interdit in ("GRANT", "REVOKE", "DROP", "CREATE", "SECURITY", "ROLE", "UPDATE"):
        assert interdit not in code, interdit
    # L'en-tête dit ce que la migration n'est pas, et qu'elle attend la production.
    assert "aucune élévation" in texte
    assert "EN ATTENTE" in texte


def test_031_passe_sur_une_base_vide(conteneur_postgres):
    with harnais.base_vide(conteneur_postgres) as dsn:
        harnais.migrer(dsn)
        with psycopg.connect(dsn) as cx:
            appliquees = {
                v
                for (v,) in cx.execute(
                    "SELECT version FROM public.schema_migrations"
                ).fetchall()
            }
    assert "031" in appliquees


# --------------------------------------------------------------------------- #
#  Les colonnes
# --------------------------------------------------------------------------- #
def test_les_deux_colonnes_nullables_et_commentees(base_migree):
    with psycopg.connect(base_migree) as cx:
        colonnes = cx.execute(
            "SELECT a.attname, format_type(a.atttypid, a.atttypmod), a.attnotnull,"
            "       col_description(a.attrelid, a.attnum)"
            " FROM pg_attribute a"
            " WHERE a.attrelid = 'bench.encodages'::regclass"
            "   AND a.attname IN ('encodage_parent_id', 'nb_vecteurs_repris')"
            " ORDER BY a.attname"
        ).fetchall()
    assert [(nom, type_, nn) for nom, type_, nn, _ in colonnes] == [
        ("encodage_parent_id", "bigint", False),
        ("nb_vecteurs_repris", "integer", False),
    ]
    assert all("Migration 031" in commentaire for *_, commentaire in colonnes)


def test_les_lignes_existantes_restent_valides(conteneur_postgres):
    """Un encodage ordinaire en cours et un terminé, inscrits avant la 031."""
    with harnais.base_vide(conteneur_postgres) as dsn:
        harnais.migrer(dsn, "030")
        with psycopg.connect(dsn) as cx:
            en_cours = encodage(cx, image_digest=digest("e"))
            termine = parent_termine(cx)
        harnais.migrer(dsn)
        with psycopg.connect(dsn) as cx:
            lignes = cx.execute(
                "SELECT encodage_id, encodage_parent_id, nb_vecteurs_repris"
                " FROM bench.encodages ORDER BY encodage_id"
            ).fetchall()
            non_validees = cx.execute(
                "SELECT conname FROM pg_constraint"
                " WHERE conrelid = 'bench.encodages'::regclass AND NOT convalidated"
            ).fetchall()
    assert lignes == [(en_cours, None, None), (termine, None, None)]
    assert non_validees == []


# --------------------------------------------------------------------------- #
#  La règle : le nombre si, et seulement si, un parent et la clôture
# --------------------------------------------------------------------------- #
def test_un_encodage_ordinaire_se_clot_sans_nombre(base_migree):
    with psycopg.connect(base_migree) as cx:
        eid = encodage(cx)
        clore(cx, eid, fragments=3, repris=None)


def test_un_nombre_sans_parent_est_refuse(base_migree):
    with psycopg.connect(base_migree) as cx:
        eid = encodage(cx)
        with pytest.raises(
            psycopg.errors.CheckViolation, match="encodages_derive_check"
        ):
            clore(cx, eid, fragments=3, repris=0)


def test_un_derive_termine_sans_nombre_est_refuse(base_migree):
    with psycopg.connect(base_migree) as cx:
        parent = parent_termine(cx)
        eid = encodage(cx, image_digest=digest("d"), encodage_parent_id=parent)
        with pytest.raises(
            psycopg.errors.CheckViolation, match="encodages_derive_check"
        ):
            clore(cx, eid, fragments=3, repris=None)


def test_un_nombre_avant_la_cloture_est_refuse(base_migree):
    with psycopg.connect(base_migree) as cx:
        parent = parent_termine(cx)
        with pytest.raises(
            psycopg.errors.CheckViolation, match="encodages_derive_check"
        ):
            encodage(
                cx,
                image_digest=digest("d"),
                encodage_parent_id=parent,
                nb_vecteurs_repris=0,
            )


def test_un_derive_en_cours_puis_clos_est_admis(base_migree):
    """En cours : son parent, sans nombre. Clos : les deux ; tout repris, admis."""
    with psycopg.connect(base_migree) as cx:
        parent = parent_termine(cx)
        eid = encodage(cx, image_digest=digest("d"), encodage_parent_id=parent)
        clore(cx, eid, fragments=5, repris=5)
        ligne = cx.execute(
            "SELECT encodage_parent_id, nb_fragments, nb_vecteurs_repris"
            " FROM bench.encodages WHERE encodage_id = %s",
            (eid,),
        ).fetchone()
    assert ligne == (parent, 5, 5)


def test_un_nombre_superieur_aux_fragments_est_refuse(base_migree):
    with psycopg.connect(base_migree) as cx:
        parent = parent_termine(cx)
        eid = encodage(cx, image_digest=digest("d"), encodage_parent_id=parent)
        with pytest.raises(
            psycopg.errors.CheckViolation, match="encodages_repris_check"
        ):
            clore(cx, eid, fragments=5, repris=6)


def test_un_nombre_negatif_est_refuse(base_migree):
    with psycopg.connect(base_migree) as cx:
        parent = parent_termine(cx)
        eid = encodage(cx, image_digest=digest("d"), encodage_parent_id=parent)
        with pytest.raises(
            psycopg.errors.CheckViolation, match="encodages_nb_vecteurs_repris_check"
        ):
            clore(cx, eid, fragments=5, repris=-1)


# --------------------------------------------------------------------------- #
#  La clé : le parent existe, et encode avec le même modèle
# --------------------------------------------------------------------------- #
def test_un_parent_inexistant_est_refuse(base_migree):
    with psycopg.connect(base_migree) as cx:
        with pytest.raises(
            psycopg.errors.ForeignKeyViolation, match="encodages_parent_fkey"
        ):
            encodage(cx, encodage_parent_id=999_999)


def test_un_parent_d_un_autre_modele_est_refuse(base_migree):
    with psycopg.connect(base_migree) as cx:
        parent = parent_termine(cx)  # BGE-M3
        with pytest.raises(
            psycopg.errors.ForeignKeyViolation, match="encodages_parent_fkey"
        ):
            encodage(
                cx,
                modele="google/embeddinggemma-300m",
                dimension=768,
                encodage_parent_id=parent,
            )
