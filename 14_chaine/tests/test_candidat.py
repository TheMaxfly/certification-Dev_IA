"""Le fichier de candidat : schéma fermé (21) ; suivi par git, identique à HEAD (20)."""

from __future__ import annotations

from pathlib import Path

import pytest
from conftest import CANDIDATS, DERIVE, RACINE, Factice

from chaine import candidat, environnement
from chaine.codes import Arret, Code
from chaine.environnement import Sortie

REFUS = CANDIDATS / "refus_bgem3_v2.toml"
REQUALIFICATION = CANDIDATS / "requalification_v2.toml"


def test_les_deux_candidats_reels_se_lisent():
    r = candidat.lire(REFUS)
    assert (r.nom, r.corpus, r.nouvel_encodage, r.encodage, r.mesure) == (
        "refus_bgem3_v2",
        "v2",
        True,
        None,
        7,
    )
    assert (r.modele, r.instance, r.encodage_en_service) == ("BAAI/bge-m3", "bge-m3", 3)
    q = candidat.lire(REQUALIFICATION)
    assert (q.nouvel_encodage, q.encodage, q.mesure, q.encodage_en_service) == (
        False,
        3,
        8,
        2,
    )
    assert q.reference_run == "a3b7f0e025e4476ea4b60e7d0498876b"
    assert r.regle == q.regle == "10_mesures_recherche/config/promotion_corpus_v2.toml"


def ecrire(tmp_path: Path, texte: str, nom: str = "refus_bgem3_v2") -> Path:
    chemin = tmp_path / f"{nom}.toml"
    chemin.write_text(texte, encoding="utf-8")
    return chemin


BASE = REFUS.read_text(encoding="utf-8")
EXISTANT = REQUALIFICATION.read_text(encoding="utf-8")

INVALIDES = {
    "clé inconnue à la racine": BASE + 'en_trop = "x"\n',
    "table inconnue": BASE + "[ailleurs]\ncle = 1\n",
    "clé inconnue dans une table": BASE.replace("numero = 7", "numero = 7\nk = 10"),
    "clé manquante": BASE.replace('motif = "', 'autre = "'),
    "table manquante": BASE.replace("[preproduction]\n", "[x]\n").replace(
        "encodage_en_service = 3", ""
    ),
    "type faux, nombre en texte": BASE.replace("numero = 7", 'numero = "7"'),
    "type faux, booléen pour un nombre": BASE.replace("numero = 7", "numero = true"),
    "type faux, nombre pour un booléen": BASE.replace("nouveau = true", "nouveau = 1"),
    "nouveau sans modèle": BASE.replace('modele = "BAAI/bge-m3"\n', ""),
    "nouveau avec un numéro": BASE.replace(
        "nouveau = true", "nouveau = true\nnumero = 4"
    ),
    "modèle et instance discordants": BASE.replace(
        'instance = "bge-m3"', 'instance = "embeddinggemma"'
    ),
    "révision mal formée": BASE.replace("5617a9f6", "zz17a9f6"),
    "existant avec un modèle": EXISTANT.replace(
        "numero = 3\n", 'numero = 3\nmodele = "BAAI/bge-m3"\n'
    ),
    "existant sans numéro": EXISTANT.replace("numero = 3\n", ""),
    "instance inconnue": EXISTANT.replace('"embeddinggemma"', '"autre"'),
    "run de référence mal formé": EXISTANT.replace("a3b7f0e025e4", "a3b7"),
    "corpus v1": BASE.replace('version = "v2"', 'version = "v1"'),
    "autre règle": BASE.replace("promotion_corpus_v2.toml", "autre.toml"),
    "TOML illisible": BASE + "[[[",
}


@pytest.mark.parametrize("texte", INVALIDES.values(), ids=INVALIDES.keys())
def test_un_candidat_hors_schema_rend_21(tmp_path: Path, texte: str):
    nom = "requalification_v2" if texte.startswith(EXISTANT[:40]) else "refus_bgem3_v2"
    with pytest.raises(Arret) as e:
        candidat.lire(ecrire(tmp_path, texte, nom))
    assert e.value.code == Code.CANDIDAT_INVALIDE


def test_le_nom_doit_etre_celui_du_fichier(tmp_path: Path):
    with pytest.raises(Arret) as e:
        candidat.lire(ecrire(tmp_path, BASE, "autre_nom"))
    assert e.value.code == Code.CANDIDAT_INVALIDE and "nom" in e.value.motif


def test_un_candidat_absent_rend_20(tmp_path: Path):
    with pytest.raises(Arret) as e:
        candidat.lire(tmp_path / "absent.toml")
    assert e.value.code == Code.PREREQUIS


def test_un_chemin_relatif_se_lit_depuis_la_racine_du_depot():
    assert candidat.resoudre("14_chaine/candidats/refus_bgem3_v2.toml") == REFUS
    assert candidat.resoudre(str(REFUS)) == REFUS


@pytest.mark.parametrize(
    "reponses, motif",
    [
        ({"git.suivi": Sortie(1), "git.inchange": Sortie(0)}, "suivi"),
        ({"git.suivi": Sortie(0), "git.inchange": Sortie(1)}, "diffère de HEAD"),
    ],
)
def test_un_candidat_non_suivi_ou_modifie_rend_20(reponses, motif):
    with pytest.raises(Arret) as e:
        environnement.suivi_et_inchange(Factice(dict(reponses)), REFUS)
    assert e.value.code == Code.PREREQUIS and motif in e.value.motif


# --------------------------------------------------------------------------- #
#  Les versions admises (P1) et la version dérivée (corpus v3, spec 04)
# --------------------------------------------------------------------------- #

CONSTRUCTION_V3 = "05_nettoyage_agregation_bdd/config/corpus_v3.toml"
REGLE_V3 = "10_mesures_recherche/config/promotion_corpus_v3.toml"
REGLE_V2 = "10_mesures_recherche/config/promotion_corpus_v2.toml"
QUESTIONS = "10_mesures_recherche/config/q.toml"


def test_une_version_derivee_se_lit(tmp_path: Path):
    d = candidat.lire(ecrire(tmp_path, DERIVE, "critiques_libraires_v3"))
    assert (d.corpus, d.corpus_parent, d.nouvelle_version, d.derivee) == (
        "v3",
        "v2",
        True,
        True,
    )
    assert (d.nouvel_encodage, d.encodage, d.encodage_parent) == (True, None, 3)
    assert (d.construction, d.regle) == (CONSTRUCTION_V3, REGLE_V3)
    assert not d.regle_par_defaut and d.demonstration is None
    avec = DERIVE.replace(
        f'fichier = "{REGLE_V3}"\n',
        f'fichier = "{REGLE_V3}"\ndemonstration = "{QUESTIONS}"\n',
    )
    lu = candidat.lire(ecrire(tmp_path, avec, "critiques_libraires_v3"))
    assert lu.demonstration == QUESTIONS


def test_les_candidats_du_v2_ne_sont_pas_des_versions_derivees():
    for chemin in (REFUS, REQUALIFICATION):
        c = candidat.lire(chemin)
        assert not c.derivee and c.regle_par_defaut
        assert (c.corpus_parent, c.encodage_parent, c.demonstration) == (None,) * 3


INCOHERENTS = {
    "nouvelle version sans parent": DERIVE.replace('parent = "v2"\n', ""),
    "parent autre que celui du fichier de construction": DERIVE.replace(
        'parent = "v2"', 'parent = "v1"'
    ),
    "parent de corpus sans nouvelle version": DERIVE.replace(
        "nouvelle_version = true", "nouvelle_version = false"
    ),
    "encodage parent sans nouvel encodage": DERIVE.replace(
        "nouveau = true", "nouveau = false\nnumero = 3"
    )
    .replace('modele = "google/embeddinggemma-300m"\n', "")
    .replace('revision = "57c266a740f537b4dc058e1b0cda161fd15afa75"\n', "")
    .replace('precision = "float32"\n', ""),
    "encodage parent d'un autre type": DERIVE.replace("parent = 3", 'parent = "3"'),
    "démonstration d'un autre type": DERIVE.replace(
        f'fichier = "{REGLE_V3}"\n', f'fichier = "{REGLE_V3}"\ndemonstration = 1\n'
    ),
}


@pytest.mark.parametrize("texte", INCOHERENTS.values(), ids=INCOHERENTS.keys())
def test_une_version_derivee_incoherente_rend_21(tmp_path: Path, texte: str):
    with pytest.raises(Arret) as e:
        candidat.lire(ecrire(tmp_path, texte, "critiques_libraires_v3"))
    assert e.value.code == Code.CANDIDAT_INVALIDE


def test_reconstruire_le_v2_comme_nouvelle_version_rend_21(tmp_path: Path):
    """Une nouvelle version déclare son parent ; le v2 n'en a pas (point 9)."""
    texte = BASE.replace("nouvelle_version = false", "nouvelle_version = true")
    with pytest.raises(Arret) as e:
        candidat.lire(ecrire(tmp_path, texte))
    assert e.value.code == Code.CANDIDAT_INVALIDE
    assert "déclare son parent" in e.value.motif


def depot_factice(tmp_path: Path, *, construction=True, regle: str | None = "v3"):
    """Un dépôt qui porte, ou non, les deux fichiers de la version v3 ; `regle` : le
    corpus que nomme la règle."""
    depot = tmp_path / "depot"
    if construction:
        f = depot / CONSTRUCTION_V3
        f.parent.mkdir(parents=True)
        f.write_text((RACINE / CONSTRUCTION_V3).read_text("utf-8"), "utf-8")
    if regle is not None:
        f = depot / REGLE_V3
        f.parent.mkdir(parents=True)
        f.write_text(
            (RACINE / REGLE_V3)
            .read_text("utf-8")
            .replace('corpus = "v3"', f'corpus = "{regle}"'),
            "utf-8",
        )
    return depot


@pytest.mark.parametrize(
    "fichiers, motif",
    [
        ({"construction": False}, "fichier de construction absent"),
        ({"regle": None}, "règle absente"),
        ({"regle": "v2"}, "ne porte pas sur le corpus v3"),
    ],
    ids=["construction absente", "règle absente", "règle d'un autre corpus"],
)
def test_une_version_sans_ses_deux_fichiers_rend_21(tmp_path: Path, fichiers, motif):
    depot = depot_factice(tmp_path, **fichiers)
    chemin = ecrire(tmp_path, DERIVE, "critiques_libraires_v3")
    with pytest.raises(Arret) as e:
        candidat.lire(chemin, depot)
    assert e.value.code == Code.CANDIDAT_INVALIDE and motif in e.value.motif
    assert candidat.lire(chemin, depot_factice(tmp_path / "complet")).corpus == "v3"


@pytest.mark.parametrize(
    "texte",
    [
        DERIVE.replace(REGLE_V3, REGLE_V2),
        DERIVE.replace('version = "v3"', 'version = "3"'),
        DERIVE.replace('version = "v3"', 'version = "v3/../v2"'),
    ],
    ids=["règle d'une autre version", "version sans v", "version en chemin"],
)
def test_une_version_mal_designee_rend_21(tmp_path: Path, texte: str):
    with pytest.raises(Arret) as e:
        candidat.lire(ecrire(tmp_path, texte, "critiques_libraires_v3"))
    assert e.value.code == Code.CANDIDAT_INVALIDE
