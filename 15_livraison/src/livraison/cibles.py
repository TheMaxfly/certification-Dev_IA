"""Les deux cibles, un fichier chacune (`cibles/<nom>.env`), sans secret.

LE FICHIER DE CIBLE ne contient que ce qui diffère d'une cible à l'autre : le nom du
projet Compose, le nom de la base (dans les DSN des conteneurs et `DB_NAME`), les ports
publiés, l'environnement de l'application, et la présence du monitorage — levé dans les
deux cibles depuis la 0.1.3 ; en staging, la sonde du 13 ne lit pas la base et n'écrit
pas dans le journal de la production (variables facultatives, défauts inchangés). Il est
passé **en dernier** à `docker compose --env-file` : il l'emporte sur les fichiers des
modules.

L'ORDRE DES FICHIERS D'ENVIRONNEMENT : ceux des modules (11, 12, 02 ; 13 pour une cible
avec monitorage, s'il existe), puis `12_application/.env.<cible>` s'il existe (la clé
de session du staging : une par environnement), puis le fichier de cible. `livrer` ne
les ouvre jamais : il vérifie qu'ils existent.

CE QUE LE FICHIER NE PEUT PAS SURCHARGER : le contenu d'un fichier de mots de passe
monté. Pour le staging, l'API lit la base de préproduction avec le fichier de la chaîne,
dont le chemin vient de `PREPROD_PGPASS_CONTENEUR` (variable du terminal, fichier jamais
ouvert) et entre par l'environnement du processus (`API_MODELE_PGPASS`).

L'HÔTE EST DISTINCT DE LA CIBLE (0.2.0) : la cible dit quoi déployer, l'hôte sur quel
matériel. `poste` (le défaut) n'ajoute aucun fichier ; `serveur` ajoute le mode
processeur du 11 puis son fichier d'hôte versionné (`hotes/serveur.compose.yaml`, la
politique de redémarrage), **après** les Compose des modules 11, 12 et 13 : le dernier
fichier l'emporte. L'hôte vient de `--hote`, sinon de `LIVRER_HOTE`, sinon `poste` ;
`lire` le valide.

L'OPTION `--swagger` (0.7.0) ajoute un dernier fichier
(`options/swagger.compose.yaml`) : la documentation interactive de l'API ouverte, son
port publié sur l'adresse locale. Elle se demande à chaque geste, par la commande seule
(aucune variable d'environnement, aucun fichier) : l'oublier referme, jamais l'inverse.
Elle n'est admise que sur l'hôte `serveur` ; sur le poste, la même page s'ouvre par
`make demo-direct`.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from livraison.codes import Arret, Code
from livraison.outils import RACINE_MODULE, Commande, Outils

NOMS = ("staging", "production")
DOSSIER_CIBLES = RACINE_MODULE / "cibles"
COMPOSE_11 = "11_api_modele/docker-compose.yml"
COMPOSE_12 = "12_application/compose.yaml"
COMPOSE_13 = "13_monitorage/compose.yaml"
COMPOSE_CPU = "11_api_modele/compose.cpu.yml"
COMPOSE_SERVEUR = "15_livraison/hotes/serveur.compose.yaml"
#: L'hôte → les fichiers Compose qu'il ajoute après ceux des modules, dans cet ordre ;
#: seul celui de l'option `--swagger` passe après eux.
HOTES: dict[str, tuple[str, ...]] = {
    "poste": (),
    "serveur": (COMPOSE_CPU, COMPOSE_SERVEUR),
}
HOTE_DEFAUT = "poste"
#: L'option `--swagger` : son fichier Compose, passé après ceux de l'hôte ; le seul hôte
#: qui l'admet ; l'adresse qu'il publie.
COMPOSE_SWAGGER = "15_livraison/options/swagger.compose.yaml"
HOTE_SWAGGER = "serveur"
ADRESSE_API = "127.0.0.1:8010"
VARIABLE_HOTE = "LIVRER_HOTE"
ENV_MODULES = ("11_api_modele/.env", "12_application/.env", "02_api_manga/.env")
ENV_13 = "13_monitorage/.env"
VARIABLE_PGPASS_PREPROD = "PREPROD_PGPASS_CONTENEUR"
#: Le dossier du projet Compose (celui du premier fichier) : les chemins relatifs des
#: Compose en partent.
DOSSIER_PROJET = "11_api_modele"
#: Les deux fichiers hors dépôt que la sonde du 13 monte : l'échantillon exporté, et
#: son journal — les défauts du Compose du 13, sauf `MONITORAGE_ECHANTILLON_SONDE` (avec
#: `MONITORAGE_ENCODAGE_SONDE`) et `MONITORAGE_JOURNAL_SONDE` posées par le fichier de
#: cible. Absent, Docker créerait un dossier à sa place, sans erreur.
ECHANTILLON_SONDE = "09_service_embedding/mesures/equivalence/encodage_3.json"
JOURNAL_SONDE_DEFAUT = "09_service_embedding/mesures/equivalence/journal_sonde.jsonl"
#: L'environnement de l'application → la seule base qu'il admet (la garde du 12).
BASES = {"preproduction": "apimanga_preprod", "production": "apimanga"}
#: Les seules variables admises dans un fichier de cible (décision 2 du cadre).
ADMISES = frozenset(
    {
        "COMPOSE_PROJECT_NAME",
        "LIVRER_MONITORAGE",
        "DB_NAME",
        "API_MODELE_DSN_CONTENEUR",
        "APPLICATION_BASE_DSN_CONTENEUR",
        "APPLICATION_ENVIRONNEMENT",
        "APPLICATION_PORT_PUBLIE",
        "CATALOGUE_PORT_PUBLIE",
        "API_MODELE_VERIFIER_MODELES",
        "MONITORAGE_LECTURE_BASE",
        "MONITORAGE_DSN_LECTURE",
        "MONITORAGE_JOURNAL_SONDE",
        "MONITORAGE_ENCODAGE_SONDE",
        "MONITORAGE_ECHANTILLON_SONDE",
    }
)
#: Les variables admises qu'une cible peut omettre : leur défaut est celui des modules
#: (la production ne les pose pas).
FACULTATIVES = frozenset(
    {
        "API_MODELE_VERIFIER_MODELES",
        "MONITORAGE_LECTURE_BASE",
        "MONITORAGE_DSN_LECTURE",
        "MONITORAGE_JOURNAL_SONDE",
        "MONITORAGE_ENCODAGE_SONDE",
        "MONITORAGE_ECHANTILLON_SONDE",
    }
)


@dataclass(frozen=True)
class Cible:
    nom: str
    projet: str
    fichier_env: Path
    base: str
    environnement: str
    port_application: int
    port_catalogue: int
    avec_monitorage: bool
    compose: tuple[str, ...]
    hote: str
    #: `MONITORAGE_JOURNAL_SONDE` du fichier de cible ; `None` : le défaut du 13.
    journal_sonde: str | None
    #: `MONITORAGE_ENCODAGE_SONDE` et `MONITORAGE_ECHANTILLON_SONDE`, ensemble ;
    #: `None` : les défauts du 13 (l'encodage 3, son échantillon).
    encodage_sonde: int | None = None
    echantillon_sonde: str | None = None
    #: L'option `--swagger` : la documentation de l'API ouverte, son port publié.
    swagger: bool = False

    @property
    def documentation(self) -> str:
        """L'état de l'option, tel que l'écran et le journal l'écrivent."""
        return f"ouverte ({ADRESSE_API})" if self.swagger else "fermée"

    @property
    def autre(self) -> str:
        return NOMS[1 - NOMS.index(self.nom)]

    @property
    def env_propre(self) -> str:
        """`12_application/.env.<cible>` : exigé en staging, facultatif ailleurs."""
        return f"12_application/.env.{self.nom}"


def valeurs(texte: str) -> dict[str, str]:
    """`CLE=valeur` par ligne, commentaires et lignes vides ignorés, sans guillemets."""
    lu: dict[str, str] = {}
    for brute in texte.splitlines():
        ligne = brute.strip()
        if not ligne or ligne.startswith("#"):
            continue
        cle, egal, valeur = ligne.partition("=")
        if not egal:
            raise Arret(Code.PREREQUIS, f"fichier de cible : ligne illisible ({cle})")
        lu[cle.strip()] = valeur.strip()
    return lu


def hote_choisi(option: str | None, environ: Mapping[str, str]) -> str:
    """L'hôte : l'option, sinon `LIVRER_HOTE`, sinon `poste`. Non validé ici : `lire`
    le valide, d'où qu'il vienne (une valeur par défaut d'`argparse` échappe à
    `choices`)."""
    return option or environ.get(VARIABLE_HOTE) or HOTE_DEFAUT


def lire(
    nom: str,
    dossier: Path | None = None,
    hote: str = HOTE_DEFAUT,
    swagger: bool = False,
) -> Cible:
    """La cible `nom` sur l'hôte `hote`, lue et contrôlée ; sinon refus. `swagger` :
    l'option `--swagger`, admise sur le seul hôte `serveur`."""
    if nom not in NOMS:
        raise Arret(Code.PREREQUIS, f"cible {nom!r} : {' ou '.join(NOMS)} seulement")
    if hote not in HOTES:
        raise Arret(
            Code.PREREQUIS,
            f"hôte {hote!r} : {' ou '.join(HOTES)} seulement (--hote, {VARIABLE_HOTE})",
        )
    if swagger and hote != HOTE_SWAGGER:
        raise Arret(
            Code.PREREQUIS,
            f"--swagger : hôte {HOTE_SWAGGER} seulement (hôte {hote} ici) ; sur le"
            " poste, la documentation de l'API s'ouvre par make demo-direct",
        )
    fichier = (dossier or DOSSIER_CIBLES) / f"{nom}.env"
    if not fichier.is_file():
        raise Arret(Code.PREREQUIS, f"fichier de cible absent : cibles/{nom}.env")
    v = valeurs(fichier.read_text(encoding="utf-8"))
    hors = sorted(set(v) - ADMISES)
    if hors:
        raise Arret(
            Code.PREREQUIS,
            f"cibles/{nom}.env : variables non admises ({', '.join(hors)}) — le fichier"
            " ne porte que ce qui diffère d'une cible à l'autre, jamais un secret",
        )
    manquent = sorted(ADMISES - FACULTATIVES - set(v))
    if manquent:
        raise Arret(
            Code.PREREQUIS, f"cibles/{nom}.env : manquent {', '.join(manquent)}"
        )
    base, environnement = v["DB_NAME"], v["APPLICATION_ENVIRONNEMENT"]
    if BASES.get(environnement) != base:
        raise Arret(
            Code.PREREQUIS,
            f"cibles/{nom}.env : l'environnement {environnement} n'admet pas la base"
            f" {base}",
        )
    for cle in (
        "API_MODELE_DSN_CONTENEUR",
        "APPLICATION_BASE_DSN_CONTENEUR",
        "MONITORAGE_DSN_LECTURE",
    ):
        dsn = v.get(cle, "")
        if not dsn and cle == "MONITORAGE_DSN_LECTURE":
            continue  # facultatif ; vide, la sonde ne lit pas la base
        if not dsn.endswith(f"/{base}") or ":" in dsn.split("//", 1)[-1].split("@")[0]:
            raise Arret(
                Code.PREREQUIS,
                f"cibles/{nom}.env : {cle} doit viser {base}, sans mot de passe",
            )
    try:
        ports = int(v["APPLICATION_PORT_PUBLIE"]), int(v["CATALOGUE_PORT_PUBLIE"])
    except ValueError as exc:
        raise Arret(Code.PREREQUIS, f"cibles/{nom}.env : port illisible") from exc
    monitorage = v["LIVRER_MONITORAGE"] == "oui"
    encodage_sonde, echantillon_sonde = sonde_de(nom, v)
    if HOTES[hote] and not monitorage:
        raise Arret(
            Code.PREREQUIS,
            f"hôte {hote} : la cible {nom} doit lever le monitorage"
            " (LIVRER_MONITORAGE=oui) — le fichier d'hôte nomme les services du 13",
        )
    return Cible(
        nom=nom,
        projet=v["COMPOSE_PROJECT_NAME"],
        fichier_env=fichier,
        base=base,
        environnement=environnement,
        port_application=ports[0],
        port_catalogue=ports[1],
        avec_monitorage=monitorage,
        compose=(
            COMPOSE_11,
            COMPOSE_12,
            *((COMPOSE_13,) if monitorage else ()),
            *HOTES[hote],
            *((COMPOSE_SWAGGER,) if swagger else ()),
        ),
        hote=hote,
        journal_sonde=v.get("MONITORAGE_JOURNAL_SONDE") or None,
        encodage_sonde=encodage_sonde,
        echantillon_sonde=echantillon_sonde,
        swagger=swagger,
    )


def sonde_de(nom: str, v: Mapping[str, str]) -> tuple[int | None, str | None]:
    """L'encodage que la sonde juge et son échantillon : les deux, ou aucun (les défauts
    du 13). L'une sans l'autre, la sonde jugerait un encodage sur l'échantillon d'un
    autre : refus, avant tout lever. L'échantillon porte le nom que la sonde lit
    (`encodage_<n>.json`)."""
    encodage = v.get("MONITORAGE_ENCODAGE_SONDE") or None
    echantillon = v.get("MONITORAGE_ECHANTILLON_SONDE") or None
    if (encodage is None) != (echantillon is None):
        raise Arret(
            Code.PREREQUIS,
            f"cibles/{nom}.env : MONITORAGE_ENCODAGE_SONDE et"
            " MONITORAGE_ECHANTILLON_SONDE vont ensemble (l'une sans l'autre, la sonde"
            " jugerait un encodage sur l'échantillon d'un autre)",
        )
    if encodage is None or echantillon is None:
        return None, None
    if not encodage.isdecimal() or int(encodage) < 1:
        raise Arret(
            Code.PREREQUIS,
            f"cibles/{nom}.env : MONITORAGE_ENCODAGE_SONDE, un identifiant d'encodage",
        )
    if Path(echantillon).name != f"encodage_{int(encodage)}.json":
        raise Arret(
            Code.PREREQUIS,
            f"cibles/{nom}.env : l'échantillon de l'encodage {int(encodage)} s'appelle"
            f" encodage_{int(encodage)}.json (MONITORAGE_ECHANTILLON_SONDE)",
        )
    return int(encodage), echantillon


def fichiers_env(cible: Cible, racine: Path) -> list[Path]:
    """Les fichiers d'environnement, dans l'ordre où Compose les lit (le dernier
    l'emporte). Aucun n'est ouvert ici."""
    fichiers = [racine / f for f in ENV_MODULES]
    if cible.avec_monitorage and (racine / ENV_13).is_file():
        fichiers.append(racine / ENV_13)
    if (racine / cible.env_propre).is_file():
        fichiers.append(racine / cible.env_propre)
    return [*fichiers, cible.fichier_env]


def fichiers_sonde(cible: Cible, racine: Path) -> list[Path]:
    """Les deux fichiers que la sonde monte, pour une cible avec monitorage (aucun
    sinon) : l'échantillon, puis le journal — chacun, le chemin du fichier de cible,
    relatif au dossier du projet Compose s'il n'est pas absolu (`/dev/null` pour le
    journal du staging), sinon le défaut du Compose du 13. Aucun n'est ouvert, et aucun
    `.env` de module n'est lu."""
    if not cible.avec_monitorage:
        return []
    echantillon = (
        racine / DOSSIER_PROJET / cible.echantillon_sonde
        if cible.echantillon_sonde
        else racine / ECHANTILLON_SONDE
    )
    journal = (
        racine / DOSSIER_PROJET / cible.journal_sonde
        if cible.journal_sonde
        else racine / JOURNAL_SONDE_DEFAUT
    )
    return [Path(os.path.normpath(echantillon)), Path(os.path.normpath(journal))]


def env_processus(cible: Cible, o: Outils) -> dict[str, str]:
    """Ce que la commande Compose reçoit de plus dans son environnement : pour le
    staging, le chemin du fichier de mots de passe de la préproduction."""
    if cible.nom == "staging":
        return {"API_MODELE_PGPASS": o.environ.get(VARIABLE_PGPASS_PREPROD, "")}
    return {}


def commande_compose(
    cible: Cible,
    o: Outils,
    *action: str,
    fichiers_compose: tuple[Path, ...] | None = None,
) -> Commande:
    """`docker compose` pour la cible : fichiers d'environnement, projet, fichiers
    Compose (ceux de l'arbre, ou ceux d'une étiquette extraits ailleurs — les chemins
    relatifs restent ceux du dépôt, par `--project-directory`)."""
    argv: list[str] = ["docker", "compose"]
    for f in fichiers_env(cible, o.racine):
        argv += ["--env-file", str(f)]
    argv += ["-p", cible.projet]
    if fichiers_compose is None:
        fichiers = tuple(o.racine / c for c in cible.compose)
    else:
        fichiers = fichiers_compose
        argv += ["--project-directory", str(o.racine / "11_api_modele")]
    for f in fichiers:
        argv += ["-f", str(f)]
    return Commande(
        f"compose.{cible.nom}.{action[0]}",
        (*argv, *action),
        dossier=o.racine,
        env=env_processus(cible, o),
    )
