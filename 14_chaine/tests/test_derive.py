"""Le passage d'une version dérivée (corpus v3, spec 04) : préalables, commandes des
étapes 1, 2, 3 et 6, équivalence en deux groupes, démonstration, rapport — sur les
sorties de l'essai jetable, avec le lanceur factice. Aucune base, aucun service."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from conftest import (
    CANDIDATS,
    DERIVE,
    IMAGE_PROCESSEUR,
    MIGRATIONS,
    RACINE,
    Monde,
    bilan_derive,
    construction_rend,
    demonstration_rend,
    groupes_rend,
    reponses_derivees,
    verdict_rend,
)
from test_executer import commandes_du_plan, ecarts_au_plan, lancer

from chaine import environnement, etapes
from chaine.codes import Code
from chaine.environnement import Sortie

NOM = "critiques_libraires_v3"
CONSTRUCTION = RACINE / "05_nettoyage_agregation_bdd/config/corpus_v3.toml"
REGLE = RACINE / "10_mesures_recherche/config/promotion_corpus_v3.toml"
QUESTIONS = "10_mesures_recherche/config/demonstration_exemple.toml"
#: Le modèle du parent, tel que le registre le dit (modèle, révision, précision, outil).
GEMMA = "\t".join(
    (
        "google/embeddinggemma-300m",
        "57c266a740f537b4dc058e1b0cda161fd15afa75",
        "float32",
        "1.9.4",
    )
)
AVEC_DEMONSTRATION = DERIVE.replace(
    'fichier = "10_mesures_recherche/config/promotion_corpus_v3.toml"\n',
    'fichier = "10_mesures_recherche/config/promotion_corpus_v3.toml"\n'
    f'demonstration = "{QUESTIONS}"\n',
)


@pytest.fixture
def derive(monde: Monde, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Un candidat de version dérivée, écrit dans un dépôt factice (les fichiers de sa
    version sont lus dans le vrai) ; toutes les commandes tenues."""
    monkeypatch.setattr(environnement, "RACINE_DEPOT", tmp_path)
    monde.lanceur.reponses |= reponses_derivees()
    monde.http.reponses = {
        "http://127.0.0.1:8082/info": (
            200,
            json.dumps(
                {
                    "model_id": "google/embeddinggemma-300m",
                    "model_sha": "57c266a740f537b4dc058e1b0cda161fd15afa75",
                    "model_dtype": "float32",
                    "version": "1.9.4",
                }
            ),
        )
    }

    def ecrire(texte: str = DERIVE) -> Path:
        chemin = tmp_path / f"{NOM}.toml"
        chemin.write_text(texte, "utf-8")
        return chemin

    return ecrire


def details(p, numero: int) -> dict:
    return next(r.details for r in p.resultats if r.numero == numero)


# --------------------------------------------------------------------------- #
#  Le passage complet
# --------------------------------------------------------------------------- #


def test_un_passage_derive_va_jusqu_a_la_regle_sans_jamais_promouvoir(
    monde: Monde, derive
):
    p = lancer(monde, derive())
    assert p.code == Code.REFUS_REGLE, [(r.numero, r.motif) for r in p.resultats]
    assert [r.statut for r in p.resultats][:7] == ["tenue"] * 6 + ["refus"]
    noms = monde.lanceur.noms()
    assert not any(n.startswith("10.journal") for n in noms), "jamais la promotion"
    assert "05.construire_v2" not in noms and "05.construire_v2.dry_run" not in noms


def test_une_promotion_proposee_construit_l_image_et_s_arrete(monde: Monde, derive):
    monde.lanceur.reponses["10.promotion"] = verdict_rend("promotion proposée", 31, 21)
    p = lancer(monde, derive())
    assert p.code == Code.PROMOTION_PROPOSEE
    assert not any(n.startswith("10.journal") for n in monde.lanceur.noms())


# --------------------------------------------------------------------------- #
#  Les commandes des étapes 1, 2, 3 et 6, argument pour argument
# --------------------------------------------------------------------------- #


def test_les_commandes_d_une_version_derivee(monde: Monde, derive):
    lancer(monde, derive(AVEC_DEMONSTRATION))
    travail = Path(monde.lanceur.une("09.encodage").argv[-3]).parent
    uv = ("uv", "run", "--locked", "--no-env-file", "python", "-m")
    attendu = {
        "05.construire_version.dry_run": (
            *uv,
            "corpus.construire_version",
            "--config",
            str(CONSTRUCTION),
            "--dry-run",
            "--rapports",
            str(travail),
        ),
        "05.construire_version": (
            *uv,
            "corpus.construire_version",
            "--config",
            str(CONSTRUCTION),
            "--rapports",
            str(travail),
        ),
        "09.encodage": (
            *uv,
            "service_embedding.encodage",
            "embeddinggemma",
            "--corpus",
            "v3",
            "--sortie",
            str(travail / "encodage.json"),
            "--parent",
            "3",
        ),
        "10.promotion": (
            *uv,
            "mesures_recherche.promotion",
            "--run",
            "f" * 32,
            "--sortie",
            str(travail / "verdict.json"),
            "--regle",
            str(REGLE),
        ),
        "10.demonstration": (
            *uv,
            "mesures_recherche.demonstration",
            "--encodage",
            "4",
            "--questions",
            str(RACINE / QUESTIONS),
            "--sortie",
            str(travail / "demonstration.json"),
        ),
    }
    for nom, argv in attendu.items():
        assert tuple(monde.lanceur.une(nom).argv) == argv, nom
    assert monde.lanceur.une("psql.empreintes.v2"), "le parent face à la référence"


# --------------------------------------------------------------------------- #
#  Les préalables (étape 0)
# --------------------------------------------------------------------------- #


def test_le_passage_a_blanc_montre_les_commandes_du_passage_reel_derive(
    monde: Monde, derive
):
    """Dette 14 (spec 06) : à blanc, la version dérivée montre ses préalables, sa
    construction (`construire_version`), sa règle désignée et sa démonstration —
    les commandes mêmes du passage réel, dans l'ordre ; hors du plan, seules les
    lectures de `HORS_PLAN`."""
    monde.lanceur.reponses["10.promotion"] = verdict_rend("promotion proposée", 31, 21)
    p = lancer(monde, derive(AVEC_DEMONSTRATION))
    assert p.code == Code.PROMOTION_PROPOSEE
    plan = commandes_du_plan(monde, p)
    noms = [c.nom for c in plan]
    for attendu in (
        "psql.migrations",
        "psql.parent",
        "docker.instance",
        "05.construire_version.dry_run",
        "05.construire_version",
        "10.promotion",
        "10.demonstration",
    ):
        assert attendu in noms, attendu
    assert "--regle" in plan[noms.index("10.promotion")].argv
    assert ecarts_au_plan(plan, monde.lanceur.lancees) == ([], [])


def test_une_migration_absente_rend_20_en_la_nommant(monde: Monde, derive):
    sans = [m for m in MIGRATIONS if m not in ("030", "031")]
    monde.lanceur.reponses["psql.migrations"] = Sortie(0, "\n".join(sans) + "\n")
    p = lancer(monde, derive())
    assert p.code == Code.PREREQUIS and p.resultats[-1].numero == 0
    assert "030, 031" in p.resultats[-1].motif
    assert not any(n.startswith(("05.", "09.")) for n in monde.lanceur.noms())


def test_un_candidat_du_v2_passe_sans_la_030_ni_la_031(monde: Monde):
    """Point 6 : les migrations ne sont exigées que d'une version dérivée."""
    sans = [m for m in MIGRATIONS if m not in ("030", "031")]
    monde.lanceur.reponses["psql.migrations"] = Sortie(0, "\n".join(sans) + "\n")
    p = lancer(monde, CANDIDATS / "refus_bgem3_v2.toml")
    assert p.code == Code.REFUS_REGLE
    assert "psql.migrations" not in monde.lanceur.noms()


@pytest.mark.parametrize(
    "ligne, motif",
    [
        (f"2\tv2\tt\t{GEMMA}\n", "absent du registre"),
        (f"3\tv2\tf\t{GEMMA}\n", "non terminé"),
        (f"3\tv1\tt\t{GEMMA}\n", "corpus v1"),
    ],
    ids=["inconnu", "non terminé", "d'un autre corpus"],
)
def test_un_encodage_parent_mal_choisi_rend_20(monde: Monde, derive, ligne, motif):
    monde.lanceur.reponses["psql.parent"] = Sortie(0, ligne)
    p = lancer(monde, derive())
    assert p.code == Code.PREREQUIS and p.resultats[-1].numero == 0
    assert motif in p.resultats[-1].motif
    assert not any(n.startswith(("05.", "09.")) for n in monde.lanceur.noms())


def test_une_instance_d_un_autre_modele_que_le_parent_rend_20(monde: Monde, derive):
    monde.lanceur.reponses["psql.parent"] = Sortie(
        0,
        "3\tv2\tt\tgoogle/embeddinggemma-300m\t" + "0" * 40 + "\tfloat32\t1.9.4\n",
    )
    p = lancer(monde, derive())
    assert p.code == Code.PREREQUIS and p.resultats[-1].numero == 0
    assert "encodage parent 3" in p.resultats[-1].motif


@pytest.mark.parametrize(
    "sortie",
    [
        Sortie(
            0,
            "ghcr.io/huggingface/text-embeddings-inference:86-1.9.4@sha256:"
            + "b" * 64
            + "\n",
        ),
        Sortie(1, "", "Error: No such object: tei-embeddinggemma"),
    ],
    ids=["image de la carte", "conteneur introuvable"],
)
def test_l_instance_hors_de_l_image_processeur_rend_20(monde: Monde, derive, sortie):
    monde.lanceur.reponses["docker.instance"] = sortie
    p = lancer(monde, derive())
    assert p.code == Code.PREREQUIS and p.resultats[-1].numero == 0
    assert "image processeur" in p.resultats[-1].motif
    assert IMAGE_PROCESSEUR in p.resultats[-1].motif


def test_les_prealables_d_une_version_derivee_sont_au_rapport(monde: Monde, derive):
    p = lancer(monde, derive())
    d = details(p, 0)["version_derivee"]
    assert d == {
        "corpus_parent": "v2",
        "encodage_parent": 3,
        "migrations": len(MIGRATIONS),
        "image_instance": IMAGE_PROCESSEUR,
    }


# --------------------------------------------------------------------------- #
#  Les étapes 1 à 4
# --------------------------------------------------------------------------- #


def test_l_etape_1_juge_les_empreintes_du_parent(monde: Monde, derive):
    monde.lanceur.reponses["psql.empreintes.v2"] = Sortie(
        0, "docs\t1\tx\nfragments\t1\ty\n"
    )
    monde.lanceur.reponses["psql.empreintes.v3"] = Sortie(0, "")
    p = lancer(monde, derive())
    assert p.code == Code.DONNEES and p.resultats[-1].numero == 1
    assert "corpus v2" in p.resultats[-1].motif


def test_l_etape_1_rapporte_ce_que_la_version_ajoute(monde: Monde, derive):
    p = lancer(monde, derive())
    blanc = details(p, 1)["reconstruction_a_blanc"]
    assert blanc["critiques_publiees"] == 2
    assert blanc["documents_ajoutes"]["critique_libraire"] == 2


@pytest.mark.parametrize("cle", ["docs retirés", "docs modifiés", "fragments retirés"])
def test_une_version_qui_touche_a_son_heritage_rend_30(monde: Monde, derive, cle):
    ecritures = {cle: {"ms_review": 1}}
    monde.lanceur.reponses["05.construire_version.dry_run"] = construction_rend(
        True, ecritures
    )
    p = lancer(monde, derive())
    assert p.code == Code.DONNEES and p.resultats[-1].numero == 1
    assert cle in p.resultats[-1].motif


def test_un_dry_run_qui_valide_au_lieu_d_annuler_rend_30(monde: Monde, derive):
    monde.lanceur.reponses["05.construire_version.dry_run"] = construction_rend(False)
    p = lancer(monde, derive())
    assert p.code == Code.DONNEES and p.resultats[-1].numero == 1


def test_une_construction_qui_annule_au_lieu_de_valider_rend_40(monde: Monde, derive):
    monde.lanceur.reponses["05.construire_version"] = construction_rend(True)
    p = lancer(monde, derive())
    assert p.code == Code.CONSTRUCTION and p.resultats[-1].numero == 2


def test_un_bilan_d_un_autre_parent_rend_50(monde: Monde, derive):
    monde.lanceur.reponses["09.encodage"] = bilan_derive(parent=2)
    p = lancer(monde, derive())
    assert p.code == Code.ENCODAGE and p.resultats[-1].numero == 3
    assert "parent 2" in p.resultats[-1].motif


def test_des_comptes_incoherents_rendent_50(monde: Monde, derive):
    monde.lanceur.reponses["09.encodage"] = bilan_derive(repris=9)
    p = lancer(monde, derive())
    assert p.code == Code.ENCODAGE and p.resultats[-1].numero == 3


def test_un_encodage_relance_reste_refuse(monde: Monde, derive):
    monde.lanceur.reponses["09.encodage"] = bilan_derive(cree=False)
    p = lancer(monde, derive())
    assert p.code == Code.ENCODAGE and p.resultats[-1].numero == 3


def test_le_rapport_dit_les_vecteurs_repris_et_encodes(monde: Monde, derive):
    p = lancer(monde, derive())
    assert details(p, 3)["vecteurs_repris"] == 10
    js = json.loads(
        (monde.outils.livraisons / f"{p.nom_livraison}.json").read_text("utf-8")
    )
    v = js["version_derivee"]
    assert (v["vecteurs_repris"], v["vecteurs_encodes"]) == (10, 3)
    md = (monde.outils.livraisons / f"{p.nom_livraison}.md").read_text("utf-8")
    assert "10 repris, 3 encodés" in md


def test_un_ajout_en_echec_arrete_meme_si_les_repris_sont_equivalents(
    monde: Monde, derive
):
    monde.lanceur.reponses["09.equivalence.comparer"] = groupes_rend("echec")
    p = lancer(monde, derive())
    assert p.code == Code.TEST_MODELE and p.resultats[-1].numero == 4


def test_une_sortie_derivee_sans_ses_groupes_rend_90(monde: Monde, derive):
    monde.lanceur.reponses["09.equivalence.comparer"] = groupes_rend(avec_groupes=False)
    p = lancer(monde, derive())
    assert p.code == Code.INTERNE and p.resultats[-1].numero == 4
    assert "sortie sans ses deux groupes" in p.resultats[-1].motif, "refus nommé"


def test_les_deux_groupes_sont_au_rapport(monde: Monde, derive):
    p = lancer(monde, derive())
    g = details(p, 4)["groupes"]
    assert (g["ajouts"]["n"], g["repris"]["n"]) == (3, 10)
    md = (monde.outils.livraisons / f"{p.nom_livraison}.md").read_text("utf-8")
    assert "mesure de la cohabitation" in md


# --------------------------------------------------------------------------- #
#  L'étape 6 : la règle du candidat, la démonstration
# --------------------------------------------------------------------------- #


def test_un_refus_de_juger_rend_11(monde: Monde, derive):
    monde.lanceur.reponses["10.promotion"] = Sortie(
        1, "", "VerdictRefuse: la règle porte sur le corpus v3"
    )
    p = lancer(monde, derive())
    assert p.code == Code.PAS_DE_VERDICT


def test_sans_demonstration_declaree_la_chaine_ne_la_joue_pas(monde: Monde, derive):
    p = lancer(monde, derive())
    assert "10.demonstration" not in monde.lanceur.noms()
    assert "demonstration" not in p.derivee
    md = (monde.outils.livraisons / f"{p.nom_livraison}.md").read_text("utf-8")
    assert "| Démonstration | non déclarée par le candidat |" in md


@pytest.mark.parametrize(
    "sortie, tenue",
    [
        (demonstration_rend((True, True)), True),
        (demonstration_rend((True, False)), False),
        (
            Sortie(1, "", "Traceback\nDemonstrationRefusee: question 2 : texte absent"),
            False,
        ),
    ],
    ids=["tenue", "non tenue", "refus nommé"],
)
def test_la_demonstration_est_au_rapport_sans_changer_le_code(
    monde: Monde, derive, sortie, tenue
):
    monde.lanceur.reponses["10.demonstration"] = sortie
    p = lancer(monde, derive(AVEC_DEMONSTRATION))
    assert p.code == Code.REFUS_REGLE, "la règle seule décide du code"
    # L'étape refusée par la règle ne garde pas ses détails : la démonstration est
    # dans ce que le rapport dit de la version dérivée.
    d = p.derivee["demonstration"]
    assert d["tenue"] is tenue
    if sortie.code:
        assert d["refus"] == "DemonstrationRefusee: question 2 : texte absent"
    else:
        assert [q["rang"] for q in d["questions"]] == [1, 2]
        assert all(set(q) == {"rang", "document", "tenue"} for q in d["questions"])


def test_le_rapport_d_un_derive_ne_porte_ni_pseudonyme_ni_texte(monde: Monde, derive):
    p = lancer(monde, derive(AVEC_DEMONSTRATION))
    for suffixe in (".md", ".json"):
        texte = (monde.outils.livraisons / f"{p.nom_livraison}{suffixe}").read_text(
            "utf-8"
        )
        assert "Zorglub" not in texte and "Mlle Factice" not in texte
        assert "question factice" not in texte
        assert "critique_libraire:1" in texte, "la clé du document, pas son texte"


def test_lire_demonstration_ne_garde_que_rang_document_tenue():
    r = etapes.lire_demonstration(demonstration_rend((True,)))
    assert r == {
        "tenue": True,
        "tenues": 1,
        "sur": 1,
        "questions": [{"rang": 1, "document": "critique_libraire:1", "tenue": True}],
    }
