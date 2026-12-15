"""L'instance EmbeddingGemma sur l'image processeur (corpus v3, spec 04, P3) : une
surcharge du Compose du module, qui étend le service déclaré par le module 11 sans en
recopier l'image ni l'empreinte, et remet à zéro la réservation de la carte.

Lu en YAML seulement : `docker compose config` lirait le `.env` du module, que les
tests ne lisent jamais.
"""

from __future__ import annotations

from pathlib import Path

import yaml

RACINE = Path(__file__).resolve().parents[1]
SURCHARGE = RACINE / "compose.processeur.yml"


class Chargeur(yaml.SafeLoader):
    """Le chargeur sûr, qui lit l'étiquette `!reset` de Compose comme un marqueur."""


RESET = object()
Chargeur.add_constructor("!reset", lambda chargeur, noeud: RESET)


def lire(chemin: Path) -> dict:
    texte = chemin.read_text(encoding="utf-8")
    return yaml.load(texte, Loader=Chargeur)  # nosec B506 — chargeur sûr étendu


def test_la_surcharge_etend_le_service_du_module_11():
    services = lire(SURCHARGE)["services"]
    assert list(services) == ["embeddinggemma"]
    s = services["embeddinggemma"]
    assert s["extends"] == {
        "file": "../11_api_modele/compose.cpu.yml",
        "service": "embedding",
    }
    etendu = lire((RACINE / s["extends"]["file"]).resolve())["services"]["embedding"]
    assert "cpu-1.9.4@sha256:" in etendu["image"], "l'image épinglée du serveur"


def test_la_surcharge_remet_a_zero_la_reservation_de_la_carte():
    assert lire(SURCHARGE)["services"]["embeddinggemma"]["deploy"] is RESET


def test_la_surcharge_ne_recopie_ni_image_ni_empreinte():
    s = lire(SURCHARGE)["services"]["embeddinggemma"]
    assert "image" not in s
    assert "sha256" not in SURCHARGE.read_text(encoding="utf-8")


def test_le_conteneur_et_le_port_restent_ceux_du_compose_du_module():
    base = lire(RACINE / "compose.yml")["services"]["embeddinggemma"]
    s = lire(SURCHARGE)["services"]["embeddinggemma"]
    assert base["container_name"] == "tei-embeddinggemma"
    assert not {"container_name", "ports", "env_file", "profiles"} & set(s)
