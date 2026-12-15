"""L'équivalence d'un encodage dérivé, en deux groupes (corpus v3, spec 04), sur base
jetable et service simulé.

Le parent : un encodage ordinaire du `v2` par la doublure. La version `v3` : le
contenu du parent recopié sous d'autres identifiants, un fragment de même clé et de
même rang au texte changé, deux critiques de libraire. Les AJOUTS sont tous les
fragments non repris, sans tirage ni filtre ; les REPRIS, l'échantillon habituel, tiré
parmi les autres. Un pseudonyme dans un ajout : admis s'il est un homonyme admis de ce
document (liste factice) ou la signature du libraire de ce document ; sinon, refus
nommé par le document et l'empreinte. Noms factices ; aucune base réelle, aucun
service réel.
"""

from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import sys
from dataclasses import dataclass
from pathlib import Path

import psycopg
import pytest
from conftest import harnais
from test_encodage import doublure  # noqa: F401 — la fixture du service simulé
from test_equivalence import tourner

from service_embedding import equivalence
from service_embedding.client import ClientService
from service_embedding.encodage import encoder_corpus

RACINE_DEPOT = Path(__file__).resolve().parents[2]
CONFIG = equivalence.charger_config()
#: Un membre factice.
MEMBRE = "Zorglub"
EMPREINTE = hashlib.sha256(MEMBRE.encode("utf-8")).hexdigest()[:16]
ENTETE = "Critique de libraire {libraire} — Manga {titre}{tome} — note {note}/10{label}"

#: Le parent : (chunk_id, doc_key, rang, texte).
PARENT = [
    (401, "ms_review:1", 0, "Une critique enthousiaste du premier tome."),
    (402, "ms_review:1", 1, "Le dessin reste inégal, mais le rythme tient."),
    (403, "kitsu:2", 0, "A young pirate sets sail to find a treasure."),
    (404, "kitsu:3", 0, "Un synopsis d'avant la correction."),
]
#: La version : le parent recopié sous d'autres identifiants, sauf `kitsu:3` (même
#: clé, même rang, texte changé).
HERITES = [
    (501, "ms_review:1", 0, "Une critique enthousiaste du premier tome."),
    (502, "ms_review:1", 1, "Le dessin reste inégal, mais le rythme tient."),
    (503, "kitsu:2", 0, "A young pirate sets sail to find a treasure."),
    (504, "kitsu:3", 0, "Un synopsis d'après la correction."),
]
REPRIS = {501, 502, 503}
#: Les critiques de libraire : un fragment chacune, 511 et 512.
CRITIQUES = {1: 511, 2: 512}
AJOUTS = {504, 511, 512}
NEUVES = {
    1: ("Librairie Essai", "Une critique de libraire, toute neuve."),
    2: ("Librairie Démo", "Une autre critique de libraire."),
}


def condense(texte: str) -> str:
    return hashlib.sha1(texte.encode("utf-8")).hexdigest()  # nosec B324 — contenu


def critique(libraire: str, corps: str) -> str:
    """Le document d'une critique, comme la construction le pose : l'en-tête, sur une
    ligne, puis le texte."""
    return (
        ENTETE.format(
            libraire=" ".join(libraire.split()),
            titre="Essai",
            tome="",
            note=8,
            label="",
        )
        + "\n"
        + corps
    )


def inserer(cx, corpus: str, docs: dict[str, tuple[str, dict | None]], fragments):
    """Une version : ses documents, puis ses fragments, à leur place dans le
    document."""
    cx.execute(
        "INSERT INTO bench.corpus (corpus_id, regle, chunking_id)"
        " SELECT %s, 'essai', chunking_id FROM bench.chunking_strategies"
        " WHERE name = 'char_1200_overlap_200'",
        (corpus,),
    )
    for doc_key, (texte, meta) in docs.items():
        cx.execute(
            "INSERT INTO bench.corpus_docs (corpus_id, doc_key, source, doc_text,"
            " metadata_json) VALUES (%s, %s, %s, %s, %s)",
            (
                corpus,
                doc_key,
                doc_key.split(":")[0],
                texte,
                json.dumps(meta, ensure_ascii=False) if meta else None,
            ),
        )
    for chunk_id, doc_key, rang, texte in fragments:
        debut = docs[doc_key][0].index(texte)
        cx.execute(
            "INSERT INTO bench.corpus_chunks (corpus_id, chunk_id, doc_key,"
            " chunk_index, chunk_text, char_start, char_end, chunk_hash)"
            " VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
            (
                corpus,
                chunk_id,
                doc_key,
                rang,
                texte,
                debut,
                debut + len(texte),
                condense(texte),
            ),
        )


def documents(fragments) -> dict[str, tuple[str, None]]:
    """Le texte d'un document hérité : ses fragments, joints par une espace."""
    return {
        k: (" ".join(t for _, d, _, t in fragments if d == k), None)
        for _, k, _, _ in fragments
    }


@dataclass
class Derive:
    dsn: str
    client: ClientService
    parent: int
    encodage: int
    config: dict
    homonymes: Path
    configs: Path
    dossier: Path

    def exporter(self) -> dict:
        chemin = equivalence.exporter(
            self.dsn,
            self.encodage,
            self.config,
            self.dossier,
            homonymes=self.homonymes,
            configs=self.configs,
        )
        return json.loads(chemin.read_text(encoding="utf-8"))


@pytest.fixture
def monter(base, doublure, tmp_path):  # noqa: F811
    """`monter({n: (libraire, corps)}, admis=[doc_key…])` : le parent encodé, la
    version dérivée encodée, la liste factice des homonymes admis (le membre factice,
    pour les documents donnés), la forme de l'en-tête dans un fichier de construction
    factice."""

    def faire(critiques: dict[int, tuple[str, str]], admis=()) -> Derive:
        instance, client, service = doublure("bge-m3")
        docs_version = documents(HERITES)
        fragments_version = list(HERITES)
        for n, (libraire, corps) in critiques.items():
            texte = critique(libraire, corps)
            cle = f"critique_libraire:{n}"
            docs_version[cle] = (texte, {"libraire": libraire, "critique_id": n})
            fragments_version.append((CRITIQUES[n], cle, 0, texte))
        with psycopg.connect(base) as cx:
            cx.execute(
                "INSERT INTO manga.ms_reviews_all (review_id, review_author)"
                " VALUES (1, %s)",
                (MEMBRE,),
            )
            inserer(cx, "v2", documents(PARENT), PARENT)
            inserer(cx, "v3", docs_version, fragments_version)
        parent = encoder_corpus(instance, client, service, base, corpus_id="v2")
        derive = encoder_corpus(
            instance,
            client,
            service,
            base,
            corpus_id="v3",
            encodage_parent=parent["encodage_id"],
        )
        homonymes = tmp_path / "homonymes.csv"
        homonymes.write_text(
            "doc_key,empreinte_pseudo,motif\n"
            + "".join(f"{k},{EMPREINTE},personnage\n" for k in admis),
            encoding="utf-8",
        )
        configs = tmp_path / "configs"
        configs.mkdir()
        (configs / "corpus_v3.toml").write_text(
            f'[critiques_libraires]\nentete = "{ENTETE}"\n', encoding="utf-8"
        )
        config = copy.deepcopy(CONFIG)
        # Une tranche de trois : l'échantillon des repris les prend tous.
        config["echantillon"] |= {"tranches": 1, "par_tranche": 3, "graine": 7}
        return Derive(
            base,
            client,
            parent["encodage_id"],
            derive["encodage_id"],
            config,
            homonymes,
            configs,
            tmp_path / "export",
        )

    return faire


# --------------------------------------------------------------------------- #
#  Les deux groupes
# --------------------------------------------------------------------------- #


def test_tous_les_ajouts_et_seulement_eux_sont_dans_le_premier_groupe(monter):
    d = monter(NEUVES)
    export = d.exporter()
    assert [a["chunk_id"] for a in export["ajouts"]] == sorted(AJOUTS)
    assert export["parent"] == {
        "encodage_id": d.parent,
        "corpus_id": "v2",
        "ajouts": 3,
        "ajouts_porteurs_d_un_homonyme_admis": 0,
        "ajouts_porteurs_de_la_signature": 0,
    }


def test_l_echantillon_des_repris_est_tire_parmi_les_seuls_repris(monter):
    d = monter(NEUVES)
    # Trois tirés parmi les trois repris : les mêmes à chaque graine. Tirés parmi
    # les six fragments, ils ne le seraient pas.
    for graine in range(1, 11):
        d.config["echantillon"]["graine"] = graine
        export = d.exporter()
        assert {f["chunk_id"] for f in export["echantillon"]} == REPRIS, graine


def test_un_fragment_de_meme_cle_au_texte_change_est_un_ajout(monter):
    d = monter(NEUVES)
    assert 504 in {a["chunk_id"] for a in d.exporter()["ajouts"]}


def test_un_service_identique_est_equivalent_dans_les_deux_groupes(monter):
    d = monter(NEUVES)
    r = equivalence.comparer(d.client, d.exporter(), d.config)
    assert r["verdict"] == "equivalent" and r["n"] == 6
    assert r["groupes"]["ajouts"]["n"] == 3 and r["groupes"]["repris"]["n"] == 3
    assert r["groupes"]["ajouts"]["verdict"] == "equivalent"
    assert r["groupes"]["repris"]["mesure"] == equivalence.COHABITATION
    assert r["parent"] == {"encodage_id": d.parent, "corpus_id": "v2"}
    assert r["sous_equivalent"] == []


@pytest.mark.parametrize("cos, attendu", [(0.995, "a_surveiller"), (0.9, "echec")])
def test_le_verdict_d_ensemble_est_le_plus_bas_des_deux(monter, cos, attendu):
    d = monter(NEUVES)
    export = d.exporter()
    a = export["ajouts"]
    a[0]["vecteur"] = tourner(a[0]["vecteur"], a[1]["vecteur"], cos)
    r = equivalence.comparer(d.client, export, d.config)
    assert r["groupes"]["repris"]["verdict"] == "equivalent"
    assert r["groupes"]["ajouts"]["verdict"] == attendu
    assert r["verdict"] == attendu
    assert r["cos_min"] == pytest.approx(cos, abs=1e-6)
    assert [(x["chunk_id"], x["groupe"]) for x in r["sous_equivalent"]] == [
        (a[0]["chunk_id"], "ajouts")
    ]


def test_un_ajout_en_echec_fait_rendre_1_a_la_commande(monter, monkeypatch, capsys):
    d = monter(NEUVES)
    export = d.exporter()
    a = export["ajouts"]
    a[0]["vecteur"] = tourner(a[0]["vecteur"], a[1]["vecteur"], 0.9)
    chemin = equivalence.chemin_export(d.config, d.encodage, d.dossier)
    chemin.write_text(json.dumps(export), encoding="utf-8")
    monkeypatch.setenv(equivalence.VARIABLE_DOSSIER, str(d.dossier))
    monkeypatch.setattr(equivalence, "charger_config", lambda: d.config)
    monkeypatch.setattr(equivalence, "client_de", lambda _: d.client)
    assert equivalence.main(["comparer", "--encodage", str(d.encodage)]) == 1
    r = json.loads(capsys.readouterr().out)
    assert r["verdict"] == "echec"
    assert r["groupes"]["repris"]["verdict"] == "equivalent"


# --------------------------------------------------------------------------- #
#  L'encodage ordinaire : rien ne change
# --------------------------------------------------------------------------- #


def test_l_export_ordinaire_garde_ses_quatre_cles_et_son_tirage(monter):
    d = monter(NEUVES)
    chemin = equivalence.exporter(d.dsn, d.parent, d.config, d.dossier)
    export = json.loads(chemin.read_text(encoding="utf-8"))
    with psycopg.connect(d.dsn) as cx:
        e, ech = equivalence.echantillon(cx, d.parent, d.config)
    assert sorted(export) == [
        "config_empreinte",
        "echantillon",
        "encodage",
        "exporte_le",
    ]
    assert export["echantillon"] == json.loads(json.dumps(ech, default=str))
    assert export["encodage"] == json.loads(json.dumps(e, default=str))


def test_la_sortie_ordinaire_garde_ses_neuf_cles(monter):
    d = monter(NEUVES)
    chemin = equivalence.exporter(d.dsn, d.parent, d.config, d.dossier)
    export = json.loads(chemin.read_text(encoding="utf-8"))
    ech = export["echantillon"]
    ech[0]["vecteur"] = tourner(ech[0]["vecteur"], ech[1]["vecteur"], 0.995)
    r = equivalence.comparer(d.client, export, d.config)
    assert sorted(r) == sorted(
        [
            "encodage_id",
            "corpus_id",
            "n",
            "cos_min",
            "cos_mediane",
            "par_tranche",
            "sous_equivalent",
            "verdict",
            "seuils",
        ]
    )
    assert [sorted(x) for x in r["sous_equivalent"]] == [
        ["chunk_id", "cos", "longueur"]
    ]


def test_l_export_ordinaire_passe_sur_une_base_sans_la_031(
    conteneur,
    doublure,  # noqa: F811
    tmp_path,
):
    instance, client, service = doublure("bge-m3")
    with harnais.base_vide(conteneur) as dsn:
        harnais.migrer(dsn, "030")
        with psycopg.connect(dsn) as cx:
            inserer(cx, "v2", documents(PARENT), PARENT)
        eid = encoder_corpus(instance, client, service, dsn, corpus_id="v2")[
            "encodage_id"
        ]
        config = copy.deepcopy(CONFIG)
        config["echantillon"] |= {"tranches": 1, "par_tranche": 3, "graine": 7}
        chemin = equivalence.exporter(dsn, eid, config, tmp_path)
    export = json.loads(chemin.read_text(encoding="utf-8"))
    assert sorted(export) == [
        "config_empreinte",
        "echantillon",
        "encodage",
        "exporte_le",
    ]


# --------------------------------------------------------------------------- #
#  Les pseudonymes d'un ajout
# --------------------------------------------------------------------------- #


def test_un_homonyme_admis_dans_un_ajout_entre_dans_le_groupe(monter):
    d = monter(
        {1: ("Librairie Essai", f"Le héros {MEMBRE} revient."), 2: NEUVES[2]},
        admis=["critique_libraire:1"],
    )
    export = d.exporter()
    assert [a["chunk_id"] for a in export["ajouts"]] == sorted(AJOUTS)
    assert export["parent"]["ajouts_porteurs_d_un_homonyme_admis"] == 1
    assert export["parent"]["ajouts_porteurs_de_la_signature"] == 0
    r = equivalence.comparer(d.client, export, d.config)
    assert r["groupes"]["ajouts"]["n"] == 3
    assert r["groupes"]["ajouts"]["porteurs_d_un_homonyme_admis"] == 1


def test_un_pseudonyme_non_admis_refuse_l_export_sans_le_nommer(monter):
    d = monter({1: ("Librairie Essai", f"Merci à {MEMBRE}."), 2: NEUVES[2]})
    with pytest.raises(equivalence.AjoutRefuse) as refus:
        d.exporter()
    message = str(refus.value)
    assert "ajout critique_libraire:1 (fragment 511)" in message
    assert EMPREINTE in message
    assert MEMBRE.lower() not in message.lower()
    assert not d.dossier.exists()


def test_un_homonyme_admis_d_un_autre_document_ne_vaut_pas_ici(monter):
    d = monter(
        {1: ("Librairie Essai", f"Merci à {MEMBRE}."), 2: NEUVES[2]},
        admis=["critique_libraire:2"],
    )
    with pytest.raises(equivalence.AjoutRefuse, match="critique_libraire:1"):
        d.exporter()


def test_la_signature_du_libraire_est_admise_pour_son_document(monter):
    d = monter({1: (f"Librairie  {MEMBRE}", "Une critique signée."), 2: NEUVES[2]})
    export = d.exporter()
    assert [a["chunk_id"] for a in export["ajouts"]] == sorted(AJOUTS)
    assert export["parent"]["ajouts_porteurs_de_la_signature"] == 1
    assert export["parent"]["ajouts_porteurs_d_un_homonyme_admis"] == 0


def test_un_autre_document_portant_ce_nom_n_en_beneficie_pas(monter):
    d = monter(
        {
            1: (f"Librairie {MEMBRE}", "Une critique signée."),
            2: ("Librairie Démo", f"Comme le dit la Librairie {MEMBRE}."),
        }
    )
    with pytest.raises(equivalence.AjoutRefuse, match="critique_libraire:2"):
        d.exporter()


def test_le_nom_du_libraire_dans_le_corps_n_est_pas_une_signature(monter):
    d = monter({1: (f"Librairie {MEMBRE}", f"Signé : {MEMBRE}."), 2: NEUVES[2]})
    with pytest.raises(equivalence.AjoutRefuse, match="critique_libraire:1"):
        d.exporter()


def test_le_refus_d_un_ajout_rend_2_par_la_commande(monter, monkeypatch, capsys):
    d = monter({1: ("Librairie Essai", f"Merci à {MEMBRE}."), 2: NEUVES[2]})
    monkeypatch.setenv("DATABASE_URL", d.dsn)
    monkeypatch.setenv(equivalence.VARIABLE_DOSSIER, str(d.dossier))
    monkeypatch.setattr(equivalence, "FICHIER_HOMONYMES", d.homonymes)
    monkeypatch.setattr(equivalence, "CONFIGS_CORPUS", d.configs)
    assert equivalence.main(["exporter", "--encodage", str(d.encodage)]) == 2
    sortie = capsys.readouterr()
    assert sortie.err.startswith("refus : ajout critique_libraire:1")
    assert MEMBRE.lower() not in (sortie.out + sortie.err).lower()
    assert not d.dossier.exists()


@pytest.mark.parametrize(
    "doc, libraire, entete, attendu",
    [
        ("Critique de libraire Le Nom — Manga X", "Le  Nom", ENTETE, (21, 27)),
        ("Critique de libraire Le Nom — Manga X", "Autre", ENTETE, None),
        ("Critique de libraire Le Nom — Manga X", None, ENTETE, None),
        ("Critique de libraire Le Nom — Manga X", "Le Nom", None, None),
        ("Le Nom — Manga X", "Le Nom", "{titre} {libraire}", None),
        ("Le Nom — Manga X", "Le Nom", "Sans signature", None),
    ],
)
def test_la_place_de_la_signature(doc, libraire, entete, attendu):
    assert equivalence.place_de_la_signature(doc, libraire, entete) == attendu


# --------------------------------------------------------------------------- #
#  Ce que l'équivalence lit ailleurs : la liste unique, la forme de l'en-tête
# --------------------------------------------------------------------------- #


def methode_du_05():
    """`corpus/pseudonymes.py` du module 05, par son chemin (le test seul le charge)."""
    nom = "pseudonymes_du_corpus_v2"
    if nom in sys.modules:
        return sys.modules[nom]
    spec = importlib.util.spec_from_file_location(
        nom, RACINE_DEPOT / "05_nettoyage_agregation_bdd/src/corpus/pseudonymes.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[nom] = module
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("nom", [MEMBRE, "Mlle Factice", "Éloïse-Ünïcode", "a.b"])
def test_l_empreinte_et_le_motif_sont_ceux_du_module_05(nom):
    m = methode_du_05()
    assert equivalence.empreinte(nom) == m.empreinte(nom)
    assert equivalence.motif(nom).pattern == m.motif(nom).pattern
    assert equivalence.motif(nom).flags == m.motif(nom).flags


def test_la_liste_lue_est_la_liste_versionnee_unique():
    chemin = RACINE_DEPOT / "database/donnees/corpus_homonymes_admis.csv"
    assert equivalence.FICHIER_HOMONYMES == chemin
    m = methode_du_05()
    attendus = m.lire_liste(chemin, "motif", m.MOTIFS_HOMONYMIE)
    couples = equivalence.homonymes_admis(chemin)
    assert couples and couples == {(e.doc_key, e.empreinte) for e in attendus}


def test_une_liste_d_un_autre_en_tete_est_refusee(tmp_path):
    chemin = tmp_path / "homonymes.csv"
    chemin.write_text("doc_key,empreinte\n", encoding="utf-8")
    with pytest.raises(equivalence.AjoutRefuse, match="en-tête"):
        equivalence.homonymes_admis(chemin)
    with pytest.raises(equivalence.AjoutRefuse, match="introuvable"):
        equivalence.homonymes_admis(tmp_path / "absente.csv")


def test_la_forme_de_l_entete_est_lue_dans_le_fichier_de_construction():
    forme = equivalence.forme_de_l_entete("v3", equivalence.CONFIGS_CORPUS)
    assert forme is not None and forme.startswith("Critique de libraire {libraire}")
    assert equivalence.forme_de_l_entete("v2", equivalence.CONFIGS_CORPUS) is None
    assert equivalence.forme_de_l_entete("v9", equivalence.CONFIGS_CORPUS) is None
