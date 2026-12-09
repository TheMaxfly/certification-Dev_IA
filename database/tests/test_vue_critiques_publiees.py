"""Migration 030 — la vue des critiques publiées, `application.v_critiques_publiees`
(corpus v3, spec 01).

En une phrase : la vue rend les critiques au statut `publiee`, avec le seul nom affiché
du compte qui signe ; elle n'accorde aucun droit, et aucun rôle n'y gagne une lecture
qu'il n'avait pas déjà sur les tables (précision P2 de Max, relevée ici sur base
jetable : rôles du conteneur, droits par défaut du schéma compris).

Les comptes, les textes et les noms d'essai sont factices ; aucun test ne lit la base
réelle.
"""

from __future__ import annotations

import psycopg
import pytest
from conftest import harnais, migrate
from test_schema_application import Role, creer_role, refuse, sous

FICHIER = migrate.MIGRATIONS_DIR / "030_vue_critiques_publiees.sql"
VUE = "application.v_critiques_publiees"
#: Les colonnes de la vue, dans l'ordre : ni compte, ni pseudonyme, ni empreinte.
COLONNES = (
    "id",
    "series_id",
    "volume_libelle",
    "texte",
    "note",
    "label",
    "publie_le",
    "modifie_le",
    "nom_affiche",
)

#: Tous les droits de niveau base, tous bénéficiaires : relations, colonnes, schémas,
#: la base, les droits par défaut.
DROITS_DE_LA_BASE = """
SELECT 'relation', n.nspname || '.' || c.relname, a.grantee::regrole::text,
       a.privilege_type
  FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace,
       aclexplode(c.relacl) a
UNION ALL
SELECT 'colonne', n.nspname || '.' || c.relname || '.' || t.attname,
       a.grantee::regrole::text, a.privilege_type
  FROM pg_attribute t JOIN pg_class c ON c.oid = t.attrelid
  JOIN pg_namespace n ON n.oid = c.relnamespace, aclexplode(t.attacl) a
UNION ALL
SELECT 'schema', s.nspname, a.grantee::regrole::text, a.privilege_type
  FROM pg_namespace s, aclexplode(s.nspacl) a
UNION ALL
SELECT 'base', d.datname, a.grantee::regrole::text, a.privilege_type
  FROM pg_database d, aclexplode(d.datacl) a WHERE d.datname = current_database()
UNION ALL
SELECT 'defaut', coalesce(d.defaclnamespace::regnamespace::text, '(tous)') || ':'
       || d.defaclobjtype::text, a.grantee::regrole::text, a.privilege_type
  FROM pg_default_acl d, aclexplode(d.defaclacl) a
ORDER BY 1, 2, 3, 4
"""

#: Les rôles non superutilisateurs du conteneur qui peuvent lire une relation.
LECTEURS = """
SELECT r.rolname FROM pg_roles r
 WHERE NOT r.rolsuper AND has_table_privilege(r.oid, %s::regclass, 'SELECT')
 ORDER BY 1
"""


@pytest.fixture(scope="module")
def role_app(conteneur_postgres: str, gabarit: str) -> Role:
    """Un rôle de connexion de test, membre de app_rw (créé par le gabarit)."""
    del gabarit
    return creer_role(conteneur_postgres, "essai_vue030", "app_rw")


def libraire(cx: psycopg.Connection, pseudo: str, nom: str) -> int:
    return cx.execute(
        "INSERT INTO application.comptes (pseudo, nom_affiche, role, hachage)"
        " VALUES (%s, %s, 'libraire', '$argon2id$v=19$factice') RETURNING id",
        (pseudo, nom),
    ).fetchone()[0]


def critique(
    cx: psycopg.Connection,
    compte_id: int,
    series_id: int,
    statut: str = "publiee",
    tome: str | None = None,
    label: str | None = None,
) -> int:
    return cx.execute(
        "INSERT INTO application.critiques (compte_id, series_id, volume_url,"
        " volume_libelle, texte, note, label, statut)"
        " VALUES (%s, %s, %s, %s, %s, 7, %s, %s) RETURNING id",
        (
            compte_id,
            series_id,
            f"https://exemple.invalid/tome/{series_id}" if tome else None,
            tome,
            f"Un texte factice et neutre sur la série {series_id}.",
            label,
            statut,
        ),
    ).fetchone()[0]


# --------------------------------------------------------------------------- #
#  Le fichier
# --------------------------------------------------------------------------- #
def test_030_ne_cree_qu_une_vue_et_n_accorde_rien():
    lignes = [
        ligne
        for ligne in FICHIER.read_text(encoding="utf-8").splitlines()
        if ligne.strip() and not ligne.lstrip().startswith("--")
    ]
    code = "\n".join(lignes).upper()
    ordres = [
        instruction.split()[0] for instruction in code.split(";") if instruction.strip()
    ]

    assert ordres == ["CREATE", "COMMENT"]
    assert "GRANT" not in code and "REVOKE" not in code
    assert "DROP" not in code and "ALTER" not in code
    assert "SECURITY_INVOKER" not in code


def test_030_passe_sur_une_base_vide(conteneur_postgres):
    with harnais.base_vide(conteneur_postgres) as dsn:
        harnais.migrer(dsn)
        with psycopg.connect(dsn) as cx:
            (vue,) = cx.execute(f"SELECT to_regclass('{VUE}')::text").fetchone()

    assert vue == VUE


# --------------------------------------------------------------------------- #
#  Ce que la vue rend
# --------------------------------------------------------------------------- #
def test_la_vue_ne_rend_que_les_critiques_publiees(base_migree):
    with psycopg.connect(base_migree) as cx:
        a = libraire(cx, "libraire_essai", "Librairie Essai")
        publiees = [critique(cx, a, 101), critique(cx, a, 102, tome="Tome 2")]
        critique(cx, a, 103, statut="retiree")
        lues = [r[0] for r in cx.execute(f"SELECT id FROM {VUE} ORDER BY id")]

    assert lues == publiees


def test_les_colonnes_de_la_vue_exactement(base_migree):
    with psycopg.connect(base_migree) as cx:
        colonnes = tuple(
            r[0]
            for r in cx.execute(
                "SELECT attname FROM pg_attribute WHERE attrelid = %s::regclass"
                " AND attnum > 0 AND NOT attisdropped ORDER BY attnum",
                (VUE,),
            )
        )

    assert colonnes == COLONNES
    assert not {"compte_id", "pseudo", "hachage", "statut"} & set(colonnes)


def test_le_nom_affiche_est_celui_du_compte_qui_signe(base_migree):
    with psycopg.connect(base_migree) as cx:
        a = libraire(cx, "libraire_essai", "Librairie Essai")
        b = libraire(cx, "libraire_demo", "Librairie Démo")
        ca = critique(cx, a, 101, label="coup_de_coeur")
        cb = critique(cx, b, 101, tome="Tome 1")
        lus = cx.execute(
            f"SELECT id, nom_affiche, volume_libelle, label, note FROM {VUE}"
            " ORDER BY id"
        ).fetchall()

    assert lus == [
        (ca, "Librairie Essai", None, "coup_de_coeur", 7),
        (cb, "Librairie Démo", "Tome 1", None, 7),
    ]


# --------------------------------------------------------------------------- #
#  Les droits réels (P2)
# --------------------------------------------------------------------------- #
def test_030_ne_change_aucun_droit_de_la_base(base):
    """Jusqu'à 029, puis 030 : tous les droits de niveau base, tous bénéficiaires et
    droits par défaut compris, sont les mêmes ; la vue n'a aucune entrée."""
    harnais.migrer(base, "029")
    with psycopg.connect(base) as cx:
        avant = cx.execute(DROITS_DE_LA_BASE).fetchall()
    harnais.migrer(base, "030")
    with psycopg.connect(base) as cx:
        apres = cx.execute(DROITS_DE_LA_BASE).fetchall()
        (acl,) = cx.execute(
            "SELECT relacl::text FROM pg_class WHERE oid = %s::regclass", (VUE,)
        ).fetchone()
        defauts_du_schema = cx.execute(
            "SELECT count(*) FROM pg_default_acl"
            " WHERE defaclnamespace = 'application'::regnamespace"
        ).fetchone()[0]

    assert avant, "aucun droit relevé à 029 : le test ne prouverait rien"
    assert apres == avant
    assert acl is None, "la vue porte une liste de droits"
    assert defauts_du_schema == 0


def test_aucun_role_ne_gagne_une_lecture_par_la_vue(base_migree, role_app):
    """Les rôles non superutilisateurs qui lisent la vue lisent déjà les deux tables
    qu'elle joint ; le rôle de l'application lui-même ne la lit pas."""
    del role_app  # présent dans le conteneur : un membre de app_rw est éprouvé
    with psycopg.connect(base_migree) as cx:
        vue = {r[0] for r in cx.execute(LECTEURS, (VUE,))}
        critiques = {r[0] for r in cx.execute(LECTEURS, ("application.critiques",))}
        comptes = {r[0] for r in cx.execute(LECTEURS, ("application.comptes",))}
        membres_app = {
            r[0]
            for r in cx.execute(
                "SELECT r.rolname FROM pg_roles r"
                " WHERE pg_has_role(r.oid, 'app_rw', 'MEMBER')"
            )
        }

    assert vue <= critiques & comptes
    assert len(membres_app) >= 2, "app_rw et le rôle d'essai : sentinelle"
    assert not vue & membres_app, "un membre de app_rw lit la vue"
    # Seul lecteur non superutilisateur : le rôle prédéfini de PostgreSQL qui lit
    # toutes les données, et qui lit déjà les tables.
    assert vue == {"pg_read_all_data"}


def test_un_membre_de_app_rw_ne_lit_pas_la_vue(base_migree, role_app):
    with sous(base_migree, role_app) as cx:
        refuse(cx, f"SELECT count(*) FROM {VUE}")
        (n,) = cx.execute("SELECT count(*) FROM application.critiques").fetchone()

    assert n == 0, "le témoin : la table lui reste lisible"
