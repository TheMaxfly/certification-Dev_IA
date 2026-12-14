"""Le poste en double : git, docker, Compose, psql, uv, le bouclage.

Aucune commande réelle n'est lancée (sauf l'essai de la relecture par le hook, dans un
dépôt jetable, et git dans le dépôt jetable de `test_arbre_reel.py`) ; aucun journal
n'est écrit hors de `tmp_path`. L'état de départ est une production saine à l'étiquette
`e4-livraison`.
"""

from __future__ import annotations

import hashlib
import io
import json
import sys
import tarfile
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import pytest

MODULE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(MODULE / "tests"))

from livraison import deployer, sante  # noqa: E402
from livraison.outils import Commande, Outils, Sortie  # noqa: E402

E4 = "e4-livraison"
E3 = "chaine-livraison"
COMMIT_E4 = "a" * 40
COMMIT_E3 = "b" * 40


#: L'image du service d'embedding : épinglée par empreinte dans le Compose du 11, lue
#: sans elle par `docker ps` sur le poste (journaux versionnés, 0.1.x).
IMAGE_TEI = "ghcr.io/huggingface/text-embeddings-inference:86-1.9.4@sha256:" + "e" * 64
IMAGE_TEI_SERVIE = IMAGE_TEI.split("@")[0]


def compose_11(version: str) -> str:
    return (
        "name: api-modele\n"
        "services:\n"
        "  embedding:\n"
        f"    image: {IMAGE_TEI}\n"
        "    deploy:\n"
        "      resources: {}\n"
        '    restart: "no"\n'
        "  api:\n"
        f"    image: api-modele:{version}\n"
        '    restart: "no"\n'
    )


def compose_12(app: str, catalogue: str | None, comptes: bool) -> str:
    t = "services:\n"
    if catalogue:
        t += f"  catalogue:\n    image: api-catalogue:{catalogue}\n"
    t += f"  application:\n    image: application-conseiller:{app}\n"
    if comptes:
        t += "    environment:\n      APPLICATION_BASE_DSN: ${X:-}\n"
    return t


def pyproject(version: str) -> str:
    return f'[project]\nname = "x"\nversion = "{version}"\n'


#: Le mode processeur du 11, dans la forme du vrai fichier (`!reset` compris).
IMAGE_TEI_CPU = (
    "ghcr.io/huggingface/text-embeddings-inference:cpu-1.9.4@sha256:" + "c" * 64
)
COMPOSE_CPU = (
    f"services:\n  embedding:\n    image: {IMAGE_TEI_CPU}\n    deploy: !reset {{}}\n"
)
#: Le fichier d'hôte du serveur, réduit aux services des doublures.
COMPOSE_SERVEUR = "services:\n" + "".join(
    f"  {s}: {{ restart: unless-stopped }}\n"
    for s in ("embedding", "api", "catalogue", "application")
)


#: Le fichier de l'option `--swagger` (0.7.0) : ni image ni politique.
COMPOSE_SWAGGER = (
    "services:\n  api:\n    environment:\n"
    '      API_MODELE_DOCUMENTATION: "vrai"\n'
    '    ports:\n      - "127.0.0.1:8010:8010"\n'
)


#: Des Dockerfile réduits, aux deux étiquettes : ce que lit l'empreinte des sources.
DOCKERFILES = {
    "11_api_modele/Dockerfile": "FROM python AS api\nCOPY 11_api_modele/src /app/src\n",
    "02_api_manga/Dockerfile": "FROM python\nCOPY requirements.txt app ./\n",
    "12_application/Dockerfile": (
        "FROM python AS construction\nCOPY 12_application/src /src\n"
        "FROM python AS application\nCOPY --from=construction /src /app\n"
    ),
    "13_monitorage/Dockerfile": "FROM python\nCOPY 13_monitorage/src /app\n",
}
#: Le dépôt des images, et une empreinte au registre pour les doublures.
GHCR = "ghcr.io/themaxfly"


def empreinte_de(chiffre: str) -> str:
    return "sha256:" + chiffre * 64


def empreinte_construite(ref: str) -> str:
    """L'identifiant d'une image construite par la doublure : une empreinte tirée de
    sa référence (une construction neuve en a une à elle)."""
    return "sha256:" + hashlib.sha256(ref.encode()).hexdigest()


def archive_vide() -> bytes:
    flux = io.BytesIO()
    with tarfile.open(fileobj=flux, mode="w"):
        pass
    return flux.getvalue()


FICHIERS = {
    E4: {
        **DOCKERFILES,
        "11_api_modele/docker-compose.yml": compose_11("1.5.0"),
        "12_application/compose.yaml": compose_12("0.9.1", "0.7.0", True),
        "13_monitorage/compose.yaml": "services: {}\n",
        "11_api_modele/compose.cpu.yml": COMPOSE_CPU,
        "15_livraison/hotes/serveur.compose.yaml": COMPOSE_SERVEUR,
        "15_livraison/options/swagger.compose.yaml": COMPOSE_SWAGGER,
        "11_api_modele/pyproject.toml": pyproject("1.5.0"),
        "02_api_manga/pyproject.toml": pyproject("0.7.0"),
        "12_application/pyproject.toml": pyproject("0.9.1"),
    },
    E3: {
        **DOCKERFILES,
        "11_api_modele/docker-compose.yml": compose_11("1.4.0"),
        "12_application/compose.yaml": compose_12("0.1.0", None, False),
        "13_monitorage/compose.yaml": "services: {}\n",
        # Le mode processeur existe à chaine-livraison ; le fichier d'hôte, non.
        "11_api_modele/compose.cpu.yml": COMPOSE_CPU,
        "11_api_modele/pyproject.toml": pyproject("1.4.0"),
        "02_api_manga/pyproject.toml": pyproject("0.4.0"),
        "12_application/pyproject.toml": pyproject("0.1.0"),
    },
}
SERVIES = {
    E4: {
        "api": "api-modele:1.5.0",
        "catalogue": "api-catalogue:0.7.0",
        "application": "application-conseiller:0.9.1",
        "embedding": IMAGE_TEI_SERVIE,
    },
    E3: {
        "api": "api-modele:1.4.0",
        "application": "application-conseiller:0.1.0",
        "embedding": IMAGE_TEI_SERVIE,
    },
}
PROJETS = {"production": "api-modele", "staging": "senpai-staging"}
#: Les réseaux d'une pile levée (relevé du poste, 2026-11-13, rapport du lot, spec 02,
#: § 2.1) : `<projet>_<réseau>`, cinq à sous-réseau fixe ; ils restent après une
#: extinction du poste, avec les conteneurs arrêtés, jusqu'au `down`.
RESEAUX = (
    "applicatif",
    "application_sortie",
    "catalogue_sortie",
    "collecte",
    "collecte_embedding",
    "interne",
    "publication",
    "publication_monitorage",
    "sortie",
)


def reseaux_de(projet: str) -> list[str]:
    return [f"{projet}_{r}" for r in RESEAUX]


@dataclass
class Poste:
    """Un poste simulé ; chaque commande reçue est gardée dans `appels`."""

    appels: list[Commande] = field(default_factory=list[Commande])
    statut_git: str = ""
    branche: str = "main"
    head: str | None = E4
    annotees: dict[str, str] = field(
        default_factory=lambda: {E4: COMMIT_E4, E3: COMMIT_E3}
    )
    legeres: set[str] = field(default_factory=set[str])
    fichiers: dict[str, dict[str, str]] = field(
        default_factory=lambda: {k: dict(v) for k, v in FICHIERS.items()}
    )
    images: dict[str, str] = field(
        default_factory=lambda: {
            "api-modele:1.5.0": "sha256:" + "1" * 64,
            "api-catalogue:0.7.0": "sha256:" + "2" * 64,
            "application-conseiller:0.9.1": "sha256:" + "3" * 64,
            "api-modele:1.4.0": "sha256:" + "4" * 64,
            "application-conseiller:0.1.0": "sha256:" + "5" * 64,
        }
    )
    construction: dict[str, str] = field(default_factory=dict[str, str])
    build_code: int = 0
    en_marche: dict[str, dict[str, str]] = field(
        default_factory=lambda: {"api-modele": dict(SERVIES[E4])}
    )
    #: Les services arrêtés mais présents (`docker ps -a`), par projet : l'état d'une
    #: pile après l'extinction du poste.
    arretes: dict[str, list[str]] = field(default_factory=dict[str, list[str]])
    reseaux: dict[str, list[str]] = field(
        default_factory=lambda: {"api-modele": reseaux_de("api-modele")}
    )
    apres_up: dict[str, str] | None = None
    #: Service → politique de redémarrage lue par `docker inspect` ; `no` sinon (la
    #: forme du poste, où tous les services sont en `restart: "no"`).
    politiques: dict[str, str] = field(default_factory=dict[str, str])
    #: Où Docker publie le port de l'API ; vide : rien de publié (code 0, sans ligne).
    ports_api: list[str] = field(default_factory=list[str])
    #: Ce que rend `docker port` s'il échoue (conteneur absent, Docker injoignable).
    port_refus: Sortie | None = None
    compose_code: int = 0
    migrations: tuple[int, int] = (30, 0)
    encodage: str = "3"
    api: dict[str, object] = field(
        default_factory=lambda: {
            "sante": 200,
            "statut": "ok",
            "info": 200,
            "version_api": "1.5.0",
            "encodage_id": 3,
            "corpus_id": "v2",
            "nb_fragments": 77006,
        }
    )
    #: `/metrics` lu dans le conteneur de l'API, hors production (le bouclage admis).
    metriques: dict[str, object] = field(
        default_factory=lambda: {"statut": 200, "appels": 4, "cout": 0.0123}
    )
    #: Sous le monitorage, le 13 n'admet que le réseau de collecte : ce que le programme
    #: rend réellement dans le conteneur (relevé sur le poste le 2026-11-12, E5-4).
    metriques_collecte: dict[str, object] = field(
        default_factory=lambda: {"statut": 404, "appels": 0, "cout": 0}
    )
    #: Les projets levés avec le 13 : les deux cibles depuis la 0.1.3.
    collecte: set[str] = field(default_factory=lambda: set(PROJETS.values()))
    refus_cles: list[str] = field(default_factory=list[str])
    refus_mention: bool = False
    #: git : objets d'un chemin à une référence (`rev-parse <réf>:<chemin>`), sinon
    #: « 0 × 40 » ; chemins absents ; commits de `origin/main`.
    objets: dict[str, str] = field(default_factory=dict[str, str])
    absents: set[str] = field(default_factory=set[str])
    sur_main: set[str] = field(default_factory=lambda: {COMMIT_E4, COMMIT_E3})
    #: Le registre (0.6.0) : référence → empreinte ; étiquettes d'image par empreinte ;
    #: public ou non ; une panne (« refus », « erreur ») ; la réponse sans identifiant
    #: forcée ; les codes de `docker push` et `docker pull`.
    registre: dict[str, str] = field(default_factory=dict[str, str])
    etiquettes_registre: dict[str, dict[str, str]] = field(
        default_factory=dict[str, dict[str, str]]
    )
    public: bool = False
    registre_panne: str | None = None
    anonyme: str | None = None
    push_code: int = 0
    pull_code: int = 0
    #: Les étiquettes d'image des images locales ; ce que rend la relecture, par image.
    etiquettes: dict[str, dict[str, str]] = field(
        default_factory=dict[str, dict[str, str]]
    )
    relectures: dict[str, str] = field(default_factory=dict[str, str])
    sauvee: str = ""

    def noms(self) -> list[str]:
        return [c.nom for c in self.appels]

    def argvs(self) -> list[tuple[str, ...]]:
        return [c.argv for c in self.appels]

    def __call__(self, c: Commande) -> Sortie:  # noqa: C901 — un aiguillage
        self.appels.append(c)
        a = c.argv
        if a[0] == "git":
            return self.git(a[1:])
        if a[:3] == ("docker", "image", "inspect"):
            ref = a[-1]
            if ref not in self.images:
                return Sortie(1)
            if "{{json .Config.Labels}}" in a:
                return Sortie(0, json.dumps(self.etiquettes.get(ref)) + "\n")
            return Sortie(0, self.images[ref])
        if a[:4] == ("docker", "buildx", "imagetools", "inspect"):
            return self.lire_registre(a[4], "DOCKER_CONFIG" in c.env)
        if a[:2] == ("docker", "pull"):
            if self.pull_code:
                return Sortie(self.pull_code, stderr="pull refusé")
            empreinte = a[2].split("@")[1]
            self.images[a[2]] = empreinte
            self.etiquettes[a[2]] = dict(self.etiquettes_registre.get(empreinte, {}))
            return Sortie(0)
        if a[:2] == ("docker", "push"):
            if self.push_code:
                return Sortie(self.push_code, stderr="push refusé")
            empreinte = self.images[a[2]]
            self.registre[a[2]] = empreinte
            self.etiquettes_registre[empreinte] = dict(self.etiquettes.get(a[2], {}))
            return Sortie(0)
        if a[:2] == ("docker", "save"):
            Path(a[3]).write_bytes(archive_vide())
            self.sauvee = a[4]
            return Sortie(0)
        if c.nom == "hook.relecture":
            return Sortie(0, self.relectures.get(self.sauvee, ""))
        if a[:2] == ("docker", "build"):
            cand = a[a.index("-t") + 1]
            if self.build_code:
                return Sortie(self.build_code, stderr="échec")
            ref = cand.removesuffix("-candidat")
            self.images[cand] = self.construction.get(
                ref, self.images.get(ref, empreinte_construite(ref))
            )
            self.etiquettes[cand] = dict(
                a[i + 1].split("=", 1) for i, x in enumerate(a) if x == "--label"
            )
            return Sortie(0)
        if a[:2] == ("docker", "tag"):
            self.images[a[3]] = self.images[a[2]]
            self.etiquettes[a[3]] = dict(self.etiquettes.get(a[2], {}))
            return Sortie(0)
        if a[:3] == ("docker", "image", "rm"):
            self.images.pop(a[3], None)
            return Sortie(0)
        if a[:2] == ("docker", "ps"):
            projet = a[a.index("--filter") + 1].rsplit("=", 1)[1]
            servies = self.en_marche.get(projet, {})
            if "{{.Names}}" in a:
                noms = [*servies, *(self.arretes.get(projet, []) if "-a" in a else [])]
                return Sortie(0, "".join(f"{projet}-{s}-1\n" for s in noms))
            return Sortie(0, "".join(f"{s}\t{i}\n" for s, i in servies.items()))
        if a[:2] == ("docker", "inspect"):
            return Sortie(0, "".join(self.politique(n) for n in a[4:]))
        if a[:2] == ("docker", "port"):
            if self.port_refus:
                return self.port_refus
            return Sortie(0, "".join(f"8010/tcp -> {p}\n" for p in self.ports_api))
        if a[:3] == ("docker", "network", "ls"):
            projet = a[a.index("--filter") + 1].rsplit("=", 1)[1]
            return Sortie(0, "".join(f"{r}\n" for r in self.reseaux.get(projet, [])))
        if a[:2] == ("docker", "compose"):
            projet = a[a.index("-p") + 1]
            if self.compose_code:
                return Sortie(self.compose_code, stderr="refus")
            if "up" in a:
                self.en_marche[projet] = dict(self.apres_up or SERVIES[E4])
                self.arretes.pop(projet, None)
                self.reseaux[projet] = reseaux_de(projet)
            if "down" in a:
                self.en_marche.pop(projet, None)
                self.arretes.pop(projet, None)
                self.reseaux.pop(projet, None)
            return Sortie(0)
        if a[:2] == ("docker", "exec"):
            if a[-1] == sante.PROGRAMME_API:
                return Sortie(0, json.dumps(self.api))
            if a[-1] == deployer.PROGRAMME_METRIQUES:
                monitore = any(a[2].startswith(f"{p}-") for p in self.collecte)
                lues = self.metriques_collecte if monitore else self.metriques
                return Sortie(0, json.dumps(lues))
            return Sortie(1)
        if a[0] == "uv" and "migrate.py" in a:
            if a[-1] != "status":
                raise AssertionError(f"migrate.py {a[-1]} : livrer ne migre jamais")
            m = self.migrations
            return Sortie(0, f"…\n{m[0]} appliquée(s), {m[1]} en attente\n")
        if a[0] == "psql":
            return Sortie(0, self.encodage + "\n")
        if c.nom == "hook.cles":
            return Sortie(0, "".join(f"{r}\n" for r in self.refus_cles))
        if c.nom == "hook.mentions":
            return Sortie(1 if self.refus_mention else 0)
        raise AssertionError(f"commande inattendue : {a}")

    def lire_registre(self, ref: str, anonyme: bool) -> Sortie:
        """`docker buildx imagetools inspect`, dans les formes relevées le 2026-12-08 :
        présente (le manifeste en JSON), absente (« <réf>: not found »), demande de
        jeton refusée (403), registre injoignable."""
        if self.registre_panne == "erreur":
            return Sortie(1, stderr="ERROR: dial tcp: lookup ghcr.io: no such host")
        if anonyme and self.anonyme is not None:
            return Sortie(1, stderr=self.anonyme)
        if anonyme and not (self.public and ref in self.registre):
            return Sortie(
                1,
                stderr="ERROR: failed to fetch anonymous token: unexpected status from"
                " GET request to https://ghcr.io/token: 403 Forbidden",
            )
        if self.registre_panne == "refus":
            return Sortie(1, stderr="ERROR: failed to authorize: 403 Forbidden")
        if ref in self.registre:
            manifeste = {"mediaType": "application/vnd.oci.image.manifest.v1+json"}
            return Sortie(0, json.dumps(manifeste | {"digest": self.registre[ref]}))
        return Sortie(1, stderr=f"ERROR: {ref}: not found")

    def politique(self, nom: str) -> str:
        """`service<TAB>politique` pour un conteneur `<projet>-<service>-1`."""
        for projet in [*self.en_marche, *self.arretes]:
            if nom.startswith(f"{projet}-"):
                service = nom.removeprefix(f"{projet}-").removesuffix("-1")
                return f"{service}\t{self.politiques.get(service, 'no')}\n"
        raise AssertionError(f"conteneur inconnu : {nom}")

    def git(self, a: tuple[str, ...]) -> Sortie:
        if a[0] == "status":
            return Sortie(0, self.statut_git)
        if a[0] == "branch":
            return Sortie(0, self.branche + "\n")
        if a[0] == "describe":
            return Sortie(0, self.head + "\n") if self.head else Sortie(128)
        if a[0] == "cat-file":
            nom = a[2].removeprefix("refs/tags/")
            if nom in self.annotees:
                return Sortie(0, "tag\n")
            return Sortie(0, "commit\n") if nom in self.legeres else Sortie(1)
        if a[:3] == ("rev-parse", "--verify", "--quiet"):
            _, _, chemin = a[3].partition(":")
            if chemin in self.absents:
                return Sortie(1)
            return Sortie(0, self.objets.get(chemin, "0" * 40) + "\n")
        if a[0] == "rev-parse":
            nom = a[1].removeprefix("refs/tags/").removesuffix("^{commit}")
            return Sortie(0, self.annotees[nom] + "\n")
        if a[:2] == ("merge-base", "--is-ancestor"):
            return Sortie(0 if a[2] in self.sur_main else 1)
        if a[0] == "show":
            ref, _, chemin = a[1].partition(":")
            ref = (self.head or E4) if ref == "HEAD" else ref
            texte = self.fichiers.get(ref or "", {}).get(chemin)
            return Sortie(0, texte) if texte is not None else Sortie(128)
        if a[0] == "worktree":
            return Sortie(0)
        raise AssertionError(f"git inattendu : {a}")


Reponse = tuple[int, str]


@dataclass
class Bouclage:
    """Le bouclage : URL → (statut, corps) ; ce qui n'est pas réglé ne répond pas. Une
    liste de réponses est rendue dans l'ordre, la dernière ensuite à chaque demande
    (les lectures successives de Prometheus pendant une attente)."""

    reponses: dict[str, Reponse | list[Reponse]] = field(
        default_factory=dict[str, Reponse | list[Reponse]]
    )
    demandes: list[str] = field(default_factory=list[str])

    def __call__(self, url: str) -> Reponse:
        self.demandes.append(url)
        for debut, reponse in self.reponses.items():
            if url.startswith(debut):
                if isinstance(reponse, list):
                    return reponse.pop(0) if len(reponse) > 1 else reponse[0]
                return reponse
        return 0, "ConnectError"


#: `/api/v1/targets`, dans la forme relevée sur le poste le 2026-11-12 (Prometheus
#: v3.15.1, rapport du lot, § 2.2) : les champs que `livrer` lit, sans adresse.
CIBLES = "http://127.0.0.1:9090/api/v1/targets"
JOBS = ("api", "application", "embedding", "machine", "qualite")
#: L'instant de référence des doubles : `maintenant` du poste simulé.
DEPUIS = datetime(2026, 11, 11, 10, 0, 0, tzinfo=UTC)
RELEVE_AVANT = "2026-11-11T09:59:52.149113766Z"
RELEVE_APRES = "2026-11-11T10:00:07.450771275Z"
#: L'heure d'une cible jamais relevée : l'heure nulle de Prometheus.
JAMAIS = "0001-01-01T00:00:00Z"


def cible_prometheus(
    job: str,
    health: str = "up",
    releve: str = RELEVE_APRES,
    intervalle: str | None = "15s",
    delai: str | None = "10s",
) -> dict[str, object]:
    c: dict[str, object] = {
        "labels": {"job": job},
        "health": health,
        "lastScrape": releve,
        "lastError": "" if health == "up" else "connexion refusée",
        "lastScrapeDuration": 0.006050338,
    }
    if intervalle is not None:
        c["scrapeInterval"] = intervalle
    if delai is not None:
        c["scrapeTimeout"] = delai
    return c


def cibles(*actives: dict[str, object]) -> Reponse:
    """Une réponse de `/api/v1/targets` ; sans argument, les cinq cibles relevées
    après l'instant de référence, `up`."""
    corps = {
        "status": "success",
        "data": {
            "activeTargets": list(actives) or [cible_prometheus(j) for j in JOBS],
            "droppedTargets": [],
            "droppedTargetCounts": {},
        },
    }
    return 200, json.dumps(corps)


REQUETE = "http://127.0.0.1:9090/api/v1/query?query="
APPELS = REQUETE + "sum(api_modele_llm_appels_total)"
COUT = REQUETE + "sum(api_modele_llm_cout_usd_total)"


def requete(valeur: str | None) -> Reponse:
    """Une réponse de `/api/v1/query`, dans la forme relevée sur le poste ; `None` :
    aucune série."""
    resultat = (
        [] if valeur is None else [{"metric": {}, "value": [1762855200.0, valeur]}]
    )
    corps = {"status": "success", "data": {"resultType": "vector", "result": resultat}}
    return 200, json.dumps(corps)


def cibles_sauf(**autres: dict[str, object]) -> Reponse:
    """Les cinq cibles saines, sauf celles nommées (job → cible)."""
    return cibles(*[autres.get(j) or cible_prometheus(j) for j in JOBS])


def sante_application(**surcharges: object) -> str:
    corps: dict[str, object] = {
        "application": "ok",
        "api": "ok",
        "base": "ok",
        "catalogue": "ok",
        "cles_api": "deux",
        "profil_actif": "defaut",
        "version": "0.9.1",
    }
    return json.dumps(corps | surcharges)


def bouclage_sain(port_app: int = 8020, port_cat: int = 8000) -> Bouclage:
    return Bouclage(
        {
            f"http://127.0.0.1:{port_app}/sante": (200, sante_application()),
            f"http://127.0.0.1:{port_cat}/health": (
                200,
                json.dumps({"status": "ok", "db": "ok", "normalisation": "fonction"}),
            ),
            CIBLES: cibles(),
            APPELS: requete("4"),
            COUT: requete("0.0123"),
        }
    )


def ouvrir_swagger(poste: Poste, bouclage: Bouclage) -> None:
    """La pile telle que l'option `--swagger` la lève : le port publié, et ce que
    l'API y rend sans clé."""
    poste.ports_api = ["127.0.0.1:8010"]
    api = "http://127.0.0.1:8010"
    bouclage.reponses |= {
        f"{api}/v1/docs": (200, "<!doctype html>"),
        f"{api}/v1/info": (401, "{}"),
        f"{api}/metrics": (404, "{}"),
    }


#: Les deux fichiers hors dépôt que la sonde du 13 monte (0.2.0 : exigés) — les défauts
#: du 13, ceux de la production.
FICHIERS_SONDE = (
    "09_service_embedding/mesures/equivalence/encodage_3.json",
    "09_service_embedding/mesures/equivalence/journal_sonde.jsonl",
)
#: L'échantillon que la sonde du staging monte (0.6.1) : celui de l'encodage 4, exporté
#: par la chaîne pour la préproduction.
ECHANTILLON_STAGING = "09_service_embedding/mesures/equivalence_preprod/encodage_4.json"


@pytest.fixture
def racine(tmp_path: Path) -> Path:
    """Un dépôt de travail : les fichiers d'environnement des modules (vides), et les
    fichiers de la sonde (ceux de la production, l'échantillon du staging)."""
    r = tmp_path / "depot"
    for f in (
        "11_api_modele/.env",
        "12_application/.env",
        "02_api_manga/.env",
        *FICHIERS_SONDE,
        ECHANTILLON_STAGING,
    ):
        (r / f).parent.mkdir(parents=True, exist_ok=True)
        (r / f).write_text("", encoding="utf-8")
    return r


@pytest.fixture
def poste() -> Poste:
    return Poste()


@pytest.fixture
def bouclage() -> Bouclage:
    return bouclage_sain()


@pytest.fixture
def ecran() -> list[str]:
    return []


@pytest.fixture
def o(
    racine: Path, poste: Poste, bouclage: Bouclage, ecran: list[str], tmp_path: Path
) -> Outils:
    temps = iter(float(i) for i in range(10_000))
    return Outils(
        lanceur=poste,
        http=bouclage,
        afficher=ecran.append,
        horloge=lambda: next(temps),
        dormir=lambda _s: None,
        maintenant=lambda: DEPUIS,
        racine=racine,
        environ={},
        utilisateur=lambda: "poste",
        journal=tmp_path / "journal",
        constructions=tmp_path / "constructions",
    )
