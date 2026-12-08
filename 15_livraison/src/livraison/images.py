"""`livrer construire` : les images de la pile, construites à l'étiquette.

UNE ÉTIQUETTE = UNE CONSTRUCTION (leçon des lots 4 et 5). Chaque image est d'abord
construite sous une étiquette d'image provisoire (`<version>-candidat`) ; son
empreinte est comparée à celle de l'étiquette d'image définitive, si elle existe déjà.
Égales : rien ne change. Différentes : refus, **avant toute réécriture** — sauf
`--reconstruire`, journalisé avec l'ancienne empreinte. Absente : l'image est étiquetée.

LES VERSIONS viennent des `pyproject.toml` de l'étiquette ; le Compose de l'étiquette
doit désigner la même (sinon refus). Une image que le Compose de l'étiquette ne nomme
pas n'en fait pas partie (le catalogue n'est pas dans la pile de `chaine-livraison`).

L'IMAGE DE LA SONDE (0.5.0) : construite comme les autres depuis le module 13 en 0.5.0.
Aux étiquettes d'avant, son Compose désignait `monitorage-sonde:0.1.0` alors que le
module était en 0.2.0 à 0.4.0 : cette étiquette d'image est son `historique`, laissée
hors de `livrer` comme avant (levée telle qu'elle est sur l'hôte), pour que `revenir`
vers ces étiquettes ne refuse pas.

`livrer` ne supprime jamais une image : il ne retire que ses étiquettes provisoires
`…-candidat`.

SANS ATTESTATION, AVEC SES SOURCES (0.6.0). Chaque construction porte
`--provenance=false` (l'attestation de BuildKit changeait l'identifiant à chaque
construction ; sans elle, l'image publiée est un manifeste seul) et des étiquettes
d'image : le dépôt, la version, le commit, et l'empreinte des sources (`sources.py`)
que le registre tient. La note de construction (`.construction/<étiquette>.json`, hors
dépôt) garde, par image, l'empreinte locale, le statut, l'empreinte des sources,
l'empreinte au registre et la relecture.
"""

from __future__ import annotations

import json
import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from livraison import depot
from livraison.codes import Arret, Code
from livraison.outils import Commande, Outils, commande_affichee, objet
from livraison.sources import ETIQUETTE_IMAGE

SUFFIXE_CANDIDAT = "-candidat"
SOURCE_OCI = "https://github.com/TheMaxfly/certification-Dev_IA"
Notes = dict[str, dict[str, object]]


@dataclass(frozen=True)
class Recette:
    """Comment une image se construit, depuis la racine d'un arbre du dépôt."""

    module: str
    nom: str
    service: str
    compose: str
    dockerfile: str
    contexte: str
    cible_build: str | None = None
    #: Les étiquettes d'image d'avant que `livrer` ne construise cette image : à une
    #: référence dont le Compose en désigne une, l'image reste hors de `livrer`.
    historique: frozenset[str] = frozenset()


RECETTES = (
    Recette(
        "11_api_modele",
        "api-modele",
        "api",
        "11_api_modele/docker-compose.yml",
        "11_api_modele/Dockerfile",
        ".",
    ),
    Recette(
        "02_api_manga",
        "api-catalogue",
        "catalogue",
        "12_application/compose.yaml",
        "02_api_manga/Dockerfile",
        "02_api_manga",
    ),
    Recette(
        "12_application",
        "application-conseiller",
        "application",
        "12_application/compose.yaml",
        "12_application/Dockerfile",
        ".",
        "application",
    ),
    Recette(
        "13_monitorage",
        "monitorage-sonde",
        "sonde",
        "13_monitorage/compose.yaml",
        "13_monitorage/Dockerfile",
        ".",
        historique=frozenset({"0.1.0"}),
    ),
)


@dataclass(frozen=True)
class Image:
    recette: Recette
    version: str

    @property
    def ref(self) -> str:
        return f"{self.recette.nom}:{self.version}"

    @property
    def candidat(self) -> str:
        return f"{self.ref}{SUFFIXE_CANDIDAT}"


@dataclass(frozen=True)
class Construite:
    image: Image
    empreinte: str
    #: « construite », « inchangée », « réécrite (ancienne …) », « présente »,
    #: « déjà au registre », « publiée », « tirée », « amorcée (ancienne …) »
    statut: str
    #: L'empreinte des sources que porte l'image (0.6.0) ; vide si inconnue.
    sources: str = ""
    #: L'empreinte au registre (0.6.0) ; vide si l'image n'en vient pas.
    registre: str = ""


def version_du_projet(texte: str) -> str:
    version = objet(tomllib.loads(texte).get("project")).get("version")
    if not isinstance(version, str):
        raise Arret(Code.PREREQUIS, "pyproject sans version de projet")
    return version


def images_de(o: Outils, reference: str) -> list[Image]:
    """Les images de la pile à cette référence, à la version de leur `pyproject`."""
    images: list[Image] = []
    for r in RECETTES:
        compose = depot.fichier_a(o, reference, r.compose)
        if compose is None:
            raise Arret(Code.PREREQUIS, f"{r.compose} absent à {reference}")
        m = re.search(rf"^\s*image:\s*{re.escape(r.nom)}:(\S+)\s*$", compose, re.M)
        if m is None or m.group(1) in r.historique:
            continue
        pyproject = depot.fichier_a(o, reference, f"{r.module}/pyproject.toml")
        if pyproject is None:
            raise Arret(
                Code.PREREQUIS, f"{r.module}/pyproject.toml absent à {reference}"
            )
        version = version_du_projet(pyproject)
        if m.group(1) != version:
            raise Arret(
                Code.PREREQUIS,
                f"{r.nom} : le Compose désigne {m.group(1)}, le pyproject {version}"
                f" (à {reference}) — une version, une image",
            )
        images.append(Image(r, version))
    return images


def empreinte(o: Outils, ref: str) -> str | None:
    s = o.lanceur(
        Commande(
            f"docker.empreinte.{ref}",
            ("docker", "image", "inspect", "--format", "{{.Id}}", ref),
            dossier=o.racine,
        )
    )
    lu = s.stdout.strip()
    return lu if s.code == 0 and lu else None


def etiquettes_oci(image: Image, commit: str, sources: str) -> dict[str, str]:
    """Les étiquettes d'image d'une construction : le dépôt, la version, le commit,
    l'empreinte des sources."""
    return {
        "org.opencontainers.image.source": SOURCE_OCI,
        "org.opencontainers.image.version": image.version,
        "org.opencontainers.image.revision": commit,
        ETIQUETTE_IMAGE: sources,
    }


def commande_construction(
    image: Image, arbre: Path, etiquettes: Mapping[str, str] | None = None
) -> Commande:
    r = image.recette
    argv = ["docker", "build", "--provenance=false", "-f", str(arbre / r.dockerfile)]
    if r.cible_build:
        argv += ["--target", r.cible_build]
    for cle, valeur in sorted((etiquettes or {}).items()):
        argv += ["--label", f"{cle}={valeur}"]
    argv += ["-t", image.candidat, str(arbre / r.contexte)]
    return Commande(f"docker.build.{r.nom}", tuple(argv), dossier=arbre)


def etiqueter(image: Image, racine: Path) -> Commande:
    return Commande(
        f"docker.tag.{image.recette.nom}",
        ("docker", "tag", image.candidat, image.ref),
        dossier=racine,
    )


def retirer_candidat(image: Image, racine: Path) -> Commande:
    """Retire l'étiquette provisoire, et elle seule (jamais une image livrée)."""
    if not image.candidat.endswith(SUFFIXE_CANDIDAT):  # pragma: no cover — garde
        raise Arret(Code.INTERNE, "seules les étiquettes provisoires se retirent")
    return Commande(
        f"docker.rmi.{image.recette.nom}",
        ("docker", "image", "rm", image.candidat),
        dossier=racine,
    )


def construire(
    o: Outils,
    images: list[Image],
    *,
    arbre: Path | None = None,
    reconstruire: bool = False,
    a_blanc: bool = False,
    etiquettes: Mapping[str, Mapping[str, str]] | None = None,
) -> list[Construite]:
    """Construit les images depuis `arbre` (l'arbre à l'étiquette), compare, étiquette.
    Refus avant toute réécriture si une étiquette d'image existe avec une autre
    empreinte, sauf `reconstruire`. `etiquettes` : par image (`<nom>:<version>`), ses
    étiquettes d'image."""
    arbre = arbre or o.racine
    etiquettes = etiquettes or {}

    def commande(image: Image) -> Commande:
        return commande_construction(image, arbre, etiquettes.get(image.ref))

    if a_blanc:
        for image in images:
            commande_ = commande(image)
            o.afficher(f"  {commande_affichee(commande_, o.racine)}")
            o.afficher(
                f"  docker tag {image.candidat} {image.ref}  (si absente ou égale)"
            )
        return []
    avant = {image.ref: empreinte(o, image.ref) for image in images}
    neuves: dict[str, str] = {}
    for image in images:
        s = o.lanceur(commande(image))
        lu = empreinte(o, image.candidat) if s.code == 0 else None
        if lu is None:
            raise Arret(
                Code.CONSTRUCTION, f"construction de {image.ref} en échec", s.stderr
            )
        neuves[image.ref] = lu
    conflits = [
        i for i in images if avant[i.ref] is not None and avant[i.ref] != neuves[i.ref]
    ]
    if conflits and not reconstruire:
        for image in images:
            o.lanceur(retirer_candidat(image, o.racine))
        raise Arret(
            Code.PREREQUIS,
            "une étiquette = une construction : "
            + " ; ".join(
                f"{i.ref} existe avec {str(avant[i.ref])[:19]}…, la construction à"
                f" l'étiquette donne {neuves[i.ref][:19]}…"
                for i in conflits
            )
            + " — `--reconstruire` pour la réécrire (journalisé)",
        )
    faites: list[Construite] = []
    for image in images:
        ancienne, neuve = avant[image.ref], neuves[image.ref]
        if ancienne == neuve:
            statut = "inchangée"
        else:
            o.lanceur(etiqueter(image, o.racine))
            statut = (
                "construite"
                if ancienne is None
                else f"réécrite (ancienne empreinte {ancienne})"
            )
        o.lanceur(retirer_candidat(image, o.racine))
        sources = etiquettes.get(image.ref, {}).get(ETIQUETTE_IMAGE, "")
        faites.append(Construite(image, neuve, statut, sources))
    return faites


def presentes(o: Outils, images: list[Image]) -> list[Construite]:
    """Les images présentes sur le poste, et leur empreinte ; sinon refus."""
    absentes = [i.ref for i in images if empreinte(o, i.ref) is None]
    if absentes:
        raise Arret(
            Code.PREREQUIS,
            f"images absentes du poste : {', '.join(absentes)} — lancez"
            " `livrer construire` à l'étiquette",
        )
    return [Construite(i, str(empreinte(o, i.ref)), "présente") for i in images]


def lire_notes(o: Outils, etiquette: str) -> Notes:
    """La note de construction d'une étiquette ; vide si elle manque ou ne se lit
    pas."""
    try:
        lu: object = json.loads(
            (o.constructions / f"{etiquette}.json").read_text(encoding="utf-8")
        )
    except (FileNotFoundError, json.JSONDecodeError):
        return {}
    return {ref: objet(note) for ref, note in objet(lu).items()}


def ecrire_notes(o: Outils, etiquette: str, notes: Notes) -> Path:
    dossier = o.constructions
    dossier.mkdir(parents=True, exist_ok=True)
    chemin = dossier / f"{etiquette}.json"
    chemin.write_text(json.dumps(notes, ensure_ascii=False, indent=1), "utf-8")
    return chemin


def noter_construction(o: Outils, etiquette: str, faites: list[Construite]) -> Path:
    """La construction d'une étiquette, gardée hors dépôt pour le journal qui suit."""
    return ecrire_notes(
        o,
        etiquette,
        {
            c.image.ref: {
                "empreinte": c.empreinte,
                "statut": c.statut,
                "sources": c.sources,
                "registre": c.registre,
                "relue": False,
            }
            for c in faites
        },
    )


def texte_de(note: dict[str, object], cle: str) -> str:
    valeur = note.get(cle)
    return valeur if isinstance(valeur, str) else ""


def construites_notees(images: list[Image], notes: Notes) -> list[Construite]:
    """Les images notées, dans l'ordre de la pile."""
    return [
        Construite(
            i,
            texte_de(notes[i.ref], "empreinte"),
            texte_de(notes[i.ref], "statut"),
            texte_de(notes[i.ref], "sources"),
            texte_de(notes[i.ref], "registre"),
        )
        for i in images
        if i.ref in notes
    ]


def avec_construction(
    o: Outils, etiquette: str, presentes_: list[Construite]
) -> list[Construite]:
    """Les images présentes, avec le statut, les sources et l'empreinte au registre
    notés à cette étiquette quand l'empreinte est la même (« réécrite (ancienne …) »,
    « amorcée (ancienne …) » restent visibles)."""
    notes = lire_notes(o, etiquette)
    sorties: list[Construite] = []
    for c in presentes_:
        note = notes.get(c.image.ref, {})
        if texte_de(note, "empreinte") == c.empreinte:
            c = Construite(
                c.image,
                c.empreinte,
                texte_de(note, "statut") or c.statut,
                texte_de(note, "sources"),
                texte_de(note, "registre"),
            )
        sorties.append(c)
    return sorties
