"""Le README du 15 (0.6.0) : un format accessible ; son tableau des déclencheurs dit
vrai (la clé `on:` de chaque workflow, les cibles du `Makefile`, les actions de
`livrer`, les hooks) ; les sections que citent les messages de `livrer` existent."""

from __future__ import annotations

import argparse
import re
from typing import Any, cast

import pytest
import yaml
from conftest import MODULE

from livraison import __main__ as principal

README = MODULE / "README.md"
TEXTE = README.read_text(encoding="utf-8")
RACINE = MODULE.parent
WORKFLOWS = RACINE / ".github" / "workflows"
# Les précisions d'un événement, au tableau : la branche, l'horaire, les étiquettes.
PRECISIONS = {"develop", "0 6 * * 1", "tags"}


def section(titre: str) -> str:
    debut = TEXTE.index(f"\n## {titre}\n")
    fin = TEXTE.find("\n## ", debut + 1)
    return TEXTE[debut : fin if fin != -1 else len(TEXTE)]


def lignes_du_tableau(texte: str) -> list[list[str]]:
    lignes = [ligne for ligne in texte.splitlines() if ligne.startswith("|")]
    return [[c.strip() for c in ligne.strip("|").split("|")] for ligne in lignes[2:]]


def sans_code(texte: str) -> str:
    texte = re.sub(r"```.*?```", "", texte, flags=re.S)
    return re.sub(r"`[^`\n]*`", "", texte)


# --------------------------------------------------------------------------- #
#  Un format accessible
# --------------------------------------------------------------------------- #


def test_les_titres_se_suivent_sans_saut_de_niveau():
    niveaux = [len(m.group(1)) for m in re.finditer(r"^(#+) ", sans_code(TEXTE), re.M)]
    assert niveaux[0] == 1 and niveaux.count(1) == 1
    for avant, apres in zip(niveaux, niveaux[1:], strict=False):
        assert apres <= avant + 1, (avant, apres)


def test_chaque_tableau_a_sa_ligne_d_en_tete():
    blocs = re.findall(r"(?:^\|.*\n)+", sans_code(TEXTE), re.M)
    assert len(blocs) >= 8
    for bloc in blocs:
        lignes = bloc.splitlines()
        assert len(lignes) >= 3, lignes[0]
        assert re.fullmatch(r"\|(\s*:?-{3,}:?\s*\|)+", lignes[1]), lignes[1]
        colonnes = lignes[0].count("|")
        assert all(ligne.count("|") >= colonnes for ligne in lignes), lignes[0]


def test_chaque_image_a_un_texte_alternatif():
    for alt in re.findall(r"!\[([^\]]*)\]\(", TEXTE):
        assert alt.strip(), "image sans texte alternatif"


def test_aucun_lien_nu_et_des_liens_qui_disent_ou_ils_menent():
    texte = sans_code(TEXTE)
    for libelle, _ in re.findall(r"\[([^\]]+)\]\(([^)]+)\)", texte):
        assert libelle.strip().lower() not in {"ici", "lien", "cliquez ici", "voir"}
    reste = re.sub(r"\[[^\]]+\]\([^)]+\)", "", texte)
    assert not re.search(r"https?://", reste), "lien nu"


def test_aucune_information_par_la_seule_couleur():
    assert not re.search(r"[\U0001F534-\U0001F7EB⭕✅❌]", TEXTE)


def test_les_liens_vers_les_journaux_menent_a_un_fichier():
    for cible in re.findall(r"\]\((journal/[^)]+)\)", TEXTE):
        assert (MODULE / cible).is_file(), cible


# --------------------------------------------------------------------------- #
#  Les déclencheurs, tels que configurés
# --------------------------------------------------------------------------- #


def declencheurs() -> list[list[str]]:
    lignes = lignes_du_tableau(section("Les déclencheurs"))
    assert [ligne[0] for ligne in lignes] == [str(n) for n in range(1, len(lignes) + 1)]
    return lignes


def on_de(fichier: str) -> dict[str, Any]:
    d = cast(dict[Any, Any], yaml.safe_load((WORKFLOWS / fichier).read_text("utf-8")))
    return cast(dict[str, Any], d.get("on", d.get(True)))  # YAML 1.1 : « on »


def evenements_du_tableau(fichier: str) -> set[str]:
    trouves: set[str] = set()
    for ligne in declencheurs():
        for parenthese in re.findall(rf"`{re.escape(fichier)}` \(([^)]*)\)", ligne[2]):
            trouves |= set(re.findall(r"`([^`]+)`", parenthese))
    return trouves


@pytest.mark.parametrize("fichier", sorted(p.name for p in WORKFLOWS.glob("*.yml")))
def test_chaque_workflow_et_ses_evenements_sont_au_tableau(fichier: str):
    assert set(on_de(fichier)) == evenements_du_tableau(fichier) - PRECISIONS


def test_les_precisions_sont_celles_des_workflows():
    assert on_de("verify.yml")["push"]["branches"] == ["develop"]
    assert [s["cron"] for s in on_de("indicatif.yml")["schedule"]] == ["0 6 * * 1"]
    assert on_de("images.yml")["push"] == {"tags": ["*"]}
    assert "inputs" in on_de("images.yml")["workflow_dispatch"]


def cibles_du_makefile() -> set[str]:
    texte = (RACINE / "Makefile").read_text(encoding="utf-8")
    return set(re.findall(r"^([a-z][a-z-]*):", texte, re.M))


def test_les_cibles_du_tableau_existent():
    cibles: set[str] = set()
    for ligne in declencheurs():
        for parenthese in re.findall(r"`Makefile` \(([^)]*)\)", ligne[2]):
            cibles |= set(re.findall(r"`([^`]+)`", parenthese))
    assert {
        "verify",
        "verify-poste",
        "verify-mutations",
        "livrer",
        "livrer-etat",
    } <= cibles
    assert cibles <= cibles_du_makefile(), cibles - cibles_du_makefile()


def test_chaque_action_de_livrer_est_au_tableau():
    sous = next(
        a
        for a in principal.analyseur()._actions  # noqa: SLF001 — la liste des actions
        if isinstance(a, argparse._SubParsersAction)  # noqa: SLF001
    )
    actions = set(cast(dict[str, Any], sous.choices))
    nommees: set[str] = set()
    for ligne in declencheurs():
        if "`livrer`" in ligne[2]:
            nommees |= set(re.findall(r"`([a-z]+)`", ligne[2].split(":", 1)[-1]))
    assert actions <= nommees, actions - nommees


def test_les_hooks_et_les_etapes_du_transfert_du_tableau_existent():
    texte = section("Les déclencheurs")
    hooks = set(re.findall(r"`\.githooks/([a-z-]+)`", texte))
    assert hooks == {"pre-commit", "pre-push"}
    for hook in hooks:
        assert (RACINE / ".githooks" / hook).is_file()
    script = (MODULE / "serveur" / "transferer.sh").read_text(encoding="utf-8")
    assert re.search(r"^ETAPES=\(.* journaux clone\)$", script, re.M)
    assert "`serveur/transferer.sh` (`journaux`, `clone`)" in texte


# --------------------------------------------------------------------------- #
#  Ce que citent les messages, et ce que le référentiel note
# --------------------------------------------------------------------------- #


def test_la_section_que_cite_la_relecture_existe():
    titre = "Quand la relecture arrête la publication"
    code = (MODULE / "src" / "livraison" / "relecture.py").read_text(encoding="utf-8")
    assert f"15_livraison/README.md, « {titre} »" in code
    assert f"\n### {titre}\n" in TEXTE


def test_le_tableau_de_c19_relie_chaque_critere_a_une_preuve():
    lignes = lignes_du_tableau(section("Ce que note le référentiel (C19)"))
    assert len(lignes) == 6
    assert all(ligne[0] and ligne[1] for ligne in lignes)


def test_le_readme_dit_ce_qui_n_a_pas_ete_joue():
    assert "## La première utilisation sur le serveur — écrite, non jouée" in TEXTE
    assert "La production en cours, au 8 décembre 2026, a été livrée par l'ancien" in (
        " ".join(TEXTE.split())
    )
