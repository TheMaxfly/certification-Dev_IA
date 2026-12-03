"""Le Compose des traces (Langfuse), contrôlé sans lancer les services.

Le Compose est résolu par `docker compose config`, comme celui du monitorage : si Docker
manque, le test échoue, il ne saute pas. Les secrets y prennent des valeurs factices,
passées par l'environnement ; le `.env` des traces n'est jamais lu. Le script des cibles
`traces*` est essayé dans un dossier temporaire, sans Docker.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import stat
import subprocess
import sys
from functools import cache
from pathlib import Path
from typing import Any

import pytest
import yaml
from conftest import MODULE, RACINE
from test_configurations import SECRETS

TRACES = MODULE / "traces"
COMPOSE = TRACES / "compose.yaml"
EXEMPLE = TRACES / ".env.example"
SCRIPT = TRACES / "traces.sh"
ESSAI = TRACES / "essai_trace.py"
#: Les ports pris sur le poste : ceux du cadre de l'étape, et ceux relevés en plus à la
#: lecture préalable du 2026-11-30 (service d'embedding autonome, Ollama).
PORTS_PRIS = {3000, 5000, 5432, 8000, 8001, 8010, 8020, 8021, 9090, 9100}
PORTS_PRIS |= {8081, 8082, 11434}
#: Les bases de Langfuse, et son stockage d'objets : jamais publiés.
BASES = ("postgres", "clickhouse", "redis", "minio")
#: Les valeurs par défaut des secrets du Compose de Langfuse (v4.90.0).
DEFAUTS_AMONT = (
    "mysalt",
    "mysecret",
    "miniosecret",
    "myredissecret",
    "0" * 64,
    "postgres:postgres@",
    "CHANGEME",
)
#: Les aspects des clés de Langfuse, comme le hook les voit.
CLES_LANGFUSE = re.compile(r"(?:^|[^A-Za-z0-9_-])[sp]k-lf-[A-Za-z0-9-]{32,}")
REFERENCE = re.compile(r"\$\{([A-Z_]+):\?[^}]*\}")


def noms_de_l_exemple() -> list[str]:
    lignes = EXEMPLE.read_text(encoding="utf-8").splitlines()
    return [ligne for ligne in lignes if ligne and not ligne.startswith("#")]


def factices() -> dict[str, str]:
    return {
        nom.removesuffix("="): f"factice-{nom.removesuffix('=')}"
        for nom in noms_de_l_exemple()
    }


def compose_config(environnement: dict[str, str]) -> subprocess.CompletedProcess[str]:
    """`docker compose config` du projet des traces, dans cet environnement seul."""
    return subprocess.run(
        ["docker", "compose", "--env-file", "/dev/null", "-f", str(COMPOSE), "config"],
        cwd=RACINE,
        env={
            "PATH": os.environ.get("PATH", ""),
            "HOME": os.environ.get("HOME", ""),
            **environnement,
        },
        capture_output=True,
        text=True,
    )


@cache
def resolu() -> dict[str, Any]:
    fini = compose_config(factices())
    assert fini.returncode == 0, fini.stderr
    return yaml.safe_load(fini.stdout)


def services() -> dict[str, Any]:
    return resolu()["services"]


def brut() -> dict[str, Any]:
    return yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))


def applicatifs() -> list[str]:
    """Les conteneurs de Langfuse lui-même : ceux de ses images."""
    return sorted(n for n, s in services().items() if "/langfuse/" in s["image"])


def test_le_projet_compose_est_a_part():
    assert resolu()["name"] == "traces"
    assert set(services()) == {
        "langfuse-web",
        "langfuse-worker",
        "clickhouse",
        "minio",
        "redis",
        "postgres",
    }
    assert applicatifs() == ["langfuse-web", "langfuse-worker"]


@pytest.mark.parametrize(
    "service",
    ["langfuse-web", "langfuse-worker", "clickhouse", "minio", "redis", "postgres"],
)
def test_chaque_image_est_epinglee_par_etiquette_et_empreinte(service: str):
    image = services()[service]["image"]
    assert re.fullmatch(r"[a-z0-9./-]+:[A-Za-z0-9._-]+@sha256:[0-9a-f]{64}", image), (
        image
    )


def test_seule_l_interface_est_publiee_sur_l_adresse_locale_hors_des_ports_pris():
    publies = [
        (nom, p["host_ip"], int(p["published"]), p["target"])
        for nom, service in services().items()
        for p in service.get("ports", [])
    ]
    assert publies == [("langfuse-web", "127.0.0.1", 3100, 3000)]
    for _, hote, port, _ in publies:
        assert hote == "127.0.0.1"
        assert port not in PORTS_PRIS


@pytest.mark.parametrize("service", BASES)
def test_aucune_base_n_est_publiee(service: str):
    assert not services()[service].get("ports")


def test_la_telemetrie_est_coupee_sur_chaque_conteneur_applicatif():
    for nom in applicatifs():
        assert services()[nom]["environment"]["TELEMETRY_ENABLED"] == "false", nom


def test_la_passerelle_ia_est_absente():
    for nom, service in services().items():
        assert "gateway" not in nom
        assert "ai-gateway" not in service["image"]
        assert not [v for v in service.get("environment", {}) if "AI_GATEWAY" in v], nom


def test_le_worker_et_les_bases_sans_sortie_le_web_seul_sur_la_publication():
    """Le worker et les bases sur le réseau interne seul : aucune sortie. Le web y est
    aussi, et seul sur le réseau de publication, qui publie 3100 sans masquage
    d'adresse : une connexion du web vers l'extérieur reste sans réponse (essayé le
    2026-12-01, E3 étape 7, spec 03). Sa télémétrie reste coupée (plus haut) et sa
    vérification de version renvoyée sur lui-même."""
    assert resolu()["networks"]["interne"]["internal"] is True
    publication = resolu()["networks"]["publication"]
    assert not publication.get("internal")
    assert publication["driver_opts"] == {
        "com.docker.network.bridge.enable_ip_masquerade": "false"
    }
    for nom, service in services().items():
        reseaux = set(service["networks"])
        attendus = {"interne", "publication"} if nom == "langfuse-web" else {"interne"}
        assert reseaux == attendus, nom
    hotes = [h.replace("=", ":") for h in services()["langfuse-web"]["extra_hosts"]]
    assert hotes == ["langfuse.com:127.0.0.1"]
    # Sur deux réseaux, le serveur écoute sur toutes ses adresses ; le port, lui, n'est
    # publié que sur 127.0.0.1 (plus haut).
    assert services()["langfuse-web"]["environment"]["HOSTNAME"] == "0.0.0.0"


def test_l_initialisation_sans_interface_et_l_inscription_coupee():
    environnement = services()["langfuse-web"]["environment"]
    # L'adresse ouverte dans le navigateur, celle que donnent le script et le README.
    assert environnement["NEXTAUTH_URL"] == "http://127.0.0.1:3100"
    assert environnement["AUTH_DISABLE_SIGNUP"] == "true"
    assert environnement["LANGFUSE_DISABLE_SIGNUP_ONBOARDING"] == "true"
    assert environnement["LANGFUSE_INIT_PROJECT_NAME"] == "senpai-traces"
    assert environnement["LANGFUSE_INIT_USER_EMAIL"] == "traces@exemple.invalid"
    assert "LANGFUSE_INIT_PROJECT_RETENTION" not in environnement


def test_les_reseaux_et_les_volumes_sont_au_projet():
    for genre in ("networks", "volumes"):
        for nom, objet in resolu()[genre].items():
            assert not objet.get("external"), (genre, nom)
            assert objet["name"] == f"traces_{nom}", (genre, nom)


def test_chaque_service_ne_redemarre_pas_de_lui_meme():
    for nom, service in services().items():
        assert service["restart"] == "no", nom


def test_chaque_secret_est_une_reference_obligatoire():
    """Dans le fichier suivi : une référence `${NOM:?…}`, sans valeur de repli, y
    compris dans l'adresse de la base et la commande de Redis."""
    secret = re.compile(r"PASSWORD|SECRET|SALT|ENCRYPTION_KEY|REDIS_AUTH|_KEY$")
    vus: set[str] = set()
    for nom, service in brut()["services"].items():
        for variable, valeur in (service.get("environment") or {}).items():
            if secret.search(variable) and not variable.endswith("ACCESS_KEY_ID"):
                assert REFERENCE.fullmatch(str(valeur)), (nom, variable)
                vus.add(variable)
    assert {"NEXTAUTH_SECRET", "SALT", "ENCRYPTION_KEY", "POSTGRES_PASSWORD"} <= vus
    environnement = brut()["services"]["langfuse-worker"]["environment"]
    assert "${TRACES_POSTGRES_MOT_DE_PASSE:?" in environnement["DATABASE_URL"]
    assert (
        "--requirepass ${TRACES_REDIS_MOT_DE_PASSE:?"
        in brut()["services"]["redis"]["command"]
    )


def test_aucune_valeur_par_defaut_de_l_amont_ne_subsiste():
    texte = COMPOSE.read_text(encoding="utf-8")
    for defaut in DEFAUTS_AMONT:
        assert defaut not in texte, defaut
    assert ":-" not in "".join(re.findall(r"\$\{[^}]*\}", texte))


def test_sans_ses_secrets_le_compose_refuse_de_demarrer():
    fini = compose_config({})
    assert fini.returncode != 0
    assert "required variable" in fini.stderr


def test_l_exemple_le_compose_et_le_script_nomment_les_memes_secrets():
    """Le fichier d'exemple ne porte que des noms : ceux que le Compose exige, ceux que
    le script écrit."""
    lignes = noms_de_l_exemple()
    assert all(re.fullmatch(r"[A-Z_]+=", ligne) for ligne in lignes), lignes
    exemple = {ligne.removesuffix("=") for ligne in lignes}
    exiges = set(REFERENCE.findall(COMPOSE.read_text(encoding="utf-8")))
    ecrits = set(
        re.findall(r"printf '([A-Z_]+)=%s", SCRIPT.read_text(encoding="utf-8"))
    )
    assert exemple == exiges == ecrits
    assert len(exemple) == 10


@pytest.mark.parametrize(
    "fichier", [COMPOSE, EXEMPLE, SCRIPT, ESSAI, MODULE / "README.md"]
)
def test_aucun_secret_litteral_dans_les_fichiers_suivis(fichier: Path):
    """Ligne à ligne, comme le hook : sinon, dans le fichier d'exemple, le nom qui suit
    `…_MOT_DE_PASSE=` serait pris pour sa valeur."""
    for ligne in fichier.read_text(encoding="utf-8").splitlines():
        assert SECRETS.search(ligne) is None, fichier.name
        assert CLES_LANGFUSE.search(ligne) is None, fichier.name


@pytest.mark.parametrize("fichier", [".env", ".env.partiel"])
def test_les_secrets_des_traces_ne_sont_pas_suivis(fichier: str):
    fini = subprocess.run(
        ["git", "check-ignore", "-q", f"13_monitorage/traces/{fichier}"], cwd=RACINE
    )
    assert fini.returncode == 0


def blocs_du_makefile() -> tuple[dict[str, str], dict[str, str]]:
    """Les variables (avec leurs suites de ligne) et les recettes, par nom."""
    variables: dict[str, str] = {}
    recettes: dict[str, str] = {}
    lignes = (RACINE / "Makefile").read_text(encoding="utf-8").splitlines()
    i = 0
    while i < len(lignes):
        ligne = lignes[i]
        if m := re.match(r"^([A-Z_]+) [?:+]?= ", ligne):
            bloc = [ligne]
            while bloc[-1].endswith("\\"):
                i += 1
                bloc.append(lignes[i])
            variables[m.group(1)] = "\n".join(bloc)
        elif m := re.match(r"^([a-z][a-z0-9-]*):", ligne):
            bloc = []
            while i + 1 < len(lignes) and lignes[i + 1].startswith("\t"):
                i += 1
                bloc.append(lignes[i])
            recettes[m.group(1)] = "\n".join(bloc)
        i += 1
    return variables, recettes


def test_le_compose_des_traces_n_est_lu_que_par_les_cibles_traces():
    variables, recettes = blocs_du_makefile()
    assert "13_monitorage/traces/compose.yaml" in variables["TRACES_COMPOSE"]
    for nom, bloc in variables.items():
        if nom != "TRACES_COMPOSE":
            assert "13_monitorage/traces" not in bloc, nom
            assert "TRACES_COMPOSE" not in bloc, nom
    assert {"traces", "traces-etat", "traces-arret", "traces-effacer"} <= set(recettes)
    for cible, recette in recettes.items():
        if "TRACES_COMPOSE" in recette or "13_monitorage/traces" in recette:
            assert cible.startswith("traces"), cible
    for nom in ("APP_COMPOSE", "DEMO_COMPOSE", "MONITORAGE_COMPOSE"):
        assert nom in variables


def test_le_module_15_ne_lit_pas_le_compose_des_traces():
    lus = [
        f
        for dossier in ("15_livraison/src", "15_livraison/cibles")
        for f in (RACINE / dossier).rglob("*")
        if f.is_file() and "__pycache__" not in f.parts and ".egg-info" not in str(f)
    ]
    assert lus
    for fichier in lus:
        texte = fichier.read_text(encoding="utf-8", errors="replace")
        assert "13_monitorage/traces" not in texte, fichier
        assert "traces/compose" not in texte, fichier


def lancer_script(
    *arguments: str, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(SCRIPT), *arguments],
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
        env={**os.environ, **(env or {})},
    )


def test_les_secrets_sont_generes_une_fois_mode_600_jamais_affiches(tmp_path: Path):
    fichier = tmp_path / "secrets"
    premier = lancer_script("secrets", env={"TRACES_ENV": str(fichier)})
    assert premier.returncode == 0, premier.stderr
    assert stat.S_IMODE(fichier.stat().st_mode) == 0o600
    valeurs = dict(
        ligne.split("=", 1)
        for ligne in fichier.read_text(encoding="utf-8").splitlines()
        if ligne and not ligne.startswith("#")
    )
    assert set(valeurs) == {ligne.removesuffix("=") for ligne in noms_de_l_exemple()}
    sorties = premier.stdout + premier.stderr
    assert not [nom for nom, v in valeurs.items() if v in sorties]
    uuid = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
    assert re.fullmatch(rf"pk-lf-{uuid}", valeurs["LANGFUSE_INIT_PROJECT_PUBLIC_KEY"])
    assert re.fullmatch(rf"sk-lf-{uuid}", valeurs["LANGFUSE_INIT_PROJECT_SECRET_KEY"])
    assert re.fullmatch(r"[0-9a-f]{64}", valeurs["TRACES_ENCRYPTION_KEY"])
    # La règle des mots de passe de Langfuse : lettres, chiffres, un caractère spécial.
    mot_de_passe = valeurs["LANGFUSE_INIT_USER_PASSWORD"]
    assert len(mot_de_passe) >= 8
    assert all(
        re.search(m, mot_de_passe) for m in (r"[A-Za-z]", r"[0-9]", r"[^A-Za-z0-9]")
    )
    # Hexadécimal : sans échappement dans l'adresse de la base.
    assert re.fullmatch(r"[0-9a-f]{48}", valeurs["TRACES_POSTGRES_MOT_DE_PASSE"])
    avant = fichier.read_bytes()
    second = lancer_script("secrets", env={"TRACES_ENV": str(fichier)})
    assert second.returncode == 0
    assert "gardé tel quel" in second.stdout
    assert fichier.read_bytes() == avant


def test_effacer_sans_clavier_refuse_et_n_appelle_pas_compose():
    fini = lancer_script("effacer", "echo", "COMPOSE-APPELE")
    assert fini.returncode == 1
    assert "COMPOSE-APPELE" not in fini.stdout
    assert "confirmation tapée au clavier" in fini.stderr


@pytest.mark.parametrize("action", ["lancer", "arreter", "effacer"])
def test_sans_commande_compose_le_script_refuse(action: str):
    assert lancer_script(action).returncode == 2


def test_un_env_existant_est_ramene_au_mode_600_sans_changer(tmp_path: Path):
    fichier = tmp_path / "secrets"
    fichier.write_text("# déjà là\n", encoding="utf-8")
    fichier.chmod(0o644)
    fini = lancer_script("secrets", env={"TRACES_ENV": str(fichier)})
    assert fini.returncode == 0
    assert "ramené au mode 600" in fini.stdout
    assert stat.S_IMODE(fichier.stat().st_mode) == 0o600
    assert fichier.read_text(encoding="utf-8") == "# déjà là\n"


def test_l_arret_garde_les_volumes(tmp_path: Path):
    fichier = tmp_path / "secrets"
    fichier.write_text("", encoding="utf-8")
    fini = lancer_script("arreter", "echo", "COMPOSE", env={"TRACES_ENV": str(fichier)})
    assert fini.returncode == 0
    assert fini.stdout.strip() == "COMPOSE down"


def test_sans_env_l_arret_designe_le_projet_par_son_nom(tmp_path: Path):
    """Le .env perdu : Compose ne pourrait plus lire le fichier ; le projet s'arrête
    quand même, par son nom."""
    fini = lancer_script(
        "arreter",
        "echo",
        "COMPOSE",
        env={"TRACES_ENV": str(tmp_path / "absent"), "TRACES_DOCKER": "echo"},
    )
    assert fini.returncode == 0
    assert fini.stdout.strip() == "compose --project-name traces down"


def lancer_essai(env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    """Le script d'essai, sans son client : les refus viennent avant tout import."""
    return subprocess.run(
        [sys.executable, "-I", str(ESSAI)],
        capture_output=True,
        text=True,
        env={"PATH": os.environ.get("PATH", ""), **env},
    )


@pytest.mark.parametrize(
    "adresse",
    [
        "http://exemple.invalid:3100",
        "https://127.0.0.1:3100",
        "",
        "http://10.0.0.1:3100",
    ],
)
def test_l_essai_refuse_une_adresse_des_traces_non_locale(adresse: str):
    fini = lancer_essai(
        {
            "LANGFUSE_BASE_URL": adresse,
            "LANGFUSE_INIT_PROJECT_PUBLIC_KEY": "factice-publique",
            "LANGFUSE_INIT_PROJECT_SECRET_KEY": "factice-secrete",
        }
    )
    assert fini.returncode == 2
    assert "non locale" in fini.stdout


def test_l_essai_refuse_sans_la_paire_de_cles():
    fini = lancer_essai({"LANGFUSE_BASE_URL": "http://127.0.0.1:3100"})
    assert fini.returncode == 2
    assert "paire de clés" in fini.stdout


def test_l_essai_demande_le_env_des_traces(tmp_path: Path):
    fini = lancer_script("essai", env={"TRACES_ENV": str(tmp_path / "absent")})
    assert fini.returncode == 1
    assert "make traces" in fini.stderr


def test_l_essai_ne_porte_rien_du_projet():
    """Un contenu inventé : ni l'API du modèle, ni la base, ni le jeu d'évaluation."""
    texte = ESSAI.read_text(encoding="utf-8")
    for motif in ("api_modele", "apimanga", "bench.", "eval_", "jeu", "psycopg"):
        assert motif not in texte, motif
    assert texte.count("inventé") >= 4


class Horloge:
    """Le temps du script d'essai, avancé par ses seules attentes."""

    def __init__(self) -> None:
        self.instant = 0.0

    def monotonic(self) -> float:
        return self.instant

    def sleep(self, secondes: float) -> None:
        self.instant += secondes


def charger_essai() -> Any:
    """Le script d'essai, chargé comme un module : sans son client ni httpx, que les
    doublures remplacent."""
    spec = importlib.util.spec_from_file_location("essai_trace_double", ESSAI)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def trace_complete(trace: str) -> list[dict[str, Any]]:
    """Les trois observations d'une trace d'essai : sa racine et ses deux étapes."""
    racine = f"{trace}-racine"
    return [
        {"traceId": trace, "name": "essai-installation", "type": "SPAN"},
        {
            "traceId": trace,
            "name": "recherche",
            "parentObservationId": racine,
            "type": "RETRIEVER",
        },
        {
            "traceId": trace,
            "name": "generation",
            "parentObservationId": racine,
            "type": "GENERATION",
        },
    ]


def essai_sur_doublures(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    lectures: list[list[dict[str, Any]]],
) -> tuple[int, dict[str, Any], int]:
    """L'essai, la trace envoyée nommée `envoyee` ; chaque relecture rend la lecture
    suivante, la dernière ensuite. Rend le code, la ligne JSON, le nombre de
    lectures."""
    essai = charger_essai()
    monkeypatch.setenv("LANGFUSE_BASE_URL", "http://127.0.0.1:3100")
    monkeypatch.setenv("LANGFUSE_INIT_PROJECT_PUBLIC_KEY", "factice-publique")
    monkeypatch.setenv("LANGFUSE_INIT_PROJECT_SECRET_KEY", "factice-secrete")
    faites: list[int] = []

    def observations(base: str, publique: str, secrete: str) -> list[dict[str, Any]]:
        faites.append(1)
        return lectures[min(len(faites), len(lectures)) - 1]

    monkeypatch.setattr(essai, "envoyer", lambda base, pub, sec: ("envoyee", 0.01))
    monkeypatch.setattr(essai, "observations", observations)
    monkeypatch.setattr(essai, "time", Horloge())
    code = essai.principal([])
    return code, json.loads(capsys.readouterr().out), len(faites)


def test_l_essai_tient_sur_un_projet_qui_porte_d_autres_traces(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    """Sa trace relue complète suffit ; les autres sont comptées, non exigées
    absentes."""
    projet = trace_complete("ancienne") + trace_complete("envoyee")
    code, ligne, _ = essai_sur_doublures(monkeypatch, capsys, [projet])
    assert code == 0
    assert ligne["tenu"] is True
    assert ligne["traces_du_projet"] == 2
    assert ligne["observations"] == 3
    assert ligne["racine"] == ["essai-installation"]
    assert ligne["etapes"] == ["generation", "recherche"]


def test_l_essai_attend_sa_trace_et_non_trois_observations(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    """Les trois observations d'une autre trace ne l'arrêtent pas : il attend la sienne,
    jusqu'à ce qu'elle soit complète."""
    ancienne = trace_complete("ancienne")
    envoyee = trace_complete("envoyee")
    lectures = [ancienne, ancienne + envoyee[:2], ancienne + envoyee]
    code, ligne, faites = essai_sur_doublures(monkeypatch, capsys, lectures)
    assert (code, ligne["tenu"], faites) == (0, True, 3)
    assert ligne["traces_du_projet"] == 2


@pytest.mark.parametrize("envoyee", [[], trace_complete("envoyee")[:2]])
def test_l_essai_echoue_si_sa_trace_n_est_pas_relue_complete_dans_le_delai(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    envoyee: list[dict[str, Any]],
):
    """Absente, ou sans l'une de ses étapes, au bout de l'attente : code 1."""
    projet = trace_complete("ancienne") + envoyee
    code, ligne, faites = essai_sur_doublures(monkeypatch, capsys, [projet])
    assert code == 1
    assert ligne["tenu"] is False
    assert ligne["relecture_s"] > charger_essai().ATTENTE_RELECTURE_S
    assert ligne["traces_du_projet"] == (2 if envoyee else 1)
    assert ligne["observations"] == len(envoyee)
    assert faites > 1


#: Les quatre variables que reçoit la commande lancée par `avec-traces`.
VARIABLES_TRACES = (
    "API_MODELE_TRACES",
    "LANGFUSE_BASE_URL",
    "LANGFUSE_PUBLIC_KEY",
    "LANGFUSE_SECRET_KEY",
)
#: La commande qui écrit l'environnement qu'elle reçoit dans un fichier.
NOTER_ENVIRONNEMENT = (
    "import json, os, sys; "
    "json.dump(dict(os.environ), open(sys.argv[1], 'w', encoding='utf-8'))"
)


def env_des_traces_factice(chemin: Path) -> dict[str, str]:
    """Un .env des traces aux valeurs factices, sous les noms de l'exemple."""
    valeurs = factices()
    lignes = ["# factice"] + [f"{nom}={valeur}" for nom, valeur in valeurs.items()]
    chemin.write_text("\n".join(lignes) + "\n", encoding="utf-8")
    chemin.chmod(0o600)
    return valeurs


def test_avec_traces_passe_les_quatre_variables_a_la_seule_commande(tmp_path: Path):
    """L'interrupteur, l'adresse locale et la paire de clés sous les noms du client :
    rien d'autre du .env, même un nom que l'appelant exportait déjà ; rien d'affiché."""
    secrets_ = tmp_path / "secrets"
    valeurs = env_des_traces_factice(secrets_)
    note = tmp_path / "environnement.json"
    fini = lancer_script(
        "avec-traces",
        sys.executable,
        "-I",
        "-c",
        NOTER_ENVIRONNEMENT,
        str(note),
        env={
            "TRACES_ENV": str(secrets_),
            "TRACES_REDIS_MOT_DE_PASSE": "exporte-par-l-appelant",
            "LANGFUSE_DEBUG": "1",
        },
    )
    assert fini.returncode == 0, fini.stderr
    recu = json.loads(note.read_text(encoding="utf-8"))
    assert recu["API_MODELE_TRACES"] == "1"
    assert recu["LANGFUSE_BASE_URL"] == "http://127.0.0.1:3100"
    assert recu["LANGFUSE_PUBLIC_KEY"] == valeurs["LANGFUSE_INIT_PROJECT_PUBLIC_KEY"]
    assert recu["LANGFUSE_SECRET_KEY"] == valeurs["LANGFUSE_INIT_PROJECT_SECRET_KEY"]
    assert not sorted(set(valeurs) & set(recu))
    assert "LANGFUSE_DEBUG" not in recu
    sorties = fini.stdout + fini.stderr
    assert not [nom for nom, valeur in valeurs.items() if valeur in sorties]


@pytest.mark.parametrize("forme", ["bash", "."])
def test_avec_traces_ne_laisse_rien_dans_le_shell_appelant(tmp_path: Path, forme: str):
    """Lancé ou lu par le shell appelant : le sous-shell garde tout pour lui."""
    secrets_ = tmp_path / "secrets"
    valeurs = env_des_traces_factice(secrets_)
    noms = " ".join([*VARIABLES_TRACES, *valeurs])
    fini = subprocess.run(
        [
            "bash",
            "-c",
            f'{forme} "$1" avec-traces true || exit 9; '
            f'for v in {noms}; do printf "%s=%s\\n" "$v" "${{!v-absente}}"; done',
            "appelant",
            str(SCRIPT),
        ],
        capture_output=True,
        text=True,
        env={
            "PATH": os.environ.get("PATH", ""),
            "HOME": os.environ.get("HOME", ""),
            "TRACES_ENV": str(secrets_),
        },
    )
    assert fini.returncode == 0, fini.stderr
    lignes = fini.stdout.splitlines()
    assert len(lignes) == len(VARIABLES_TRACES) + len(valeurs)
    assert [ligne for ligne in lignes if not ligne.endswith("=absente")] == []


def test_avec_traces_rend_le_code_de_la_commande(tmp_path: Path):
    """Les codes du banc (2 refusé, 3 interrompu, 4 non enregistré) restent lisibles."""
    secrets_ = tmp_path / "secrets"
    env_des_traces_factice(secrets_)
    fini = lancer_script(
        "avec-traces", "bash", "-c", "exit 3", env={"TRACES_ENV": str(secrets_)}
    )
    assert fini.returncode == 3


def test_avec_traces_refuse_sans_le_env_des_traces(tmp_path: Path):
    fini = lancer_script(
        "avec-traces",
        "echo",
        "COMMANDE-LANCEE",
        env={"TRACES_ENV": str(tmp_path / "absent")},
    )
    assert fini.returncode == 1
    assert "COMMANDE-LANCEE" not in fini.stdout
    assert "make traces" in fini.stderr


def test_avec_traces_refuse_sans_la_paire_de_cles(tmp_path: Path):
    secrets_ = tmp_path / "secrets"
    secrets_.write_text("TRACES_SALT=factice\n", encoding="utf-8")
    fini = lancer_script(
        "avec-traces", "echo", "COMMANDE-LANCEE", env={"TRACES_ENV": str(secrets_)}
    )
    assert fini.returncode == 1
    assert "COMMANDE-LANCEE" not in fini.stdout
    assert "paire de clés" in fini.stderr


def test_avec_traces_refuse_sans_commande(tmp_path: Path):
    secrets_ = tmp_path / "secrets"
    env_des_traces_factice(secrets_)
    fini = lancer_script("avec-traces", env={"TRACES_ENV": str(secrets_)})
    assert fini.returncode == 2
    assert "la commande manque" in fini.stderr
