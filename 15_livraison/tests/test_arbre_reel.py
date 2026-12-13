"""L'arbre propre, journaux exceptés, sur un dépôt jetable RÉEL (correctif 0.1.1).

Un outil qui écrit dans l'arbre se teste sur un dépôt réel, deux gestes à la suite :
git est réel (dépôt et HOME jetables, `tmp_path`) ; docker, Compose, psql, uv et la
relecture par le hook restent doublés par le poste simulé. Le premier déploiement écrit
son journal et met `index.md` à jour dans l'arbre ; le second est accepté ; un fichier
modifié hors des journaux est refusé, nommé.

LE PROFIL D'HÔTE SUR LES VRAIS FICHIERS (0.2.0) : le fichier d'hôte du serveur nomme
exactement les services des Compose des modules 11, 12 et 13, et ne porte que la
politique de redémarrage et, depuis 0.5.0, la cadence de la sonde ; les valeurs
attendues de la santé (image d'embedding, politique de redémarrage) se lisent sur les
vrais fichiers, `!reset` compris.
"""

from __future__ import annotations

import re
import subprocess  # nosec B404 — essai, commandes fixes
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import yaml
from conftest import (
    CIBLES,
    E4,
    ECHANTILLON_STAGING,
    FICHIERS,
    FICHIERS_SONDE,
    JOBS,
    Bouclage,
    Poste,
    cible_prometheus,
    cibles,
)
from outils_essai import DEPOT

from livraison import deployer, lecture_compose, sante
from livraison.cibles import (
    COMPOSE_11,
    COMPOSE_12,
    COMPOSE_13,
    COMPOSE_CPU,
    COMPOSE_SERVEUR,
    COMPOSE_SWAGGER,
)
from livraison.cibles import lire as lire_cible
from livraison.codes import Arret, Code
from livraison.journal import EN_TETE_INDEX
from livraison.outils import Commande, Outils, Sortie, lancer_reel

#: git sans configuration du poste : identité factice, aucun crochet, aucune signature.
GIT = (
    "git",
    "-c",
    "user.name=essai",
    "-c",
    "user.email=essai@example.invalid",
    "-c",
    "core.hooksPath=/dev/null",
    "-c",
    "commit.gpgsign=false",
    "-c",
    "tag.gpgsign=false",
)
ENV_MODULES = ("11_api_modele/.env", "12_application/.env", "02_api_manga/.env")


def git_reel(depot: Path, maison: Path, *arguments: str) -> str:
    s = subprocess.run(  # noqa: S603 — commande fixe, dépôt jetable
        [*GIT, "-C", str(depot), *arguments],
        check=True,
        capture_output=True,
        text=True,
        env={"HOME": str(maison), "PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"},
    )
    return s.stdout


@pytest.fixture
def depot_reel(tmp_path: Path) -> tuple[Path, Path]:
    """Un dépôt à l'étiquette annotée `e4-livraison`, sur `main`, propre ; les `.env`
    des modules présents et ignorés, comme au vrai dépôt."""
    r = tmp_path / "reel"
    maison = tmp_path / "maison_git"
    maison.mkdir()
    r.mkdir()
    git_reel(r, maison, "init", "-q", "-b", "main")
    for chemin, texte in FICHIERS[E4].items():
        (r / chemin).parent.mkdir(parents=True, exist_ok=True)
        (r / chemin).write_text(texte, encoding="utf-8")
    # Hors dépôt, comme au vrai dépôt : les `.env` et les fichiers de la sonde.
    (r / ".gitignore").write_text(
        ".env\n09_service_embedding/mesures/\n", encoding="utf-8"
    )
    for f in (*ENV_MODULES, *FICHIERS_SONDE, ECHANTILLON_STAGING):
        (r / f).parent.mkdir(parents=True, exist_ok=True)
        (r / f).write_text("", encoding="utf-8")
    journal = r / "15_livraison" / "journal"
    journal.mkdir(parents=True)
    (journal / "index.md").write_text(EN_TETE_INDEX, encoding="utf-8")
    git_reel(r, maison, "add", "-A")
    git_reel(r, maison, "commit", "-q", "-m", "départ")
    git_reel(r, maison, "tag", "-a", E4, "-m", "étiquette de l'essai")
    assert git_reel(r, maison, "status", "--porcelain") == ""
    return r, maison


def horloge_murale() -> Iterator[datetime]:
    t = datetime(2026, 11, 11, 10, 0, 0, tzinfo=UTC)
    while True:
        yield t
        t += timedelta(minutes=5)


@pytest.fixture
def o_reel(
    o: Outils, poste: Poste, bouclage: Bouclage, depot_reel: tuple[Path, Path]
) -> Outils:
    r, maison = depot_reel

    def lanceur(c: Commande) -> Sortie:
        if c.argv[0] == "git":
            return lancer_reel(
                Commande(c.nom, c.argv, r, {**c.env, "HOME": str(maison)}, c.entree)
            )
        return poste(c)

    murale = horloge_murale()
    lue = [datetime(2026, 11, 11, 10, 0, 0, tzinfo=UTC)]

    def maintenant() -> datetime:
        lue[0] = next(murale)
        return lue[0]

    def http(url: str) -> tuple[int, str]:
        """Prometheus suit l'horloge murale : son dernier relevé commence 7 s après la
        dernière heure lue par `livrer` (l'instant où la pile a répondu)."""
        if url == CIBLES:
            releve = (lue[0] + timedelta(seconds=7)).strftime(
                "%Y-%m-%dT%H:%M:%S.450771275Z"
            )
            return cibles(*[cible_prometheus(j, releve=releve) for j in JOBS])
        return bouclage(url)

    return replace(
        o,
        lanceur=lanceur,
        http=http,
        racine=r,
        journal=r / "15_livraison" / "journal",
        maintenant=maintenant,
    )


def statut(o: Outils, depot_reel: tuple[Path, Path]) -> list[str]:
    r, maison = depot_reel
    return git_reel(r, maison, "status", "--porcelain").splitlines()


def test_deux_deploiements_a_la_suite_le_journal_du_premier_dans_l_arbre(
    o_reel: Outils, depot_reel: tuple[Path, Path], ecran: list[str]
):
    assert deployer.deployer(o_reel, "production") == Code.OK
    apres_premier = statut(o_reel, depot_reel)
    assert " M 15_livraison/journal/index.md" in apres_premier
    assert "?? 15_livraison/journal/20261111T100000Z_production_e4-livraison.md" in (
        apres_premier
    )
    ecran.clear()
    assert deployer.deployer(o_reel, "production", a_blanc=True) == Code.OK
    assert "  préalable tenu : étiquette" in ecran
    assert deployer.deployer(o_reel, "production") == Code.OK
    journaux = sorted(p.name for p in o_reel.journal.glob("2*.md"))
    # Le premier journal à 10:00 ; le second plus tard (l'horloge murale avance à chaque
    # heure que `livrer` lit : début, fin des commandes Compose, instant du lever).
    assert len(journaux) == 2
    assert journaux[0] == "20261111T100000Z_production_e4-livraison.md"
    assert journaux[1] > journaux[0] and journaux[1].endswith(
        "_production_e4-livraison.md"
    )


@pytest.mark.parametrize(
    "nom",
    ["12_application/compose.yaml", "notes.txt"],
    ids=["suivi_modifie", "non_suivi"],
)
def test_un_fichier_hors_journal_est_refuse_et_nomme(
    o_reel: Outils, depot_reel: tuple[Path, Path], ecran: list[str], nom: str
):
    r, _ = depot_reel
    assert deployer.deployer(o_reel, "production") == Code.OK
    (r / nom).write_text("modifié hors des journaux\n", encoding="utf-8")
    with pytest.raises(Arret, match=f"premier fichier en cause : {nom}") as e:
        deployer.deployer(o_reel, "production")
    assert e.value.code == Code.PREREQUIS
    ecran.clear()
    deployer.deployer(o_reel, "production", a_blanc=True)
    assert any(
        ligne.startswith("  refuserait : étiquette") and nom in ligne for ligne in ecran
    )


# --------------------------------------------------------------------------- #
#  Le fichier d'hôte du serveur, sur les vrais fichiers du dépôt
# --------------------------------------------------------------------------- #

MODULES = (COMPOSE_11, COMPOSE_12, COMPOSE_13)


def lu(chemin: str) -> str:
    return (DEPOT / chemin).read_text(encoding="utf-8")


def test_11_le_fichier_d_hote_nomme_exactement_les_services_des_trois_compose():
    """Un service ajouté à un module sans l'être au fichier d'hôte fait rougir ce test :
    sur le serveur, il ne redémarrerait pas avec les autres."""
    des_modules = set(lecture_compose.fusion(lu(f) for f in MODULES))
    assert len(des_modules) == 8
    assert set(lecture_compose.services(lu(COMPOSE_SERVEUR))) == des_modules
    ajoute = lu(COMPOSE_13).replace(
        "\nservices:\n", "\nservices:\n  temoin:\n    image: x:1\n", 1
    )
    assert (
        set(lecture_compose.fusion([lu(COMPOSE_11), lu(COMPOSE_12), ajoute]))
        != des_modules
    )


#: Une ligne du fichier d'hôte : un service, sa politique, rien d'autre.
ENTREE_HOTE = r"  [a-z][a-z-]*: +\{ restart: unless-stopped \}"
#: La seule exception (0.5.0) : la sonde, sa politique, et sa cadence, en entiers.
BLOC_SONDE = (
    r"  sonde:",
    r"    restart: unless-stopped",
    r"    environment:",
    r'      SONDE_PERIODE_S: "[0-9]+"',
    r'      SONDE_REPRISE_S: "[0-9]+"',
)


def lignes_utiles(texte: str) -> list[str]:
    return [
        x for x in texte.splitlines() if x.strip() and not x.lstrip().startswith("#")
    ]


def test_12_le_fichier_d_hote_ne_porte_que_la_politique_et_la_cadence_de_la_sonde():
    """Tout ce qui n'est ni la politique de redémarrage ni la cadence de la sonde est
    refusé : une clé de plus, une variable de plus, une valeur qui n'est pas entière."""
    texte = lu(COMPOSE_SERVEUR)
    lignes = lignes_utiles(texte)
    assert lignes[0] == "services:"
    debut = lignes.index(BLOC_SONDE[0])
    bloc = lignes[debut : debut + len(BLOC_SONDE)]
    assert len(bloc) == len(BLOC_SONDE)
    for ligne, motif in zip(bloc, BLOC_SONDE, strict=True):
        assert re.fullmatch(motif, ligne), ligne
    for ligne in lignes[1:debut] + lignes[debut + len(BLOC_SONDE) :]:
        assert re.fullmatch(ENTREE_HOTE, ligne), ligne
    valeurs = lecture_compose.services(texte).values()
    assert list(valeurs) and all(v == {"restart": "unless-stopped"} for v in valeurs)


def cadence(texte: str) -> dict[str, str]:
    """Les variables `SONDE_PERIODE_S` / `SONDE_REPRISE_S` écrites dans un Compose."""
    return dict(
        re.findall(r'^ +(SONDE_PERIODE_S|SONDE_REPRISE_S): "([0-9]+)"$', texte, re.M)
    )


def test_12b_la_cadence_de_la_sonde_par_hote():
    """Le serveur : 24 h, reprise à 5 min ; le poste (Compose du 13) : 900 s, sans
    reprise. Le fichier d'hôte vient en dernier : il l'emporte sur le serveur seul."""
    assert cadence(lu(COMPOSE_SERVEUR)) == {
        "SONDE_PERIODE_S": "86400",
        "SONDE_REPRISE_S": "300",
    }
    assert cadence(lu(COMPOSE_13)) == {"SONDE_PERIODE_S": "900"}


def arbre_de_travail(o: Outils) -> Outils:
    """`git show <réf>:<chemin>` rendu par les vrais fichiers de l'arbre du dépôt."""

    def lanceur(c: Commande) -> Sortie:
        if c.argv[:2] == ("git", "show"):
            chemin = DEPOT / c.argv[2].partition(":")[2]
            if chemin.is_file():
                return Sortie(0, chemin.read_text(encoding="utf-8"))
            return Sortie(128)
        raise AssertionError(f"commande inattendue : {c.argv}")

    return replace(o, lanceur=lanceur)


@pytest.mark.parametrize(
    ("hote", "image", "politique"),
    [
        ("poste", ":86-1.9.4@sha256:bee0bdb887096229", "no"),
        ("serveur", ":cpu-1.9.4@sha256:2538ea1c9640d376", "unless-stopped"),
    ],
)
@pytest.mark.parametrize("nom", ["staging", "production"])
def test_13_les_valeurs_attendues_lues_sur_les_vrais_fichiers(
    o: Outils, nom: str, hote: str, image: str, politique: str
):
    """`compose.cpu.yml` porte `!reset` : la lecture le tolère ; la dernière valeur
    l'emporte (l'image processeur, puis la politique du fichier d'hôte)."""
    at = sante.attendus(arbre_de_travail(o), "HEAD", lire_cible(nom, hote=hote))
    assert at.image_embedding is not None
    assert at.image_embedding.startswith(
        "ghcr.io/huggingface/text-embeddings-inference" + image
    )
    assert re.fullmatch(r".+@sha256:[0-9a-f]{64}", at.image_embedding)
    assert dict(at.redemarrage) == dict.fromkeys(
        (
            "embedding",
            "api",
            "catalogue",
            "application",
            "prometheus",
            "grafana",
            "node-exporter",
            "sonde",
        ),
        politique,
    )
    cpu = lecture_compose.services(lu(COMPOSE_CPU))
    assert cpu["embedding"]["deploy"] is None  # `!reset {}` : remis au défaut


# --------------------------------------------------------------------------- #
#  Le fichier de l'option `--swagger`, sur les vrais fichiers du dépôt (0.7.0)
# --------------------------------------------------------------------------- #


def test_swagger_le_fichier_n_ouvre_que_la_page_et_le_port_local():
    """Le seul service `api`, une variable, un port en toutes lettres. Tout le reste
    est refusé : une autre variable (le contrôle d'exploitation des modèles compris),
    une autre adresse, un autre port."""
    assert yaml.safe_load(lu(COMPOSE_SWAGGER)) == {
        "services": {
            "api": {
                "environment": {"API_MODELE_DOCUMENTATION": "vrai"},
                "ports": ["127.0.0.1:8010:8010"],
            }
        }
    }
    assert not any("$" in ligne for ligne in lignes_utiles(lu(COMPOSE_SWAGGER)))


def test_swagger_la_variable_est_celle_que_le_compose_du_11_transmet():
    assert "API_MODELE_DOCUMENTATION: ${API_MODELE_DOCUMENTATION:-}" in lu(COMPOSE_11)
    assert "    ports: !reset []\n" in lu(COMPOSE_12)


def test_swagger_ne_change_ni_l_image_ni_la_politique_attendues(o: Outils):
    ferme = lire_cible("production", hote="serveur")
    ouvert = lire_cible("production", hote="serveur", swagger=True)
    reel = arbre_de_travail(o)
    assert sante.attendus(reel, "HEAD", ouvert) == sante.attendus(reel, "HEAD", ferme)
