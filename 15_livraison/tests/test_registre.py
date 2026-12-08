"""Le registre des images (0.6.0) : construire pour lui, relire, publier, tirer, et la
provenance exigée au déploiement. Tout sur doubles : aucun appel au registre, aucune
commande réelle (`conftest.Poste.lire_registre` rend les formes relevées le
2026-12-08 : présente, « not found », 403 à la demande de jeton, hôte injoignable)."""

from __future__ import annotations

import pytest
from conftest import E4, GHCR, Poste, empreinte_de, pyproject

from livraison import __main__ as principal
from livraison import deployer, images, registre
from livraison.codes import Arret, Code
from livraison.depot import Etiquette
from livraison.outils import Commande, Outils, Sortie
from livraison.sources import ETIQUETTE_IMAGE

REFS = ["api-modele:1.5.0", "api-catalogue:0.7.0", "application-conseiller:0.9.1"]
ETIQ = Etiquette(E4, "a" * 40)


def ghcr(ref: str) -> str:
    return f"{GHCR}/{ref}"


def au_workflow(poste: Poste) -> None:
    """L'exécuteur de GitHub : tête détachée à l'étiquette, aucune image locale."""
    poste.branche = ""
    poste.images = {}


def avec_sonde(poste: Poste) -> None:
    poste.fichiers[E4]["13_monitorage/compose.yaml"] = (
        "services:\n  sonde:\n    image: monitorage-sonde:0.5.0\n"
    )
    poste.fichiers[E4]["13_monitorage/pyproject.toml"] = pyproject("0.5.0")


def publiee(o: Outils, poste: Poste, ref: str, chiffre: str, sources: str = "") -> str:
    """Une version au registre, qui porte l'empreinte des sources de l'étiquette (ou
    celle donnée)."""
    image = next(i for i in images.images_de(o, E4) if i.ref == ref)
    d = empreinte_de(chiffre)
    poste.registre[ghcr(ref)] = d
    poste.etiquettes_registre[d] = {
        ETIQUETTE_IMAGE: sources or registre.sources_de(o, E4, image)
    }
    return d


def constructions(poste: Poste) -> list[tuple[str, ...]]:
    return [a for a in poste.argvs() if a[:2] == ("docker", "build")]


def poussees(poste: Poste) -> list[str]:
    return [a[2] for a in poste.argvs() if a[:2] == ("docker", "push")]


def etiquetages(poste: Poste) -> list[tuple[str, str]]:
    return [(a[2], a[3]) for a in poste.argvs() if a[:2] == ("docker", "tag")]


# --- La lecture du registre -------------------------------------------------------


def test_lire_presente_absente_refusee_erreur(o: Outils, poste: Poste):
    d = empreinte_de("7")
    poste.registre[ghcr("x:1")] = d
    assert registre.lire(o, ghcr("x:1")) == registre.Lecture(registre.PRESENTE, d)
    assert registre.lire(o, ghcr("y:1")).etat == registre.ABSENTE
    poste.registre_panne = "refus"
    lu = registre.lire(o, ghcr("x:1"))
    assert lu.etat == registre.REFUSEE and "403" in lu.detail
    poste.registre_panne = "erreur"
    assert registre.lire(o, ghcr("x:1")).etat == registre.ERREUR


def test_lire_sans_identifiant_passe_un_dossier_de_configuration(
    o: Outils, poste: Poste
):
    poste.registre[ghcr("x:1")] = empreinte_de("7")
    assert registre.lire(o, ghcr("x:1"), configuration="/vide").etat == "refusée"
    (appel,) = [c for c in poste.appels if c.nom.endswith(".anonyme")]
    assert appel.env == {"DOCKER_CONFIG": "/vide"}
    poste.public = True
    assert registre.lire(o, ghcr("x:1"), configuration="/vide").etat == "présente"


@pytest.mark.parametrize(
    ("sortie", "etat"),
    [
        (Sortie(0, '{"digest": "pas une empreinte"}'), registre.ERREUR),
        (Sortie(0, "illisible"), registre.ERREUR),
        (Sortie(1, stderr="ERROR: unauthorized: authentication required"), "refusée"),
        (Sortie(1, stderr="denied: permission_denied"), registre.REFUSEE),
        (Sortie(1, stderr=""), registre.ERREUR),
        (Sortie(1, "ERROR: ghcr.io/themaxfly/x:1: not found\n"), registre.ABSENTE),
    ],
)
def test_lire_classe_chaque_reponse(sortie: Sortie, etat: str):
    o = Outils(lanceur=lambda _c: sortie, http=lambda _u: (0, ""))
    assert registre.lire(o, ghcr("x:1")).etat == etat


# --- construire --registre --------------------------------------------------------


def test_absentes_construites_sans_attestation_avec_leurs_sources(
    o: Outils, poste: Poste, ecran: list[str]
):
    au_workflow(poste)
    assert principal.principal(["construire", "--registre"], o) == Code.OK
    assert len(constructions(poste)) == 3
    assert all("--provenance=false" in a for a in constructions(poste))
    notes = images.lire_notes(o, E4)
    assert {r: n["statut"] for r, n in notes.items()} == dict.fromkeys(
        REFS, "construite"
    )
    for i in images.images_de(o, E4):
        attendue = registre.sources_de(o, E4, i)
        assert notes[i.ref]["sources"] == attendue
        assert poste.etiquettes[i.ref][ETIQUETTE_IMAGE] == attendue
        assert poste.etiquettes[i.ref]["org.opencontainers.image.revision"] == "a" * 40
    assert "| `api-modele` | 1.5.0 | `—` |" in "\n".join(ecran)


def test_presente_et_egale_rien_n_est_construit(o: Outils, poste: Poste):
    au_workflow(poste)
    for k, ref in enumerate(REFS):
        publiee(o, poste, ref, str(k + 1))
    assert principal.principal(["construire", "--registre"], o) == Code.OK
    assert constructions(poste) == []
    tires = [a[2] for a in poste.argvs() if a[:2] == ("docker", "pull")]
    assert tires == [
        f"{GHCR}/{r.split(':')[0]}@{empreinte_de(str(k + 1))}"
        for k, r in enumerate(REFS)
    ]
    notes = images.lire_notes(o, E4)
    assert notes["api-modele:1.5.0"]["statut"] == "déjà au registre"
    assert notes["api-modele:1.5.0"]["registre"] == empreinte_de("1")


def test_une_seule_absente_seule_construite(o: Outils, poste: Poste):
    au_workflow(poste)
    publiee(o, poste, REFS[0], "1")
    publiee(o, poste, REFS[1], "2")
    assert principal.principal(["construire", "--registre"], o) == Code.OK
    (seule,) = constructions(poste)
    assert "application-conseiller:0.9.1-candidat" in seule


def test_sources_changees_sans_montee_de_version_refus_avant_toute_construction(
    o: Outils, poste: Poste, ecran: list[str]
):
    au_workflow(poste)
    publiee(o, poste, REFS[1], "2", sources=empreinte_de("9"))
    assert principal.principal(["construire", "--registre"], o) == Code.PREREQUIS
    assert "montez la version de 02_api_manga" in ecran[-1]
    assert constructions(poste) == []


def test_presente_sans_empreinte_des_sources_refusee(o: Outils, poste: Poste, ecran):
    au_workflow(poste)
    d = publiee(o, poste, REFS[0], "1")
    poste.etiquettes_registre[d] = {}
    assert principal.principal(["construire", "--registre"], o) == Code.PREREQUIS
    assert "aucune empreinte des sources" in ecran[-1]


def test_une_erreur_du_registre_n_est_jamais_absente(o: Outils, poste: Poste, ecran):
    au_workflow(poste)
    poste.registre_panne = "erreur"
    assert principal.principal(["construire", "--registre"], o) == Code.PREREQUIS
    assert "registre injoignable" in ecran[-1]
    assert constructions(poste) == []


def test_un_refus_au_jeton_du_workflow_se_lit_absente(o: Outils, poste: Poste):
    """Le jeton du workflow ne lit pas un paquet qui n'existe pas encore : la poussée
    tranche ; ce n'est jamais une réécriture."""
    au_workflow(poste)
    poste.registre_panne = "refus"
    assert principal.principal(["construire", "--registre"], o) == Code.OK
    assert len(constructions(poste)) == 3


def test_tirage_en_echec_refuse(o: Outils, poste: Poste, ecran):
    au_workflow(poste)
    publiee(o, poste, REFS[0], "1")
    poste.pull_code = 1
    assert principal.principal(["construire", "--registre"], o) == Code.PREREQUIS
    assert "tirage en échec" in ecran[-1]


def test_tete_detachee_hors_de_main_refusee(o: Outils, poste: Poste, ecran):
    au_workflow(poste)
    poste.sur_main = set()
    assert principal.principal(["construire", "--registre"], o) == Code.PREREQUIS
    assert f"étiquette {E4} hors de main" in ecran[-1]
    assert constructions(poste) == []


def test_tete_detachee_refusee_hors_du_workflow(o: Outils, poste: Poste, ecran):
    poste.branche = ""
    assert principal.principal(["construire"], o) == Code.PREREQUIS
    assert "branche (détachée)" in ecran[-1]
    poste.branche = "autre"
    assert principal.principal(["construire", "--registre"], o) == Code.PREREQUIS
    assert "branche autre" in ecran[-1]


def test_construire_sur_main_porte_aussi_ses_etiquettes(o: Outils, poste: Poste, ecran):
    poste.images = {}
    assert principal.principal(["construire"], o) == Code.OK
    assert all(
        any(x.startswith(ETIQUETTE_IMAGE) for x in a) for a in constructions(poste)
    )
    assert "| Image | Empreinte | Statut | Empreinte des sources |" in ecran


# --- relire -----------------------------------------------------------------------

CONSTAT = "mention\tm\tcouches/01_aa/usr/x\tsha256:" + "e" * 64 + "\n"


def construites(o: Outils, poste: Poste) -> None:
    au_workflow(poste)
    assert principal.principal(["construire", "--registre"], o) == Code.OK


def test_relire_note_relues_les_images_sans_constat(o: Outils, poste: Poste, ecran):
    construites(o, poste)
    assert principal.principal(["relire"], o) == Code.OK
    notes = images.lire_notes(o, E4)
    assert all(n["relue"] is True for n in notes.values())
    sauvees = [a[4] for a in poste.argvs() if a[:2] == ("docker", "save")]
    assert sauvees == REFS
    assert "| `api-modele:1.5.0` | 0 | 0 |" in ecran


def test_relire_un_constat_non_admis_arrete_en_90(o: Outils, poste: Poste, ecran):
    construites(o, poste)
    poste.relectures["api-catalogue:0.7.0"] = CONSTAT
    assert principal.principal(["relire"], o) == Code.INTERNE
    notes = images.lire_notes(o, E4)
    assert notes["api-catalogue:0.7.0"]["relue"] is False
    assert notes["api-modele:1.5.0"]["relue"] is True
    assert any("sha256:" + "e" * 64 in x for x in ecran)
    assert "rien n'est publié" in ecran[-1]


def test_relire_lit_la_liste_a_l_etiquette(o: Outils, poste: Poste):
    construites(o, poste)
    poste.relectures["api-catalogue:0.7.0"] = CONSTAT
    poste.fichiers[E4]["15_livraison/relecture_admises.tsv"] = (
        "usr/site-packages/p/*\tmention\tsha256:" + "e" * 64 + "\traison\n"
    )
    assert principal.principal(["relire"], o) == Code.INTERNE  # chemin hors paquet
    poste.fichiers[E4]["15_livraison/relecture_admises.tsv"] = (
        "*/x\tmention\tsha256:" + "e" * 64 + "\traison\n"
    )
    assert principal.principal(["relire"], o) == Code.PREREQUIS  # liste refusée
    poste.relectures["api-catalogue:0.7.0"] = (
        "mention\tm\tcouches/01_aa/usr/site-packages/p/x\tsha256:" + "e" * 64 + "\n"
    )
    poste.fichiers[E4]["15_livraison/relecture_admises.tsv"] = (
        "*/site-packages/p/*\tmention\tsha256:" + "e" * 64 + "\texemple tiers\n"
    )
    assert principal.principal(["relire"], o) == Code.OK


def test_relire_sans_image_construite(o: Outils, poste: Poste, ecran):
    au_workflow(poste)
    assert principal.principal(["relire"], o) == Code.OK
    assert ecran[-1] == f"Aucune image construite à {E4} : rien à relire."


def test_relire_une_image_nommee_avec_la_liste_de_head(o: Outils, poste: Poste, ecran):
    poste.images["essai:relecture"] = empreinte_de("8")
    assert principal.principal(["relire", "--image", "essai:relecture"], o) == 0
    poste.relectures["essai:relecture"] = CONSTAT
    assert principal.principal(["relire", "--image", "essai:relecture"], o) == 90
    assert any(
        "`essai:relecture` — couche 01 (aa) : /usr/x — mention" in x for x in ecran
    )


# --- publier ----------------------------------------------------------------------


def relues(o: Outils, poste: Poste) -> None:
    construites(o, poste)
    assert principal.principal(["relire"], o) == Code.OK


def test_publier_exige_les_images_relues_toutes(o: Outils, poste: Poste, ecran):
    construites(o, poste)
    assert principal.principal(["publier"], o) == Code.INTERNE
    assert "non relue(s) — rien n'est publié" in ecran[-1]
    assert poussees(poste) == []


def test_publier_la_sonde_d_abord_puis_les_autres(o: Outils, poste: Poste, ecran):
    avec_sonde(poste)
    relues(o, poste)
    assert principal.principal(["publier"], o) == Code.OK
    assert poussees(poste) == [
        ghcr("monitorage-sonde:0.5.0"),
        *[ghcr(r) for r in REFS],
    ]
    anonymes = [c.argv[4] for c in poste.appels if c.nom.endswith(".anonyme")]
    assert anonymes == poussees(poste)  # la garde après chaque poussée
    notes = images.lire_notes(o, E4)
    assert all(n["statut"] == "publiée" and n["registre"] for n in notes.values())
    texte = "\n".join(ecran)
    assert (
        "| Image | Version | Empreinte au registre | Empreinte des sources |" in texte
    )
    assert (
        f"| `api-modele` | 1.5.0 | `{notes['api-modele:1.5.0']['registre']}` |" in texte
    )


def test_un_paquet_public_arrete_apres_la_premiere_poussee(
    o: Outils, poste: Poste, ecran
):
    avec_sonde(poste)
    relues(o, poste)
    poste.public = True
    assert principal.principal(["publier"], o) == Code.INTERNE
    assert poussees(poste) == [ghcr("monitorage-sonde:0.5.0")]
    assert "lisible sans identifiant : le paquet est public" in ecran[-1]


@pytest.mark.parametrize(
    "reponse", ["ERROR: dial tcp: i/o timeout", "ERROR: ghcr.io/themaxfly/x: not found"]
)
def test_une_visibilite_non_etablie_arrete(
    o: Outils, poste: Poste, ecran, reponse: str
):
    relues(o, poste)
    poste.anonyme = reponse
    assert principal.principal(["publier"], o) == Code.INTERNE
    assert len(poussees(poste)) == 1
    assert "visibilité de" in ecran[-1] and "non établie" in ecran[-1]


def test_jamais_une_version_presente_repoussee(o: Outils, poste: Poste, ecran):
    relues(o, poste)
    poste.registre[ghcr(REFS[0])] = empreinte_de("1")
    assert principal.principal(["publier"], o) == Code.PREREQUIS
    assert "ne se réécrit jamais" in ecran[-1]
    assert poussees(poste) == []


def test_publier_registre_injoignable(o: Outils, poste: Poste, ecran):
    relues(o, poste)
    poste.registre_panne = "erreur"
    assert principal.principal(["publier"], o) == Code.PREREQUIS
    assert "registre injoignable" in ecran[-1]


def test_publier_poussee_en_echec(o: Outils, poste: Poste, ecran):
    relues(o, poste)
    poste.push_code = 1
    assert principal.principal(["publier"], o) == Code.PREREQUIS
    assert "poussée de" in ecran[-1]


def test_publier_illisible_apres_la_poussee(o: Outils, poste: Poste, ecran):
    relues(o, poste)

    def lanceur(c: Commande) -> Sortie:
        s = poste(c)
        if c.argv[:2] == ("docker", "push"):
            poste.registre.pop(c.argv[2])
        return s

    o.lanceur = lanceur
    assert principal.principal(["publier"], o) == Code.INTERNE
    assert "illisible ensuite" in ecran[-1]


def test_publier_etiquette_d_image_non_posee(o: Outils, poste: Poste, ecran):
    relues(o, poste)

    def lanceur(c: Commande) -> Sortie:
        return (
            Sortie(1, stderr="refus") if c.argv[:2] == ("docker", "tag") else poste(c)
        )

    o.lanceur = lanceur
    assert principal.principal(["publier"], o) == Code.PREREQUIS
    assert "non posée" in ecran[-1]


def test_publier_les_deja_au_registre_restent_au_resume(o: Outils, poste: Poste, ecran):
    au_workflow(poste)
    publiee(o, poste, REFS[0], "1")
    assert principal.principal(["construire", "--registre"], o) == Code.OK
    assert principal.principal(["relire"], o) == Code.OK
    assert principal.principal(["publier"], o) == Code.OK
    assert ghcr(REFS[0]) not in poussees(poste)
    assert f"| `api-modele` | 1.5.0 | `{empreinte_de('1')}` |" in "\n".join(ecran)
    assert "déjà au registre |" in "\n".join(ecran)


def test_le_dossier_vide_par_defaut():
    with registre.dossier_vide() as d:
        assert "livrer_anonyme_" in d


# --- tirer ------------------------------------------------------------------------


def tout_publie(o: Outils, poste: Poste) -> dict[str, str]:
    """Les trois versions au registre, d'empreintes autres que celles du poste."""
    return {r: publiee(o, poste, r, "abc"[k]) for k, r in enumerate(REFS)}


def test_tirer_absentes_du_poste_etiquetees(o: Outils, poste: Poste, ecran):
    d = tout_publie(o, poste)
    poste.images = {}
    assert principal.principal(["tirer"], o) == Code.OK
    for ref in REFS:
        nom = ref.split(":")[0]
        assert (f"{GHCR}/{nom}@{d[ref]}", ref) in etiquetages(poste)
        assert poste.images[ref] == d[ref]
    notes = images.lire_notes(o, E4)
    assert notes["api-modele:1.5.0"] == {
        "empreinte": d["api-modele:1.5.0"],
        "statut": "tirée",
        "sources": notes["api-modele:1.5.0"]["sources"],
        "registre": d["api-modele:1.5.0"],
        "relue": False,
    }
    assert any(x.startswith("Tirage à l'étiquette e4-livraison") for x in ecran)


def test_tirer_egales_rien_ne_change(o: Outils, poste: Poste):
    d = tout_publie(o, poste)
    poste.images = dict(d)
    assert principal.principal(["tirer"], o) == Code.OK
    assert etiquetages(poste) == []
    assert {n["statut"] for n in images.lire_notes(o, E4).values()} == {"inchangée"}


def test_tirer_differente_refus_avant_toute_reecriture(o: Outils, poste: Poste, ecran):
    tout_publie(o, poste)  # les images locales du poste diffèrent
    assert principal.principal(["tirer"], o) == Code.PREREQUIS
    assert etiquetages(poste) == []
    assert "refus avant toute réécriture" in ecran[-1] and "AMORCER=1" in ecran[-1]


def test_amorcer_garde_l_ancienne_et_le_note(o: Outils, poste: Poste):
    d = tout_publie(o, poste)
    anciennes = {r: poste.images[r] for r in REFS}
    assert principal.principal(["tirer", "--amorcer"], o) == Code.OK
    for ref in REFS:
        assert poste.images[f"{ref}-avant-registre"] == anciennes[ref]
        assert poste.images[ref] == d[ref]
    statut = images.lire_notes(o, E4)["api-modele:1.5.0"]["statut"]
    assert statut == (
        f"amorcée (ancienne empreinte {anciennes['api-modele:1.5.0']}, gardée sous"
        " api-modele:1.5.0-avant-registre)"
    )


def test_un_second_amorcage_est_refuse(o: Outils, poste: Poste, ecran):
    tout_publie(o, poste)
    poste.images["api-modele:1.5.0-avant-registre"] = empreinte_de("f")
    assert principal.principal(["tirer", "--amorcer"], o) == Code.PREREQUIS
    assert "second amorçage refusé" in ecran[-1]
    assert etiquetages(poste) == []


@pytest.mark.parametrize(
    ("panne", "attendu"),
    [
        (None, "absente du registre"),
        ("refus", "docker login ghcr.io"),
        ("erreur", "transferer.sh images"),
    ],
)
def test_tirer_registre_absent_refuse_ou_muet(
    o: Outils, poste: Poste, ecran, panne: str | None, attendu: str
):
    poste.registre_panne = panne
    assert principal.principal(["tirer"], o) == Code.PREREQUIS
    assert attendu in ecran[-1]


def test_tirer_des_sources_qui_ne_sont_pas_celles_de_l_etiquette(
    o: Outils, poste: Poste, ecran
):
    tout_publie(o, poste)
    publiee(o, poste, REFS[2], "3", sources=empreinte_de("9"))
    assert principal.principal(["tirer"], o) == Code.PREREQUIS
    assert "image refusée" in ecran[-1]


def test_tirer_image_introuvable_apres_le_tirage(o: Outils, poste: Poste, ecran):
    tout_publie(o, poste)

    def lanceur(c: Commande) -> Sortie:
        s = poste(c)
        if c.argv[:2] == ("docker", "pull"):
            poste.images.pop(c.argv[2])
        return s

    o.lanceur = lanceur
    assert principal.principal(["tirer"], o) == Code.PREREQUIS
    assert "introuvable ensuite" in ecran[-1]


def test_tirer_exige_main(o: Outils, poste: Poste, ecran):
    poste.branche = ""
    assert principal.principal(["tirer"], o) == Code.PREREQUIS
    assert "branche (détachée)" in ecran[-1]


# --- deployer : la provenance -----------------------------------------------------


def avec_workflow(poste: Poste) -> None:
    poste.fichiers[E4][registre.WORKFLOW_IMAGES] = "name: images\n"


def test_etiquette_d_avant_le_workflow_exempte(o: Outils, poste: Poste):
    assert deployer.deployer(o, "production") == Code.OK


def test_deployer_refuse_des_images_qui_ne_viennent_pas_du_registre(
    o: Outils, poste: Poste, ecran
):
    avec_workflow(poste)
    assert principal.principal(["deployer", "--cible", "production"], o) == 20
    assert "images hors du registre" in ecran[-1] and "livrer tirer" in ecran[-1]
    assert not [
        a for a in poste.argvs() if a[:2] == ("docker", "compose") and "up" in a
    ]


def test_deployer_apres_tirer_le_journal_porte_l_empreinte_au_registre(
    o: Outils, poste: Poste
):
    avec_workflow(poste)
    d = tout_publie(o, poste)
    poste.images = {}
    assert principal.principal(["tirer"], o) == Code.OK
    assert deployer.deployer(o, "production") == Code.OK
    (journal,) = sorted(o.journal.glob("2*.md"))
    texte = journal.read_text(encoding="utf-8")
    assert "| Image | Empreinte | Statut | Empreinte au registre |" in texte
    assert f"| `api-modele:1.5.0` | `{d['api-modele:1.5.0']}` | tirée |" in texte
    assert f"`{d['api-modele:1.5.0']}` |" in texte


def test_deployer_une_image_locale_changee_apres_le_tirage(o: Outils, poste: Poste):
    avec_workflow(poste)
    tout_publie(o, poste)
    poste.images = {}
    assert principal.principal(["tirer"], o) == Code.OK
    poste.images["api-catalogue:0.7.0"] = empreinte_de("c")
    with pytest.raises(Arret, match="api-catalogue:0.7.0"):
        deployer.deployer(o, "production")


def test_la_derogation_de_secours_est_journalisee(o: Outils, poste: Poste):
    avec_workflow(poste)
    code = principal.principal(
        ["deployer", "--cible", "production", "--secours", "registre muet"], o
    )
    assert code == Code.OK
    (journal,) = sorted(o.journal.glob("2*.md"))
    texte = journal.read_text(encoding="utf-8")
    assert "Dérogation de secours : api-modele:1.5.0" in texte
    assert "(motif : registre muet)" in texte


def test_un_motif_de_secours_vide_ne_deroge_pas(o: Outils, poste: Poste):
    avec_workflow(poste)
    with pytest.raises(Arret, match="images hors du registre"):
        deployer.deployer(o, "production", secours="  ")


def test_a_blanc_dit_si_les_images_viennent_du_registre(o: Outils, poste: Poste, ecran):
    avec_workflow(poste)
    assert deployer.deployer(o, "production", a_blanc=True) == Code.OK
    assert any(x.startswith("  refuserait : images venues du registre") for x in ecran)


# --- Le point d'entrée et le Makefile ---------------------------------------------


def test_les_sous_commandes_du_registre():
    a = principal.analyseur()
    assert a.parse_args(["construire", "--registre"]).registre
    assert a.parse_args(["relire", "--image", "x:1"]).image == "x:1"
    assert a.parse_args(["publier"]).commande == "publier"
    assert a.parse_args(["tirer", "--amorcer"]).amorcer
    args = a.parse_args(["deployer", "--cible", "staging", "--secours", "m"])
    assert args.secours == "m"
