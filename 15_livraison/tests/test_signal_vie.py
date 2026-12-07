"""Le signal de vie du serveur (`serveur/signal_vie.sh`, ses unités systemd, son
installeur) : joué pour de vrai sur des doublures.

`curl` est remplacé par une doublure qui note ses arguments et ce qu'elle lit sur son
entrée standard, et rend le statut voulu ; les secrets sont factices
(`exemple.invalid`). Les gardes : aucun secret en argument ni au journal ; le signal
« application » seulement si l'application est saine ; au démarrage, la sortie de pause
puis l'attente ; l'arrêt propre met en pause, l'arrêt brutal non.
"""

from __future__ import annotations

import json
import os
import re
import subprocess  # nosec B404 — essai, commandes fixes
from pathlib import Path

import pytest
from conftest import MODULE
from outils_essai import relecture_reelle

SERVEUR = MODULE / "serveur"
SCRIPT = SERVEUR / "signal_vie.sh"
INSTALLER = SERVEUR / "installer_signal_vie.sh"
UNITES = SERVEUR / "systemd"
PING_MACHINE = "https://hc-ping.exemple.invalid/uuid-machine-factice"
PING_APPLICATION = "https://hc-ping.exemple.invalid/uuid-application-factice"
CLE = "cle-api-factice-0123456789"
SECRETS = (PING_MACHINE, PING_APPLICATION, CLE, "uuid-machine", "uuid-application")
SAINE = {
    "application": "ok",
    "api": "ok",
    "base": "ok",
    "catalogue": "ok",
    "version": "0.9.4",
}

#: La doublure de curl : une ligne par appel, ses arguments, puis ce qu'elle a lu.
DOUBLURE_CURL = """#!/usr/bin/env bash
entree=""
if [[ " $* " == *" --config - "* ]]; then entree=$(cat); fi
printf '%s\\n' "$(printf 'ARGS %s' "$*")" >>"$TRACE"
printf 'ENTREE %s\\n' "$(printf '%s' "$entree" | tr '\\n' '|')" >>"$TRACE"
if [[ " $* " == *" --write-out "* ]]; then printf '%s' "${CODE_HTTP:-200}"; exit 0; fi
printf '%s' "$CORPS_SANTE"
"""


def jouer(
    tmp: Path,
    *arguments: str,
    sante: dict[str, str] | None = None,
    secrets: bool = True,
    code_http: str = "200",
) -> tuple[subprocess.CompletedProcess[str], list[tuple[str, str]]]:
    curl = tmp / "curl"
    curl.write_text(DOUBLURE_CURL, encoding="utf-8")
    curl.chmod(0o755)
    fichier = tmp / "signal_vie.env"
    if secrets:
        fichier.write_text(
            f"HC_PING_MACHINE={PING_MACHINE}\nHC_PING_APPLICATION={PING_APPLICATION}\n"
            f"HC_CLE_API={CLE}\n",
            encoding="utf-8",
        )
    trace = tmp / "trace"
    trace.write_text("", encoding="utf-8")
    env = {
        "PATH": os.environ["PATH"],
        "SIGNAL_VIE_SECRETS": str(fichier),
        "SIGNAL_VIE_CURL": str(curl),
        "SIGNAL_VIE_API": "https://api.exemple.invalid/v3/checks",
        "TRACE": str(trace),
        "CORPS_SANTE": json.dumps(SAINE if sante is None else sante),
        "CODE_HTTP": code_http,
    }
    r = subprocess.run(  # nosec B603 — bash, chemin du dépôt
        ["bash", str(SCRIPT), *arguments],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )
    lignes = trace.read_text(encoding="utf-8").splitlines()
    appels = [
        (a.removeprefix("ARGS "), e.removeprefix("ENTREE "))
        for a, e in zip(lignes[::2], lignes[1::2], strict=True)
    ]
    return r, appels


def envois(appels: list[tuple[str, str]]) -> list[str]:
    """Les adresses POSTées (lues sur l'entrée de curl), dans l'ordre."""
    return [
        m.group(1)
        for _args, entree in appels
        for m in [re.search(r'url = "([^"]+)"', entree)]
        if m
    ]


def sans_secret(r: subprocess.CompletedProcess[str], appels: list[tuple[str, str]]):
    for secret in SECRETS:
        assert secret not in r.stdout + r.stderr, "secret au journal"
        for args, _entree in appels:
            assert secret not in args, "secret en argument (visible par ps)"


def test_01_machine_un_signal_par_l_entree_de_curl(tmp_path: Path):
    r, appels = jouer(tmp_path, "machine")
    assert r.returncode == 0
    assert envois(appels) == [PING_MACHINE]
    sans_secret(r, appels)


def test_02_application_saine_un_signal(tmp_path: Path):
    r, appels = jouer(tmp_path, "application")
    assert envois(appels) == [PING_APPLICATION]
    assert "application : saine, signal envoyé" in r.stdout
    sans_secret(r, appels)


@pytest.mark.parametrize("champ", ["application", "api", "base", "catalogue"])
def test_03_application_pas_saine_aucun_signal(tmp_path: Path, champ: str):
    r, appels = jouer(tmp_path, "application", sante={**SAINE, champ: "indisponible"})
    assert envois(appels) == []
    assert "pas saine, aucun signal" in r.stdout


def test_04_application_muette_aucun_signal(tmp_path: Path):
    r, appels = jouer(tmp_path, "application", sante={})
    assert envois(appels) == []


def test_05_demarrage_sortie_de_pause_puis_attente(tmp_path: Path):
    """Un `/start` seul ne sort pas un contrôle de la pause (Healthchecks.io,
    `Check.ping`) : un signal d'abord, puis `/start`, qui arme le délai de grâce."""
    r, appels = jouer(tmp_path, "demarrage")
    assert envois(appels) == [PING_APPLICATION, PING_APPLICATION + "/start"]
    sans_secret(r, appels)


def test_06_pause_des_deux_controles_la_cle_par_l_entree(tmp_path: Path):
    r, appels = jouer(tmp_path, "pause")
    assert r.returncode == 0
    api = "https://api.exemple.invalid/v3/checks"
    assert envois(appels) == [
        f"{api}/uuid-application-factice/pause",
        f"{api}/uuid-machine-factice/pause",
    ]
    assert all(f'header = "X-Api-Key: {CLE}"' in e for _a, e in appels)
    sans_secret(r, appels)


def test_07_pause_de_l_application_seule(tmp_path: Path):
    _r, appels = jouer(tmp_path, "pause", "application")
    pauses = [u.rsplit("/", 2)[-2] for u in envois(appels)]
    assert pauses == ["uuid-application-factice"]


def test_08_une_pause_refusee_se_dit_et_rend_1(tmp_path: Path):
    r, _appels = jouer(tmp_path, "pause", code_http="401")
    assert r.returncode == 1
    assert "pause non remise" in r.stdout


def test_09_sans_secrets_aucun_signal(tmp_path: Path):
    r, appels = jouer(tmp_path, "machine", secrets=False)
    assert r.returncode == 1
    assert appels == []


def test_10_les_signaux_periodiques_ne_mettent_jamais_en_pause(tmp_path: Path):
    for action in ("machine", "application", "demarrage"):
        _r, appels = jouer(tmp_path, action)
        assert not any("/pause" in u for u in envois(appels)), action


# --------------------------------------------------------------------------- #
#  Les unités systemd : l'arrêt propre met en pause, l'arrêt brutal non
# --------------------------------------------------------------------------- #


def unite(nom: str) -> dict[str, list[str]]:
    """Clé → valeurs d'une unité (toutes sections confondues, commentaires exclus)."""
    lues: dict[str, list[str]] = {}
    for ligne in (UNITES / nom).read_text(encoding="utf-8").splitlines():
        if "=" in ligne and not ligne.lstrip().startswith(("#", "[")):
            cle, _, v = ligne.partition("=")
            lues.setdefault(cle.strip(), []).append(v.strip())
    return lues


NOMS = sorted(p.name for p in UNITES.iterdir())
CHEMIN = "/usr/local/lib/senpai/signal_vie.sh"


def test_11_les_cinq_unites():
    assert NOMS == [
        "senpai-signal-application.service",
        "senpai-signal-application.timer",
        "senpai-signal-arret.service",
        "senpai-signal-machine.service",
        "senpai-signal-machine.timer",
    ]


def test_12_la_pause_n_est_que_dans_l_arret_propre():
    arret = unite("senpai-signal-arret.service")
    assert arret["ExecStop"] == [f"{CHEMIN} pause"]
    assert arret["ExecStart"] == [f"-{CHEMIN} demarrage"]
    assert arret["RemainAfterExit"] == ["yes"]
    for nom in NOMS:
        for cle, valeurs in unite(nom).items():
            if cle.startswith("Exec") and (nom, cle) != (
                "senpai-signal-arret.service",
                "ExecStop",
            ):
                assert not any("pause" in v.split() for v in valeurs), (nom, cle)


def test_13_a_l_arret_les_signaux_s_arretent_avant_la_pause_et_le_reseau_apres():
    arret = unite("senpai-signal-arret.service")
    assert set(arret["After"][0].split()) == {"network-online.target", "docker.service"}
    for nom in NOMS:
        if nom != "senpai-signal-arret.service":
            assert "senpai-signal-arret.service" in unite(nom)["After"][0].split(), nom


@pytest.mark.parametrize(
    ("nom", "periode"), [("machine", "5min"), ("application", "1min")]
)
def test_14_les_periodes(nom: str, periode: str):
    minuterie = unite(f"senpai-signal-{nom}.timer")
    assert minuterie["OnUnitActiveSec"] == [periode]
    assert unite(f"senpai-signal-{nom}.service")["ExecStart"] == [f"{CHEMIN} {nom}"]


def commandes(nom: str, cle: str) -> list[list[str]]:
    return [v.lstrip("-").split() for v in unite(nom).get(cle, [])]


def rejouer(tmp: Path, lignes: list[list[str]]) -> list[str]:
    """Les commandes des unités jouées dans l'ordre, sur doublures : les adresses
    envoyées."""
    urls: list[str] = []
    for commande in lignes:
        assert commande[0] == CHEMIN, commande
        _r, appels = jouer(tmp, *commande[1:])
        urls += envois(appels)
    return urls


def test_15_arret_propre_pause_arret_brutal_rien(tmp_path: Path):
    """Sur doublures, la vie de la machine rejouée d'après ses unités : le démarrage,
    un passage de chaque minuterie, puis l'arrêt. Propre : systemd joue les ExecStop,
    la pause des deux contrôles part en dernier. Brutal : aucun ExecStop ne s'exécute,
    rien de ce qui est parti n'est une pause — les signaux cessent, l'alerte part."""
    vie = [
        c
        for nom in (
            "senpai-signal-arret.service",
            "senpai-signal-machine.service",
            "senpai-signal-application.service",
        )
        for c in commandes(nom, "ExecStart")
    ]
    arret_propre = [c for nom in NOMS for c in commandes(nom, "ExecStop")]
    brutal = rejouer(tmp_path, vie)
    propre = rejouer(tmp_path, vie + arret_propre)
    assert brutal and not any(u.endswith("/pause") for u in brutal)
    assert propre[: len(brutal)] == brutal
    assert [u.rsplit("/", 2)[-2:] for u in propre[len(brutal) :]] == [
        ["uuid-application-factice", "pause"],
        ["uuid-machine-factice", "pause"],
    ]


def test_16_l_installeur_verifie_les_secrets_sans_les_lire():
    texte = INSTALLER.read_text(encoding="utf-8")
    usages = [ligne for ligne in texte.splitlines() if "$SECRETS" in ligne]
    assert usages
    for ligne in usages:
        assert not re.search(r"\b(cat|head|tail|less|grep|sed|awk|source|cp)\b", ligne)
        assert not re.search(r"<\s*\"?\$SECRETS", ligne), ligne
    assert '"700 root:root"' in texte and '"600 root:root"' in texte


def test_17_scripts_lisibles_et_sans_motif_refuse(tmp_path: Path):
    relire = relecture_reelle(tmp_path)
    for chemin in (SCRIPT, INSTALLER, *sorted(UNITES.iterdir())):
        if chemin.suffix == ".sh":
            r = subprocess.run(  # nosec B603 B607 — bash, chemin du dépôt
                ["bash", "-n", str(chemin)], capture_output=True, text=True, check=False
            )
            assert r.returncode == 0, r.stderr
        texte = chemin.read_text(encoding="utf-8")
        assert relire(texte) == [], chemin.name
        assert not re.search(r"hc-ping\.com/[0-9a-f-]{20,}", texte), chemin.name
        assert not re.search(r"X-Api-Key: [A-Za-z0-9_-]{8,}", texte), chemin.name
