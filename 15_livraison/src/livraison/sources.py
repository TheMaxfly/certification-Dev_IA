"""L'empreinte des sources d'une image (0.6.0) : ce que son Dockerfile copie, dans git.

UNE VERSION, UNE CONSTRUCTION — TENUE PAR LE REGISTRE. Une image publiée porte cette
empreinte en étiquette d'image (`livraison.empreinte_sources`). À la livraison
suivante, si la version de l'image est déjà au registre, le workflow ne reconstruit
pas : il compare l'empreinte portée à celle des sources de l'étiquette. Différentes :
les sources ont changé sans que la version monte — refus.

CE QUI ENTRE dans l'empreinte, lu à la référence (jamais dans l'arbre de travail) :

- le Dockerfile, et la liste qui borne son contexte (`<Dockerfile>.dockerignore` à côté
  de lui, sinon `.dockerignore` du contexte), si elle existe ;
- les sources des `COPY` et `ADD` **des seules étapes atteintes** depuis la cible de la
  recette (sinon la dernière étape) : `FROM <étape>` et `COPY --from=<étape>` sont
  suivis ; une source est relative au contexte de la recette ;
- pour chaque chemin, l'identifiant de son objet dans git (`git rev-parse
  <référence>:<chemin>`) : un arbre couvre tout ce qui est suivi dessous.

L'empreinte est le SHA-256 des lignes `chemin<TAB>objet` triées, de la cible et du
contexte. Elle ne voit ni les journaux, ni la documentation non copiée, ni une étape non
atteinte (la doublure du 12). Un fichier suivi sous un dossier copié mais exclu par la
liste du contexte la change sans effet sur l'image : erreur du côté sûr, jamais un
oubli.

CE QUI N'EST PAS PRIS EN CHARGE est un refus, jamais une empreinte partielle : source à
motif (`*`, `?`, `[`), à variable (`$`), distante (`ADD <url>`), hors du contexte, et
`RUN --mount` (qui lirait le contexte sans `COPY`).
"""

from __future__ import annotations

import hashlib
import json
import posixpath
import re
import shlex
from dataclasses import dataclass, field
from typing import cast

from livraison.codes import Arret, Code
from livraison.outils import Commande, Outils

ETIQUETTE_IMAGE = "livraison.empreinte_sources"
VERSION_CALCUL = "livraison.empreinte_sources v1"
MOTIF_NON_PRIS = re.compile(r"[*?\[$]")


@dataclass(frozen=True)
class Copie:
    """Un `COPY` ou un `ADD` : l'étape d'où il copie (`--from`), ou le contexte."""

    depuis: str | None
    sources: tuple[str, ...]


@dataclass
class Etape:
    nom: str | None
    base: str
    copies: list[Copie] = field(default_factory=list[Copie])
    #: Un `RUN --mount` : il lirait le contexte sans `COPY` (refusé s'il est atteint).
    montage: bool = False


@dataclass(frozen=True)
class Sources:
    """L'empreinte, et les chemins qui la font (avec leur objet git)."""

    empreinte: str
    chemins: tuple[tuple[str, str], ...]


def instructions(texte: str) -> list[tuple[str, str]]:
    """Les instructions d'un Dockerfile : (MOT, reste), lignes de suite jointes,
    commentaires et lignes vides ôtés."""
    sorties: list[tuple[str, str]] = []
    courante = ""
    for brute in texte.splitlines():
        ligne = brute.strip()
        if not ligne or ligne.startswith("#"):
            continue
        if ligne.endswith("\\"):
            courante += ligne[:-1].rstrip() + " "
            continue
        courante += ligne
        mot, _, reste = courante.partition(" ")
        sorties.append((mot.upper(), reste.strip()))
        courante = ""
    if courante.strip():
        mot, _, reste = courante.strip().partition(" ")
        sorties.append((mot.upper(), reste.strip()))
    return sorties


def options_et_arguments(reste: str) -> tuple[dict[str, str], list[str]]:
    """`--option=valeur` en tête, puis les arguments (forme JSON ou forme simple)."""
    options: dict[str, str] = {}
    texte = reste.strip()
    while texte.startswith("--"):
        jeton, _, texte = texte.partition(" ")
        cle, _, valeur = jeton[2:].partition("=")
        options[cle.lower()] = valeur
        texte = texte.strip()
    if texte.startswith("["):
        try:
            lu: object = json.loads(texte)
        except json.JSONDecodeError as exc:
            raise Arret(Code.PREREQUIS, f"forme JSON illisible : {texte}") from exc
        # Un texte JSON lisible qui commence par « [ » est une liste.
        return options, [str(a) for a in cast(list[object], lu)]
    return options, shlex.split(texte)


def etapes_du(texte: str) -> list[Etape]:
    etapes: list[Etape] = []
    for mot, reste in instructions(texte):
        if mot == "FROM":
            _, args = options_et_arguments(reste)
            nom = args[2] if len(args) >= 3 and args[1].upper() == "AS" else None
            etapes.append(Etape(nom, args[0] if args else ""))
        elif not etapes:
            continue  # ARG avant le premier FROM, directives
        elif mot in ("COPY", "ADD"):
            options, args = options_et_arguments(reste)
            if len(args) < 2:
                raise Arret(Code.PREREQUIS, f"{mot} sans source : {reste}")
            etapes[-1].copies.append(Copie(options.get("from"), tuple(args[:-1])))
        elif mot == "RUN" and "--mount" in reste:
            etapes[-1].montage = True
    if not etapes:
        raise Arret(Code.PREREQUIS, "Dockerfile sans FROM")
    return etapes


def atteintes(etapes: list[Etape], cible: str | None) -> list[Etape]:
    """Les étapes atteintes depuis la cible (sinon la dernière), dans leur ordre."""
    noms: dict[str, int] = {}
    for i, e in enumerate(etapes):
        noms[str(i)] = i
        if e.nom:
            noms[e.nom.lower()] = i
    if cible is not None and cible.lower() not in noms:
        raise Arret(Code.PREREQUIS, f"cible {cible} absente du Dockerfile")
    pile = [noms[cible.lower()] if cible else len(etapes) - 1]
    vues: set[int] = set()
    while pile:
        i = pile.pop()
        if i in vues:
            continue
        vues.add(i)
        e = etapes[i]
        suivantes = [e.base, *(c.depuis for c in e.copies if c.depuis is not None)]
        pile += [noms[s.lower()] for s in suivantes if s.lower() in noms]
    return [etapes[i] for i in sorted(vues)]


def chemin_du_contexte(contexte: str, source: str) -> str:
    if MOTIF_NON_PRIS.search(source) or "://" in source or source.startswith("git@"):
        raise Arret(
            Code.PREREQUIS,
            f"source non prise en charge par l'empreinte des sources : {source}",
        )
    relatif = posixpath.normpath(source.lstrip("/"))
    if relatif == ".." or relatif.startswith("../"):
        raise Arret(Code.PREREQUIS, f"source hors du contexte : {source}")
    return posixpath.normpath(posixpath.join(contexte, relatif)).removeprefix("./")


def objet_git(o: Outils, reference: str, chemin: str) -> str | None:
    s = o.lanceur(
        Commande(
            f"git.objet.{chemin}",
            ("git", "rev-parse", "--verify", "--quiet", f"{reference}:{chemin}"),
            dossier=o.racine,
        )
    )
    lu = s.stdout.strip()
    return lu if s.code == 0 and lu else None


def chemins_copies(texte: str, contexte: str, cible: str | None) -> list[str]:
    """Les chemins du dépôt que copient les étapes atteintes, sans doublon."""
    chemins: list[str] = []
    for e in atteintes(etapes_du(texte), cible):
        if e.montage:
            raise Arret(
                Code.PREREQUIS,
                "RUN --mount non pris en charge par l'empreinte des sources",
            )
        for c in e.copies:
            if c.depuis is None:
                chemins += [chemin_du_contexte(contexte, s) for s in c.sources]
    return list(dict.fromkeys(chemins))


def empreinte_sources(
    o: Outils, reference: str, dockerfile: str, contexte: str, cible: str | None
) -> Sources:
    """L'empreinte des sources de l'image, à la référence ; refus si un chemin copié
    n'y existe pas."""
    s = o.lanceur(
        Commande(
            f"git.show.{dockerfile}",
            ("git", "show", f"{reference}:{dockerfile}"),
            dossier=o.racine,
        )
    )
    if s.code != 0:
        raise Arret(Code.PREREQUIS, f"{dockerfile} absent à {reference}")
    chemins = [dockerfile, *chemins_copies(s.stdout, contexte, cible)]
    lus: list[tuple[str, str]] = []
    for chemin in chemins:
        objet = objet_git(o, reference, chemin)
        if objet is None:
            raise Arret(
                Code.PREREQUIS,
                f"{chemin} (copié par {dockerfile}) absent à {reference}",
            )
        lus.append((chemin, objet))
    for liste in (
        f"{dockerfile}.dockerignore",
        posixpath.normpath(posixpath.join(contexte, ".dockerignore")),
    ):
        objet = objet_git(o, reference, liste)
        if objet is not None:
            lus.append((liste, objet))
            break
    lus.sort()
    texte = "\n".join(
        [
            VERSION_CALCUL,
            f"cible\t{cible or ''}",
            f"contexte\t{contexte}",
            *(f"{c}\t{obj}" for c, obj in lus),
        ]
    )
    return Sources(
        "sha256:" + hashlib.sha256(texte.encode("utf-8")).hexdigest(), tuple(lus)
    )
