"""Le workflow `images.yml`, relu (0.6.0) : déclencheurs, droits, exécuteur, aucune
image en artefact, aucune recette recopiée ; il ne joue que les commandes de `livrer`,
dans l'ordre construire, relire, publier."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, cast

import pytest
import yaml

DEPOT = Path(__file__).resolve().parents[2]
WORKFLOWS = DEPOT / ".github" / "workflows"
TEXTE = (WORKFLOWS / "images.yml").read_text(encoding="utf-8")
LU = cast(dict[Any, Any], yaml.safe_load(TEXTE))
TACHES = cast(dict[str, dict[str, Any]], LU["jobs"])


def on() -> dict[str, Any]:
    return cast(dict[str, Any], LU.get("on", LU.get(True)))  # YAML 1.1 : « on »


def etapes(tache: str) -> list[dict[str, Any]]:
    return cast(list[dict[str, Any]], TACHES[tache]["steps"])


def scripts(tache: str) -> list[str]:
    return [e["run"] for e in etapes(tache) if "run" in e]


def actions(texte: str) -> set[str]:
    return set(re.findall(r"^\s*-?\s*uses:\s*(\S+)", texte, re.M))


def test_les_declencheurs_sont_l_etiquette_et_le_rejeu():
    assert on() == {
        "push": {"tags": ["*"]},
        "workflow_dispatch": {
            "inputs": {
                "etiquette": {
                    "description": "Étiquette annotée de main, à rejouer",
                    "required": True,
                    "type": "string",
                }
            }
        },
    }


def test_l_etiquette_passe_par_l_environnement_jamais_par_un_script():
    assert LU["env"]["ETIQUETTE"] == "${{ inputs.etiquette || github.ref_name }}"
    for tache in TACHES:
        for script in scripts(tache):
            assert "${{" not in script, script


def test_lecture_seule_au_premier_niveau_et_paquets_sur_la_seule_publication():
    assert LU["permissions"] == {"contents": "read"}
    assert "permissions" not in TACHES["etiquette"]
    assert TACHES["publication"]["permissions"] == {
        "contents": "read",
        "packages": "write",
    }
    assert TEXTE.count("write") == 1


def test_une_publication_a_la_fois_jamais_interrompue():
    assert LU["concurrency"] == {"group": "images", "cancel-in-progress": False}


def test_l_executeur_standard_et_les_seules_actions_deja_epinglees():
    assert {t["runs-on"] for t in TACHES.values()} == {"ubuntu-24.04"}
    deja = actions((WORKFLOWS / "verify.yml").read_text(encoding="utf-8"))
    assert actions(TEXTE) <= deja
    assert {a.split("@")[0] for a in actions(TEXTE)} == {
        "actions/checkout",
        "astral-sh/setup-uv",
    }


def test_aucune_image_en_artefact_ni_cache_partage():
    assert "upload-artifact" not in TEXTE and "actions/cache" not in TEXTE
    uv = next(e for e in etapes("publication") if "setup-uv" in e.get("uses", ""))
    assert uv["with"]["enable-cache"] is False


@pytest.mark.parametrize("tache", ["etiquette", "publication"])
def test_chaque_tache_recupere_l_etiquette_avec_l_historique_sans_jeton(tache: str):
    recuperation = etapes(tache)[0]
    assert recuperation["uses"].startswith("actions/checkout@")
    assert recuperation["with"] == {
        "persist-credentials": False,
        "fetch-depth": 0,
        "ref": "refs/tags/${{ env.ETIQUETTE }}",
    }
    # actions/checkout peut réécrire l'étiquette en étiquette légère : on la reprend.
    reprise = 'origin "+refs/tags/$ETIQUETTE:refs/tags/$ETIQUETTE"'
    assert any(f"git fetch --force --no-tags {reprise}" in s for s in scripts(tache))


def test_l_etiquette_legere_ou_hors_de_main_est_refusee_avant_la_publication():
    (script,) = [s for s in scripts("etiquette") if "cat-file" in s]
    assert 'git cat-file -t "refs/tags/$ETIQUETTE"' in script
    assert '[ "$genre" != tag ]' in script
    assert 'git merge-base --is-ancestor "$commit" origin/main' in script
    assert script.count("exit 1") == 2
    assert TACHES["publication"]["needs"] == "etiquette"


def test_la_publication_ne_joue_que_les_commandes_de_livrer_dans_l_ordre():
    lignes = [
        ligne.strip()
        for s in scripts("publication")
        for ligne in s.splitlines()
        if ligne.strip().startswith("make ")
    ]
    assert lignes == [
        'make livrer ACTION=construire REGISTRE=1 | tee -a "$GITHUB_STEP_SUMMARY"',
        'make livrer ACTION=relire | tee -a "$GITHUB_STEP_SUMMARY"',
        'make livrer ACTION=publier | tee -a "$GITHUB_STEP_SUMMARY"',
    ]
    # Les recettes restent celles d'images.py : aucune construction ni poussée ici.
    for mot in (
        "docker build",
        "docker push",
        "docker tag",
        "buildx build",
        "docker save",
    ):
        assert re.search(rf"{mot}\b", TEXTE) is None, mot


def test_un_echec_de_livrer_n_est_pas_avale_par_le_resume():
    assert LU["defaults"] == {"run": {"shell": "bash"}}  # -eo pipefail
    for s in scripts("publication"):
        if "| tee" in s:
            assert s.startswith("set -euo pipefail\n"), s


def test_le_jeton_du_workflow_passe_par_l_entree_standard_et_se_retire_toujours():
    connexion = next(
        e for e in etapes("publication") if "docker login" in e.get("run", "")
    )
    assert connexion["env"] == {
        "JETON": "${{ secrets.GITHUB_TOKEN }}",
        "ACTEUR": "${{ github.actor }}",
    }
    assert connexion["run"] == (
        'printf \'%s\' "$JETON" | docker login ghcr.io --username "$ACTEUR"'
        " --password-stdin"
    )
    noms = [e["name"] for e in etapes("publication")]
    assert noms.index(connexion["name"]) < noms.index(
        "Construire les images absentes du registre"
    )
    sortie = etapes("publication")[-1]
    assert sortie == {
        "name": "Déconnexion du registre",
        "if": "always()",
        "run": "docker logout ghcr.io",
    }
    assert TEXTE.count("secrets.") == 1


def test_le_resume_releve_le_docker_de_l_executeur():
    (script,) = [s for s in scripts("publication") if "docker info" in s]
    assert "docker buildx version" in script
    assert "{{.Driver}}" in script and '>>"$GITHUB_STEP_SUMMARY"' in script
