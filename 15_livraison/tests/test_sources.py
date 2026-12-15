"""L'empreinte des sources (0.6.0) : ce que le Dockerfile copie, lu dans git.

git est doublé : `show <réf>:<chemin>` rend un fichier, `rev-parse --verify --quiet
<réf>:<chemin>` l'identifiant de son objet. Sur les vrais Dockerfile, la doublure lit
l'arbre de travail : chaque source existe, et ce qui n'est pas copié (README du 02,
doublure du 12, journaux) n'entre pas.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import pytest
from outils_essai import DEPOT

from livraison import images, sources
from livraison.codes import Arret, Code
from livraison.outils import Commande, Outils, Sortie

DOCKERFILE = """\
# syntax=docker/dockerfile:1
ARG BASE=python:3.12-slim
FROM ${BASE} AS outils
RUN --mount=type=cache,target=/root/.cache pip install uv
COPY outils.txt /outils.txt

FROM python:3.12-slim AS construction
COPY pyproject.toml uv.lock \\
     /src/
COPY ["src", "/src/src"]

FROM construction AS doublure
COPY doublure /doublure

FROM python:3.12-slim AS application
COPY --from=construction /src /app
COPY --chown=1000:1000 config/reglages.toml /app/config/
"""


@dataclass
class Git:
    """git doublé : fichiers et objets par référence."""

    fichiers: dict[str, str] = field(default_factory=dict[str, str])
    objets: dict[str, str] = field(default_factory=dict[str, str])
    appels: list[tuple[str, ...]] = field(default_factory=list[tuple[str, ...]])

    def __call__(self, c: Commande) -> Sortie:
        self.appels.append(c.argv)
        if c.argv[:2] == ("git", "show"):
            _, _, chemin = c.argv[2].partition(":")
            texte = self.fichiers.get(chemin)
            return Sortie(0, texte) if texte is not None else Sortie(128)
        if c.argv[:4] == ("git", "rev-parse", "--verify", "--quiet"):
            _, _, chemin = c.argv[4].partition(":")
            objet = self.objets.get(chemin)
            return Sortie(0, objet + "\n") if objet else Sortie(1)
        raise AssertionError(f"commande inattendue : {c.argv}")


def outils(git: Git) -> Outils:
    return Outils(lanceur=git, http=lambda _u: (0, ""), afficher=lambda _t: None)


@pytest.fixture
def git() -> Git:
    return Git(
        fichiers={"m/Dockerfile": DOCKERFILE},
        objets={
            "m/Dockerfile": "d" * 40,
            "m/pyproject.toml": "1" * 40,
            "m/uv.lock": "2" * 40,
            "m/src": "3" * 40,
            "m/config/reglages.toml": "4" * 40,
            "m/doublure": "5" * 40,
            "m/outils.txt": "6" * 40,
        },
    )


def empreinte(git: Git, cible: str | None = "application") -> sources.Sources:
    return sources.empreinte_sources(outils(git), "e1", "m/Dockerfile", "m", cible)


def test_instructions_lignes_de_suite_jointes_commentaires_otes():
    lues = sources.instructions("# c\nFROM a\n\nCOPY x \\\n  y /z\nrun echo\nCOPY q \\")
    assert lues == [("FROM", "a"), ("COPY", "x y /z"), ("RUN", "echo"), ("COPY", "q")]


def test_options_et_arguments_formes_simple_et_json():
    assert sources.options_et_arguments("--from=b --chown=1:1 a /c") == (
        {"from": "b", "chown": "1:1"},
        ["a", "/c"],
    )
    assert sources.options_et_arguments('["a b", "/c"]') == ({}, ["a b", "/c"])
    with pytest.raises(Arret, match="forme JSON illisible"):
        sources.options_et_arguments('["a", ')


def test_etapes_noms_bases_copies_et_montage():
    etapes = sources.etapes_du(DOCKERFILE)
    assert [(e.nom, e.base) for e in etapes] == [
        ("outils", "${BASE}"),
        ("construction", "python:3.12-slim"),
        ("doublure", "construction"),
        ("application", "python:3.12-slim"),
    ]
    assert etapes[0].montage and not etapes[1].montage
    assert etapes[3].copies[0] == sources.Copie("construction", ("/src",))
    with pytest.raises(Arret, match="sans FROM"):
        sources.etapes_du("COPY a /b\n")
    with pytest.raises(Arret, match="COPY sans source"):
        sources.etapes_du("FROM a\nCOPY /b\n")


def test_etapes_atteintes_depuis_la_cible_ou_la_derniere():
    etapes = sources.etapes_du(DOCKERFILE)
    noms = [e.nom for e in sources.atteintes(etapes, "application")]
    assert noms == ["construction", "application"]
    assert [e.nom for e in sources.atteintes(etapes, None)] == noms
    assert [e.nom for e in sources.atteintes(etapes, "doublure")] == [
        "construction",
        "doublure",
    ]
    with pytest.raises(Arret, match="cible inconnue absente du Dockerfile"):
        sources.atteintes(etapes, "inconnue")


def test_etapes_atteintes_par_indice_et_sans_boucle():
    etapes = sources.etapes_du("FROM a\nCOPY x /x\nFROM 0\nCOPY --from=0 /x /y\n")
    assert len(sources.atteintes(etapes, None)) == 2


@pytest.mark.parametrize(
    "source", ["src/*.py", "a?b", "[ab]", "$DOSSIER", "https://x/y", "git@h:d.git"]
)
def test_source_non_prise_en_charge_refusee(source: str):
    with pytest.raises(Arret, match="non prise en charge") as e:
        sources.chemin_du_contexte("m", source)
    assert e.value.code is Code.PREREQUIS


def test_source_hors_du_contexte_refusee():
    with pytest.raises(Arret, match="hors du contexte"):
        sources.chemin_du_contexte("m", "../autre")
    with pytest.raises(Arret, match="hors du contexte"):
        sources.chemin_du_contexte(".", "..")
    assert sources.chemin_du_contexte(".", "./a/b") == "a/b"
    assert sources.chemin_du_contexte("m", "/a") == "m/a"


def test_montage_refuse_seulement_dans_une_etape_atteinte():
    assert sources.chemins_copies(DOCKERFILE, "m", "application") == [
        "m/pyproject.toml",
        "m/uv.lock",
        "m/src",
        "m/config/reglages.toml",
    ]
    with pytest.raises(Arret, match="RUN --mount"):
        sources.chemins_copies(DOCKERFILE, "m", "outils")


def test_empreinte_chemins_et_objets(git: Git):
    s = empreinte(git)
    assert s.empreinte.startswith("sha256:") and len(s.empreinte) == 71
    assert [c for c, _ in s.chemins] == sorted(
        [
            "m/Dockerfile",
            "m/pyproject.toml",
            "m/uv.lock",
            "m/src",
            "m/config/reglages.toml",
        ]
    )
    assert empreinte(git).empreinte == s.empreinte


def test_empreinte_change_avec_une_source_copiee_ou_le_dockerfile(git: Git):
    avant = empreinte(git).empreinte
    git.objets["m/src"] = "9" * 40
    apres = empreinte(git).empreinte
    git.objets["m/Dockerfile"] = "8" * 40
    assert len({avant, apres, empreinte(git).empreinte}) == 3


def test_empreinte_ignore_ce_qui_n_est_pas_copie(git: Git):
    avant = empreinte(git).empreinte
    git.objets["m/doublure"] = "0" * 40
    git.objets["m/outils.txt"] = "0" * 40
    git.objets["m/README.md"] = "0" * 40
    assert empreinte(git).empreinte == avant


def test_empreinte_depend_de_la_cible_et_du_contexte(git: Git):
    git.objets["m/doublure"] = "5" * 40
    a = empreinte(git, "application").empreinte
    b = empreinte(git, None).empreinte
    assert a != b  # mêmes chemins, cible différente


def test_liste_du_contexte_a_cote_du_dockerfile_d_abord(git: Git):
    sans = empreinte(git).empreinte
    git.objets["m/.dockerignore"] = "a" * 40
    contexte = empreinte(git)
    assert ("m/.dockerignore", "a" * 40) in contexte.chemins
    git.objets["m/Dockerfile.dockerignore"] = "b" * 40
    propre = empreinte(git)
    assert ("m/Dockerfile.dockerignore", "b" * 40) in propre.chemins
    assert all(c != "m/.dockerignore" for c, _ in propre.chemins)
    assert len({sans, contexte.empreinte, propre.empreinte}) == 3


def test_dockerfile_ou_source_absents_refuses(git: Git):
    del git.objets["m/uv.lock"]
    with pytest.raises(Arret, match="m/uv.lock .copié par m/Dockerfile. absent à e1"):
        empreinte(git)
    git.fichiers.clear()
    with pytest.raises(Arret, match="m/Dockerfile absent à e1"):
        empreinte(git)


def test_lu_a_la_reference_jamais_dans_l_arbre(git: Git):
    empreinte(git)
    assert all(a[-1].startswith("e1:") for a in git.appels), (
        "chaque lecture vise la référence"
    )


@dataclass
class ArbreDeTravail:
    """git doublé sur l'arbre de travail réel : un chemin existe s'il est dans
    l'arbre ; son objet est un identifiant tiré de son nom."""

    def __call__(self, c: Commande) -> Sortie:
        _, _, chemin = c.argv[-1].partition(":")
        p = DEPOT / chemin
        if c.argv[1] == "show":
            return (
                Sortie(0, p.read_text(encoding="utf-8")) if p.is_file() else Sortie(1)
            )
        return Sortie(0, f"objet:{chemin}\n") if p.exists() else Sortie(1)


@pytest.mark.parametrize("recette", images.RECETTES, ids=lambda r: r.nom)
def test_vrais_dockerfile_chaque_source_existe(recette: images.Recette):
    o = Outils(lanceur=ArbreDeTravail(), http=lambda _u: (0, ""))
    s = sources.empreinte_sources(
        o, "HEAD", recette.dockerfile, recette.contexte, recette.cible_build
    )
    chemins = [c for c, _ in s.chemins]
    assert recette.dockerfile in chemins
    assert not any(c.startswith("15_livraison/journal") for c in chemins)
    assert all((DEPOT / c).exists() for c in chemins)


def test_vrais_dockerfile_ni_readme_du_02_ni_doublure_du_12():
    o = Outils(lanceur=ArbreDeTravail(), http=lambda _u: (0, ""))
    par_nom = {r.nom: r for r in images.RECETTES}
    r02, r12 = par_nom["api-catalogue"], par_nom["application-conseiller"]
    c02 = sources.empreinte_sources(o, "HEAD", r02.dockerfile, r02.contexte, None)
    assert "02_api_manga/README.md" not in [c for c, _ in c02.chemins]
    c12 = sources.empreinte_sources(
        o, "HEAD", r12.dockerfile, r12.contexte, r12.cible_build
    )
    assert not any("doublure" in c for c, _ in c12.chemins)
    assert Path(DEPOT / r12.dockerfile).read_text(encoding="utf-8").count("FROM") > 1
