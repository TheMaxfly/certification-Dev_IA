"""Le point d'entrée : la boucle, la mesure à la main, le refus de démarrer."""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

import pytest
from conftest import DoublureService, echantillon

from monitorage import __main__ as principal_
from monitorage.configuration import charger
from monitorage.metriques import Metriques
from monitorage.sonde import Sonde


class SondeComptee(Sonde):
    def __init__(self, arret: threading.Event) -> None:
        self.passages = 0
        self.arret = arret

    def passage(self, origine: str = "sonde") -> dict[str, Any] | None:
        self.passages += 1
        self.arret.set()
        return {}


class LecteurCompte:
    def __init__(self) -> None:
        self.lectures = 0

    def lire(self) -> None:
        self.lectures += 1


def test_la_boucle_lance_la_sonde_et_la_lecture_puis_s_arrete():
    arret = threading.Event()
    sonde = SondeComptee(arret)
    lecteur = LecteurCompte()
    principal_.executer(
        charger({"SONDE_DELAI_INITIAL_S": "0"}),
        sonde,
        lecteur,  # type: ignore[arg-type]
        arret,
    )
    assert sonde.passages == 1
    assert lecteur.lectures == 1


def test_la_boucle_attend_le_delai_initial():
    arret = threading.Event()
    arret.set()
    sonde = SondeComptee(arret)
    principal_.executer(charger({}), sonde, None, arret)
    assert sonde.passages == 0


# --------------------------------------------------------------------------- #
#  La cadence : un seul passage bas ne notifie pas, et les reprises sont plafonnées
# --------------------------------------------------------------------------- #

BAS: dict[str, Any] = {"tranches_sous_seuil": 2}
CONFORME: dict[str, Any] = {"tranches_sous_seuil": 0}
SERVEUR = {"SONDE_PERIODE_S": "86400", "SONDE_REPRISE_S": "300"}


def test_sans_reprise_la_periode_suit_tout_passage():
    """Le poste : ni confirmation ni reprise, le comportement d'avant 0.5.0."""
    c = charger({})
    for ligne in (BAS, CONFORME, None):
        assert principal_.suite_du_passage(
            c, principal_.Suite(60), ligne
        ) == principal_.Suite(900)


def test_un_passage_bas_est_confirme_une_fois_puis_la_periode():
    c = charger(SERVEUR)
    apres_bas = principal_.suite_du_passage(c, principal_.Suite(60), BAS)
    assert apres_bas == principal_.Suite(300, "confirmation")
    for resultat in (BAS, CONFORME, None):  # quel que soit son résultat
        assert principal_.suite_du_passage(c, apres_bas, resultat) == principal_.Suite(
            86400
        )


def test_un_passage_conforme_mene_a_la_periode():
    c = charger(SERVEUR)
    assert principal_.suite_du_passage(
        c, principal_.Suite(60), CONFORME
    ) == principal_.Suite(86400)


def test_les_reprises_apres_echec_sont_plafonnees_a_trois():
    c = charger(SERVEUR)
    prevue = principal_.Suite(60)
    vues = []
    for _ in range(5):
        prevue = principal_.suite_du_passage(c, prevue, None)
        vues.append((prevue.delai_s, prevue.origine))
    # Trois reprises, puis la période ; un nouvel échec, la période passée, en
    # rouvre trois : jamais plus de trois de suite.
    assert vues == [(300, "reprise")] * 3 + [(86400, "sonde"), (300, "reprise")]


def test_un_bas_apres_des_echecs_est_confirme_une_fois():
    c = charger(SERVEUR)
    prevue = principal_.Suite(300, "reprise", 2)
    prevue = principal_.suite_du_passage(c, prevue, BAS)
    assert prevue == principal_.Suite(300, "confirmation")
    assert principal_.suite_du_passage(c, prevue, None) == principal_.Suite(86400)


class SondeScriptee(Sonde):
    """Rend toujours le même résultat ; note l'origine de chaque passage."""

    def __init__(self, resultat: dict[str, Any] | None) -> None:
        self.resultat = resultat
        self.origines: list[str] = []

    def passage(self, origine: str = "sonde") -> dict[str, Any] | None:
        self.origines.append(origine)
        return self.resultat


def boucle(monkeypatch: pytest.MonkeyPatch, resultat: dict[str, Any] | None) -> list:
    """La vraie boucle, 0,4 s : reprise à 10 ms, période d'une heure."""
    monkeypatch.setattr(principal_, "TIC_S", 0.002)
    sonde = SondeScriptee(resultat)
    arret = threading.Event()
    minuteur = threading.Timer(0.4, arret.set)
    minuteur.start()
    principal_.executer(
        charger(
            {
                "SONDE_DELAI_INITIAL_S": "0",
                "SONDE_REPRISE_S": "0.01",
                "SONDE_PERIODE_S": "3600",
            }
        ),
        sonde,
        None,
        arret,
    )
    minuteur.cancel()
    return sonde.origines


def test_la_boucle_ne_reprend_jamais_en_boucle_des_passages_bas(
    monkeypatch: pytest.MonkeyPatch,
):
    assert boucle(monkeypatch, BAS) == ["sonde", "confirmation"]


def test_la_boucle_ne_reprend_jamais_en_boucle_des_passages_en_echec(
    monkeypatch: pytest.MonkeyPatch,
):
    assert boucle(monkeypatch, None) == ["sonde", "reprise", "reprise", "reprise"]


def test_le_demarrage_journalise_la_reprise(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
):
    monkeypatch.setenv("SONDE_ECOUTE", "127.0.0.1:0")
    monkeypatch.setenv("SONDE_REPRISE_S", "300")
    monkeypatch.delenv("MONITORAGE_DSN_LECTURE", raising=False)
    monkeypatch.setattr(principal_, "executer", lambda *_: None)
    assert principal_.principal([]) == 0
    sortie = capsys.readouterr()
    evenements = [
        json.loads(x) for x in (sortie.out + sortie.err).splitlines() if x.strip()
    ]
    demarrage = [e for e in evenements if e.get("evenement") == "demarrage"]
    assert demarrage and demarrage[0]["reprise_s"] == 300.0


def preparer(
    monkeypatch: pytest.MonkeyPatch, doublure: DoublureService, tmp_path: Path
) -> Path:
    chemin = tmp_path / "encodage_3.json"
    chemin.write_text(json.dumps(echantillon(doublure.prefixe)), encoding="utf-8")
    journal = tmp_path / "journal.jsonl"
    monkeypatch.setenv("SONDE_HOTE_SERVICE", "127.0.0.1")
    monkeypatch.setenv("SONDE_ECHANTILLON", str(chemin))
    monkeypatch.setenv("SONDE_JOURNAL", str(journal))
    return journal


def test_mesurer_rend_le_passage_et_le_journalise(
    monkeypatch: pytest.MonkeyPatch,
    doublure: DoublureService,
    tmp_path: Path,
    capsys: Any,
):
    journal = preparer(monkeypatch, doublure, tmp_path)
    doublure.cosinus["texte secret 2"] = 0.9985

    assert principal_.principal(["mesurer"]) == 0

    ligne = json.loads(capsys.readouterr().out)
    assert ligne["origine"] == "mesure"
    assert [f["chunk_id"] for f in ligne["fragments_sous_seuil"]] == [102]
    assert json.loads(journal.read_text(encoding="utf-8")) == ligne


def test_mesurer_rend_1_si_le_service_est_en_panne(
    monkeypatch: pytest.MonkeyPatch, doublure: DoublureService, tmp_path: Path
):
    preparer(monkeypatch, doublure, tmp_path)
    doublure.panne = True
    assert principal_.principal(["mesurer"]) == 1


def test_un_argument_inconnu_est_refuse(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("MONITORAGE_DSN_LECTURE", raising=False)
    assert principal_.principal(["autre"]) == 2


def test_une_configuration_fausse_refuse_de_demarrer_sans_montrer_le_dsn(
    monkeypatch: pytest.MonkeyPatch, capsys: Any
):
    monkeypatch.setenv(
        "MONITORAGE_DSN_LECTURE", "postgresql://u:motdepassefactice@hote/base"
    )
    assert principal_.principal([]) == 2
    assert "motdepassefactice" not in capsys.readouterr().err


def test_le_demarrage_sert_les_metriques_puis_s_arrete(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("SONDE_ECOUTE", "127.0.0.1:0")
    monkeypatch.setenv("MONITORAGE_LECTURE_BASE", "1")
    monkeypatch.setenv("MONITORAGE_DSN_LECTURE", "postgresql://u@hote/base")
    vus: dict[str, Any] = {}

    def executer(configuration: Any, sonde: Any, lecteur: Any, arret: Any) -> None:
        vus.update(lecteur=lecteur, arret=arret)

    monkeypatch.setattr(principal_, "executer", executer)
    assert principal_.principal([]) == 0
    assert vus["lecteur"] is not None
    assert isinstance(vus["arret"], threading.Event)


def test_les_metriques_du_processus_disent_si_la_base_est_lue():
    assert "modele_exporteur_base_activee 1.0" in (
        Metriques(lecture_base=True).exposer().decode()
    )
