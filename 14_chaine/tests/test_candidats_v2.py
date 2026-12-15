"""Les deux candidats du v2 ne changent pas (corpus v3, spec 04) : leurs fichiers à
l'octet, et les commandes que la chaîne leur associe, argument pour argument.

`commandes_candidats_v2.json` a été produit par le code du module 14 au commit
`571aa3a`, avant la spec, avec le lanceur factice d'un passage complet. Depuis, l'étape
0 lit en plus, pour tout candidat, l'état git des deux fichiers de sa version (P1,
accepté par Max) : quatre lectures, à l'étape 0, et rien d'autre ; les étapes 1 à 7
sont identiques.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
from conftest import CANDIDATS, Monde
from test_executer import lancer, requalification

from chaine import etapes

FIGEES = Path(__file__).resolve().parent / "commandes_candidats_v2.json"
DEPOT = str(Path(__file__).resolve().parents[2])
#: Les empreintes des deux fichiers, inchangés depuis le commit 5897814 (2026-11-07).
EMPREINTES = {
    "refus_bgem3_v2": (
        "1d12d2db96b2b76bcdd20f819a59d6ca5374664d903af4e845e30c95661d9b1b"
    ),
    "requalification_v2": (
        "7342671ba279820f40c45d82423b3acb01ee087ca531606d784b04d23ec16471"
    ),
}
VERSION_V2 = (
    "05_nettoyage_agregation_bdd/config/corpus_v2.toml",
    "10_mesures_recherche/config/promotion_corpus_v2.toml",
)


def relatif(texte: str, tmp: str) -> str:
    return (
        texte.replace(tmp, "<tmp>")
        .replace(DEPOT, "<depot>")
        .replace(etapes.image_de_preproduction(), "<image de préproduction>")
    )


def commandes(m: Monde, tmp: Path, nom: str) -> tuple[int, list[dict[str, Any]]]:
    if nom == "requalification_v2":
        requalification(m)
    p = lancer(m, CANDIDATS / f"{nom}.toml")
    t = str(tmp)
    return int(p.code), [
        {
            "nom": c.nom,
            "argv": [relatif(a, t) for a in c.argv],
            "dossier": relatif(str(c.dossier), t),
            "env": {k: relatif(v, t) for k, v in sorted(c.env.items())},
        }
        for c in m.lanceur.lancees
    ]


@pytest.mark.parametrize("nom", sorted(EMPREINTES))
def test_les_fichiers_des_candidats_du_v2_sont_inchanges(nom: str):
    brut = (CANDIDATS / f"{nom}.toml").read_bytes()
    assert hashlib.sha256(brut).hexdigest() == EMPREINTES[nom]


@pytest.mark.parametrize("nom", sorted(EMPREINTES))
def test_les_candidats_du_v2_gardent_leurs_commandes(
    monde: Monde, tmp_path: Path, nom: str
):
    figees = json.loads(FIGEES.read_text(encoding="utf-8"))["candidats"][nom]
    code, lancees = commandes(monde, tmp_path, nom)
    assert code == figees["code"]
    version = [
        c
        for c in lancees
        if c["nom"] in ("git.suivi", "git.inchange") and c["argv"][-1] in VERSION_V2
    ]
    assert [(c["nom"], c["argv"][-1]) for c in version] == [
        ("git.suivi", VERSION_V2[0]),
        ("git.inchange", VERSION_V2[0]),
        ("git.suivi", VERSION_V2[1]),
        ("git.inchange", VERSION_V2[1]),
    ]
    etape_1 = next(i for i, c in enumerate(lancees) if c["nom"] == "psql.jeu")
    assert all(lancees.index(c) < etape_1 for c in version), "à l'étape 0"
    assert [c for c in lancees if c not in version] == figees["commandes"]
