"""Le fichier de candidat : lecture, schéma fermé, versions admises, contrôle git.

Un candidat dit ce que la chaîne doit juger : le corpus, l'encodage (nouveau, avec son
modèle, ou existant, par son numéro), le **numéro** de la mesure du module 10, la règle
de sa version, une référence de rejeu facultative et l'état attendu de la
préproduction au départ. Schéma fermé : une clé inconnue, une clé manquante, une clé de
trop pour le cas déclaré ou un type faux → `CANDIDAT_INVALIDE` (21). Le fichier doit
être suivi par git et identique à `HEAD`, sinon `PREREQUIS` (20).

LES VERSIONS ADMISES (corpus v3, spec 04, P1) ne sont plus une liste : une version est
admise quand son fichier de construction (`05_…/config/corpus_<version>.toml`) et son
fichier de règle (`10_…/config/promotion_corpus_<version>.toml`) existent, que la règle
porte sur ce même corpus et que le candidat la désigne (21 sinon, à la lecture) ; les
deux fichiers sont suivis par git et identiques à `HEAD` (20 sinon, à l'étape 0).

UNE VERSION DÉRIVÉE déclare trois clés facultatives : `[corpus] parent` (le corpus
parent, celui que nomme le fichier de construction), `[encodage] parent` (l'encodage
dont un nouvel encodage reprend les vecteurs), `[regle] demonstration` (le fichier de
questions du contrôle de démonstration du module 10). Refusés à la lecture (21) : une
nouvelle version sans parent (reconstruire le v2 comme une nouvelle version, donc) ; un
parent qui n'est pas celui du fichier de construction ; un parent de corpus sans
nouvelle version ; un encodage parent sans nouvel encodage. Ce qui se constate dans la
préproduction — l'encodage parent terminé, du corpus parent — est un préalable de
l'étape 0 (20) : le code 21 est réservé à ce qui se décide à la lecture du fichier.
"""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from chaine.codes import Arret, Code
from chaine.environnement import RACINE_DEPOT

#: La règle que le module 10 lit sans désignation (`promotion.FICHIER`) : un candidat
#: qui la désigne est jugé sans `--regle`, comme avant (les commandes du v2 inchangées).
REGLE_PAR_DEFAUT = "10_mesures_recherche/config/promotion_corpus_v2.toml"
CONSTRUCTION = "05_nettoyage_agregation_bdd/config/corpus_{version}.toml"
REGLE_DU_CORPUS = "10_mesures_recherche/config/promotion_corpus_{version}.toml"
VERSION = re.compile(r"^v[0-9]+$")
MODELES = {"BAAI/bge-m3": "bge-m3", "google/embeddinggemma-300m": "embeddinggemma"}
RUN = re.compile(r"^[0-9a-f]{32}$")
REVISION = re.compile(r"^[0-9a-f]{40}$")

# table → clé → (type, obligatoire)
SCHEMA: dict[str, dict[str, tuple[type, bool]]] = {
    "": {"nom": (str, True), "motif": (str, True)},
    "corpus": {
        "version": (str, True),
        "nouvelle_version": (bool, True),
        "parent": (str, False),
    },
    "encodage": {
        "nouveau": (bool, True),
        "instance": (str, True),
        "numero": (int, False),
        "modele": (str, False),
        "revision": (str, False),
        "precision": (str, False),
        "parent": (int, False),
    },
    "mesure": {"numero": (int, True), "reference_run": (str, False)},
    "regle": {"fichier": (str, True), "demonstration": (str, False)},
    "preproduction": {"encodage_en_service": (int, True)},
}


@dataclass(frozen=True)
class Candidat:
    chemin: Path
    nom: str
    motif: str
    corpus: str
    nouvelle_version: bool
    nouvel_encodage: bool
    instance: str
    encodage: int | None  # existant ; None pour un nouvel encodage (lu dans le bilan)
    modele: str | None
    revision: str | None
    precision: str | None
    mesure: int
    reference_run: str | None
    regle: str
    encodage_en_service: int
    corpus_parent: str | None = None
    encodage_parent: int | None = None
    demonstration: str | None = None

    @property
    def derivee(self) -> bool:
        """Une version dérivée : une nouvelle version, qui déclare son parent."""
        return self.corpus_parent is not None

    @property
    def construction(self) -> str:
        """Le fichier de construction de la version, relatif au dépôt."""
        return CONSTRUCTION.format(version=self.corpus)

    @property
    def regle_par_defaut(self) -> bool:
        """La règle est celle que le module 10 lit sans `--regle`."""
        return self.regle == REGLE_PAR_DEFAUT

    @property
    def regle_designee(self) -> str | None:
        """La règle à passer par `--regle` : aucune pour celle que le module 10 lit
        sans désignation (les commandes du v2 inchangées, point 10)."""
        return None if self.regle_par_defaut else self.regle


def invalide(chemin: Path, motif: str) -> Arret:
    return Arret(Code.CANDIDAT_INVALIDE, f"candidat {chemin.name} : {motif}")


def du_bon_type(valeur: object, attendu: type) -> bool:
    # bool est un int en Python : un booléen n'est pas un nombre, ni l'inverse.
    if attendu is int:
        return isinstance(valeur, int) and not isinstance(valeur, bool)
    return isinstance(valeur, attendu)


def verifier_schema(chemin: Path, donnees: dict[str, Any]) -> None:
    tables = {k for k, v in donnees.items() if isinstance(v, dict)}
    racine = {k: v for k, v in donnees.items() if k not in tables}
    inconnues = tables - set(SCHEMA)
    if inconnues:
        raise invalide(chemin, f"table(s) inconnue(s) {sorted(inconnues)}")
    for table, cles in SCHEMA.items():
        if table and table not in tables:
            raise invalide(chemin, f"table [{table}] manquante")
        contenu: dict[str, Any] = racine if not table else donnees[table]
        nom = f"[{table}] " if table else ""
        for cle in contenu:
            if cle not in cles:
                raise invalide(chemin, f"clé inconnue {nom}{cle}")
        for cle, (attendu, obligatoire) in cles.items():
            if cle not in contenu:
                if obligatoire:
                    raise invalide(chemin, f"clé manquante {nom}{cle}")
                continue
            if not du_bon_type(contenu[cle], attendu):
                raise invalide(chemin, f"{nom}{cle} : {attendu.__name__} attendu")


def toml_du_depot(depot: Path, relatif: str) -> dict[str, Any] | None:
    """Un fichier TOML du dépôt ; `None` s'il est absent ou illisible."""
    chemin = depot / relatif
    if not chemin.is_file():
        return None
    try:
        return tomllib.loads(chemin.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError:
        return None


def verifier_version(chemin: Path, donnees: dict[str, Any], depot: Path) -> None:
    """La version admise par ses deux fichiers (P1), et les cohérences d'une version
    dérivée qui se décident à la lecture du fichier seul (21)."""
    c: dict[str, Any] = donnees["corpus"]
    version: str = c["version"]
    if not VERSION.match(version):
        raise invalide(chemin, f"corpus {version!r} : une version vN attendue")
    fichier_construction = CONSTRUCTION.format(version=version)
    construction = toml_du_depot(depot, fichier_construction)
    if construction is None:
        raise invalide(
            chemin,
            f"corpus {version} : fichier de construction absent ou illisible"
            f" ({fichier_construction})",
        )
    regle = REGLE_DU_CORPUS.format(version=version)
    if donnees["regle"]["fichier"] != regle:
        raise invalide(chemin, f"la règle du corpus {version} est {regle}")
    lue = toml_du_depot(depot, regle)
    if lue is None:
        raise invalide(chemin, f"règle absente ou illisible : {regle}")
    if lue.get("mesure", {}).get("corpus") != version:
        raise invalide(chemin, f"la règle {regle} ne porte pas sur le corpus {version}")
    parent_construction = construction.get("corpus", {}).get("parent")
    if c["nouvelle_version"] and "parent" not in c:
        raise invalide(
            chemin, "une nouvelle version déclare son parent ([corpus] parent)"
        )
    if "parent" in c and not c["nouvelle_version"]:
        raise invalide(chemin, "[corpus] parent : seulement pour une nouvelle version")
    if "parent" in c and c["parent"] != parent_construction:
        raise invalide(
            chemin,
            f"[corpus] parent {c['parent']!r} : le fichier de construction dit"
            f" {parent_construction!r}",
        )
    if "parent" in donnees["encodage"] and not donnees["encodage"]["nouveau"]:
        raise invalide(chemin, "[encodage] parent : seulement pour un nouvel encodage")


def lire(chemin: Path, depot: Path = RACINE_DEPOT) -> Candidat:
    """Le candidat, ou un refus (21) — sans contrôle git (voir `suivi_et_inchange`,
    à l'étape 0, pour le candidat et les deux fichiers de sa version)."""
    try:
        donnees = tomllib.loads(chemin.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise Arret(Code.PREREQUIS, f"candidat introuvable : {chemin.name}") from exc
    except tomllib.TOMLDecodeError as exc:
        raise invalide(chemin, f"TOML illisible ({exc})") from exc
    verifier_schema(chemin, donnees)
    e: dict[str, Any] = donnees["encodage"]
    nouveau: bool = e["nouveau"]
    propres_au_nouveau = {"modele", "revision", "precision"}
    if nouveau:
        manquent = sorted(propres_au_nouveau - set(e))
        if manquent or "numero" in e:
            raise invalide(
                chemin,
                "un nouvel encodage déclare modele, revision et precision,"
                " pas de numero",
            )
        if e["modele"] not in MODELES or MODELES[e["modele"]] != e["instance"]:
            raise invalide(
                chemin, f"modèle {e['modele']!r} et instance {e['instance']!r}"
            )
        if not REVISION.match(e["revision"]):
            raise invalide(chemin, "revision : 40 caractères hexadécimaux attendus")
    elif "numero" not in e or propres_au_nouveau & set(e):
        raise invalide(
            chemin, "un encodage existant déclare son numero, et seulement lui"
        )
    elif e["instance"] not in MODELES.values():
        raise invalide(chemin, f"instance {e['instance']!r} inconnue du module 09")
    m: dict[str, Any] = donnees["mesure"]
    if "reference_run" in m and not RUN.match(m["reference_run"]):
        raise invalide(chemin, "reference_run : un identifiant de run MLflow (32 hex)")
    verifier_version(chemin, donnees, depot)
    if donnees["nom"] != chemin.stem:
        raise invalide(chemin, f"nom {donnees['nom']!r} ≠ nom du fichier")
    return Candidat(
        chemin=chemin,
        nom=donnees["nom"],
        motif=donnees["motif"],
        corpus=donnees["corpus"]["version"],
        nouvelle_version=donnees["corpus"]["nouvelle_version"],
        nouvel_encodage=nouveau,
        instance=e["instance"],
        encodage=None if nouveau else e["numero"],
        modele=e.get("modele"),
        revision=e.get("revision"),
        precision=e.get("precision"),
        mesure=m["numero"],
        reference_run=m.get("reference_run"),
        regle=donnees["regle"]["fichier"],
        encodage_en_service=donnees["preproduction"]["encodage_en_service"],
        corpus_parent=donnees["corpus"].get("parent"),
        encodage_parent=e.get("parent"),
        demonstration=donnees["regle"].get("demonstration"),
    )


def resoudre(argument: str) -> Path:
    """Un chemin de candidat, relatif à la racine du dépôt s'il n'est pas absolu."""
    chemin = Path(argument)
    return chemin if chemin.is_absolute() else RACINE_DEPOT / chemin
