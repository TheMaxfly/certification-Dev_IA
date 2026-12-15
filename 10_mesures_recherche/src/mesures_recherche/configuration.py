"""Lecture de `config/mesures.toml` — la seule source des réglages ; et la garde des
fichiers qu'une commande lit sur désignation (`exiger_suivi`)."""

from __future__ import annotations

import hashlib
import subprocess
import tomllib
from pathlib import Path

RACINE_MODULE = Path(__file__).resolve().parents[2]
RACINE_DEPOT = RACINE_MODULE.parent
FICHIER = RACINE_MODULE / "config" / "mesures.toml"


PERIMETRES = ("toutes", "catalogue")
REPRESENTATIONS = ("meilleur_fragment", "vecteur_serie", "trois_meilleurs")


class ConfigurationInvalide(Exception):
    pass


def charger(chemin: Path = FICHIER) -> dict:
    config = tomllib.loads(chemin.read_text(encoding="utf-8"))
    numeros = [m["numero"] for m in config["mesures"]]
    if numeros != list(range(1, len(numeros) + 1)):
        raise ConfigurationInvalide(f"mesures numérotées 1..n attendues : {numeros}")
    for m in config["mesures"]:
        if m["type"] == "fusion" and not all(s < m["numero"] for s in m["sources"]):
            raise ConfigurationInvalide(f"fusion {m['numero']} : sources postérieures")
    for m in config["mesures"]:
        if perimetre(m) not in PERIMETRES:
            raise ConfigurationInvalide(
                f"mesure {m['numero']} : perimetre_entites {perimetre(m)!r}"
            )
        if representation(m) not in REPRESENTATIONS:
            raise ConfigurationInvalide(
                f"mesure {m['numero']} : representation {representation(m)!r}"
            )
        if str(tour(m)) not in config["tours"]:
            raise ConfigurationInvalide(f"mesure {m['numero']} : tour inconnu")
    for a, b in config["bootstrap"]["comparaisons"]:
        if not {a, b} <= set(numeros):
            raise ConfigurationInvalide(f"comparaison {a}–{b} : mesure inconnue")
    return config


def mesure(config: dict, numero: int) -> dict:
    for m in config["mesures"]:
        if m["numero"] == numero:
            return m
    raise ConfigurationInvalide(f"mesure {numero} absente de la configuration")


def perimetre(m: dict) -> str:
    """Périmètre des entités classées ; absent (tour 1) : « toutes »."""
    return m.get("perimetre_entites", "toutes")


def representation(m: dict) -> str:
    """Représentation d'une entité ; absente (tours 1 et 2) : son meilleur
    fragment."""
    return m.get("representation", "meilleur_fragment")


def tour(m: dict) -> int:
    """Tour de mesure ; absent : le premier."""
    return m.get("tour", 1)


def empreinte(chemin: Path = FICHIER) -> str:
    return hashlib.sha256(chemin.read_bytes()).hexdigest()


# --------------------------------------------------------------------------- #
#  Un fichier lu sur désignation : sous config/, suivi par git
# --------------------------------------------------------------------------- #


class FichierRefuse(Exception):
    """Un fichier désigné n'est pas recevable : rien n'en est lu."""


def _git(racine: Path, *args: str) -> int:
    return subprocess.run(  # nosec B603 B607 — commande fixe, sans shell
        ["git", *args], cwd=racine, capture_output=True, check=False
    ).returncode


def exiger_suivi(
    chemin: Path,
    *,
    commite: bool = False,
    dossier: Path | None = None,
    racine: Path | None = None,
) -> Path:
    """Un fichier qu'une commande lit sur désignation (une règle de promotion, un
    fichier de questions) : sous le dossier de configuration du module, et suivi par
    git — il s'écrit, se relit et se commite avant de servir. Avec `commite`, il
    n'est pas non plus modifié depuis le dernier commit. Rend son chemin résolu ;
    sinon `FichierRefuse`, nommé. `dossier` et `racine` : ceux du module et du
    dépôt, sauf dans les tests (un dépôt jetable)."""
    racine = (racine or RACINE_DEPOT).resolve()
    dossier = (dossier or RACINE_MODULE / "config").resolve()
    resolu = Path(chemin).resolve()
    if not resolu.is_relative_to(dossier):
        raise FichierRefuse(
            f"{chemin} : hors du dossier de configuration du module"
            f" ({dossier.relative_to(racine).as_posix()}/)"
        )
    relatif = resolu.relative_to(racine).as_posix()
    if _git(racine, "ls-files", "--error-unmatch", "--", relatif) != 0:
        raise FichierRefuse(f"{relatif} : non suivi par git — il se commite d'abord")
    if commite and _git(racine, "diff", "--quiet", "HEAD", "--", relatif) != 0:
        raise FichierRefuse(
            f"{relatif} : modifié depuis le dernier commit — il se commite d'abord"
        )
    return resolu
