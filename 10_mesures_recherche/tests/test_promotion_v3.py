"""La règle de promotion du corpus v3 (corpus v3, spec 03) : écrite avant toute
mesure du v3, dans un commit à elle, et lue par la commande de verdict sur
désignation (`--regle config/promotion_corpus_v3.toml`) ; puis éprouvée : un run du
v2 refusé, un run du v3 en service refusé, un run du v3 hors service jugé, et
chacun des garde-fous."""

from __future__ import annotations

import copy
import hashlib
import json
import uuid

import psycopg
import pytest
from test_promotion import HEAD, run
from verdict_fige import ARBRE_VIDE, resultat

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


# --------------------------------------------------------------------------- #
#  La règle du v3 éprouvée : base jetable, magasin MLflow jetable. Le fichier
#  commité, dont seul l'id du run de référence est substitué en mémoire (MLflow ne
#  laisse pas choisir les ids) : l'empreinte comparée reste celle du fichier.
# --------------------------------------------------------------------------- #

#: L'empreinte du fichier de la règle du v3, telle que commitée.
EMPREINTE_V3 = hashlib.sha256(FICHIER_V3.read_bytes()).hexdigest()


def substituee(regle: dict, reference_run: str) -> dict:
    """La règle lue, l'id du run de référence remplacé par celui du magasin jetable."""
    r = copy.deepcopy(regle)
    r["mesure"]["reference_run"] = reference_run
    return r


def inscrire_run(dsn: str, run_id: str, corpus: str, encodage: int) -> None:
    with psycopg.connect(dsn) as cx:
        cx.execute(
            "INSERT INTO bench.eval_runs (run_id, corpus_id, encodage_id)"
            " VALUES (%s, %s, %s)",
            (uuid.UUID(run_id), corpus, encodage),
        )


@pytest.fixture
def banc_v3(banc, stockage_mlflow):
    """L'encodage du v2 en service, celui de la référence ; un encodage du v3 hors
    service. Runs : la référence (31, 21, 10), un run du v3 (32, 22, 10), un run du
    v2 (32, 22, 10). Rend (dsn, magasin, règle substituée, runs, encodages)."""
    dsn, _, _ = banc
    stockage = stockage_mlflow
    runs = {
        "reference": run(stockage, resultat(21, 10, 0.31)),
        "v3": run(stockage, resultat(22, 10, 0.33)),
        "v2": run(stockage, resultat(22, 10, 0.33)),
    }
    with psycopg.connect(dsn) as cx:
        (e1,) = cx.execute("SELECT encodage_id FROM bench.encodages").fetchone()
        encodages = {}
        for corpus in ("v2", "v3"):
            cx.execute(
                "INSERT INTO bench.corpus (corpus_id, regle, chunking_id) SELECT %s,"
                " 'essai', chunking_id FROM bench.chunking_strategies"
                " WHERE name = 'char_1200_overlap_200'",
                (corpus,),
            )
            (encodages[corpus],) = cx.execute(
                "INSERT INTO bench.encodages (corpus_id, modele, revision, dimension,"
                " precision_calcul, prefixe_document, prefixe_requete, outil,"
                " outil_version, image, image_digest, taille_lot, nb_fragments,"
                " termine_le) SELECT %s, modele, revision, dimension,"
                " precision_calcul, prefixe_document, prefixe_requete, outil,"
                " outil_version, image, image_digest, taille_lot, 0, now()"
                " FROM bench.encodages WHERE encodage_id = %s RETURNING encodage_id",
                (corpus, e1),
            ).fetchone()
        cx.execute(
            "INSERT INTO bench.promotions (decision, encodage_id, motif, decide_par)"
            " VALUES ('promu', %s, 'essai', 'essai')",
            (encodages["v2"],),
        )
    inscrire_run(dsn, runs["reference"], "v2", encodages["v2"])
    inscrire_run(dsn, runs["v3"], "v3", encodages["v3"])
    inscrire_run(dsn, runs["v2"], "v2", encodages["v2"])
    return dsn, stockage, substituee(REGLE_V3, runs["reference"]), runs, encodages


def test_v3_un_run_du_v3_hors_service_recoit_un_verdict_par_la_commande(
    banc_v3, commande, monkeypatch, tmp_path, capsys
):
    """Par la commande, `--regle config/promotion_corpus_v3.toml` : le fichier
    commité est lu par la garde de git, puis l'id de référence substitué."""
    _, _, _, runs, encodages = banc_v3
    lire = promotion.charger_regle
    lues = []

    def charger(chemin=promotion.FICHIER):
        lues.append(chemin)
        return substituee(lire(chemin), runs["reference"])

    monkeypatch.setattr(promotion, "charger_regle", charger)
    sortie = tmp_path / "v3.json"
    argv = ["--run", runs["v3"], "--sortie", str(sortie), "--regle", str(FICHIER_V3)]
    assert promotion.main(argv) == 0
    assert lues == [FICHIER_V3]
    c = json.loads(sortie.read_text(encoding="utf-8"))
    assert c["verdict"] == "promotion proposée"
    assert (c["regle_empreinte"], c["regle_commit"]) == (EMPREINTE_V3, HEAD)
    assert c["run"]["corpus_id"] == "v3"
    assert c["run"]["encodage_id"] == str(encodages["v3"])
    assert (c["nouveau"]["global"], c["nouveau"]["reconnaissance"]) == (32, 22)
    assert c["reference"]["global"] == 31
    assert c["hypothese"]["global"] == {
        "attendu": [30, 32],
        "mesure": 32,
        "tenue": True,
    }
    assert json.loads(capsys.readouterr().out)["verdict"] == "promotion proposée"


def test_v3_un_run_du_v2_est_refuse(banc_v3):
    dsn, stockage, regle, runs, _ = banc_v3
    with pytest.raises(promotion.VerdictRefuse, match="corpus v3"):
        promotion.comparer(dsn, runs["v2"], regle, stockage)


def test_v3_un_run_du_v3_dont_l_encodage_est_en_service_est_refuse(banc_v3):
    dsn, stockage, regle, runs, encodages = banc_v3
    assert promotion.comparer(dsn, runs["v3"], regle, stockage)["verdict"]
    with psycopg.connect(dsn) as cx:
        cx.execute(
            "INSERT INTO bench.promotions (decision, encodage_id,"
            " encodage_precedent_id, motif, decide_par)"
            " VALUES ('promu', %s, %s, 'essai', 'essai')",
            (encodages["v3"], encodages["v2"]),
        )
    with pytest.raises(promotion.VerdictRefuse, match="celui en service"):
        promotion.comparer(dsn, runs["v3"], regle, stockage)


def test_v3_garde_fou_un_run_sans_ligne_eval_runs(banc_v3):
    dsn, stockage, regle, _, _ = banc_v3
    absent = run(stockage, resultat(22, 10, 0.33))
    with pytest.raises(promotion.VerdictRefuse, match="sans ligne bench.eval_runs"):
        promotion.comparer(dsn, absent, regle, stockage)


def test_v3_garde_fou_la_reference_doit_rendre_31_21_10(banc_v3):
    dsn, stockage, regle, runs, encodages = banc_v3
    autre = run(stockage, resultat(21, 9, 0.30))
    inscrire_run(dsn, autre, "v2", encodages["v2"])
    with pytest.raises(promotion.VerdictRefuse, match="la référence rend"):
        promotion.comparer(dsn, runs["v3"], substituee(regle, autre), stockage)


def test_v3_garde_fou_la_regle_differe_de_celle_du_commit_de_la_mesure(banc_v3):
    """Mesuré à un état du dépôt où la règle du v3 n'existait pas (l'arbre vide de
    git) : la règle aurait suivi la mesure."""
    dsn, stockage, regle, _, encodages = banc_v3
    tardif = run(stockage, resultat(22, 10, 0.33), ARBRE_VIDE)
    inscrire_run(dsn, tardif, "v3", encodages["v3"])
    with pytest.raises(promotion.VerdictRefuse, match="pas celle du commit"):
        promotion.comparer(dsn, tardif, regle, stockage)


def test_v3_garde_fou_un_run_sans_commit(banc_v3):
    dsn, stockage, regle, _, encodages = banc_v3
    sans = run(stockage, resultat(22, 10, 0.33), None)
    inscrire_run(dsn, sans, "v3", encodages["v3"])
    with pytest.raises(promotion.VerdictRefuse, match="sans commit"):
        promotion.comparer(dsn, sans, regle, stockage)
