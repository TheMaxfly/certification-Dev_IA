"""La construction d'une version du corpus depuis son parent (corpus v3, spec 01), sur
base JETABLE : l'héritage à l'identique, un document par critique de libraire
publiée, l'en-tête, les pseudonymes et la liste blanche, les refus, le rejeu, la
clôture. Critiques factices et neutres, libraires de démonstration ; les pseudonymes
de membres sont ceux, factices, du jeu des tests du corpus.

Le parent est un v2 construit par le vrai `construire_v2` (`jeu_v2`), clos, avec ses
trois sources."""

from __future__ import annotations

import copy
import json
import re
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import psycopg
import pytest
from conftest import lire

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from test_corpus_construire import (  # noqa: E402, F401
    HOMONYMES,
    charger,
    ecrire_listes,
    jeu,
)
from test_corpus_v2 import batir, jeu_v2  # noqa: E402, F401

from corpus import construire, construire_version  # noqa: E402
from corpus.construire import ErreurChargement  # noqa: E402
from corpus.construire_v2 import charger_config  # noqa: E402
from corpus.pseudonymes import empreinte  # noqa: E402

MODULE = Path(__file__).resolve().parents[1]
CONFIG = MODULE / "config/corpus_v3.toml"
ESSAI = "Librairie Essai"
DEMO = "Librairie Démo"
#: Des espaces de bord, des sauts de ligne, des accents : rendus à l'octet près.
TEXTE_ESSAI = "  Une lecture agréable, au dessin soigné.\n\nLa suite promet.  \n"
#: Assez long pour plusieurs fragments.
TEXTE_DEMO = "Un tome de transition, sans surprise mais bien mené. " * 40
TEXTE_RETIRE = "Une critique que son libraire a retirée."
SOURCES_V2 = {"ms_review", "kitsu_synopsis", "ms_synopsis"}

HERITES = """
SELECT count(*), md5(string_agg(ROW(doc_key, source, series_id, kitsu_id,
       boost_score, doc_text, metadata_json, title)::text, E'\\n' ORDER BY doc_key))
FROM bench.corpus_docs WHERE corpus_id = %s AND source <> 'critique_libraire'
"""
FRAGMENTS_HERITES = """
SELECT count(*), md5(string_agg(ROW(k.doc_key, k.chunk_index, k.chunk_text,
       k.char_start, k.char_end, k.chunk_hash)::text,
       E'\\n' ORDER BY k.doc_key, k.chunk_index))
FROM bench.corpus_chunks k JOIN bench.corpus_docs d USING (corpus_id, doc_key)
WHERE k.corpus_id = %s AND d.source <> 'critique_libraire'
"""


# --------------------------------------------------------------------------- #
#  Le jeu : un v2 clos, deux libraires, deux critiques publiées, une retirée
# --------------------------------------------------------------------------- #


def libraire(url: str, pseudo: str, nom: str) -> int:
    with psycopg.connect(url) as cx:
        return cx.execute(
            "INSERT INTO application.comptes (pseudo, nom_affiche, role, hachage)"
            " VALUES (%s, %s, 'libraire', '$argon2id$v=19$factice') RETURNING id",
            (pseudo, nom),
        ).fetchone()[0]


def publier(
    url: str,
    compte: int,
    serie: int,
    texte: str,
    *,
    note: int = 7,
    tome: str | None = None,
    label: str | None = None,
    statut: str = "publiee",
) -> int:
    with psycopg.connect(url) as cx:
        return cx.execute(
            "INSERT INTO application.critiques (compte_id, series_id, volume_url,"
            " volume_libelle, texte, note, label, statut)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING id",
            (
                compte,
                serie,
                f"https://exemple.invalid/tome/{serie}" if tome else None,
                tome,
                texte,
                note,
                label,
                statut,
            ),
        ).fetchone()[0]


def modifier(url: str, sql: str, *params) -> None:
    with psycopg.connect(url) as cx:
        cx.execute(sql, params)


@pytest.fixture
def jeu_v3(jeu_v2):  # noqa: F811
    batir(jeu_v2)  # le parent : un v2 clos
    url = jeu_v2["url"]
    essai = libraire(url, "librairie_essai", ESSAI)
    demo = libraire(url, "librairie_demo", DEMO)
    return jeu_v2 | {
        "config": charger_config(CONFIG),
        "essai": essai,
        "demo": demo,
        "c1": publier(url, essai, 1, TEXTE_ESSAI, note=8, label="coup_de_coeur"),
        "c2": publier(url, demo, 2, TEXTE_DEMO, note=6, tome="Tome 3"),
        "c3": publier(url, essai, 9, TEXTE_RETIRE, statut="retiree"),
    }


def batir_version(j, **options):
    return construire_version.executer(
        j["url"], j["config"], donnees=j["donnees"], **options
    )


def config_de(j, version: str, parent: str) -> dict:
    config = copy.deepcopy(j["config"])
    config["corpus"] |= {"corpus_id": version, "parent": parent}
    return config


def documents(url: str, corpus_id: str, source: str = "critique_libraire") -> dict:
    return {
        k: (texte, meta)
        for k, texte, meta in lire(
            url,
            "SELECT doc_key, doc_text, metadata_json FROM bench.corpus_docs"
            " WHERE corpus_id = %s AND source = %s",
            (corpus_id, source),
        )
    }


def par_source(url: str, corpus_id: str) -> dict:
    return dict(
        lire(
            url,
            "SELECT source, count(*) FROM bench.corpus_docs WHERE corpus_id = %s"
            " GROUP BY source",
            (corpus_id,),
        )
    )


def empreinte_corpus(url: str, corpus_id: str) -> tuple:
    with psycopg.connect(url) as cx:
        return cx.execute(construire.SQL_EMPREINTE, {"corpus": corpus_id}).fetchone()


def ligne(tome=None, label=None, libraire=ESSAI, texte="Un texte factice."):
    moment = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
    return (1, 1, "Serie Un", libraire, 7, label, tome, texte, moment, moment)


# --------------------------------------------------------------------------- #
#  La version : l'héritage, et une critique par publication
# --------------------------------------------------------------------------- #


def test_la_version_herite_du_parent_et_ajoute_une_critique_par_publication(jeu_v3):
    url = jeu_v3["url"]
    r = batir_version(jeu_v3)
    assert r["issue"].endswith("VALIDÉ"), r["issue"]
    v2, v3 = par_source(url, "v2"), par_source(url, "v3")
    assert v3 == v2 | {"critique_libraire": 2}
    assert set(documents(url, "v3")) == {
        f"critique_libraire:{jeu_v3['c1']}",
        f"critique_libraire:{jeu_v3['c2']}",
    }
    (clos, nb_docs, regle, decoupage_v3, decoupage_v2) = lire(
        url,
        "SELECT v3.clos_le IS NOT NULL, v3.nb_documents, v3.regle, v3.chunking_id,"
        " v2.chunking_id FROM bench.corpus v3, bench.corpus v2"
        " WHERE v3.corpus_id = 'v3' AND v2.corpus_id = 'v2'",
    )[0]
    assert clos and nb_docs == sum(v2.values()) + 2
    assert regle == jeu_v3["config"]["corpus"]["regle"]
    assert decoupage_v3 == decoupage_v2
    assert r["clos_maintenant"] is True


def test_les_documents_herites_ont_les_empreintes_du_parent(jeu_v3):
    url = jeu_v3["url"]
    r = batir_version(jeu_v3)
    for sql in (HERITES, FRAGMENTS_HERITES):
        parent, version = lire(url, sql, ("v2",))[0], lire(url, sql, ("v3",))[0]
        assert parent == version and parent[0] > 0
    docs, fragments = (
        lire(url, HERITES, ("v2",))[0],
        lire(url, FRAGMENTS_HERITES, ("v2",))[0],
    )
    assert (r["heritage"]["documents"], r["heritage"]["fragments"]) == (
        docs[0],
        fragments[0],
    )


def test_les_sources_de_la_version(jeu_v3):
    url = jeu_v3["url"]
    batir_version(jeu_v3)
    assert set(par_source(url, "v2")) == SOURCES_V2
    assert set(par_source(url, "v3")) == SOURCES_V2 | {"critique_libraire"}


def test_une_critique_retiree_n_entre_pas(jeu_v3):
    url = jeu_v3["url"]
    r = batir_version(jeu_v3)
    assert f"critique_libraire:{jeu_v3['c3']}" not in documents(url, "v3")
    assert r["critiques_publiees"] == 2
    assert not any(TEXTE_RETIRE in texte for texte, _ in documents(url, "v3").values())


def test_le_parent_n_est_pas_modifie(jeu_v3):
    url = jeu_v3["url"]
    avant = empreinte_corpus(url, "v2"), lire(url, "SELECT * FROM bench.corpus")
    r = batir_version(jeu_v3)
    ligne_v2 = [x for x in lire(url, "SELECT * FROM bench.corpus") if x[0] == "v2"]
    assert empreinte_corpus(url, "v2") == avant[0]
    assert ligne_v2 == [x for x in avant[1] if x[0] == "v2"]
    assert r["parent_empreinte_avant"] == r["parent_empreinte_apres"] == avant[0]


def test_le_controle_des_empreintes_heritees_arrete(jeu_v3, monkeypatch):
    """Un héritage altéré à dessein (un texte change) : la construction s'arrête."""
    sql = construire_version.SQL_HERITAGE_DOCS
    assert sql.count("boost_score, doc_text, metadata_json,") == 1
    monkeypatch.setattr(
        construire_version,
        "SQL_HERITAGE_DOCS",
        sql.replace(
            "boost_score, doc_text, metadata_json,",
            "boost_score, doc_text || ' ', metadata_json,",
        ),
    )
    with pytest.raises(ErreurChargement, match="héritage ≠ parent"):
        batir_version(jeu_v3)
    assert (
        lire(jeu_v3["url"], "SELECT 1 FROM bench.corpus WHERE corpus_id = 'v3'") == []
    )


# --------------------------------------------------------------------------- #
#  Le document : en-tête, texte, métadonnées
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    ("tome", "label", "attendu"),
    [
        (
            None,
            None,
            "Critique de libraire Librairie Essai — Manga Serie Un — note 7/10",
        ),
        (
            None,
            "coup_de_coeur",
            "Critique de libraire Librairie Essai — Manga Serie Un — note 7/10"
            " — coup de coeur",
        ),
        (
            "Tome 3",
            None,
            "Critique de libraire Librairie Essai — Manga Serie Un Tome 3 — note 7/10",
        ),
        (
            "Tome 3",
            "coup_de_coeur",
            "Critique de libraire Librairie Essai — Manga Serie Un Tome 3 — note 7/10"
            " — coup de coeur",
        ),
    ],
)
def test_l_entete_dans_ses_quatre_cas(tome, label, attendu):
    c = charger_config(CONFIG)["critiques_libraires"]
    (doc,) = construire_version.documents_critiques([ligne(tome, label)], c)
    entete, texte = doc["doc_text"].split("\n", 1)
    assert entete == attendu
    assert texte == "Un texte factice."


def test_le_label_garde_son_code_tirets_bas_en_espaces():
    """« coup_de_coeur » s'écrit « coup de coeur » : ni table de libellés, ni accent."""
    assert construire_version.libelle_label("coup_de_coeur") == "coup de coeur"
    c = charger_config(CONFIG)["critiques_libraires"]
    (doc,) = construire_version.documents_critiques([ligne(label="a_offrir")], c)
    assert doc["doc_text"].split("\n", 1)[0].endswith(" — note 7/10 — a offrir")


def test_le_texte_de_la_critique_est_rendu_a_l_octet_pres(jeu_v3):
    url = jeu_v3["url"]
    batir_version(jeu_v3)
    docs = documents(url, "v3")
    for cle, original in (("c1", TEXTE_ESSAI), ("c2", TEXTE_DEMO)):
        texte, _ = docs[f"critique_libraire:{jeu_v3[cle]}"]
        entete, reste = texte.split("\n", 1)
        assert reste == original
        assert entete.startswith("Critique de libraire ")
    (n,) = lire(
        url,
        "SELECT count(*) FROM bench.corpus_chunks WHERE corpus_id = 'v3'"
        " AND doc_key = %s",
        (f"critique_libraire:{jeu_v3['c2']}",),
    )[0]
    assert n >= 2  # le texte long est découpé, comme le parent


def test_les_metadonnees_portent_le_libraire_la_note_et_le_label(jeu_v3):
    url = jeu_v3["url"]
    batir_version(jeu_v3)
    docs = documents(url, "v3")
    _, m1 = docs[f"critique_libraire:{jeu_v3['c1']}"]
    _, m2 = docs[f"critique_libraire:{jeu_v3['c2']}"]
    assert {k: m1[k] for k in ("critique_id", "series_id", "title", "libraire")} == {
        "critique_id": jeu_v3["c1"],
        "series_id": 1,
        "title": "Serie Un",
        "libraire": ESSAI,
    }
    assert (m1["note"], m1["label"], m1["tome"]) == (8, "coup_de_coeur", None)
    assert (m2["libraire"], m2["note"], m2["label"], m2["tome"]) == (
        DEMO,
        6,
        None,
        "Tome 3",
    )
    assert m1["texte_len"] == len(TEXTE_ESSAI)
    assert m1["publie_le"].endswith("+00:00") and m1["modifie_le"].endswith("+00:00")
    assert set(m1) == {
        "critique_id",
        "series_id",
        "title",
        "libraire",
        "note",
        "label",
        "tome",
        "publie_le",
        "modifie_le",
        "texte_len",
    }


def test_une_serie_absente_du_catalogue_arrete(jeu_v3):
    url = jeu_v3["url"]
    cid = publier(url, jeu_v3["demo"], 999, "Une série que le catalogue ignore.")
    with pytest.raises(ErreurChargement, match=rf"critique {cid} : série 999 absente"):
        batir_version(jeu_v3)
    assert lire(url, "SELECT 1 FROM bench.corpus WHERE corpus_id = 'v3'") == []


def test_la_construction_ne_lit_application_que_par_la_vue():
    source = Path(construire_version.__file__).read_text(encoding="utf-8")
    assert set(re.findall(r"\bapplication\.\w+", source)) == {
        "application.v_critiques_publiees"
    }


# --------------------------------------------------------------------------- #
#  Les pseudonymes et la liste blanche
# --------------------------------------------------------------------------- #


def test_un_pseudonyme_dans_le_texte_du_libraire_arrete(jeu_v3):
    url = jeu_v3["url"]
    cid = publier(url, jeu_v3["demo"], 3, "Un conseil de Zorglub, lecteur assidu.")
    with pytest.raises(ErreurChargement, match="pseudonymes") as erreur:
        batir_version(jeu_v3)
    message = str(erreur.value)
    assert f"critique_libraire:{cid} {empreinte('Zorglub')}" in message
    assert "Zorglub" not in message
    assert lire(url, "SELECT 1 FROM bench.corpus WHERE corpus_id = 'v3'") == []


def test_un_homonyme_admis_dans_le_texte_passe(jeu_v3):
    url = jeu_v3["url"]
    cid = publier(url, jeu_v3["demo"], 3, "Un conseil de Zorglub, lecteur assidu.")
    entree = (f"critique_libraire:{cid}", empreinte("Zorglub"), "personnage")
    ecrire_listes(jeu_v3["donnees"], homonymes=[*HOMONYMES, entree])
    r = batir_version(jeu_v3)
    assert r["issue"].endswith("VALIDÉ"), r["issue"]
    assert r["pseudonymes"]["homonymes_admis_rencontres"] == 1
    assert r["pseudonymes"]["dans_le_texte"] == 1


@pytest.mark.parametrize("cible", ["publiee_sans_le_nom", "retiree", "inconnue"])
def test_une_entree_perimee_de_la_liste_arrete(jeu_v3, cible):
    """Publiée mais sans le nom, retirée (son texte porte le nom : seul le retrait la
    rend périmée), ou inconnue : l'entrée ne correspond plus à rien."""
    retiree = publier(
        jeu_v3["url"],
        jeu_v3["essai"],
        5,
        "Un personnage nommé Mirb traverse la forêt.",
        statut="retiree",
    )
    cid = {"publiee_sans_le_nom": jeu_v3["c1"], "retiree": retiree, "inconnue": 99}
    entree = (f"critique_libraire:{cid[cible]}", empreinte("Mirb"), "personnage")
    ecrire_listes(jeu_v3["donnees"], homonymes=[*HOMONYMES, entree])
    with pytest.raises(ErreurChargement, match="manquants"):
        batir_version(jeu_v3)


def test_un_libraire_homonyme_d_un_membre_passe_et_se_compte(jeu_v3):
    url = jeu_v3["url"]
    homonyme = libraire(url, "librairie_mirb", "Librairie Mirb")
    publier(url, homonyme, 3, "Une série à recommander sans réserve.", label="a_offrir")
    r = batir_version(jeu_v3)
    assert r["issue"].endswith("VALIDÉ"), r["issue"]
    assert r["pseudonymes"]["signatures_homonymes"] == 1
    assert r["pseudonymes"]["libraires"] == 3
    assert r["pseudonymes"]["dans_le_texte"] == r["pseudonymes"]["hors_du_texte"] == 0


@pytest.mark.parametrize("auteur", ["autre", "lui_meme"])
def test_la_liste_blanche_ne_vaut_que_pour_le_libraire_du_document(jeu_v3, auteur):
    """Le nom d'un libraire homonyme d'un membre n'est admis qu'à SA signature : ni
    dans le texte d'un autre libraire, ni dans son propre texte."""
    url = jeu_v3["url"]
    homonyme = libraire(url, "librairie_mirb", "Librairie Mirb")
    publier(url, homonyme, 3, "Une série à recommander sans réserve.")
    compte = jeu_v3["essai"] if auteur == "autre" else homonyme
    cid = publier(url, compte, 4, "À lire aussi chez la Librairie Mirb.")
    with pytest.raises(ErreurChargement, match="pseudonymes") as erreur:
        batir_version(jeu_v3)
    assert f"critique_libraire:{cid} {empreinte('Mirb')}" in str(erreur.value)


# --------------------------------------------------------------------------- #
#  Le parent
# --------------------------------------------------------------------------- #


def test_un_parent_absent_est_refuse(jeu_v3):
    jeu_v3["config"] = config_de(jeu_v3, "v3", "v9")
    with pytest.raises(ErreurChargement, match="parent v9 : absent"):
        batir_version(jeu_v3)


def test_un_parent_ouvert_est_refuse(jeu_v3):
    modifier(
        jeu_v3["url"],
        "INSERT INTO bench.corpus (corpus_id, regle, chunking_id)"
        " SELECT 'v7', 'un corpus en construction', chunking_id FROM bench.corpus"
        " WHERE corpus_id = 'v2'",
    )
    jeu_v3["config"] = config_de(jeu_v3, "v8", "v7")
    with pytest.raises(ErreurChargement, match="parent v7 : ouvert"):
        batir_version(jeu_v3)
    assert (
        lire(jeu_v3["url"], "SELECT 1 FROM bench.corpus WHERE corpus_id = 'v8'") == []
    )


def test_un_parent_d_un_autre_decoupage_est_refuse(jeu_v3):
    modifier(
        jeu_v3["url"],
        "INSERT INTO bench.corpus (corpus_id, regle, chunking_id, clos_le,"
        " nb_documents, nb_fragments)"
        " SELECT 'v7', 'un corpus découpé autrement', chunking_id, now(), 0, 0"
        " FROM bench.chunking_strategies WHERE name = 'char_1200_overlap_200'",
    )
    jeu_v3["config"] = config_de(jeu_v3, "v8", "v7")
    with pytest.raises(ErreurChargement, match="parent v7 : découpé autrement"):
        batir_version(jeu_v3)


# --------------------------------------------------------------------------- #
#  Passage à blanc, rejeu, version suivante
# --------------------------------------------------------------------------- #


def test_le_dry_run_n_ecrit_rien(jeu_v3):
    url = jeu_v3["url"]
    avant = (
        lire(url, "SELECT * FROM bench.corpus ORDER BY corpus_id"),
        lire(url, "SELECT count(*) FROM bench.chunking_strategies"),
    )
    r = batir_version(jeu_v3, dry_run=True)
    assert r["issue"].endswith("ANNULÉ (aucune écriture validée)")
    assert sum(r["ecritures"]["docs ajoutés"].values()) > 0  # tout a été joué
    assert (
        lire(url, "SELECT * FROM bench.corpus ORDER BY corpus_id"),
        lire(url, "SELECT count(*) FROM bench.chunking_strategies"),
    ) == avant
    assert lire(url, "SELECT 1 FROM bench.corpus_docs WHERE corpus_id = 'v3'") == []


def test_le_rejeu_sans_ecart_n_ecrit_rien(jeu_v3):
    url = jeu_v3["url"]
    batir_version(jeu_v3)
    reference = empreinte_corpus(url, "v3")
    r = batir_version(jeu_v3)
    assert r["issue"].endswith("VALIDÉ")
    assert all(not ecrit for ecrit in r["ecritures"].values()), r["ecritures"]
    assert r["clos_maintenant"] is False
    assert empreinte_corpus(url, "v3") == reference


@pytest.mark.parametrize("changement", ["publication", "retrait", "modification"])
def test_apres_une_publication_le_rejeu_est_refuse(jeu_v3, changement):
    url = jeu_v3["url"]
    batir_version(jeu_v3)
    reference = empreinte_corpus(url, "v3")
    if changement == "publication":
        publier(url, jeu_v3["demo"], 3, "Une nouvelle critique, publiée après.")
    elif changement == "retrait":
        modifier(
            url,
            "UPDATE application.critiques SET statut = 'retiree' WHERE id = %s",
            jeu_v3["c2"],
        )
    else:
        modifier(
            url,
            "UPDATE application.critiques SET texte = 'Un texte revu.',"
            " modifie_le = now() WHERE id = %s",
            jeu_v3["c1"],
        )
    with pytest.raises(ErreurChargement, match="demandent la version suivante"):
        batir_version(jeu_v3)
    assert empreinte_corpus(url, "v3") == reference


def test_un_parent_qui_porte_des_critiques_ne_transmet_que_les_publiees(jeu_v3):
    """Le v4 construit sur le v3 : les critiques sont relues dans la vue — la
    retirée sort, la modifiée entre avec son texte courant, la nouvelle entre."""
    url = jeu_v3["url"]
    batir_version(jeu_v3)
    v3 = empreinte_corpus(url, "v3")
    modifier(
        url,
        "UPDATE application.critiques SET statut = 'retiree' WHERE id = %s",
        jeu_v3["c2"],
    )
    modifier(
        url,
        "UPDATE application.critiques SET texte = 'Un texte revu par son libraire.',"
        " modifie_le = now() WHERE id = %s",
        jeu_v3["c1"],
    )
    c4 = publier(url, jeu_v3["demo"], 3, "Une critique publiée après le v3.")
    jeu_v3["config"] = config_de(jeu_v3, "v4", "v3")
    r = batir_version(jeu_v3)
    assert r["issue"].endswith("VALIDÉ"), r["issue"]
    v4 = documents(url, "v4")
    assert set(v4) == {f"critique_libraire:{jeu_v3['c1']}", f"critique_libraire:{c4}"}
    texte, _ = v4[f"critique_libraire:{jeu_v3['c1']}"]
    assert texte.split("\n", 1)[1] == "Un texte revu par son libraire."
    for sql in (HERITES, FRAGMENTS_HERITES):
        assert lire(url, sql, ("v4",)) == lire(url, sql, ("v2",))
    assert empreinte_corpus(url, "v3") == v3


# --------------------------------------------------------------------------- #
#  Le rapport et les sorties : ni texte de critique, ni nom de libraire
# --------------------------------------------------------------------------- #


def commande(url: str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "corpus.construire_version", *args],
        cwd=MODULE,
        capture_output=True,
        text=True,
        env={
            "PATH": "/usr/bin:/bin",
            "PYTHONPATH": str(MODULE / "src"),
            "DATABASE_URL": url,
        },
    )


def test_le_rapport_et_les_sorties_ne_portent_ni_texte_ni_nom(jeu_v3, tmp_path):
    url = jeu_v3["url"]
    interdits = [
        ESSAI,
        DEMO,
        "Librairie",
        TEXTE_ESSAI.strip()[:20],
        TEXTE_DEMO[:20],
        TEXTE_RETIRE[:20],
        "Plume",
        "Zorglub",
        "Mirb",
    ]
    rapports = tmp_path / "rapports"
    # Les listes du jeu, pas celles du dépôt : le test ne dépend pas de leur contenu.
    options = ["--config", str(CONFIG), "--dry-run", "--rapports", str(rapports)]
    options += ["--donnees", str(jeu_v3["donnees"])]
    ok = commande(url, *options)
    assert ok.returncode == 0, ok.stderr
    (rapport,) = rapports.glob("corpus_v3_dryrun_*.md")
    sorties = [ok.stdout, ok.stderr, rapport.read_text(encoding="utf-8")]

    # Le cas d'erreur aussi : un pseudonyme dans un texte arrête, sans le dire.
    publier(url, jeu_v3["demo"], 3, "Un conseil de Zorglub, lecteur assidu.")
    ko = commande(url, *options)
    assert ko.returncode == 1 and "pseudonymes" in ko.stderr, ko.stderr
    sorties += [ko.stdout, ko.stderr]
    for sortie in sorties:
        for interdit in interdits:
            assert interdit not in sortie, interdit


def test_la_commande_exige_sa_configuration(base):
    sortie = commande(base, "--dry-run")
    assert sortie.returncode != 0
    assert "--config" in sortie.stderr


# --------------------------------------------------------------------------- #
#  Le constructeur du v1 et la liste partagée des homonymes (P1, option b)
# --------------------------------------------------------------------------- #


def test_le_v1_ne_confronte_a_son_corpus_que_ses_propres_entrees(jeu):  # noqa: F811
    entree = ("critique_libraire:1", empreinte("Mirb"), "personnage")
    ecrire_listes(jeu["donnees"], homonymes=[*HOMONYMES, entree])
    r = charger(jeu, dry_run=True)
    assert r["issue"].endswith("ANNULÉ (aucune écriture validée)"), r["issue"]


@pytest.mark.parametrize(
    "entree",
    [
        ("ms_review:106", empreinte("Zorglub"), "personnage"),
        ("kitsu:99", empreinte("Mirb"), "provenance_kitsu"),
    ],
    ids=["ms_review_sans_le_nom", "kitsu_absent"],
)
def test_le_v1_refuse_une_entree_perimee_de_ses_sources(jeu, entree):  # noqa: F811
    ecrire_listes(jeu["donnees"], homonymes=[*HOMONYMES, entree])
    with pytest.raises(ErreurChargement, match="D5 — liste versionnée"):
        charger(jeu, dry_run=True)


def test_le_v2_accepte_une_entree_critique_libraire(jeu_v2):  # noqa: F811
    """P1 : la liste partagée, avec une entrée `critique_libraire:`, ne casse pas le
    constructeur du v2 — passage à blanc et construction."""
    entree = ("critique_libraire:1", empreinte("Mirb"), "personnage")
    ecrire_listes(jeu_v2["donnees"], homonymes=[*HOMONYMES, entree])
    r = batir(jeu_v2, dry_run=True)
    assert r["issue"].endswith("ANNULÉ (aucune écriture validée)"), r["issue"]
    assert r["pseudonymes"]["ecarts"] == {}
    assert batir(jeu_v2)["issue"].endswith("VALIDÉ")


# --------------------------------------------------------------------------- #
#  L'en-tête sur une ligne, quels que soient le nom, le titre et le tome (spec 03)
# --------------------------------------------------------------------------- #

#: Ce que la base n'interdit pas dans un nom affiché, un titre ou un libellé de tome.
BLANCS = {
    "saut de ligne": "\n",
    "retour chariot": "\r\n",
    "tabulation": "\t",
    "séparateur de ligne Unicode": " ",
    "espace insécable": " ",
    "espaces multiples": "   ",
}


def critique(titre="Serie Un", libraire=ESSAI, tome=None, texte="Un texte factice."):
    moment = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
    return (1, 1, titre, libraire, 7, None, tome, texte, moment, moment)


@pytest.mark.parametrize("blanc", BLANCS.values(), ids=BLANCS.keys())
@pytest.mark.parametrize("champ", ["libraire", "titre", "tome"])
def test_l_entete_tient_sur_une_ligne(champ, blanc):
    """Toute suite de blancs devient une espace, et les bords tombent : dans
    l'en-tête seulement."""
    valeurs = {"libraire": ESSAI, "titre": "Serie Un", "tome": "Tome 3"}
    valeurs[champ] = f"{blanc}{valeurs[champ].replace(' ', blanc)}{blanc}"
    c = charger_config(CONFIG)["critiques_libraires"]
    (doc,) = construire_version.documents_critiques([critique(**valeurs)], c)
    attendu = "Critique de libraire Librairie Essai — Manga Serie Un Tome 3 — note 7/10"
    assert doc["doc_text"].splitlines()[0] == attendu
    assert doc["doc_text"] == attendu + "\nUn texte factice."
    assert doc["hors_signature"][0] == attendu.replace("Librairie Essai", "")


def test_un_libelle_de_tome_fait_de_blancs_ne_parait_pas():
    c = charger_config(CONFIG)["critiques_libraires"]
    (doc,) = construire_version.documents_critiques([critique(tome=" \n\t")], c)
    assert doc["doc_text"].split("\n", 1)[0] == (
        "Critique de libraire Librairie Essai — Manga Serie Un — note 7/10"
    )


def test_le_texte_et_les_metadonnees_gardent_les_valeurs_de_la_base():
    """L'en-tête est normalisé ; le texte de la critique, les métadonnées et les
    champs du contrôle des pseudonymes gardent les valeurs de la base, à l'octet."""
    titre = "Serie\nUn "
    libraire = "Librairie Essai"
    tome = "\tTome\r\n3 "
    texte = "  Une lecture agréable, au dessin\tsoigné.\r\n\nLa suite.  \n"
    c = charger_config(CONFIG)["critiques_libraires"]
    (doc,) = construire_version.documents_critiques(
        [critique(titre=titre, libraire=libraire, tome=tome, texte=texte)], c
    )
    entete, reste = doc["doc_text"].split("\n", 1)
    assert entete == (
        "Critique de libraire Librairie Essai — Manga Serie Un Tome 3 — note 7/10"
    )
    assert reste == texte
    assert reste.encode() == texte.encode()
    meta = json.loads(doc["metadata_json"])
    assert (meta["title"], meta["libraire"], meta["tome"]) == (titre, libraire, tome)
    assert meta["texte_len"] == len(texte)
    assert (doc["title"], doc["libraire"], doc["texte"]) == (titre, libraire, texte)
    assert doc["hors_signature"][1] == titre
