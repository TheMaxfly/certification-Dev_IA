"""Le retrait d'un encodage non terminé (corpus v3, spec 04, P4), sur base jetable et
service simulé : chacune des quatre conditions refuse, rien n'est retiré ; un encodage
interrompu se retire, et la version s'encode de nouveau ; un encodage terminé ne se
retire jamais.
"""

from __future__ import annotations

import uuid

import psycopg
import pytest
from test_encodage import doublure, etat  # noqa: F401 — la fixture du service simulé
from test_encodage_derive import TABLE, SwapAuPaquet, Versions, inscrire, peupler

from service_embedding import retrait
from service_embedding.encodage import ArretSwap, EncodageRefuse, retirer_encodage


@pytest.fixture
def versions(base, doublure) -> Versions:  # noqa: F811
    """Les corpus `v2` et `v3` et l'encodage parent du `v2` (ceux du test de
    l'encodage dérivé)."""
    instance, client, service = doublure("bge-m3")
    with psycopg.connect(base) as cx:
        parent = peupler(cx, instance)
    return Versions(base, instance, client, service, parent)


def interrompu(v: Versions) -> int:
    """Un encodage dérivé arrêté pour le swap : non terminé, des vecteurs écrits."""
    with pytest.raises(ArretSwap):
        v.deriver(surveillance=SwapAuPaquet(1))
    with psycopg.connect(v.dsn) as cx:
        (eid,) = cx.execute(
            "SELECT encodage_id FROM bench.encodages WHERE corpus_id = 'v3'"
        ).fetchone()
        (n,) = cx.execute(
            f"SELECT count(*) FROM {TABLE} WHERE encodage_id = %s",  # nosec B608
            (eid,),
        ).fetchone()
        (termine,) = cx.execute(
            "SELECT termine_le IS NOT NULL FROM bench.encodages WHERE encodage_id = %s",
            (eid,),
        ).fetchone()
    assert n > 0 and not termine, "un encodage interrompu, des vecteurs écrits"
    return eid


def test_un_encodage_interrompu_se_retire_puis_la_version_s_encode(versions):
    eid = interrompu(versions)
    with psycopg.connect(versions.dsn) as cx:
        (n,) = cx.execute(
            f"SELECT count(*) FROM {TABLE} WHERE encodage_id = %s",  # nosec B608
            (eid,),
        ).fetchone()
    parent_avant = etat(versions.dsn, TABLE)["vecteurs"]

    bilan = retrait.retirer(versions.dsn, eid)

    assert bilan == {"encodage_id": eid, "corpus_id": "v3", "vecteurs_retires": n}
    apres = etat(versions.dsn, TABLE)
    assert eid not in {e for e, *_ in apres["encodages"]}
    assert {c for c, _ in apres["vecteurs"]} == {
        c for c, _ in parent_avant if c < 300
    }, "seuls les vecteurs du parent restent"
    nouveau = versions.deriver()
    assert nouveau["encodage_cree"] and nouveau["termine"]


def test_un_encodage_termine_ne_se_retire_jamais(versions):
    avant = etat(versions.dsn, TABLE)
    with pytest.raises(retrait.RetraitRefuse, match="terminé"):
        retrait.retirer(versions.dsn, versions.parent)
    assert etat(versions.dsn, TABLE) == avant


def test_la_porte_elle_meme_ne_retire_jamais_un_encodage_termine(versions):
    """La seconde garde : `retirer_encodage` appelée sur un encodage terminé ne
    retire rien, vecteurs compris (la transaction est annulée)."""
    avant = etat(versions.dsn, TABLE)
    with pytest.raises(EncodageRefuse, match="aucune ligne non terminée"):
        with psycopg.connect(versions.dsn) as cx:
            retirer_encodage(
                cx,
                corpus_id="v2",
                encodage_id=versions.parent,
                modele=versions.instance.model_id,
            )
    assert etat(versions.dsn, TABLE) == avant


def test_un_encodage_nomme_par_le_journal_ne_se_retire_pas(versions):
    """Le journal n'admet que des encodages terminés : l'état est forcé (promu, puis
    sa fin effacée) pour éprouver la seconde garde."""
    with psycopg.connect(versions.dsn) as cx:
        cx.execute(
            "INSERT INTO bench.promotions (decision, encodage_id, motif, decide_par)"
            " VALUES ('promu', %s, 'essai', 'essai')",
            (versions.parent,),
        )
        cx.execute(
            "UPDATE bench.encodages SET termine_le = NULL, nb_fragments = NULL"
            " WHERE encodage_id = %s",
            (versions.parent,),
        )
    avant = etat(versions.dsn, TABLE)
    with pytest.raises(retrait.RetraitRefuse, match="journal des promotions"):
        retrait.retirer(versions.dsn, versions.parent)
    assert etat(versions.dsn, TABLE) == avant


def test_un_encodage_parent_d_un_autre_ne_se_retire_pas(versions):
    eid = interrompu(versions)
    with psycopg.connect(versions.dsn) as cx:
        enfant = inscrire(cx, versions.instance, corpus_id="v1", termine=False)
        cx.execute(
            "UPDATE bench.encodages SET encodage_parent_id = %s WHERE encodage_id = %s",
            (eid, enfant),
        )
    avant = etat(versions.dsn, TABLE)
    with pytest.raises(retrait.RetraitRefuse, match="parent de 1"):
        retrait.retirer(versions.dsn, eid)
    assert etat(versions.dsn, TABLE) == avant


def test_un_encodage_cite_par_une_mesure_ne_se_retire_pas(versions):
    eid = interrompu(versions)
    with psycopg.connect(versions.dsn) as cx:
        cx.execute(
            "INSERT INTO bench.eval_runs (run_id, corpus_id, encodage_id)"
            " VALUES (%s, 'v3', %s)",
            (uuid.uuid4(), eid),
        )
    avant = etat(versions.dsn, TABLE)
    with pytest.raises(retrait.RetraitRefuse, match="mesure"):
        retrait.retirer(versions.dsn, eid)
    assert etat(versions.dsn, TABLE) == avant


def test_la_commande_rend_2_sur_un_refus_et_0_sur_un_retrait(
    versions, monkeypatch, capsys
):
    monkeypatch.setenv("DATABASE_URL", versions.dsn)
    assert retrait.main(["--encodage", str(versions.parent)]) == 2
    assert capsys.readouterr().err.startswith("refus : encodage")
    eid = interrompu(versions)
    assert retrait.main(["--encodage", str(eid)]) == 0
    assert f'"encodage_id": {eid}' in capsys.readouterr().out
