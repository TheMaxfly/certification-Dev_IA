"""Le script d'installation du serveur (`serveur/installer_hote.sh`).

Le script installe une machine : il ne tourne jamais sur le poste ni dans un test. Les
gardes relisent le vrai fichier et fixent ce qu'il ne doit jamais faire : écouter
partout, ouvrir 80 ou 443, admettre 5432 d'ailleurs que des sous-réseaux du projet,
élargir `pg_hba.conf`, laisser le clone pousser, redémarrer seul, porter un motif que
les hooks refusent.

LE REFUS DE RECRÉER UN CLUSTER QUI PORTE UNE BASE se joue pour de vrai : les fonctions
du script sont sourcées dans `bash`, et les commandes de PostgreSQL (`pg_lsclusters`,
`psql`, `pg_dropcluster`, `pg_createcluster`, `pg_ctlcluster`) remplacées par des
fonctions qui tracent leurs appels.
"""

from __future__ import annotations

import re
import subprocess  # nosec B404 — essai, commandes fixes
from pathlib import Path

import pytest
from conftest import MODULE
from outils_essai import relecture_reelle

SCRIPT = MODULE / "serveur" / "installer_hote.sh"

#: Les sous-réseaux fixes qui joignent la base de l'hôte, et le rôle admis depuis chacun
#: (Compose du 11 : API ; du 12 : catalogue, application ; du 13 : sonde).
ROLES_PAR_SOUS_RESEAU = {
    "172.30.11.0/24": "modele_api",
    "172.30.2.0/24": "manga_api",
    "172.30.12.0/24": "app_conseiller",
    "172.30.14.0/24": "verif_lecture",
}
BOUCLAGE = {"127.0.0.1/32", "::1/128"}


def texte() -> str:
    return SCRIPT.read_text(encoding="utf-8")


def lignes_actives() -> list[str]:
    """Les lignes du script hors commentaires (les documents en ligne compris)."""
    return [
        ligne
        for ligne in texte().splitlines()
        if ligne.strip() and not ligne.lstrip().startswith("#")
    ]


def valeur(nom: str) -> str:
    m = re.search(rf'^{nom}="([^"]*)"$', texte(), re.MULTILINE)
    assert m, f"{nom} absent de l'en-tête du script"
    return m.group(1)


def document(apres: str) -> list[str]:
    """Le document en ligne (`<<FIN` … `FIN`) qui suit la première ligne contenant
    `apres`."""
    lignes = texte().splitlines()
    debut = next(i for i, ligne in enumerate(lignes) if apres in ligne)
    fin = next(i for i in range(debut + 1, len(lignes)) if lignes[i] == "FIN")
    return lignes[debut + 1 : fin]


def test_01_le_script_se_lit_sans_erreur_de_syntaxe():
    r = subprocess.run(  # nosec B603 B607 — bash, chemin du dépôt
        ["bash", "-n", str(SCRIPT)], capture_output=True, text=True, check=False
    )
    assert r.returncode == 0, r.stderr


def test_02_le_script_s_arrete_a_la_premiere_erreur():
    assert re.search(r"^set -euo pipefail$", texte(), re.MULTILINE)


def test_03_aucune_regle_ufw_pour_80_ni_443():
    regles = [
        ligne for ligne in lignes_actives() if re.match(r"\s*(regle_ufw|ufw)\s", ligne)
    ]
    assert regles, "aucune règle ufw lue"
    for ligne in regles:
        assert not re.search(r"\b(80|443|http|https)\b", ligne), ligne


def test_04_5432_seulement_des_sous_reseaux_du_projet_vers_docker0():
    assert valeur("ADRESSE_DOCKER0") == "172.17.0.1"
    regles = [
        ligne
        for ligne in lignes_actives()
        if "5432" in ligne and re.match(r"\s*(regle_ufw|ufw)\s", ligne)
    ]
    assert [r.strip() for r in regles] == [
        'regle_ufw allow in proto tcp from "$reseau" to "$ADRESSE_DOCKER0" port 5432'
    ]
    boucle = re.search(r"for reseau in ([^;]+); do", texte())
    assert boucle
    assert set(boucle.group(1).split()) == set(ROLES_PAR_SOUS_RESEAU)


def test_05_postgresql_n_ecoute_jamais_partout():
    lues = re.findall(r"listen_addresses\s*=\s*'([^']*)'", texte())
    assert lues == ["localhost,${ADRESSE_DOCKER0}"]
    for adresse in lues[0].split(","):
        assert adresse not in {"*", "0.0.0.0", "::"}


def test_06_pg_hba_rien_de_plus_large_qu_un_sous_reseau_du_projet():
    lignes = [
        ligne.split()
        for ligne in document('"$conf/pg_hba.conf"')
        if ligne.strip() and not ligne.startswith("#")
    ]
    assert lignes
    projet: dict[str, str] = {}
    for champs in lignes:
        methode = champs[-1]
        assert methode in {"peer", "scram-sha-256", "md5", "${PG_METHODE_LOCALE}"}
        if champs[0] == "local":
            continue
        assert champs[0] == "host", champs
        base, role, adresse = champs[1], champs[2], champs[3]
        if adresse in BOUCLAGE:
            continue
        assert adresse in ROLES_PAR_SOUS_RESEAU, champs
        assert base == "apimanga", champs
        projet[adresse] = role
    assert projet == ROLES_PAR_SOUS_RESEAU
    assert valeur("PG_METHODE_LOCALE") in {"scram-sha-256", "md5"}


def test_07_le_clone_ne_peut_pas_pousser_et_ne_porte_aucun_identifiant():
    url = valeur("DEPOT_URL")
    assert url.startswith("https://") and "@" not in url
    interdit = valeur("ENVOI_INTERDIT")
    assert not re.search(r"[:/@]", interdit)
    assert 'remote set-url --push origin "$ENVOI_INTERDIT"' in "\n".join(
        lignes_actives()
    )


def test_08_jamais_de_redemarrage_automatique():
    reglages = re.findall(r'Unattended-Upgrade::Automatic-Reboot "(\w+)";', texte())
    assert reglages == ["false"]


def test_09_aucun_motif_que_les_hooks_refusent(tmp_path: Path):
    assert relecture_reelle(tmp_path)(texte()) == []


def test_10_ni_base_ni_role_ni_secret_ni_deploiement():
    actif = "\n".join(lignes_actives())
    for interdit in (
        "CREATE ROLE",
        "CREATE DATABASE",
        "ALTER ROLE",
        "PASSWORD",
        ".env",
        ".pgpass",
        "livrer",
        "compose up",
        "HF_TOKEN",
    ):
        assert interdit not in actif, interdit


def jouer_preparer_cluster(
    tmp_path: Path, *, existe: bool, locale: str = "", autres: int = 0
) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    """`preparer_cluster` du vrai script, commandes de PostgreSQL doublées."""
    trace = tmp_path / "trace"
    trace.touch()
    ligne_cluster = (
        "echo '16 main 5432 online postgres /var/lib/postgresql/16/main"
        " /var/log/postgresql/postgresql-16-main.log'"
        if existe
        else ":"
    )
    programme = f"""
source "{SCRIPT}"
pg_lsclusters() {{ {ligne_cluster}; }}
requete_postgres() {{
  case "$1" in
    *datcollate*) echo "{locale}" ;;
    *count*) echo "{autres}" ;;
    *) return 9 ;;
  esac
}}
pg_ctlcluster() {{ echo "pg_ctlcluster $*" >>"{trace}"; }}
pg_dropcluster() {{ echo "pg_dropcluster $*" >>"{trace}"; }}
pg_createcluster() {{ echo "pg_createcluster $*" >>"{trace}"; }}
preparer_cluster
"""
    r = subprocess.run(  # nosec B603 B607 — bash, programme fixe de l'essai
        ["bash", "-c", programme],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    return r, trace.read_text(encoding="utf-8").splitlines()


def test_11_un_cluster_qui_porte_une_base_n_est_jamais_recree(tmp_path: Path):
    r, appels = jouer_preparer_cluster(
        tmp_path, existe=True, locale="C.UTF-8", autres=1
    )
    assert r.returncode == 1
    assert "jamais recréé" in r.stderr
    assert appels == []


@pytest.mark.parametrize(
    ("existe", "locale", "autres", "attendus"),
    [
        (False, "", 0, ["pg_createcluster --locale fr_FR.UTF-8 16 main"]),
        (True, "fr_FR.UTF-8", 3, []),
        (
            True,
            "C.UTF-8",
            0,
            [
                "pg_dropcluster --stop 16 main",
                "pg_createcluster --locale fr_FR.UTF-8 16 main",
            ],
        ),
    ],
    ids=["absent-cree", "bonne-locale-intact", "vide-autre-locale-recree"],
)
def test_12_le_cluster_est_cree_ou_laisse_dans_la_locale_du_poste(
    tmp_path: Path, existe: bool, locale: str, autres: int, attendus: list[str]
):
    r, appels = jouer_preparer_cluster(
        tmp_path, existe=existe, locale=locale, autres=autres
    )
    assert r.returncode == 0, r.stderr
    assert appels == attendus


def jouer_ecoute(
    tmp_path: Path, localhost: list[str], ecoute: list[str]
) -> subprocess.CompletedProcess[str]:
    """`ecouter_seulement_ici` du vrai script, `getent` et `ss` doublés : `localhost`
    rend `localhost`, PostgreSQL écoute sur `ecoute` (forme de `ss`, `[::1]` pour
    IPv6)."""
    rendu = "".join(
        f"{a}       STREAM localhost\\n{a}       DGRAM\\n" for a in localhost
    )
    lues = "".join(f"LISTEN 0 200 {a}:5432 0.0.0.0:*\\n" for a in ecoute)
    programme = f"""
source "{SCRIPT}"
getent() {{ printf '{rendu}'; }}
ss() {{ printf '{lues}'; }}
ecouter_seulement_ici
"""
    return subprocess.run(  # nosec B603 B607 — bash, programme fixe de l'essai
        ["bash", "-c", programme],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )


@pytest.mark.parametrize(
    ("localhost", "ecoute", "tenu"),
    [
        (["127.0.0.1"], ["127.0.0.1", "172.17.0.1"], True),
        (["127.0.0.1", "::1"], ["127.0.0.1", "[::1]", "172.17.0.1"], True),
        (["127.0.0.1"], ["127.0.0.1", "172.17.0.1", "0.0.0.0"], False),
        (["127.0.0.1"], ["0.0.0.0"], False),
        (["127.0.0.1"], ["127.0.0.1"], False),
        (["127.0.0.1"], ["127.0.0.1", "[::1]", "172.17.0.1"], False),
    ],
    ids=[
        "bouclage-ipv4-et-docker0",
        "bouclage-ipv4-ipv6-et-docker0",
        "une-adresse-de-trop",
        "ecoute-generale",
        "sans-docker0",
        "ipv6-que-localhost-ne-rend-pas",
    ],
)
def test_13_l_ecoute_est_le_bouclage_de_localhost_plus_docker0_rien_d_autre(
    tmp_path: Path, localhost: list[str], ecoute: list[str], tenu: bool
):
    r = jouer_ecoute(tmp_path, localhost, ecoute)
    assert (r.returncode == 0) is tenu, r.stdout + r.stderr


def test_14_une_adresse_de_localhost_hors_du_bouclage_est_un_refus(tmp_path: Path):
    r = jouer_ecoute(tmp_path, ["10.200.0.2"], ["10.200.0.2", "172.17.0.1"])
    assert r.returncode == 1
    assert "hors du bouclage" in r.stderr
