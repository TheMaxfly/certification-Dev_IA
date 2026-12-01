"""Les traces par requête (E3, étape 7) : un réglage éteint par défaut, des refus de
démarrer, et ce qui garde la production sans elles (l'image, le Compose).

Aucun test ne joint Langfuse : les clés sont factices, sous les formes que les hooks
admettent (ni « sk-lf- » suivi de 32 caractères, ni une affectation littérale aussi
longue à la variable de la clé secrète).
"""

from __future__ import annotations

import logging
import re
import tomllib
from pathlib import Path

import pytest
from conftest import CLE_APPLICATION, CLE_FOURNISSEUR, RACINE_MODULE
from fastapi.testclient import TestClient

from api_modele import configuration
from api_modele.application import creer_application
from api_modele.configuration import FICHIER_REGLAGES, ConfigurationInvalide, charger

DSN = "postgresql://modele_api@localhost:5432/apimanga"
BASE = {
    "API_MODELE_CLES": f"application:{CLE_APPLICATION}",
    "API_MODELE_DSN": DSN,
    "MISTRAL_API_KEY": CLE_FOURNISSEUR,
}
PUBLIQUE = "pk-lf-essai"
SECRETE = "sk-lf-essai-factice"
ADRESSE = "http://127.0.0.1:3100"
ALLUMEES = BASE | {
    "API_MODELE_TRACES": "1",
    "LANGFUSE_BASE_URL": ADRESSE,
    "LANGFUSE_PUBLIC_KEY": PUBLIQUE,
    "LANGFUSE_SECRET_KEY": SECRETE,
}


def ecarts(environ: dict[str, str], fichier: Path = FICHIER_REGLAGES) -> list[str]:
    with pytest.raises(ConfigurationInvalide) as exc:
        charger(environ, fichier)
    return exc.value.ecarts


# --------------------------------------------------------------------------- #
#  Le réglage
# --------------------------------------------------------------------------- #
def test_les_traces_sont_eteintes_par_defaut():
    r = charger(BASE)

    assert r.traces.actives is False
    assert r.traces.adresse is None
    assert r.traces.delai_s == 3


def test_eteintes_rien_n_est_exige_ni_cherche(monkeypatch):
    cherches: list[str] = []
    monkeypatch.setattr(configuration, "find_spec", cherches.append)

    r = charger(BASE | {"API_MODELE_TRACES": "0", "LANGFUSE_BASE_URL": "https://x"})

    assert r.traces.actives is False
    assert cherches == []


def test_la_surcharge_les_allume():
    r = charger(ALLUMEES)

    assert (r.traces.actives, r.traces.adresse) == (True, ADRESSE)


@pytest.mark.parametrize("valeur", ["peut-etre", "2"])
def test_la_surcharge_est_vrai_ou_faux(valeur):
    assert "API_MODELE_TRACES : vrai ou faux" in ecarts(
        BASE | {"API_MODELE_TRACES": valeur}
    )


@pytest.mark.parametrize(
    ("avant", "apres", "attendu"),
    [
        (
            "\nactives = false\n",
            '\nactives = "non"\n',
            "[traces] actives : vrai ou faux",
        ),
        ("\ndelai_s = 3\n", "\ndelai_s = 0\n", "[traces] delai_s : entier ≥ 1"),
        ("\ndelai_s = 3\n", "\ndelai_s = 2.5\n", "[traces] delai_s : entier ≥ 1"),
    ],
)
def test_le_fichier_est_valide(tmp_path, avant, apres, attendu):
    texte = FICHIER_REGLAGES.read_text(encoding="utf-8")
    assert texte.count(avant) == 1
    fichier = tmp_path / "reglages.toml"
    fichier.write_text(texte.replace(avant, apres), encoding="utf-8")

    assert attendu in " ".join(ecarts(BASE, fichier))


# --------------------------------------------------------------------------- #
#  Les refus de démarrer
# --------------------------------------------------------------------------- #
def test_refus_si_le_client_n_est_pas_installe(monkeypatch):
    monkeypatch.setattr(configuration, "find_spec", lambda nom: None)

    (ecart,) = ecarts(ALLUMEES)

    assert "extra « traces »" in ecart
    assert "uv sync --extra traces" in ecart


@pytest.mark.parametrize(
    "variable", ["LANGFUSE_BASE_URL", "LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY"]
)
@pytest.mark.parametrize("valeur", [None, "", "  "])
def test_refus_si_l_adresse_ou_une_cle_manque(variable, valeur):
    env = dict(ALLUMEES)
    if valeur is None:
        del env[variable]
    else:
        env[variable] = valeur

    assert ecarts(env) == [f"API_MODELE_TRACES : vrai, mais {variable} est absente"]


@pytest.mark.parametrize(
    "adresse",
    [
        "https://cloud.langfuse.com",
        "http://cloud.langfuse.com",
        "https://127.0.0.1:3100",
        "http://10.0.0.5:3100",
        "http://192.168.1.10:3100",
        "http://127.0.0.1.exemple.invalid:3100",
        "http://compte:mot@127.0.0.1:3100",
        "http://127.0.0.1:3100/?x=1",
        "http://127.0.0.1:3100/#x",
        "http://127.0.0.1:port",
        "ftp://127.0.0.1",
        "127.0.0.1:3100",
    ],
)
def test_refus_si_l_hote_des_traces_n_est_pas_local(adresse):
    (ecart,) = ecarts(ALLUMEES | {"LANGFUSE_BASE_URL": adresse})

    assert ecart.startswith("LANGFUSE_BASE_URL : http vers le bouclage seulement")
    assert adresse not in ecart


@pytest.mark.parametrize(
    "adresse",
    [
        "http://127.0.0.1:3100",
        "http://localhost:3100",
        "http://[::1]:3100",
        "http://127.0.0.1:3100/",
    ],
)
def test_les_adresses_du_bouclage_sont_admises(adresse):
    assert charger(ALLUMEES | {"LANGFUSE_BASE_URL": adresse}).traces.adresse == adresse


def test_aucune_cle_dans_un_ecart_ni_dans_les_reglages(monkeypatch):
    reglages = repr(charger(ALLUMEES))
    monkeypatch.setattr(configuration, "find_spec", lambda nom: None)

    texte = " ".join(ecarts(ALLUMEES | {"LANGFUSE_BASE_URL": "https://x"}))

    assert PUBLIQUE not in texte
    assert SECRETE not in texte
    assert PUBLIQUE not in reglages
    assert SECRETE not in reglages


def test_la_ligne_de_demarrage_dit_les_traces_inactives(
    reglages, service_doublure, caplog
):
    with caplog.at_level(logging.INFO, logger="api_modele"):
        with TestClient(
            creer_application(reglages, instance=service_doublure.instance)
        ):
            pass

    (demarrage,) = [r.champs for r in caplog.records if r.getMessage() == "demarrage"]
    assert demarrage["traces"] == "inactives"


# --------------------------------------------------------------------------- #
#  Ce qui garde la production sans traces
# --------------------------------------------------------------------------- #
def test_l_image_n_installe_pas_l_extra_des_traces():
    projet = tomllib.loads((RACINE_MODULE / "pyproject.toml").read_text("utf-8"))
    syncs = [
        ligne
        for ligne in (RACINE_MODULE / "Dockerfile").read_text("utf-8").splitlines()
        if "uv sync" in ligne
    ]

    assert syncs, "le Dockerfile n'installe plus ses dépendances par uv sync ?"
    for ligne in syncs:
        assert "--locked" in ligne
        assert "--extra" not in ligne and "--all-extras" not in ligne, ligne
    assert projet["project"]["optional-dependencies"]["traces"] == ["langfuse==5.2.0"]
    assert not [
        d
        for d in projet["project"]["dependencies"]
        if d.startswith(("langfuse", "opentelemetry"))
    ]


@pytest.mark.parametrize(
    "compose", sorted(RACINE_MODULE.glob("*compose*.yml")), ids=lambda p: p.name
)
def test_le_compose_ne_transmet_ni_l_interrupteur_ni_langfuse(compose):
    texte = compose.read_text(encoding="utf-8")

    assert "API_MODELE_TRACES" not in texte
    assert "LANGFUSE" not in texte


# --------------------------------------------------------------------------- #
#  La documentation
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "variable",
    [
        configuration.VARIABLE_TRACES,
        configuration.ADRESSE_TRACES,
        *configuration.CLES_TRACES,
    ],
)
def test_env_example_nomme_chaque_variable_des_traces_une_fois_sans_valeur(variable):
    texte = (RACINE_MODULE / ".env.example").read_text(encoding="utf-8")
    valeurs = re.findall(rf"^[ \t]*#?[ \t]*{variable}[ \t]*=(.*)$", texte, re.M)

    # Des booléens seulement : un échec ne recopie ni une valeur ni le fichier.
    assert [v.strip() == "" for v in valeurs] == [True], variable
