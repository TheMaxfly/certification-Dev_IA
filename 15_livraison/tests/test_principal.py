"""La commande `livrer` : les sous-commandes, les codes, les refus affichés."""

from __future__ import annotations

import pytest
from conftest import E3, Poste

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


def test_3_etat_suit_la_variable_sans_option(o: Outils, ecran):
    o.environ = {"LIVRER_HOTE": "nuage"}
    assert principal.principal(["etat"], o) == 20
    assert ecran[-1].startswith(REFUS_HOTE)
    with pytest.raises(SystemExit):
        principal.principal(["etat", "--hote", "serveur"], o)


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
