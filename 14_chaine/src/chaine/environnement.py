"""La base et le dossier visés, les commandes lancées, la copie de la préproduction.

LA PRÉPRODUCTION SEULE. La chaîne ne vise que la base `apimanga_preprod` ; la base de
production `apimanga` est refusée avant tout lancement (code 20), et toute autre base
aussi. Chaque commande appelée reçoit `DATABASE_URL` vers la préproduction —
l'environnement l'emporte sur `uv run --env-file`, et `--no-env-file` est passé par
sûreté.

LES FICHIERS SUIVENT LA BASE (question 38). Les échantillons d'équivalence de la
préproduction vont dans le dossier que donne `EQUIVALENCE_DOSSIER`, jamais dans celui
de la production (`09_service_embedding/mesures/equivalence/`, que lisent la sonde et
`verify-poste`) : sans la variable, ou avec ce dossier, refus.

LES MOTS DE PASSE. Chaque rôle trouve le sien dans `~/.pgpass`, que la chaîne n'ouvre
jamais : elle le vérifie par une connexion (« la base n'existe pas » : le mot de passe
est trouvé ; « pas de mot de passe » : la ligne manque), et donne la forme de la ligne
qui manque, sans mot de passe.

LA SOURCE DE LA COPIE. Par défaut, l'`apimanga` du poste. Avec la source `serveur`, la
production du serveur : une seule commande `ssh`, qui joue un script fixé — un relevé en
nombres, le dump sur la sortie standard, le même relevé —, sous le rôle `postgres` de la
base, en sessions de lecture seule, sans `sudo` ; rien n'est écrit au serveur. Le dump
arrive dans un dossier temporaire du poste ; avant toute suppression, il doit se lire
(`pg_restore --list`) et les deux relevés doivent être égaux ; après la restauration, le
relevé de la copie doit leur être égal.

LES COMMANDES passent toutes par un `Lanceur` : le vrai lance un sous-processus, dans un
environnement vidé (comme `verification/verifier.sh`) ; les tests en donnent un factice.
"""

from __future__ import annotations

import os
import re
import shlex
import subprocess  # nosec B404 — commandes fixes, sans shell
import tempfile
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from chaine.codes import Arret, Code

RACINE_MODULE = Path(__file__).resolve().parents[2]
RACINE_DEPOT = RACINE_MODULE.parent

BASE_PRODUCTION = "apimanga"
BASE_PREPROD = "apimanga_preprod"
BASE_ENTRETIEN = "postgres"
HOTE = "localhost"
PORT = 5432
VARIABLE_BASE = "CHAINE_BASE"
VARIABLE_DOSSIER = "EQUIVALENCE_DOSSIER"
DOSSIER_PRODUCTION = RACINE_DEPOT / "09_service_embedding" / "mesures" / "equivalence"
DOSSIER_PREPROD = (
    RACINE_DEPOT / "09_service_embedding" / "mesures" / "equivalence_preprod"
)
REFERENCE_ETAT = RACINE_DEPOT / "verification" / "etat_apimanga.tsv"
EMPREINTES_SQL = RACINE_DEPOT / "database" / "outils" / "empreintes_corpus.sql"
PROJET_PILE = "api-modele"
LECTURE_SEULE = "-c default_transaction_read_only=on"
SOURCE_POSTE = "poste"
SOURCE_SERVEUR = "serveur"
SOURCES = (SOURCE_POSTE, SOURCE_SERVEUR)
HOTE_SERVEUR = "senpai"
#: L'agent SSH du poste, seule variable transmise en plus à la commande `ssh`.
TRANSMISES_SSH = ("SSH_AUTH_SOCK",)


# --------------------------------------------------------------------------- #
#  Les commandes
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class Commande:
    """Une commande existante : son nom stable, ses arguments, son dossier, ce qu'elle
    reçoit de plus dans son environnement, et ce qu'elle écrirait. Avec `sortie`, sa
    sortie standard va dans ce fichier, créé pour elle, sans être lue."""

    nom: str
    argv: tuple[str, ...]
    dossier: Path = RACINE_DEPOT
    env: Mapping[str, str] = field(default_factory=dict[str, str])
    ecrit: str = "rien"
    sortie: Path | None = None


@dataclass(frozen=True)
class Sortie:
    code: int
    stdout: str = ""
    stderr: str = ""


Lanceur = Callable[[Commande], Sortie]


def environnement_propre(ajouts: Mapping[str, str]) -> dict[str, str]:
    """L'environnement vidé de `verifier.sh` (ni VIRTUAL_ENV, ni DSN hérité), plus les
    ajouts de la commande. Messages de PostgreSQL en anglais, qu'on analyse."""
    base = {
        cle: os.environ[cle]
        for cle in ("HOME", "USER", "PATH", "DOCKER_HOST", "XDG_RUNTIME_DIR")
        if cle in os.environ
    }
    return base | {"LANG": "C.UTF-8", "LC_ALL": "C.UTF-8"} | dict(ajouts)


def lancer_reel(commande: Commande) -> Sortie:
    """Le vrai lanceur : la commande, sans shell, dans son dossier. Une sortie binaire
    (un dump) va dans son fichier, qui ne doit pas exister : il n'écrase rien."""
    if commande.sortie is None:
        r = subprocess.run(  # nosec B603 — arguments fixés par la chaîne, sans shell
            list(commande.argv),
            cwd=commande.dossier,
            env=environnement_propre(commande.env),
            capture_output=True,
            text=True,
            check=False,
        )
        return Sortie(r.returncode, r.stdout, r.stderr)
    with commande.sortie.open("xb") as flux:
        b = subprocess.run(  # nosec B603 — arguments fixés par la chaîne, sans shell
            list(commande.argv),
            cwd=commande.dossier,
            env=environnement_propre(commande.env),
            stdout=flux,
            stderr=subprocess.PIPE,
            check=False,
        )
    return Sortie(b.returncode, "", b.stderr.decode("utf-8", errors="replace"))


Http = Callable[[str, Mapping[str, str]], tuple[int, str]]


def http_reel(url: str, entetes: Mapping[str, str]) -> tuple[int, str]:
    """GET sur le bouclage (instance d'embedding, API de préproduction) : (statut,
    corps) ; (0, raison) si rien ne répond. Les en-têtes ne sont jamais affichés."""
    import urllib.error
    import urllib.request

    if not url.startswith("http://127.0.0.1:"):
        raise Arret(Code.INTERNE, "requête hors du bouclage refusée")
    requete = urllib.request.Request(url, headers=dict(entetes))  # noqa: S310
    try:
        with urllib.request.urlopen(requete, timeout=10) as r:  # nosec B310 — bouclage
            return int(r.status), r.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        return int(exc.code), ""
    except (urllib.error.URLError, OSError) as exc:
        return 0, type(exc).__name__


def uv_run(*arguments: str, extra_dev: bool = False) -> tuple[str, ...]:
    """`uv run` dans l'environnement verrouillé du module (le dossier de la commande),
    sans fichier `.env`."""
    debut = ("uv", "run", "--locked", "--no-env-file")
    return debut + (("--extra", "dev") if extra_dev else ()) + arguments


# --------------------------------------------------------------------------- #
#  La cible : la base et le dossier
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class Cible:
    """La base visée et le dossier des échantillons de la préproduction."""

    base: str
    dossier_export: Path

    def dsn(self, role: str, base: str | None = None) -> str:
        """Un DSN sans mot de passe : il est dans `~/.pgpass`."""
        return f"postgresql://{role}@{HOTE}:{PORT}/{base or self.base}"

    def env_ecriture(self) -> dict[str, str]:
        """Ce que reçoit une commande qui écrit en préproduction (sous `postgres`)."""
        return {
            "DATABASE_URL": self.dsn("postgres"),
            VARIABLE_DOSSIER: str(self.dossier_export),
        }


def cible(environ: Mapping[str, str]) -> Cible:
    """La cible de la chaîne, ou un refus (code 20) : la production, une autre base
    que la préproduction, un dossier absent ou chez la production."""
    base = environ.get(VARIABLE_BASE, BASE_PREPROD)
    if base == BASE_PRODUCTION:
        raise Arret(
            Code.PREREQUIS,
            f"la base {BASE_PRODUCTION} est la production : la chaîne ne la vise"
            " jamais (essais, mesures, promotions : en préproduction)",
        )
    if base != BASE_PREPROD:
        raise Arret(
            Code.PREREQUIS,
            f"base {base!r} : la chaîne ne vise que la préproduction ({BASE_PREPROD})",
        )
    valeur = environ.get(VARIABLE_DOSSIER, "")
    if not valeur:
        raise Arret(
            Code.PREREQUIS,
            f"{VARIABLE_DOSSIER} n'est pas posée : la préproduction écrit ses"
            f" échantillons dans son dossier ({chemin_lisible(DOSSIER_PREPROD)})",
        )
    dossier = Path(valeur).expanduser().resolve()
    if dossier.is_relative_to(DOSSIER_PRODUCTION.resolve()):
        raise Arret(
            Code.PREREQUIS,
            f"{VARIABLE_DOSSIER} désigne le dossier des échantillons de la production"
            f" ({chemin_lisible(DOSSIER_PRODUCTION)}), ou un dossier qui s'y trouve :"
            " refus",
        )
    return Cible(base, dossier)


def chemin_lisible(chemin: Path) -> str:
    """Un chemin relatif au dépôt quand il y est : aucun chemin personnel affiché."""
    try:
        return chemin.resolve().relative_to(RACINE_DEPOT).as_posix()
    except ValueError:
        return chemin.name


# --------------------------------------------------------------------------- #
#  psql, sous un rôle, en lecture seule
# --------------------------------------------------------------------------- #


def psql(
    nom: str,
    dsn: str,
    *,
    sql: str | None = None,
    fichier: Path | None = None,
    variables: Mapping[str, str] | None = None,
    lecture_seule: bool = True,
) -> Commande:
    argv = [
        "psql",
        dsn,
        "-X",
        "-q",
        "-A",
        "-t",
        "-w",
        "-F",
        "\t",
        "-v",
        "ON_ERROR_STOP=1",
    ]
    for cle, valeur in (variables or {}).items():
        argv += ["-v", f"{cle}={valeur}"]
    argv += ["-c", sql] if sql is not None else ["-f", str(fichier)]
    env = {"PGOPTIONS": LECTURE_SEULE} if lecture_seule else {}
    return Commande(nom, tuple(argv), env=env)


def lignes(sortie: Sortie) -> list[str]:
    return [ligne for ligne in sortie.stdout.splitlines() if ligne.strip()]


def connexion(sortie: Sortie) -> str:
    """Ce que dit une tentative de connexion : « ok », « base_absente » (le mot de
    passe a été trouvé), « mot_de_passe_absent », ou « autre ». La seule analyse des
    messages de connexion de PostgreSQL ; testée sur leurs textes réels."""
    if sortie.code == 0:
        return "ok"
    texte = sortie.stderr
    if "no password supplied" in texte or "password authentication failed" in texte:
        return "mot_de_passe_absent"
    if "does not exist" in texte and "database" in texte:
        return "base_absente"
    return "autre"


def ligne_pgpass(base: str, role: str) -> str:
    """La forme d'une ligne de `~/.pgpass`, sans mot de passe."""
    return f"{HOTE}:{PORT}:{base}:{role}:<mot de passe du rôle {role}>"


def verifier_mots_de_passe(lanceur: Lanceur, c: Cible) -> list[str]:
    """Les quatre connexions de la préproduction (question 39) ; rend les lignes qui
    manquent, sans mot de passe. `~/.pgpass` n'est jamais ouvert."""
    essais = [(BASE_ENTRETIEN, "postgres")] + [
        (c.base, role) for role in ("postgres", "verif_lecture", "modele_api")
    ]
    manquent: list[str] = []
    for base, role in essais:
        etat = connexion(
            lanceur(
                psql(f"psql.connexion.{role}.{base}", c.dsn(role, base), sql="SELECT 1")
            )
        )
        if etat == "mot_de_passe_absent":
            manquent.append(ligne_pgpass(base, role))
        elif etat == "autre":
            raise Arret(
                Code.PREREQUIS,
                f"connexion de {role} à {base} impossible (serveur, pg_hba.conf ?)",
            )
    return manquent


# --------------------------------------------------------------------------- #
#  L'état d'une base, contre la référence de la production
# --------------------------------------------------------------------------- #


def reference(chemin: Path = REFERENCE_ETAT) -> list[list[str]]:
    """`verification/etat_apimanga.tsv` : une liste de champs par ligne."""
    return [
        ligne.split("\t")
        for ligne in chemin.read_text(encoding="utf-8").splitlines()
        if ligne and not ligne.startswith("#")
    ]


def empreintes(lanceur: Lanceur, dsn: str, corpus: str) -> list[list[str]]:
    """Les empreintes d'un corpus (`database/outils/empreintes_corpus.sql`)."""
    s = lanceur(
        psql(
            f"psql.empreintes.{corpus}",
            dsn,
            fichier=EMPREINTES_SQL,
            variables={"corpus": corpus},
        )
    )
    if s.code != 0:
        raise Arret(Code.DONNEES, f"empreintes du corpus {corpus} illisibles", s.stderr)
    return [ligne.split("\t") for ligne in lignes(s)]


def valeur(lanceur: Lanceur, nom: str, dsn: str, sql: str) -> str:
    s = lanceur(psql(nom, dsn, sql=sql))
    if s.code != 0:
        raise Arret(Code.PREREQUIS, f"lecture impossible ({nom})", s.stderr)
    return "\n".join(lignes(s)).strip()


COMPTES = {
    "encodage_en_service": "SELECT encodage_id FROM bench.v_encodage_en_service",
    "promotions": "SELECT count(*) FROM bench.promotions",
    "eval_runs": "SELECT count(*) FROM bench.eval_runs",
    "migrations": "SELECT count(*) FROM public.schema_migrations",
}


def etat(lanceur: Lanceur, dsn: str) -> dict[str, list[list[str]] | str]:
    """Les empreintes des corpus v1 et v2 et quatre comptes, sous `verif_lecture`."""
    r: dict[str, list[list[str]] | str] = {
        corpus: empreintes(lanceur, dsn, corpus) for corpus in ("v1", "v2")
    }
    for cle, sql in COMPTES.items():
        r[cle] = valeur(lanceur, f"psql.{cle}", dsn, sql)
    return r


def ecarts_a_la_reference(
    constate: Mapping[str, list[list[str]] | str], ref: list[list[str]]
) -> list[str]:
    """Ce qui diffère de `etat_apimanga.tsv` : empreintes des corpus, `eval_mesures`,
    encodage en service, nombre de promotions, de runs et de migrations."""
    ecarts: list[str] = []
    for corpus in ("v1", "v2"):
        lu = constate[corpus]
        if not isinstance(lu, list):
            raise Arret(Code.INTERNE, f"empreintes du corpus {corpus} absentes")
        for champs in lu:
            if champs[0] == "eval_mesures":
                attendu = [c for c in ref if c[:2] == ["-", "eval_mesures"]]
                if corpus == "v1" and [["-", *champs]] != attendu:
                    ecarts.append(f"eval_mesures : {champs[1:]} au lieu de {attendu}")
                continue
            attendu = [c for c in ref if c[:2] == [corpus, champs[0]]]
            if [[corpus, *champs]] != attendu:
                ecarts.append(
                    f"{corpus} {champs[0]} : {champs[1]} au lieu de {attendu}"
                )
    comptes = {c[1]: c[2] for c in ref if c[0] == "-" and len(c) >= 3}
    for cle in COMPTES:
        if str(constate[cle]) != comptes.get(cle):
            ecarts.append(f"{cle} : {constate[cle]} au lieu de {comptes.get(cle)}")
    return ecarts


# --------------------------------------------------------------------------- #
#  La copie : la préproduction, créée ou recréée (déclencheur 7)
# --------------------------------------------------------------------------- #


def commandes_copie(dump: Path) -> list[Commande]:
    """Les quatre commandes de la copie, sous `postgres`. Le nom de la base supprimée
    puis recréée est une constante : `apimanga_preprod`, aucun autre."""
    connexion_admin = ("-w", "-h", HOTE, "-p", str(PORT), "-U", "postgres")
    entretien = f"--maintenance-db={BASE_ENTRETIEN}"
    return [
        Commande(
            "pg_dump",
            (
                "pg_dump",
                "-Fc",
                *connexion_admin,
                "-d",
                BASE_PRODUCTION,
                "-f",
                str(dump),
            ),
            ecrit="un fichier temporaire hors dépôt (lecture de la production)",
        ),
        Commande(
            "dropdb",
            ("dropdb", *connexion_admin, entretien, "--if-exists", BASE_PREPROD),
            ecrit=f"supprime {BASE_PREPROD} si elle existe",
        ),
        Commande(
            "createdb",
            ("createdb", *connexion_admin, entretien, "-T", "template0", BASE_PREPROD),
            ecrit=f"crée {BASE_PREPROD}",
        ),
        Commande(
            "pg_restore",
            (
                "pg_restore",
                *connexion_admin,
                "-d",
                BASE_PREPROD,
                "--exit-on-error",
                str(dump),
            ),
            ecrit=f"remplit {BASE_PREPROD}",
        ),
    ]


#: Le relevé en nombres — comptes par rôle, critiques par statut, migrations ; aucun
#: texte, aucun nom —, lu au serveur avant et après le dump, puis sur la copie.
RELEVE_SQL = (
    "SELECT 'compte', role, count(*) FROM application.comptes GROUP BY role"
    " UNION ALL SELECT 'critique', statut, count(*) FROM application.critiques"
    " GROUP BY statut"
    " UNION ALL SELECT 'migrations', '-', count(*) FROM public.schema_migrations"
    " ORDER BY 1, 2"
)

#: Le script joué au serveur par `sh`, dans la seule connexion SSH. Il lit et n'écrit
#: rien, ni en base ni dans un fichier. Le relevé d'avant vaut vérification de la
#: connexion : `-w`, jamais de mot de passe demandé ; il vient du `~/.pgpass` du
#: serveur, que la chaîne n'ouvre pas. Le dump sort sur la sortie standard, les relevés
#: sur la sortie d'erreur, préfixés. Codes : 81, 82, 83 (`ARRETS_SERVEUR`).
SCRIPT_SERVEUR = "\n".join(
    [
        f"export PGOPTIONS='{LECTURE_SEULE}'",
        f"RELEVE={shlex.quote(RELEVE_SQL)}",
        "releve() {",
        "  r=$(psql -X -q -A -t -w -h localhost -p 5432 -U postgres -d apimanga"
        ' -v ON_ERROR_STOP=1 -c "$RELEVE") || exit "$2"',
        '  printf \'%s\\n\' "$r" | sed "s/^/releve|$1|/" >&2',
        "}",
        "releve avant 81",
        "pg_dump -w -h localhost -p 5432 -U postgres -d apimanga -Fc || exit 82",
        "releve apres 83",
    ]
)

DUMP_D_APIMANGA = re.compile(rf"^;\s+dbname: {BASE_PRODUCTION}$", re.M)

Releve = tuple[tuple[str, str, str], ...]


def commande_serveur(dump: Path) -> Commande:
    """La seule commande vers le serveur : `ssh`, sans interaction (aucune question,
    aucun mot de passe demandé), qui fait jouer `SCRIPT_SERVEUR` par `sh` ; sa sortie
    standard, le dump, va dans le fichier temporaire du poste."""
    return Commande(
        "ssh.serveur",
        (
            "ssh",
            "-o",
            "BatchMode=yes",
            "-o",
            "ConnectTimeout=15",
            "-o",
            "ServerAliveInterval=30",
            "-T",
            HOTE_SERVEUR,
            "sh -c " + shlex.quote(SCRIPT_SERVEUR),
        ),
        env={cle: os.environ[cle] for cle in TRANSMISES_SSH if cle in os.environ},
        ecrit="un fichier temporaire hors dépôt, au poste ; rien au serveur",
        sortie=dump,
    )


def triplet(champs: Sequence[str]) -> tuple[str, str, str] | None:
    """Une ligne de relevé : (objet, clé, nombre), ou rien si elle n'en est pas une."""
    if len(champs) != 3 or not champs[2].isdigit():
        return None
    return (champs[0], champs[1], champs[2])


def releves_du_serveur(stderr: str) -> dict[str, Releve]:
    """Les relevés d'avant et d'après, lus sur la sortie d'erreur de la commande `ssh`
    (lignes `releve|<moment>|<objet>|<clé>|<nombre>`) ; le reste est ignoré."""
    lus: dict[str, list[tuple[str, str, str]]] = {"avant": [], "apres": []}
    for ligne in stderr.splitlines():
        champs = ligne.strip().split("|")
        if len(champs) == 5 and champs[0] == "releve" and champs[1] in lus:
            t = triplet(champs[2:])
            if t is not None:
                lus[champs[1]].append(t)
    return {moment: tuple(sorted(r)) for moment, r in lus.items()}


def releve_de_la_copie(lanceur: Lanceur, dsn: str) -> Releve:
    """Le même relevé, sur la copie, sous `postgres`, en lecture seule."""
    s = lanceur(psql("psql.releve.copie", dsn, sql=RELEVE_SQL))
    if s.code != 0:
        raise Arret(Code.PREREQUIS, "relevé de la copie illisible", s.stderr)
    lus = [triplet(ligne.split("\t")) for ligne in lignes(s)]
    return tuple(sorted(t for t in lus if t is not None))


def releve_en_clair(r: Releve) -> str:
    """Le relevé tel qu'on le lit : des catégories et des nombres."""
    comptes = ", ".join(f"{cle} {n}" for objet, cle, n in r if objet == "compte")
    critiques = ", ".join(f"{cle} {n}" for objet, cle, n in r if objet == "critique")
    migrations = next((n for objet, _, n in r if objet == "migrations"), "?")
    return (
        f"comptes {comptes or 'aucun'} ; critiques {critiques or 'aucune'} ;"
        f" migrations {migrations}"
    )


def motif_serveur(s: Sortie) -> str:
    """Pourquoi la lecture du serveur a échoué, d'après son code."""
    rien = " ; rien n'est supprimé"
    if s.code == 255:
        return f"le serveur ne répond pas (ssh {HOTE_SERVEUR}, code 255){rien}"
    if s.code == 81 and connexion(Sortie(2, "", s.stderr)) == "mot_de_passe_absent":
        return (
            "au serveur, le rôle postgres n'a pas de mot de passe pour apimanga : ligne"
            " à poser dans le ~/.pgpass du serveur (geste de Max) : "
            + ligne_pgpass(BASE_PRODUCTION, "postgres")
            + rien
        )
    return ARRETS_SERVEUR.get(s.code, f"lecture du serveur : code {s.code}") + rien


ARRETS_SERVEUR = {
    81: "au serveur, la connexion à apimanga sous le rôle postgres a échoué",
    82: "au serveur, pg_dump a échoué",
    83: "au serveur, le relevé d'après le dump a échoué",
}


def lire_le_serveur(lanceur: Lanceur, dump: Path) -> Releve:
    """La lecture du serveur, puis ses contrôles, tous avant la moindre suppression :
    la commande a abouti, le dump se lit et vient d'`apimanga`, les deux relevés sont
    présents et égaux. Rend le relevé."""
    lecture = lanceur(commande_serveur(dump))
    if lecture.code != 0:
        raise Arret(Code.PREREQUIS, motif_serveur(lecture), lecture.stderr)
    if not dump.is_file() or dump.stat().st_size == 0:
        raise Arret(
            Code.PREREQUIS, "le dump reçu du serveur est vide ; rien n'est supprimé"
        )
    liste = lanceur(Commande("pg_restore.liste", ("pg_restore", "--list", str(dump))))
    if liste.code != 0 or not DUMP_D_APIMANGA.search(liste.stdout):
        raise Arret(
            Code.PREREQUIS,
            "le dump reçu du serveur ne se lit pas, ou ne vient pas d'apimanga"
            " (pg_restore --list) ; rien n'est supprimé",
            liste.stderr,
        )
    releves = releves_du_serveur(lecture.stderr)
    avant, apres = releves["avant"], releves["apres"]
    if not any(objet == "migrations" for objet, _, _ in avant):
        raise Arret(
            Code.PREREQUIS,
            "relevé du serveur absent ou incomplet ; rien n'est supprimé",
            lecture.stderr,
        )
    if avant != apres:
        raise Arret(
            Code.PREREQUIS,
            "le serveur a changé pendant la copie : relevés d'avant et d'après"
            " différents ; rien n'est supprimé",
            f"avant : {releve_en_clair(avant)}\naprès : {releve_en_clair(apres)}",
        )
    return avant


def creer_preproduction(
    lanceur: Lanceur,
    c: Cible,
    *,
    source: str = SOURCE_POSTE,
    dossier_temporaire: Callable[[], tempfile.TemporaryDirectory[str]] = (
        lambda: tempfile.TemporaryDirectory(prefix="chaine_preprod_")
    ),
    horloge: Callable[[], float] = time.monotonic,
) -> dict[str, object]:
    """Copie la production — l'`apimanga` du poste, ou celle du serveur — dans
    `apimanga_preprod` (supprimée puis recréée si elle existe), puis contrôle la copie
    et l'`apimanga` du poste contre la référence ; depuis le serveur, aussi le relevé
    de la copie contre celui du serveur."""
    if c.base != BASE_PREPROD:
        raise Arret(Code.PREREQUIS, f"la copie ne crée que {BASE_PREPROD}")
    if source not in SOURCES:
        raise Arret(
            Code.PREREQUIS, f"source {source!r} : {' ou '.join(SOURCES)} seulement"
        )
    manquent = verifier_mots_de_passe(lanceur, c)
    if manquent:
        raise Arret(
            Code.PREREQUIS,
            "mot de passe introuvable : lignes à ajouter à ~/.pgpass (copie de la ligne"
            " apimanga du même rôle, seul le nom de la base change) :\n  "
            + "\n  ".join(manquent),
        )
    debut = horloge()
    releve_serveur: Releve | None = None
    with dossier_temporaire() as tmp:
        dump = Path(tmp) / "apimanga.dump"
        commandes = commandes_copie(dump)
        if source == SOURCE_SERVEUR:
            releve_serveur = lire_le_serveur(lanceur, dump)
            commandes = commandes_copie(dump)[1:]
        for commande in commandes:
            s = lanceur(commande)
            if s.code != 0:
                raise Arret(
                    Code.PREREQUIS, f"copie : {commande.nom} a échoué", s.stderr
                )
    duree = round(horloge() - debut, 1)
    ref = reference()
    lecture_preprod = c.dsn("verif_lecture")
    ecarts_copie = ecarts_a_la_reference(etat(lanceur, lecture_preprod), ref)
    ecarts_production = ecarts_a_la_reference(
        etat(lanceur, c.dsn("verif_lecture", BASE_PRODUCTION)), ref
    )
    taille = valeur(
        lanceur,
        "psql.taille",
        lecture_preprod,
        "SELECT pg_size_pretty(pg_database_size(current_database()))",
    )
    if ecarts_production:
        raise Arret(
            Code.PREREQUIS,
            "la PRODUCTION diffère de sa référence après la copie : arrêt immédiat",
            "\n".join(ecarts_production),
        )
    if ecarts_copie:
        raise Arret(
            Code.PREREQUIS,
            "la copie diffère de la référence de la production",
            "\n".join(ecarts_copie),
        )
    d: dict[str, object] = {
        "base": BASE_PREPROD,
        "source": source,
        "duree_s": duree,
        "taille": taille,
    }
    if releve_serveur is not None:
        releve_copie = releve_de_la_copie(lanceur, c.dsn("postgres"))
        if releve_copie != releve_serveur:
            raise Arret(
                Code.PREREQUIS,
                "la copie diffère du relevé du serveur",
                f"serveur : {releve_en_clair(releve_serveur)}\n"
                f"copie : {releve_en_clair(releve_copie)}",
            )
        d["releve"] = releve_en_clair(releve_serveur)
    return d


# --------------------------------------------------------------------------- #
#  La pile du monitorage, et le dépôt
# --------------------------------------------------------------------------- #


def pile_en_marche(lanceur: Lanceur) -> list[str]:
    """Les conteneurs du projet Compose de la pile (`api-modele`) en marche."""
    s = lanceur(
        Commande(
            "docker.pile",
            (
                "docker",
                "ps",
                "--filter",
                f"label=com.docker.compose.project={PROJET_PILE}",
                "--format",
                "{{.Names}}",
            ),
        )
    )
    if s.code != 0:
        raise Arret(Code.PREREQUIS, "docker ne répond pas", s.stderr)
    return lignes(s)


def git(lanceur: Lanceur, nom: str, *arguments: str) -> Sortie:
    return lanceur(Commande(f"git.{nom}", ("git", *arguments)))


def exiger_arbre_propre_et_pousse(lanceur: Lanceur) -> str:
    """L'arbre propre et `HEAD` présent sur le distant ; rend le commit."""
    s = git(lanceur, "status", "status", "--porcelain")
    if s.code != 0 or s.stdout.strip():
        raise Arret(
            Code.PREREQUIS,
            "arbre non propre : commiter d'abord, mesurer ensuite (un passage = un"
            " rapport de livraison commité avant le suivant)",
        )
    commit = git(lanceur, "rev-parse", "rev-parse", "HEAD").stdout.strip()
    distant = git(lanceur, "contient", "branch", "-r", "--contains", "HEAD")
    if distant.code != 0 or not distant.stdout.strip():
        raise Arret(Code.PREREQUIS, f"HEAD {commit[:12]} n'est pas poussé")
    return commit


def relatif_au_depot(chemin: Path) -> str:
    try:
        return chemin.resolve().relative_to(RACINE_DEPOT).as_posix()
    except ValueError as exc:
        raise Arret(
            Code.PREREQUIS,
            f"{chemin.name} est hors du dépôt : il ne peut pas être suivi",
        ) from exc


def suivi_et_inchange(lanceur: Lanceur, chemin: Path) -> None:
    relatif = relatif_au_depot(chemin)
    if git(lanceur, "suivi", "ls-files", "--error-unmatch", relatif).code != 0:
        raise Arret(Code.PREREQUIS, f"{relatif} n'est pas suivi par git : le commiter")
    if git(lanceur, "inchange", "diff", "--quiet", "HEAD", "--", relatif).code != 0:
        raise Arret(Code.PREREQUIS, f"{relatif} diffère de HEAD : le commiter")


def pousse(lanceur: Lanceur, chemin: Path) -> str:
    """Le dernier commit du fichier, présent sur le distant ; sinon refus."""
    relatif = relatif_au_depot(chemin)
    suivi_et_inchange(lanceur, chemin)
    commit = git(lanceur, "commit-fichier", "log", "-1", "--format=%H", "--", relatif)
    empreinte = commit.stdout.strip()
    distant = git(lanceur, "fichier-pousse", "branch", "-r", "--contains", empreinte)
    if not empreinte or distant.code != 0 or not distant.stdout.strip():
        raise Arret(Code.PREREQUIS, f"{relatif} n'est pas poussé")
    return empreinte


def commande_affichee(commande: Commande, masques: Sequence[str] = ()) -> str:
    """La commande telle qu'on la lit : dossier, variables, arguments — tout chemin du
    dépôt relatif à sa racine, aucun chemin personnel."""
    texte = " ".join(
        [f"({chemin_lisible(commande.dossier)}/)"]
        + [f"{cle}={v}" for cle, v in commande.env.items()]
        + list(commande.argv)
    )
    texte = texte.replace(f"{RACINE_DEPOT}/", "").replace(str(RACINE_DEPOT), ".")
    for masque in masques:
        texte = texte.replace(masque, "[masqué]")
    return texte
