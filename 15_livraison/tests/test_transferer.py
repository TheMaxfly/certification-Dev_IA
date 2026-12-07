"""Le script de transfert vers le serveur (`serveur/transferer.sh`).

Le script copie une base, des rôles et des secrets vers une machine : il ne tourne
jamais dans un test. Les gardes relisent le vrai fichier et fixent ce qu'il ne doit
jamais faire : lever quoi que ce soit, supprimer une base ou un rôle, écrire dans la
base du poste, afficher un mot de passe, employer `sudo` à autre chose que
`sudo -n -u postgres psql`, porter un motif que les hooks refusent.

LES REFUS ET LES FILTRES SE JOUENT POUR DE VRAI : les fonctions du script sont sourcées
dans `bash`, et `serveur`, `psql_superviseur`, `psql_poste`, `pg_dump`, `pg_dumpall`
remplacés par des fonctions qui tracent leurs appels. Les mots de passe des essais sont
des valeurs factices (`<mot de passe …>`, `<empreinte>`).
"""

from __future__ import annotations

import os
import re
import subprocess  # nosec B404 — essai, commandes fixes
from pathlib import Path

import pytest
from conftest import MODULE
from outils_essai import relecture_reelle

from livraison import cibles

SCRIPT = MODULE / "serveur" / "transferer.sh"
DEPOT = MODULE.parent


def texte() -> str:
    return SCRIPT.read_text(encoding="utf-8")


def lignes_actives() -> list[str]:
    """Les lignes du script hors commentaires (les documents en ligne compris)."""
    return [
        ligne
        for ligne in texte().splitlines()
        if ligne.strip() and not ligne.lstrip().startswith("#")
    ]


def jouer(
    tmp_path: Path, corps: str, *, maison: Path | None = None
) -> subprocess.CompletedProcess[str]:
    """Le script sourcé, un dossier de travail dans `tmp_path`, puis `corps`."""
    travail = tmp_path / "travail"
    travail.mkdir(exist_ok=True)
    programme = f"""
source "{SCRIPT}"
TRAVAIL="{travail}"
T="{tmp_path}"
{corps}
"""
    env = None if maison is None else {**os.environ, "HOME": str(maison)}
    return subprocess.run(  # nosec B603 B607 — bash, programme fixe de l'essai
        ["bash", "-c", programme],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
        env=env,
    )


def liste_bash(tmp_path: Path, nom: str) -> list[str]:
    r = jouer(tmp_path, f'printf "%s\\n" "${{{nom}[@]}}"')
    assert r.returncode == 0, r.stderr
    return r.stdout.splitlines()


def test_01_le_script_se_lit_sans_erreur_de_syntaxe():
    r = subprocess.run(  # nosec B603 B607 — bash, chemin du dépôt
        ["bash", "-n", str(SCRIPT)], capture_output=True, text=True, check=False
    )
    assert r.returncode == 0, r.stderr


def test_02_arret_a_la_premiere_erreur_fichiers_prives_aucune_trace_des_commandes():
    assert re.search(r"^set -euo pipefail$", texte(), re.MULTILINE)
    assert re.search(r"^umask 077$", texte(), re.MULTILINE)
    actif = "\n".join(lignes_actives())
    for interdit in (r"\bset -[a-z]*x", r"\bbash -[a-z]*x", r"xtrace"):
        assert not re.search(interdit, actif), interdit


def test_03_aucun_motif_que_les_hooks_refusent(tmp_path: Path):
    assert relecture_reelle(tmp_path)(texte()) == []


def test_04_le_script_ne_leve_rien():
    actif = "\n".join(lignes_actives())
    for interdit in (
        r"\blivrer\b",
        r"\bdeployer\b",
        r"\bdocker\s+(compose|run|start|create|restart)\b",
        r"\bdocker-compose\s",
        r"\bsystemctl\b",
        r"\bmake\b",
    ):
        assert not re.search(interdit, actif), interdit


def test_05_jamais_une_base_ni_un_role_supprimes():
    actif = "\n".join(lignes_actives())
    for interdit in (
        r"\bdropdb\b",
        r"\bdropuser\b",
        r"(?i)\bdrop\s+(database|role|user|owned|schema)\b",
        r"--clean\b",
        r"\bpg_dropcluster\b",
    ):
        assert not re.search(interdit, actif), interdit


def test_06_seule_commande_sous_sudo_au_serveur_psql_sous_postgres():
    sudos = [ligne for ligne in lignes_actives() if re.search(r"\bsudo\b", ligne)]
    assert sudos, "la commande de psql_superviseur a disparu"
    for ligne in sudos:
        for m in re.finditer(r"\bsudo\b", ligne):
            assert ligne[m.start() :].startswith("sudo -n -u postgres psql "), ligne


DOUBLES_BASE = """
: >"$T/trace"
psql_poste() { echo "psql_poste" >>"$T/trace"; cat >/dev/null; echo 0; }
pg_dump() { echo "pg_dump" >>"$T/trace"; }
pg_dumpall() { echo "pg_dumpall" >>"$T/trace"; }
serveur() { echo "serveur $*" >>"$T/trace"; cat >/dev/null; }
"""


@pytest.mark.parametrize("compte", ["1", ""], ids=["base-presente", "compte-vide"])
def test_07_une_base_presente_au_serveur_arrete_tout(tmp_path: Path, compte: str):
    r = jouer(
        tmp_path,
        DOUBLES_BASE
        + f'psql_superviseur() {{ cat >/dev/null; echo "{compte}"; }}\netape_base',
    )
    assert r.returncode == 1
    assert "existe déjà" in r.stderr
    assert (tmp_path / "trace").read_text(encoding="utf-8") == ""


def test_07_temoin_base_absente_la_garde_laisse_passer(tmp_path: Path):
    r = jouer(
        tmp_path,
        DOUBLES_BASE + 'psql_superviseur() { cat >/dev/null; echo "0"; }\netape_base',
    )
    assert "existe déjà" not in r.stderr
    assert "psql_poste" in (tmp_path / "trace").read_text(encoding="utf-8")


def test_07_un_role_present_au_serveur_arrete_le_chargement(tmp_path: Path):
    r = jouer(
        tmp_path,
        DOUBLES_BASE + 'psql_superviseur() { cat >/dev/null; echo "2"; }\netape_roles',
    )
    assert r.returncode == 1
    assert "existent déjà" in r.stderr
    assert (tmp_path / "trace").read_text(encoding="utf-8") == ""


DUMP_DES_ROLES = """\
--
-- PostgreSQL database cluster dump
--
\\restrict essai
SET default_transaction_read_only = off;
CREATE ROLE app_rw;
ALTER ROLE app_rw WITH NOSUPERUSER INHERIT NOLOGIN NOBYPASSRLS;
CREATE ROLE max;
ALTER ROLE max WITH SUPERUSER INHERIT CREATEROLE CREATEDB LOGIN PASSWORD '<empreinte>';
CREATE ROLE maxime;
ALTER ROLE maxime WITH NOSUPERUSER INHERIT LOGIN PASSWORD '<empreinte>';
CREATE ROLE postgres;
ALTER ROLE postgres WITH SUPERUSER LOGIN BYPASSRLS PASSWORD '<empreinte>';
CREATE ROLE modele_api;
ALTER ROLE modele_api WITH NOSUPERUSER INHERIT LOGIN PASSWORD '<empreinte>';
CREATE ROLE modele_api_essai;
ALTER ROLE modele_api_essai WITH NOSUPERUSER INHERIT LOGIN;
CREATE ROLE modele_ro;
ALTER ROLE modele_ro WITH NOSUPERUSER INHERIT NOLOGIN;
ALTER ROLE modele_api SET default_transaction_read_only TO 'on';
ALTER ROLE maxime SET search_path TO 'public';
ALTER ROLE modele_api IN DATABASE apimanga SET work_mem TO '64MB';
--
-- Role memberships
--
GRANT modele_ro TO modele_api WITH INHERIT TRUE GRANTED BY postgres;
GRANT modele_ro TO maxime WITH INHERIT TRUE GRANTED BY postgres;
GRANT pg_read_all_data TO modele_api GRANTED BY postgres;
\\unrestrict essai
"""

ROLES_FILTRES = """\
CREATE ROLE app_rw;
ALTER ROLE app_rw WITH NOSUPERUSER INHERIT NOLOGIN NOBYPASSRLS;
ALTER ROLE postgres WITH SUPERUSER LOGIN BYPASSRLS PASSWORD '<empreinte>';
CREATE ROLE modele_api;
ALTER ROLE modele_api WITH NOSUPERUSER INHERIT LOGIN PASSWORD '<empreinte>';
CREATE ROLE modele_ro;
ALTER ROLE modele_ro WITH NOSUPERUSER INHERIT NOLOGIN;
ALTER ROLE modele_api SET default_transaction_read_only TO 'on';
GRANT modele_ro TO modele_api WITH INHERIT TRUE GRANTED BY postgres;
"""


def test_08_le_filtre_des_roles_ne_garde_que_les_roles_retenus(tmp_path: Path):
    (tmp_path / "dump").write_text(DUMP_DES_ROLES, encoding="utf-8")
    r = jouer(
        tmp_path,
        'filtre_roles <"$T/dump" | tee "$T/filtre" >/dev/null\n'
        'compter_roles <"$T/filtre"',
    )
    assert r.returncode == 0, r.stderr
    assert (tmp_path / "filtre").read_text(encoding="utf-8") == ROLES_FILTRES
    # postgres existe au serveur : ses attributs, jamais sa création.
    assert r.stdout == "3 4 1 1\n"


FICHIER_PGPASS = """\
localhost:5432:apimanga:postgres:<mot de passe 1>
localhost:5432:postgres:postgres:<mot de passe 2>
localhost:5432:apimanga:verif_lecture:<mot de passe 3>
localhost:5432:apimanga:maxime:<mot de passe 4>
localhost:5432:template1:postgres:<mot de passe 5>
127.0.0.1:5432:apimanga:postgres:<mot de passe 6>
localhost:5433:apimanga:postgres:<mot de passe 7>
*:*:*:postgres:<mot de passe 8>
localhost:5432:postgres:verif_lecture:<mot de passe 9>
"""
RETENUES = FICHIER_PGPASS.splitlines(keepends=True)[:3]


def test_09_le_filtre_du_pgpass_ne_garde_que_trois_entrees(tmp_path: Path):
    (tmp_path / "pgpass").write_text(FICHIER_PGPASS, encoding="utf-8")
    r = jouer(tmp_path, 'filtre_pgpass <"$T/pgpass"')
    assert r.returncode == 0, r.stderr
    assert r.stdout == "".join(RETENUES)


def test_09_le_pgpass_est_copie_sans_qu_un_mot_de_passe_s_affiche(tmp_path: Path):
    maison = tmp_path / "maison"
    maison.mkdir()
    (maison / ".pgpass").write_text(FICHIER_PGPASS, encoding="utf-8")
    r = jouer(
        tmp_path,
        """
serveur() {
  case "$1" in
    *"cat > ~/.pgpass.transfert"*) cat >"$T/ecrit" ;;
    *"stat -c"*) sha256sum <"$T/ecrit" | cut -d' ' -f1; echo "600 max" ;;
    *) if [ -f "$T/ecrit" ]; then sha256sum <"$T/ecrit" | cut -d' ' -f1; fi ;;
  esac
}
etape_pgpass
""",
        maison=maison,
    )
    assert r.returncode == 0, r.stderr
    assert (tmp_path / "ecrit").read_text(encoding="utf-8") == "".join(RETENUES)
    assert "<mot de passe" not in r.stdout + r.stderr
    assert "localhost:5432:apimanga:postgres" in r.stdout


def secrets_des_compose() -> set[str]:
    """Les fichiers de secrets des Compose, par leur défaut, relatifs au dépôt."""
    trouves: set[str] = set()
    for compose in (
        "11_api_modele/docker-compose.yml",
        "12_application/compose.yaml",
        "13_monitorage/compose.yaml",
    ):
        dossier = (DEPOT / compose).parent
        for defaut in re.findall(
            r"^\s+file: \$\{[A-Z_]+:-([^}]+)\}$",
            (DEPOT / compose).read_text(encoding="utf-8"),
            re.MULTILINE,
        ):
            trouves.add(str((dossier / defaut).resolve().relative_to(DEPOT)))
    return trouves


def test_10_les_fichiers_copies_sont_ceux_des_compose_et_de_livrer(tmp_path: Path):
    assert liste_bash(tmp_path, "FICHIERS_ENV") == [*cibles.ENV_MODULES, cibles.ENV_13]
    assert set(liste_bash(tmp_path, "FICHIERS_SECRETS")) == secrets_des_compose()
    r = jouer(tmp_path, 'echo "$ECHANTILLON"; echo "$JOURNAL_SONDE"')
    assert r.stdout.splitlines() == [
        cibles.ECHANTILLON_SONDE,
        cibles.JOURNAL_SONDE_DEFAUT,
    ]
    production = (MODULE / "cibles" / "production.env").read_text(encoding="utf-8")
    assert "MONITORAGE_JOURNAL_SONDE" not in production


def images_construites() -> set[str]:
    """Les images des services qui ont une recette `build:`, lues dans les Compose."""
    trouvees: set[str] = set()
    for compose in (
        "11_api_modele/docker-compose.yml",
        "12_application/compose.yaml",
        "13_monitorage/compose.yaml",
    ):
        contenu = (DEPOT / compose).read_text(encoding="utf-8")
        for bloc in re.split(r"^  (?=[a-z][\w-]*:$)", contenu, flags=re.MULTILINE):
            image = re.search(r"^    image: (\S+)$", bloc, re.MULTILINE)
            if image and re.search(r"^    build:", bloc, re.MULTILINE):
                trouvees.add(image.group(1))
    return trouvees


def test_11_les_images_transferees_et_tirees(tmp_path: Path):
    r = jouer(tmp_path, "images_projet")
    assert r.returncode == 0, r.stderr
    projet = r.stdout.splitlines()
    assert len(projet) == 4
    assert set(projet) == images_construites()
    assert any(i.startswith("monitorage-sonde:") for i in projet)
    r = jouer(tmp_path, "images_publiques")
    assert r.returncode == 0, r.stderr
    publiques = r.stdout.splitlines()
    assert len(publiques) == 4
    for image in publiques:
        assert re.fullmatch(r"[a-z0-9./-]+:[\w.-]+@sha256:[0-9a-f]{64}", image), image
    assert any(":cpu-" in i for i in publiques)
    # Le serveur n'a pas de carte : jamais l'image du mode GPU.
    assert not any(":86-" in i for i in publiques)


def test_12_les_requetes_de_l_etat_de_reference_sont_lues(tmp_path: Path):
    r = jouer(tmp_path, "sql_etat")
    assert r.returncode == 0, r.stderr
    lignes = r.stdout.splitlines()
    assert lignes[0] == "SET TimeZone = 'UTC';"
    assert "SQL" not in lignes
    for objet in ("eval_runs", "promotions", "corpus", "encodage_en_service", "jeu"):
        assert f"'{objet}'" in r.stdout, objet


def test_13_les_neuf_roles_retenus_et_leurs_connexions(tmp_path: Path):
    roles = liste_bash(tmp_path, "ROLES_RETENUS")
    assert sorted(roles) == sorted(
        [
            "postgres",
            "app_rw",
            "manga_ro",
            "modele_ro",
            "verif_ro",
            "app_conseiller",
            "manga_api",
            "modele_api",
            "verif_lecture",
        ]
    )
    secrets = set(liste_bash(tmp_path, "FICHIERS_SECRETS"))
    for connexion in liste_bash(tmp_path, "CONNEXIONS"):
        role, fichier = connexion.split()
        assert role in roles
        assert fichier == "~/.pgpass" or fichier in secrets, fichier


def test_14_les_commandes_qui_manipulent_un_secret_taisent_leur_sortie():
    t = texte()
    assert 'psql_superviseur -1 -v VERBOSITY=terse <"$fichier" >/dev/null 2>&1 ||' in t
    assert re.search(r"pg_dumpall .*--roles-only 2>/dev/null \|", t)
    assert "cat > ~/.pgpass.transfert" in t
    lectures = [ligne for ligne in t.splitlines() if "filtre_pgpass <" in ligne]
    assert len(lectures) == 4
    for ligne in lectures:
        assert 'filtre_pgpass <"$source" 2>/dev/null' in ligne, ligne
    # Le dump des rôles : un fichier du dossier privé, supprimé à chaque sortie.
    corps = t[t.index("etape_roles() {") : t.index("# --- base ---")]
    assert corps.count('rm -f "$fichier"') == 4


def test_15_une_etape_inconnue_est_refusee_sans_rien_ouvrir():
    for argv in ([], ["inconnue"], ["verifier", "deployer"]):
        r = subprocess.run(  # nosec B603 B607 — bash, chemin du dépôt
            ["bash", str(SCRIPT), *argv],
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
        assert r.returncode == 2, argv
        assert "transfert —" not in r.stdout


def test_16_jamais_une_ecriture_dans_la_base_du_poste():
    t = texte()
    corps = t[t.index("psql_poste() {") : t.index("# psql_serveur")]
    assert "PGOPTIONS='-c default_transaction_read_only=on' \\\n    psql -w" in corps
    # Au poste (hors des commandes passées à `serveur`), psql ne s'appelle que dans
    # psql_poste, et pg_dump en lecture seule.
    locales = [ligne.split('serveur "')[0] for ligne in lignes_actives()]
    assert [ligne for ligne in locales if re.match(r"\s+psql -w", ligne)] == [
        "    psql -w -X -q -A -t -v ON_ERROR_STOP=1 -h localhost -p 5432"
        ' -U "$role" -d "$BASE" "$@" -f -'
    ]
    dumps = [ligne for ligne in locales if re.search(r"(^|\s)pg_dump\s", ligne)]
    assert len(dumps) == 2
    for ligne in dumps:
        assert "PGOPTIONS='-c default_transaction_read_only=on' pg_dump -w" in ligne


def jouer_niveau_base(
    tmp_path: Path, acl: list[str], autres: str = ""
) -> subprocess.CompletedProcess[str]:
    (tmp_path / "acl").write_text(
        "".join(ligne.replace(" ", "\t") + "\n" for ligne in acl), encoding="utf-8"
    )
    (tmp_path / "autres").write_text(autres, encoding="utf-8")
    return jouer(
        tmp_path,
        """
psql_poste() {
  local sql
  sql="$(cat)"
  case $sql in
    *aclexplode*) cat "$T/acl" ;;
    *) cat "$T/autres" ;;
  esac
}
sql_niveau_base
""",
    )


DEFAUT = [
    "PUBLIC postgres TEMPORARY f postgres",
    "PUBLIC postgres CONNECT f postgres",
    "postgres postgres CREATE f postgres",
    "postgres postgres TEMPORARY f postgres",
    "postgres postgres CONNECT f postgres",
]


@pytest.mark.parametrize(
    ("acl", "attendu"),
    [
        (
            [
                *DEFAUT,
                "manga_ro postgres CONNECT f postgres",
                "app_rw postgres CONNECT f postgres",
            ],
            [
                "GRANT CONNECT ON DATABASE apimanga TO manga_ro;",
                "GRANT CONNECT ON DATABASE apimanga TO app_rw;",
            ],
        ),
        (
            [
                "PUBLIC postgres CONNECT f postgres",
                *DEFAUT[2:],
                "verif_ro postgres CONNECT t postgres",
                "verif_ro postgres TEMPORARY f postgres",
            ],
            [
                "REVOKE TEMPORARY ON DATABASE apimanga FROM PUBLIC;",
                "GRANT TEMPORARY ON DATABASE apimanga TO verif_ro;",
                "GRANT CONNECT ON DATABASE apimanga TO verif_ro WITH GRANT OPTION;",
            ],
        ),
        (
            DEFAUT[2:],
            [
                "REVOKE TEMPORARY ON DATABASE apimanga FROM PUBLIC;",
                "REVOKE CONNECT ON DATABASE apimanga FROM PUBLIC;",
            ],
        ),
        (DEFAUT, ["GRANT CONNECT ON DATABASE apimanga TO PUBLIC;"]),
        ([], []),
    ],
    ids=[
        "droits-ajoutes",
        "public-revoque-et-transmissible",
        "public-sans-droit",
        "defaut-ecrit",
        "acl-nulle",
    ],
)
def test_17_les_droits_de_la_base_sont_reposes_tels_qu_au_poste(
    tmp_path: Path, acl: list[str], attendu: list[str]
):
    autres = "ALTER DATABASE apimanga SET work_mem TO '64MB';\n"
    r = jouer_niveau_base(tmp_path, acl, autres)
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines() == [*attendu, autres.strip()]


def test_17_un_droit_accorde_par_un_autre_que_le_proprietaire_arrete(tmp_path: Path):
    r = jouer_niveau_base(tmp_path, [*DEFAUT, "manga_ro app_rw CONNECT f postgres"])
    assert r.returncode == 1
    assert "pas par le propriétaire" in r.stderr
