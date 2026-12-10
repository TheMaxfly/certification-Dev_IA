"""La règle de promotion du corpus v3 (corpus v3, spec 03) : écrite avant toute
mesure du v3, dans un commit à elle, et lue par la commande de verdict sur
désignation (`--regle config/promotion_corpus_v3.toml`)."""

from __future__ import annotations

import pytest

from mesures_recherche import promotion
from mesures_recherche.configuration import RACINE_MODULE

FICHIER_V3 = RACINE_MODULE / "config" / "promotion_corpus_v3.toml"
REGLE_V3 = promotion.charger_regle(FICHIER_V3)


def une_ligne(texte: str) -> str:
    return " ".join(texte.split())


def test_la_regle_du_v3_ecrite_avant_la_mesure():
    r, h, m = REGLE_V3["regle"], REGLE_V3["hypothese"], REGLE_V3["mesure"]
    assert (m["numero"], m["corpus"]) == (8, "v3")
    assert (m["experience"], m["spec"]) == ("corpus-v3", "corpus v3 — passage réel")
    assert m["reference_run"] == "a3b7f0e025e4476ea4b60e7d0498876b"
    assert m["reference"] == {"global": 31, "reconnaissance": 21, "proposition": 10}
    assert (r["metrique"], r["global_min"], r["reconnaissance_min"]) == (
        "hit_rate@10",
        31,
        20,
    )
    texte = une_ligne(r["texte"])
    for phrase in (
        "global ≥ 31 **et** reconnaissance ≥ 20",
        "Compté **en questions**, jamais en pourcentage.",
        "Aucune perte nette n'est tolérée au global",
        "une question perdue est tolérée en reconnaissance, parce qu'une question"
        " seule ne prouve rien",
        "**La décision reste celle de Max.**",
    ):
        assert phrase in texte
    assert (h["proposition_min"], h["reconnaissance"], h["global"]) == (
        9,
        [20, 22],
        [30, 32],
    )
    hypothese = une_ligne(h["texte"])
    assert "**L'hypothèse n'est pas le seuil**" in hypothese
    assert "Une hypothèse démentie est un résultat" in hypothese


@pytest.mark.parametrize(
    "glob, reco, attendu",
    [
        (31, 20, "promotion proposée"),
        (30, 21, "refus proposé"),
        (31, 19, "refus proposé"),
    ],
)
def test_les_seuils_de_la_regle_du_v3(glob, reco, attendu):
    c = {"global": glob, "reconnaissance": reco}
    assert promotion.verdict(c, REGLE_V3) == attendu


def test_l_hypothese_du_v3_n_est_pas_le_seuil():
    """30 au global : dans l'hypothèse (30 à 32), sous le seuil (31)."""
    c = {"global": 30, "reconnaissance": 21, "proposition": 10}
    assert promotion.hypothese(c, REGLE_V3)["global"]["tenue"] is True
    assert promotion.verdict(c, REGLE_V3) == "refus proposé"
