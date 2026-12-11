"""La référence de l'égalité avec le banc (`egalite_reference.py`), sans base : des
pièces factices dans un dossier jetable, et le chemin réel de la pièce de
l'encodage 3."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from conftest import RACINE_DEPOT
from egalite_reference import (
    EMPREINTE_RUN_ENCODAGE_3,
    RUN_ENCODAGE_3,
    Manque,
    Refus,
    confronter,
    lire_piece,
    reference,
)

PIECES = RACINE_DEPOT / "10_mesures_recherche" / "mlflow" / "pieces"
RUN_DERIVE = "b" * 32
#: Une pièce de mesure 8 du v3, sur un encodage 4 (factice).
PIECE_DERIVEE = {
    "mesure": 8,
    "corpus_id": "v3",
    "encodage_id": 4,
    "perimetre_entites": "catalogue",
}
PIECE_3 = PIECE_DERIVEE | {"corpus_id": "v2", "encodage_id": 3}


def ecrire(pieces: Path, run: str, piece: dict[str, Any]) -> None:
    chemin = pieces / run / "artifacts" / "resultat.json"
    chemin.parent.mkdir(parents=True)
    chemin.write_text(json.dumps(piece), encoding="utf-8")


def test_l_encodage_3_garde_son_run_son_empreinte_et_sa_piece():
    ref = reference(None, PIECES)

    assert ref.run == RUN_ENCODAGE_3 == "a3b7f0e025e4476ea4b60e7d0498876b"
    assert ref.empreinte == EMPREINTE_RUN_ENCODAGE_3
    assert ref.piece == PIECES / RUN_ENCODAGE_3 / "artifacts" / "resultat.json"
    assert ref.donne is False
    confronter(ref, PIECE_3, 3, "v2")


def test_la_piece_du_run_en_dur_est_verifiee_par_son_empreinte(tmp_path):
    ecrire(tmp_path, RUN_ENCODAGE_3, PIECE_3)

    with pytest.raises(Refus, match="n'a pas son empreinte"):
        lire_piece(reference(None, tmp_path))


def test_un_autre_encodage_prend_le_run_donne(tmp_path):
    ecrire(tmp_path, RUN_DERIVE, PIECE_DERIVEE)
    ref = reference(RUN_DERIVE, tmp_path)

    piece = lire_piece(ref)
    confronter(ref, piece, 4, "v3")

    assert (ref.run, ref.donne, ref.empreinte) == (RUN_DERIVE, True, None)
    assert piece == PIECE_DERIVEE


def test_un_autre_encodage_sans_run_donne_est_une_condition_manquante():
    with pytest.raises(Manque, match="aucun run de référence n'est donné"):
        confronter(reference(None, PIECES), PIECE_3, 4, "v3")


def test_un_run_donne_ne_remplace_jamais_celui_de_l_encodage_3(tmp_path):
    ecrire(tmp_path, RUN_DERIVE, PIECE_3)
    ref = reference(RUN_DERIVE, tmp_path)

    with pytest.raises(Refus, match="ne la remplace pas"):
        confronter(ref, lire_piece(ref), 3, "v2")


def test_le_run_de_l_encodage_3_donne_garde_son_empreinte():
    ref = reference(RUN_ENCODAGE_3, PIECES)

    assert ref.empreinte == EMPREINTE_RUN_ENCODAGE_3
    confronter(ref, PIECE_3, 3, "v2")


def test_une_piece_d_un_autre_encodage_est_refusee(tmp_path):
    ecrire(tmp_path, RUN_DERIVE, PIECE_DERIVEE | {"encodage_id": 5})
    ref = reference(RUN_DERIVE, tmp_path)

    with pytest.raises(Refus, match="désigne l'encodage 5 ; l'API sert l'encodage 4"):
        confronter(ref, lire_piece(ref), 4, "v3")


def test_une_piece_d_un_autre_corpus_est_refusee(tmp_path):
    ecrire(tmp_path, RUN_DERIVE, PIECE_DERIVEE | {"corpus_id": "v2"})
    ref = reference(RUN_DERIVE, tmp_path)

    with pytest.raises(Refus, match="désigne le corpus v2 ; l'API sert le corpus v3"):
        confronter(ref, lire_piece(ref), 4, "v3")


@pytest.mark.parametrize(
    "ecart",
    [{"mesure": 7}, {"perimetre_entites": "toutes"}],
    ids=["mesure", "perimetre"],
)
def test_une_piece_hors_de_la_mesure_8_au_catalogue_est_refusee(tmp_path, ecart):
    ecrire(tmp_path, RUN_DERIVE, PIECE_DERIVEE | ecart)
    ref = reference(RUN_DERIVE, tmp_path)

    with pytest.raises(Refus, match="n'est pas la mesure 8 limitée au catalogue"):
        confronter(ref, lire_piece(ref), 4, "v3")


@pytest.mark.parametrize("run", ["../" + "b" * 29, "B" * 32, "b" * 31, "b" * 33])
def test_un_run_mal_forme_est_refuse(tmp_path, run):
    with pytest.raises(Refus, match="run donné mal formé"):
        reference(run, tmp_path)


def test_la_piece_absente_d_un_run_donne_est_refusee(tmp_path):
    with pytest.raises(Refus, match="pièce du run donné est absente"):
        lire_piece(reference(RUN_DERIVE, tmp_path))


def test_la_piece_absente_du_run_en_dur_est_une_condition_manquante(tmp_path):
    with pytest.raises(Manque, match="pièce du run de référence est absente"):
        lire_piece(reference(None, tmp_path))
