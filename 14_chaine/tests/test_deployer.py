"""Les gestes de Max (`promouvoir`, `revenir`, `etat`), avec des étapes factices."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from conftest import IMAGE, INFO_GEMMA, Monde, rejeu_rend

from chaine import deployer, environnement
from chaine.codes import Arret, Code
from chaine.environnement import Sortie

CLE = "cle-factice-de-l-application-0123456789abcdef"
RUN = "a" * 32


def journal_etat(*lignes: tuple[int, str, int, int | None, str | None]) -> Sortie:
    """La sortie de `journal_promotions etat` : des lignes (n°, décision, encodage,
    précédent, run) ; la dernière est la décision en service."""
    journal = [
        {
            "promotion_id": n,
            "decide_le": "2026-11-07 04:00:00+01",
            "decision": decision,
            "encodage_id": encodage,
            "encodage_precedent_id": precedent,
            "run_id": run,
            "decide_par": "Max",
            "derogation": False,
        }
        for n, decision, encodage, precedent, run in lignes
    ]
    en_service = {"promotion_id": lignes[-1][0], "encodage_id": lignes[-1][2]}
    return Sortie(0, json.dumps({"en_service": en_service, "journal": journal}))


#: Le journal de la préproduction : l'encodage 2, puis le 3 promu par-dessus.
JOURNAL_2_PUIS_3 = journal_etat(
    (1, "promu", 2, None, None), (2, "promu", 3, 2, "a3b7f0e025e4476ea4b60e7d0498876b")
)


@pytest.fixture
def max_(monde: Monde, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Monde:
    """Le monde de la promotion : rapport poussé, clé, copie du pgpass, API factice."""
    env = tmp_path / "env_11"
    env.write_text(f"API_MODELE_PROFIL_ACTIF=x\nAPI_MODELE_CLES='app:{CLE},autre:zz'\n")
    monkeypatch.setattr(deployer, "ENV_11", env)
    assert deployer.ENV_11 == env, "jamais le vrai .env du 11"
    monkeypatch.setattr(deployer, "JOURNAL", tmp_path / "journal.jsonl")
    pgpass = tmp_path / "pgpass_preprod"
    pgpass.write_text("")
    monde.environ[deployer.VARIABLE_PGPASS] = str(pgpass)
    monkeypatch.setattr(environnement, "RACINE_DEPOT", tmp_path)
    monde.outils.livraisons = tmp_path / "14_chaine" / "livraisons"
    livrer(monde, "promotion proposée", 3)
    monde.lanceur.reponses |= {
        "git.commit-fichier": Sortie(0, "c0ffee" + "1" * 34 + "\n"),
        "git.fichier-pousse": Sortie(0, "  origin/feature/chaine-livraison\n"),
        "10.journal.promouvoir": Sortie(
            0, json.dumps({"verdict": "promotion proposée"})
        ),
        "10.journal.revenir": Sortie(
            0, json.dumps({"apres": {"encodage_id": 2}}, indent=1)
        ),
        "09.instances.arret": Sortie(0),
        "09.instance.embeddinggemma": Sortie(0),
        "11.api.up": Sortie(0),
        "11.api.down": Sortie(0),
        "11.egalite": Sortie(0, "1 passed"),
        "docker.image": Sortie(0, f"{IMAGE}\n"),
        "10.executer.rejeu": rejeu_rend(True),
        "10.journal.etat": JOURNAL_2_PUIS_3,
    }
    monde.http.reponses = {
        "http://127.0.0.1:8011/v1/sante": (200, '{"statut": "ok"}'),
        "http://127.0.0.1:8011/v1/info": (200, json.dumps({"encodage_id": 3})),
        "http://127.0.0.1:8082/health": (200, ""),
        "http://127.0.0.1:8082/info": (200, json.dumps(INFO_GEMMA)),
    }
    return monde


def livrer(m: Monde, verdict: str, encodage: int, image: str = IMAGE) -> str:
    m.outils.livraisons.mkdir(parents=True, exist_ok=True)
    nom = "20261107T030000Z_requalification_v2"
    d = {
        "verdict": verdict,
        "encodage": encodage,
        "run": RUN,
        "image": image,
        "code": 0 if verdict == "promotion proposée" else 10,
    }
    (m.outils.livraisons / f"{nom}.json").write_text(json.dumps(d))
    (m.outils.livraisons / f"{nom}.md").write_text("# rapport\n")
    return nom


NOM = "20261107T030000Z_requalification_v2"
#: Un motif ordinaire, tel que Max l'écrit.
MOTIF_ESSAI = "Motif de l'essai, écrit par Max."


def livrer_arrete_a_7(m: Monde) -> None:
    """Un passage arrêté à l'étape 7 : le verdict de l'étape 6, mais ni code 0 ni
    image."""
    nom = livrer(m, "promotion proposée", 3)
    js = m.outils.livraisons / f"{nom}.json"
    d = json.loads(js.read_text())
    js.write_text(json.dumps(d | {"code": 80, "image": None}))


def test_la_promotion_suit_l_ordre_et_verifie_l_api(max_: Monde):
    code = deployer.promouvoir(
        NOM, "Chaîne, run x : règle D3 tenue.", max_.environ, max_.outils
    )
    assert code == Code.PROMOTION_PROPOSEE
    noms = [n for n in max_.lanceur.noms() if not n.startswith("git.")]
    assert noms == [
        "docker.pile",
        "docker.image",
        "10.journal.promouvoir",
        "09.instances.arret",
        "docker.image",
        "11.api.up",
        "11.api.down",
        "docker.image",
        "09.instance.embeddinggemma",
        "11.egalite",
        "09.instances.arret",
    ]
    journal = max_.lanceur.une("10.journal.promouvoir").argv
    motif = journal[journal.index("--motif") + 1]
    assert motif.startswith(
        "Chaîne, run x : règle D3 tenue. — rapport 14_chaine/livraisons/"
    )
    assert f"{NOM}.md (c0ffee1111" in motif
    assert journal[journal.index("--par") + 1] == "Max"
    assert journal[journal.index("--encodage") + 1] == "3"
    assert "--regle" not in journal, "la règle par défaut : rien à désigner"
    api = max_.lanceur.une("11.api.up")
    assert api.env["API_MODELE_DSN_CONTENEUR"].endswith("/apimanga_preprod")
    assert api.env["API_MODELE_PORT_PUBLIE"] == "8011"
    assert "-p" in api.argv and "api-modele-preprod" in api.argv
    envoyee = [
        h.get("X-API-Key") == CLE for u, h in max_.http.recues if u.endswith("/v1/info")
    ]
    assert envoyee == [True], "la clé factice est envoyée (jamais la vraie)"
    egalite = max_.lanceur.une("11.egalite")
    assert egalite.env["API_MODELE_EGALITE_DSN"].endswith("/apimanga_preprod")
    assert egalite.env["API_MODELE_EGALITE_EXIGEE"] == "1"
    assert deployer.VARIABLE_RUN_EGALITE not in egalite.env, "l'encodage 3 : son run"
    journal_execution = deployer.JOURNAL.read_text("utf-8")
    for texte in ("\n".join(max_.ecran), journal_execution):
        assert CLE not in texte, "la clé n'est jamais affichée ni écrite"
    for c in max_.lanceur.lancees:
        assert CLE not in " ".join(c.argv) + json.dumps(dict(c.env))


@pytest.mark.parametrize(
    "preparer, motif_attendu",
    [
        (lambda m: livrer(m, "refus proposé", 4), "verdict"),
        (
            lambda m: m.lanceur.reponses.update({"git.fichier-pousse": Sortie(0, "")}),
            "poussé",
        ),
        (lambda m: m.environ.pop(deployer.VARIABLE_PGPASS), "PREPROD_PGPASS_CONTENEUR"),
        (
            lambda m: m.lanceur.reponses.update(
                {"docker.pile": Sortie(0, "api-modele-api-1")}
            ),
            "pile",
        ),
        (lambda m: livrer(m, "promotion proposée", 3, "sha256:" + "cd" * 32), "image"),
        (lambda m: livrer(m, "promotion proposée", 4), "aucune vérification"),
        (lambda m: livrer_arrete_a_7(m), "pas allé au bout"),
        (lambda m: m.environ.update({"CHAINE_BASE": "apimanga"}), "production"),
    ],
    ids=[
        "refus",
        "non-pousse",
        "pgpass",
        "pile",
        "image",
        "encodage-4",
        "arret-etape-7",
        "production",
    ],
)
def test_la_promotion_refusee_n_ecrit_rien_au_journal(
    max_: Monde, preparer, motif_attendu
):
    preparer(max_)
    with pytest.raises(Arret) as e:
        deployer.promouvoir(NOM, MOTIF_ESSAI, max_.environ, max_.outils)
    assert e.value.code == Code.PREREQUIS and motif_attendu in e.value.motif
    assert "10.journal.promouvoir" not in max_.lanceur.noms()


@pytest.mark.parametrize(
    "motif",
    [
        "",
        "  ",
        "…",
        "<le motif de Max>",
        "Promu, parce que <…>",
        "motif",
        "a b c d e f g h i",
    ],
    ids=["vide", "blancs", "ellipse", "gabarit", "chevron", "court", "court-espace"],
)
@pytest.mark.parametrize("geste", ["promouvoir", "revenir"])
def test_un_motif_vide_d_exemple_ou_trop_court_est_refuse(
    max_: Monde, geste: str, motif: str
):
    """Dette 16 (spec 06) : refusé avant toute commande, aux deux gestes."""
    with pytest.raises(Arret) as e:
        if geste == "promouvoir":
            deployer.promouvoir(NOM, motif, max_.environ, max_.outils)
        else:
            deployer.revenir(motif, max_.environ, max_.outils)
    assert e.value.code == Code.PREREQUIS and "motif" in e.value.motif
    assert max_.lanceur.lancees == []


def test_un_motif_ordinaire_passe_le_controle():
    assert deployer.exiger_motif("  abcde fghij  ") == "abcde fghij"
    assert deployer.exiger_motif(MOTIF_ESSAI) == MOTIF_ESSAI
    with pytest.raises(Arret):
        deployer.exiger_motif("abcde fghi")


def test_un_rapport_absent_est_refuse(max_: Monde):
    with pytest.raises(Arret):
        deployer.promouvoir(
            "20990101T000000Z_absent", MOTIF_ESSAI, max_.environ, max_.outils
        )


def test_une_promotion_refusee_par_le_module_10_rend_20(max_: Monde):
    max_.lanceur.reponses["10.journal.promouvoir"] = Sortie(1, "", "DecisionRefusee")
    with pytest.raises(Arret) as e:
        deployer.promouvoir(NOM, MOTIF_ESSAI, max_.environ, max_.outils)
    assert e.value.code == Code.PREREQUIS


def test_un_info_qui_ne_designe_pas_l_encodage_rend_80_et_arrete_l_api(max_: Monde):
    max_.http.reponses["http://127.0.0.1:8011/v1/info"] = (200, '{"encodage_id": 2}')
    with pytest.raises(Arret) as e:
        deployer.promouvoir(NOM, MOTIF_ESSAI, max_.environ, max_.outils)
    assert e.value.code == Code.PACKAGING
    assert max_.lanceur.noms()[-1] == "11.api.down", "l'API est arrêtée quand même"


def test_une_api_qui_ne_se_leve_pas_rend_80(max_: Monde):
    max_.lanceur.reponses["11.api.up"] = Sortie(1, "", "erreur")
    with pytest.raises(Arret) as e:
        deployer.promouvoir(NOM, MOTIF_ESSAI, max_.environ, max_.outils)
    assert e.value.code == Code.PACKAGING


def test_une_api_muette_rend_80_apres_le_delai(max_: Monde):
    del max_.http.reponses["http://127.0.0.1:8011/v1/sante"]
    with pytest.raises(Arret) as e:
        deployer.promouvoir(NOM, MOTIF_ESSAI, max_.environ, max_.outils)
    assert e.value.code == Code.PACKAGING and "ne répond pas" in e.value.motif


def test_une_verification_non_tenue_rend_70(max_: Monde):
    max_.lanceur.reponses["11.egalite"] = Sortie(1, "1 failed", "AssertionError")
    with pytest.raises(Arret) as e:
        deployer.promouvoir(NOM, MOTIF_ESSAI, max_.environ, max_.outils)
    assert e.value.code == Code.MESURE
    assert max_.lanceur.noms()[-1] == "09.instances.arret"


def test_le_retour_arriere_verifie_l_encodage_2_par_le_rejeu(max_: Monde):
    max_.http.reponses["http://127.0.0.1:8011/v1/info"] = (200, '{"encodage_id": 2}')
    code = deployer.revenir(
        "Retour arrière réel en préproduction.", max_.environ, max_.outils
    )
    assert code == Code.PROMOTION_PROPOSEE
    revenir = max_.lanceur.une("10.journal.revenir").argv
    assert (
        revenir[revenir.index("--motif") + 1] == "Retour arrière réel en préproduction."
    )
    rejeu = max_.lanceur.une("10.executer.rejeu").argv
    assert "28aa0e60e8014b078bf48f5c7c2ce78a" in rejeu[rejeu.index("--rejeu-de") + 1]
    assert rejeu[rejeu.index("--encodage") + 1] == "2"
    assert "11.egalite" not in max_.lanceur.noms()
    assert (
        json.loads(deployer.JOURNAL.read_text("utf-8").splitlines()[-1])["geste"]
        == "revenir"
    )


def test_un_retour_arriere_refuse_par_le_module_10_rend_20(max_: Monde):
    max_.lanceur.reponses["10.journal.revenir"] = Sortie(1, "", "DecisionRefusee")
    with pytest.raises(Arret) as e:
        deployer.revenir(MOTIF_ESSAI, max_.environ, max_.outils)
    assert e.value.code == Code.PREREQUIS


def test_un_rejeu_non_identique_apres_le_retour_rend_70(max_: Monde):
    max_.http.reponses["http://127.0.0.1:8011/v1/info"] = (200, '{"encodage_id": 2}')
    max_.lanceur.reponses["10.executer.rejeu"] = rejeu_rend(False)
    with pytest.raises(Arret) as e:
        deployer.revenir(MOTIF_ESSAI, max_.environ, max_.outils)
    assert e.value.code == Code.MESURE


def test_un_retour_vers_un_encodage_sans_verification_rend_20_sans_rien_ecrire(
    max_: Monde,
):
    """Point 12, correction d'un défaut : le retour arrière écrivait au journal et
    redéployait avant de constater qu'il ne savait pas vérifier l'encodage remis en
    service (70) ; il le constate désormais avant toute écriture (20)."""
    max_.lanceur.reponses["10.journal.etat"] = journal_etat(
        (1, "promu", 1, None, None), (2, "promu", 3, 1, "b" * 32)
    )
    with pytest.raises(Arret) as e:
        deployer.revenir(MOTIF_ESSAI, max_.environ, max_.outils)
    assert e.value.code == Code.PREREQUIS and "encodage 1" in e.value.motif
    assert "rien n'est écrit" in e.value.motif
    noms = max_.lanceur.noms()
    assert "10.journal.revenir" not in noms and "11.api.up" not in noms


def test_un_retour_sans_precedent_rend_20_sans_rien_ecrire(max_: Monde):
    max_.lanceur.reponses["10.journal.etat"] = journal_etat((1, "promu", 2, None, None))
    with pytest.raises(Arret) as e:
        deployer.revenir(MOTIF_ESSAI, max_.environ, max_.outils)
    assert e.value.code == Code.PREREQUIS and "précédent" in e.value.motif
    assert "10.journal.revenir" not in max_.lanceur.noms()


def test_un_retour_que_le_module_10_porte_ailleurs_rend_90(max_: Monde):
    max_.lanceur.reponses["10.journal.revenir"] = Sortie(
        0, '{"apres": {"encodage_id": 1}}'
    )
    with pytest.raises(Arret) as e:
        deployer.revenir(MOTIF_ESSAI, max_.environ, max_.outils)
    assert e.value.code == Code.INTERNE
    assert "11.api.up" not in max_.lanceur.noms()


def test_l_etat_montre_le_journal_avec_ses_motifs_et_les_livraisons(max_: Monde):
    journal = {
        "en_service": {"encodage_id": 3},
        "journal": [
            {
                "promotion_id": 3,
                "decide_le": "2026-11-07 04:00:00+01",
                "decision": "retour_arriere",
                "encodage_id": 2,
                "encodage_precedent_id": 3,
                "run_id": None,
                "decide_par": "Max",
                "derogation": False,
            }
        ],
    }
    max_.lanceur.reponses |= {
        "10.journal.etat": Sortie(0, json.dumps(journal, indent=1)),
        "psql.motifs": Sortie(0, "3\tRetour arrière réel, prévu.\n"),
    }
    assert deployer.etat(max_.environ, max_.outils) == Code.PROMOTION_PROPOSEE
    texte = "\n".join(max_.ecran)
    assert "encodage en service : 3" in texte
    assert "retour_arriere · encodage 2 (précédent 3)" in texte
    assert "Retour arrière réel, prévu." in texte
    assert f"{NOM}.json : promotion proposée" in texte


def test_un_etat_illisible_rend_20(max_: Monde):
    max_.lanceur.reponses["10.journal.etat"] = Sortie(1, "", "erreur")
    with pytest.raises(Arret):
        deployer.etat(max_.environ, max_.outils)


@pytest.mark.parametrize(
    "texte",
    [
        "API_MODELE_PROFIL_ACTIF=x\n",
        "API_MODELE_CLES=\n",
        "API_MODELE_CLES=sans_deux_points\n",
    ],
)
def test_une_cle_absente_rend_20(tmp_path: Path, texte: str):
    env = tmp_path / "env"
    env.write_text(texte)
    with pytest.raises(Arret) as e:
        deployer.cle_api(env)
    assert e.value.code == Code.PREREQUIS


def test_un_env_absent_rend_20(tmp_path: Path):
    with pytest.raises(Arret):
        deployer.cle_api(tmp_path / "absent")


def test_la_cle_se_lit_sous_ses_formes(tmp_path: Path):
    env = tmp_path / "env"
    env.write_text('export API_MODELE_CLES="app:secret1, b:secret2"\n')
    assert deployer.cle_api(env) == "secret1"


def test_l_api_de_preproduction_se_leve_sous_son_image_jamais_celle_de_production(
    max_: Monde,
):
    from chaine import etapes

    deployer.promouvoir(
        NOM, "Chaîne, run x : règle D3 tenue.", max_.environ, max_.outils
    )
    for nom in ("11.api.up", "11.api.down"):
        c = max_.lanceur.une(nom)
        assert str(etapes.COMPOSE_PREPROD) in c.argv, nom
        assert c.env[etapes.VARIABLE_IMAGE] == etapes.image_de_preproduction(), nom
    inspecter = max_.lanceur.une("docker.image")
    assert etapes.image_de_preproduction() in inspecter.argv
    assert etapes.image_de_l_api() not in inspecter.argv


def test_l_etat_ne_dit_pas_none_pour_un_encodage_sans_precedent(max_: Monde):
    journal = {
        "en_service": {"encodage_id": 3},
        "journal": [
            {
                "promotion_id": 1,
                "decide_le": "2026-10-10 00:03:29+02",
                "decision": "promu",
                "encodage_id": 2,
                "encodage_precedent_id": None,
                "run_id": None,
                "decide_par": "Max",
                "derogation": False,
            }
        ],
    }
    max_.lanceur.reponses |= {
        "10.journal.etat": Sortie(0, json.dumps(journal)),
        "psql.motifs": Sortie(0, "1\tReprise de la décision de Max.\n"),
    }
    deployer.etat(max_.environ, max_.outils)
    texte = "\n".join(max_.ecran)
    assert "promu · encodage 2 (précédent —) · run —" in texte
    assert "None" not in texte


@pytest.mark.parametrize("geste", ["promouvoir", "revenir"])
def test_sans_image_de_preproduction_rien_n_est_ecrit_au_journal(
    max_: Monde, geste: str
):
    max_.lanceur.reponses["docker.image"] = Sortie(1, "", "No such image")
    with pytest.raises(Arret) as e:
        if geste == "promouvoir":
            deployer.promouvoir(NOM, MOTIF_ESSAI, max_.environ, max_.outils)
        else:
            deployer.revenir(MOTIF_ESSAI, max_.environ, max_.outils)
    assert e.value.code == Code.PREREQUIS
    assert "est absente du poste" in e.value.motif
    assert f"10.journal.{geste}" not in max_.lanceur.noms()


# --------------------------------------------------------------------------- #
#  Une version dérivée (corpus v3, spec 04) : règle, vérification, P2, retour
# --------------------------------------------------------------------------- #

RUN_DERIVE = "b" * 32
REGLE_V3 = "10_mesures_recherche/config/promotion_corpus_v3.toml"
NOM_DERIVE = "20261210T030000Z_critiques_libraires_v3"


def livrer_derive(m: Monde, demonstration: dict | None = None) -> str:
    """Le rapport d'un passage dérivé allé au bout : encodage 4, mesure 8, règle du
    v3, instance EmbeddingGemma ; la démonstration si donnée."""
    derivee: dict = {"corpus_parent": "v2", "encodage_parent": 3}
    if demonstration is not None:
        derivee["demonstration"] = demonstration
    d = {
        "verdict": "promotion proposée",
        "encodage": 4,
        "run": RUN_DERIVE,
        "image": IMAGE,
        "code": 0,
        "candidat": {"nom": "critiques_libraires_v3", "corpus": "v3", "mesure": 8},
        "regle": {"fichier": REGLE_V3, "commit": "c" * 40, "date": "2026-12-10"},
        "etapes": [{"numero": 0, "details": {"instance": "embeddinggemma"}}],
        "version_derivee": derivee,
    }
    m.outils.livraisons.mkdir(parents=True, exist_ok=True)
    (m.outils.livraisons / f"{NOM_DERIVE}.json").write_text(json.dumps(d))
    (m.outils.livraisons / f"{NOM_DERIVE}.md").write_text("# rapport\n")
    return NOM_DERIVE


@pytest.fixture
def derive_(max_: Monde) -> Monde:
    livrer_derive(max_)
    max_.lanceur.reponses["09.instance.embeddinggemma.processeur"] = Sortie(0)
    max_.http.reponses["http://127.0.0.1:8011/v1/info"] = (200, '{"encodage_id": 4}')
    return max_


def test_la_promotion_d_un_derive_passe_sa_regle_rejoue_sa_mesure_et_joue_l_egalite(
    derive_: Monde,
):
    code = deployer.promouvoir(
        NOM_DERIVE, "Règle du v3 tenue.", derive_.environ, derive_.outils
    )
    assert code == Code.PROMOTION_PROPOSEE
    journal = derive_.lanceur.une("10.journal.promouvoir").argv
    assert journal[journal.index("--regle") + 1] == str(
        deployer.RACINE_DEPOT / REGLE_V3
    )
    assert journal[journal.index("--encodage") + 1] == "4"
    noms = derive_.lanceur.noms()
    assert "09.instance.embeddinggemma.processeur" in noms, "l'image processeur"
    assert "09.instance.embeddinggemma" not in noms
    assert noms[-4:] == [
        "09.instance.embeddinggemma.processeur",
        "10.executer.rejeu",
        "11.egalite",
        "09.instances.arret",
    ], "le rejeu puis l'égalité, sur la même instance"
    egalite = derive_.lanceur.une("11.egalite")
    assert egalite.env[deployer.VARIABLE_RUN_EGALITE] == RUN_DERIVE
    assert egalite.env["API_MODELE_EGALITE_DSN"].endswith(
        "modele_api@localhost:5432/apimanga_preprod"
    )
    assert egalite.env["API_MODELE_EGALITE_EXIGEE"] == "1"
    rejeu = derive_.lanceur.une("10.executer.rejeu").argv
    assert RUN_DERIVE in rejeu[rejeu.index("--rejeu-de") + 1]
    assert rejeu[rejeu.index("--encodage") + 1] == "4"
    assert rejeu[rejeu.index("mesures_recherche.executer") + 1] == "8"
    lever = derive_.lanceur.une("09.instance.embeddinggemma.processeur").argv
    assert str(deployer.COMPOSE_PROCESSEUR) in lever
    entree = json.loads(deployer.JOURNAL.read_text("utf-8").splitlines()[-1])
    assert "mention" not in entree and entree["tenue"] is True
    assert "égalité de l'API avec le banc sur ce run" in entree["verification"]
    assert not any("Non jouée" in ligne for ligne in derive_.ecran)


def test_un_rejeu_non_identique_d_un_derive_rend_70(derive_: Monde):
    derive_.lanceur.reponses["10.executer.rejeu"] = rejeu_rend(False)
    with pytest.raises(Arret) as e:
        deployer.promouvoir(NOM_DERIVE, MOTIF_ESSAI, derive_.environ, derive_.outils)
    assert e.value.code == Code.MESURE
    assert "11.egalite" not in derive_.lanceur.noms(), "pas d'égalité après un échec"


def test_une_egalite_non_tenue_d_un_derive_rend_70(derive_: Monde):
    derive_.lanceur.reponses["11.egalite"] = Sortie(1, "1 failed", "AssertionError")
    with pytest.raises(Arret) as e:
        deployer.promouvoir(NOM_DERIVE, MOTIF_ESSAI, derive_.environ, derive_.outils)
    assert e.value.code == Code.MESURE and "AssertionError" in e.value.sortie
    assert derive_.lanceur.noms()[-1] == "09.instances.arret"
    assert not deployer.JOURNAL.exists() or '"geste": "promouvoir"' not in (
        deployer.JOURNAL.read_text("utf-8")
    )


@pytest.mark.parametrize(
    "demonstration",
    [
        {"tenue": False, "tenues": 1, "sur": 2, "questions": []},
        {"tenue": False, "refus": "x"},
    ],
    ids=["non tenue", "refusée"],
)
def test_une_demonstration_non_tenue_refuse_la_promotion_sans_rien_ecrire(
    derive_: Monde, demonstration
):
    livrer_derive(derive_, demonstration)
    with pytest.raises(Arret) as e:
        deployer.promouvoir(NOM_DERIVE, MOTIF_ESSAI, derive_.environ, derive_.outils)
    assert e.value.code == Code.PREREQUIS and "démonstration" in e.value.motif
    assert "10.journal.promouvoir" not in derive_.lanceur.noms()


def test_une_demonstration_tenue_laisse_promouvoir(derive_: Monde):
    livrer_derive(derive_, {"tenue": True, "tenues": 2, "sur": 2, "questions": []})
    code = deployer.promouvoir(NOM_DERIVE, MOTIF_ESSAI, derive_.environ, derive_.outils)
    assert code == Code.PROMOTION_PROPOSEE


def test_le_retour_vers_un_derive_rejoue_la_mesure_de_son_rapport(derive_: Monde):
    derive_.lanceur.reponses |= {
        "10.journal.etat": journal_etat(
            (1, "promu", 3, 2, "a" * 32),
            (2, "promu", 4, 3, RUN_DERIVE),
            (3, "promu", 5, 4, "e" * 32),
        ),
        "10.journal.revenir": Sortie(0, '{"apres": {"encodage_id": 4}}'),
    }
    code = deployer.revenir("Retour au v3.", derive_.environ, derive_.outils)
    assert code == Code.PROMOTION_PROPOSEE
    noms = derive_.lanceur.noms()
    assert noms.index("10.journal.etat") < noms.index("10.journal.revenir")
    assert "09.instance.embeddinggemma.processeur" in noms
    rejeu = derive_.lanceur.une("10.executer.rejeu").argv
    assert RUN_DERIVE in rejeu[rejeu.index("--rejeu-de") + 1]
    egalite = derive_.lanceur.une("11.egalite")
    assert egalite.env[deployer.VARIABLE_RUN_EGALITE] == RUN_DERIVE


def test_verification_de_choisit_selon_l_encodage():
    d = json.loads(json.dumps({"encodage": 4, "run": RUN_DERIVE}))
    assert deployer.verification_de(3, None) is deployer.VERIFICATIONS[3]
    assert deployer.verification_de(4, None) is None
    assert deployer.verification_de(4, d) is None, "sans mesure ni instance"
    complet = d | {
        "candidat": {"mesure": 8},
        "etapes": [{"numero": 0, "details": {"instance": "embeddinggemma"}}],
    }
    simple = deployer.verification_de(4, complet)
    assert simple is not None and simple.nature == "rejeu"
    assert not simple.egalite and not simple.processeur, "pas une version dérivée"
    derive = deployer.verification_de(4, complet | {"version_derivee": {"x": 1}})
    assert derive is not None and derive.egalite and derive.processeur
    assert derive.run == RUN_DERIVE
    for encodage in (2, 3):
        assert not deployer.VERIFICATIONS[encodage].egalite
