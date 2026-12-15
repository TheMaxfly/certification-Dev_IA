"""La commande `livrer` : les sous-commandes, les codes, les refus affichés ; et la
règle `livrer` du Makefile, lue par `make -n` (rien n'est lancé)."""

from __future__ import annotations

import subprocess  # nosec B404 — essai, commande fixe

import pytest
from conftest import E3, Poste
from outils_essai import DEPOT

from livraison import __main__ as principal
from livraison.codes import SENS, Code
from livraison.outils import Outils


def test_chaque_code_a_son_sens():
    assert set(SENS) == set(Code)


def test_construire(o: Outils, ecran):
    assert principal.principal(["construire"], o) == 0
    assert ecran[0].startswith("Construction à l'étiquette e4-livraison")
    assert (o.constructions / "e4-livraison.json").is_file()
    assert sum(ligne.startswith("| `") for ligne in ecran) == 3


def test_construire_a_blanc_hors_etiquette(o: Outils, poste: Poste, ecran):
    poste.branche, poste.head = "feature/livraison", None
    assert principal.principal(["construire", "--a-blanc"], o) == 0
    assert "refuserait" in ecran[0] and "référence lue : HEAD" in ecran[0]
    poste.head = "e4-livraison"
    poste.branche = "main"
    ecran.clear()
    assert principal.principal(["construire", "--a-blanc"], o) == 0
    assert ecran[0] == "À blanc — construction à l'étiquette e4-livraison."
    assert not any(c.argv[:2] == ("docker", "build") for c in poste.appels)


def test_un_refus_est_affiche_avec_son_code(o: Outils, poste: Poste, ecran):
    poste.statut_git = " M x\n"
    assert principal.principal(["construire"], o) == int(Code.PREREQUIS)
    assert ecran[-1].startswith("Refus — code 20 (PREREQUIS) : arbre non propre")


@pytest.mark.parametrize(
    "arguments",
    [
        ["deployer", "--cible", "production"],
        ["deployer", "--cible", "staging", "--a-blanc"],
        ["sante", "--cible", "production"],
        ["arreter", "--cible", "production"],
        ["etat"],
    ],
)
def test_les_sous_commandes(o: Outils, arguments):
    assert principal.principal(arguments, o) in (0, 1)


def test_retour(o: Outils, ecran):
    code = principal.principal(
        ["retour", "--cible", "production", "--vers", E3, "--motif", "essai"], o
    )
    assert code == int(Code.SANTE_ROUGE)


def test_une_cible_inconnue_est_refusee_par_l_analyseur(o: Outils):
    with pytest.raises(SystemExit):
        principal.principal(["deployer", "--cible", "serveur"], o)


# --------------------------------------------------------------------------- #
#  Le profil d'hôte (0.2.0) : résolu une fois, validé par cibles.lire
# --------------------------------------------------------------------------- #

REFUS_HOTE = "Refus — code 20 (PREREQUIS) : hôte 'nuage' : poste ou serveur seulement"


@pytest.mark.parametrize(
    "arguments",
    [
        ["deployer", "--cible", "production", "--a-blanc"],
        ["deployer", "--cible", "production"],
        ["sante", "--cible", "production"],
        ["arreter", "--cible", "production"],
        ["retour", "--cible", "production", "--vers", E3, "--motif", "essai"],
    ],
)
def test_3_un_hote_inconnu_par_l_option_ou_par_la_variable(
    o: Outils, poste: Poste, ecran, arguments
):
    assert principal.principal([*arguments, "--hote", "nuage"], o) == 20
    assert ecran[-1].startswith(REFUS_HOTE)
    ecran.clear()
    o.environ = {"LIVRER_HOTE": "nuage"}
    assert principal.principal(arguments, o) == 20
    assert ecran[-1].startswith(REFUS_HOTE)
    assert not [a for a in poste.argvs() if a[:2] == ("docker", "compose")]


def test_3_etat_suit_la_variable_et_prend_l_option(o: Outils, ecran):
    """0.2.1 : `etat` a l'option `--hote` (en 0.2.0, `argparse` la refusait) ; elle
    l'emporte sur la variable, et une valeur inconnue est refusée comme ailleurs."""
    o.environ = {"LIVRER_HOTE": "nuage"}
    assert principal.principal(["etat"], o) == 20
    assert ecran[-1].startswith(REFUS_HOTE)
    ecran.clear()
    assert principal.principal(["etat", "--hote", "serveur"], o) == 0
    assert not any(ligne.startswith("Refus") for ligne in ecran)
    o.environ = {}
    assert principal.principal(["etat", "--hote", "nuage"], o) == 20
    assert ecran[-1].startswith(REFUS_HOTE)


def a_blanc(o: Outils, ecran: list[str], *hote: str) -> str:
    ecran.clear()
    arguments = ["deployer", "--cible", "production", "--a-blanc", *hote]
    assert principal.principal(arguments, o) == 0
    return "\n".join(ecran)


def test_5_l_option_l_emporte_sur_la_variable_la_variable_sur_le_defaut(
    o: Outils, ecran
):
    assert "hôte poste)" in (texte := a_blanc(o, ecran))
    assert "compose.cpu.yml" not in texte
    o.environ = {"LIVRER_HOTE": "serveur"}
    texte = a_blanc(o, ecran)
    assert "hôte serveur)" in texte
    assert (
        "-f 11_api_modele/compose.cpu.yml -f 15_livraison/hotes/serveur.compose.yaml"
        " up -d --no-build --remove-orphans" in texte
    )
    texte = a_blanc(o, ecran, "--hote", "poste")
    assert "hôte poste)" in texte and "compose.cpu.yml" not in texte


# --------------------------------------------------------------------------- #
#  0.2.1 : HOTE du Makefile, aux seules actions qui ont l'option `--hote`
# --------------------------------------------------------------------------- #


def recette(*arguments: str) -> str:
    """La commande que lancerait `make`, sans rien lancer (`make -n`), sur une ligne."""
    s = subprocess.run(  # noqa: S603 — commande fixe, rien n'est exécuté
        ["make", "-n", "-s", *arguments],  # noqa: S607
        cwd=DEPOT,
        capture_output=True,
        text=True,
        check=True,
        env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"},
    )
    return " ".join(s.stdout.replace("\\\n", " ").split())


@pytest.mark.parametrize("action", ["deployer", "sante", "retour", "arreter", "etat"])
def test_le_makefile_passe_hote_aux_actions_qui_ont_l_option(action: str):
    texte = recette("livrer", f"ACTION={action}", "HOTE=serveur")
    assert f"livrer {action} --hote serveur" in texte
    assert "--hote" not in recette("livrer", f"ACTION={action}")


def test_le_makefile_ignore_hote_pour_construire():
    texte = recette("livrer", "ACTION=construire", "HOTE=serveur", "A_BLANC=1")
    assert "livrer construire" in texte and "--a-blanc" in texte
    assert "--hote" not in texte
    # Sans `--hote`, `construire` se lit : rien ne refuse avant la commande.
    assert principal.analyseur().parse_args(["construire", "--a-blanc"]).a_blanc


def test_livrer_etat_prend_hote():
    assert "livrer etat --hote serveur" in recette("livrer-etat", "HOTE=serveur")
    assert "--hote" not in recette("livrer-etat")


def test_le_makefile_ne_passe_etiquette_qu_a_sante():
    """Le workflow `images` pose `ETIQUETTE` dans l'environnement : `make` l'importe, et
    seule `sante` a l'option `--etiquette`."""
    texte = recette("livrer", "ACTION=sante", "CIBLE=staging", "ETIQUETTE=corpus-v3")
    assert 'livrer sante --cible staging --etiquette "corpus-v3"' in texte
    for action in ("construire", "relire", "publier", "tirer", "deployer", "retour"):
        assert "--etiquette" not in recette(
            "livrer", f"ACTION={action}", "ETIQUETTE=corpus-v3"
        ), action


# --------------------------------------------------------------------------- #
#  0.6.0 : REGISTRE, AMORCER, SECOURS et IMAGE du Makefile
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    ("variable", "action", "option"),
    [
        ("REGISTRE=1", "construire", ["--registre"]),
        ("AMORCER=1", "tirer", ["--amorcer"]),
        (
            "SECOURS=registre injoignable",
            "deployer",
            ["--secours", "registre injoignable"],
        ),
        ("IMAGE=api-modele:1.5.1", "relire", ["--image", "api-modele:1.5.1"]),
    ],
)
def test_le_makefile_passe_les_options_du_registre(
    variable: str, action: str, option: list[str]
):
    attendu = " ".join([option[0], *(f'"{v}"' for v in option[1:])])
    assert f"livrer {action}" in recette("livrer", f"ACTION={action}", variable)
    assert attendu in recette("livrer", f"ACTION={action}", variable)
    assert option[0] not in recette("livrer", f"ACTION={action}")
    # La commande ainsi formée se lit.
    cible = ["--cible", "staging"] if action == "deployer" else []
    assert principal.analyseur().parse_args([action, *cible, *option])


# --------------------------------------------------------------------------- #
#  0.7.0 : l'option `--swagger`, demandée à chaque geste
# --------------------------------------------------------------------------- #

OUVERTE = (
    "Documentation de l'API : ouverte (127.0.0.1:8010) — option --swagger demandée."
)
FERMEE = "Documentation de l'API : fermée — option --swagger non demandée."


@pytest.mark.parametrize(
    "arguments",
    [
        ["deployer", "--cible", "production"],
        ["deployer", "--cible", "staging", "--a-blanc"],
        ["sante", "--cible", "production"],
    ],
)
def test_swagger_sur_le_poste_refuse_avant_toute_action(
    o: Outils, poste: Poste, bouclage, ecran, arguments
):
    assert principal.principal([*arguments, "--swagger"], o) == 20
    assert len(ecran) == 1 and "make demo-direct" in ecran[0]
    assert poste.appels == [] and bouclage.demandes == []
    assert not o.journal.exists()


@pytest.mark.parametrize(
    "arguments",
    [
        ["retour", "--cible", "production", "--vers", E3, "--motif", "essai"],
        ["arreter", "--cible", "production"],
        ["etat"],
        ["tirer"],
        ["construire"],
    ],
)
def test_swagger_n_existe_que_pour_deployer_et_sante(o: Outils, poste, arguments):
    with pytest.raises(SystemExit):
        principal.principal([*arguments, "--swagger"], o)
    assert poste.appels == []


def test_swagger_l_a_blanc_dit_si_l_option_est_demandee(o: Outils, ecran):
    texte = a_blanc(o, ecran, "--hote", "serveur", "--swagger")
    assert OUVERTE in ecran and FERMEE not in ecran
    assert (
        "-f 15_livraison/hotes/serveur.compose.yaml"
        " -f 15_livraison/options/swagger.compose.yaml up -d" in texte
    )
    for hote in ("poste", "serveur"):
        texte = a_blanc(o, ecran, "--hote", hote)
        assert FERMEE in ecran and OUVERTE not in ecran
        assert "swagger.compose.yaml" not in texte


def test_swagger_aucune_variable_d_environnement_ne_l_ouvre(o: Outils, ecran):
    o.environ = {"LIVRER_HOTE": "serveur", "SWAGGER": "1", "LIVRER_SWAGGER": "1"}
    assert "swagger.compose.yaml" not in a_blanc(o, ecran)
    assert FERMEE in ecran


def make_n(*arguments: str, **environ: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 — commande fixe, rien n'est exécuté
        ["make", "-n", "-s", "livrer", "CIBLE=staging", "HOTE=serveur", *arguments],  # noqa: S607
        cwd=DEPOT,
        capture_output=True,
        text=True,
        check=False,
        env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", **environ},
    )


@pytest.mark.parametrize("action", ["deployer", "sante"])
def test_swagger_le_makefile_la_passe_sur_sa_seule_ligne_de_commande(action: str):
    """Exportée dans le terminal de `make`, la variable ne compte pas : `make` importe
    l'environnement, et l'ouverture se demande à chaque geste."""
    demandee = make_n(f"ACTION={action}", "SWAGGER=1")
    assert demandee.returncode == 0 and "--swagger" in demandee.stdout
    for environ in ({}, {"SWAGGER": "1"}):
        sans = make_n(f"ACTION={action}", **environ)
        assert sans.returncode == 0 and "--swagger" not in sans.stdout


@pytest.mark.parametrize("valeur", ["0", "oui", "1 2"])
def test_swagger_le_makefile_refuse_une_autre_valeur(valeur: str):
    """Ni ouverte par un `0`, ni laissée fermée en silence par un `oui`."""
    r = make_n("ACTION=deployer", f"SWAGGER={valeur}")
    assert r.returncode == 2 and "SWAGGER=1, ou rien" in r.stderr
