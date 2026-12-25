"""Les deux cibles : lues, contrôlées, sans secret ; la commande Compose composée."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from conftest import MODULE
from outils_essai import DEPOT, relecture_reelle

from livraison import cibles
from livraison.codes import Arret, Code
from livraison.outils import Outils

MOTIF_SECRET = re.compile(r"CLE|KEY|PASSWORD|MOT_DE_PASSE|TOKEN|SECRET|SESSION|PGPASS")


def ecrire(dossier: Path, nom: str, texte: str) -> Path:
    dossier.mkdir(parents=True, exist_ok=True)
    (dossier / f"{nom}.env").write_text(texte, encoding="utf-8")
    return dossier


VALIDE = (MODULE / "cibles" / "staging.env").read_text(encoding="utf-8")


def test_les_deux_cibles_se_lisent():
    s, p = cibles.lire("staging"), cibles.lire("production")
    assert (s.projet, s.base, s.environnement) == (
        "senpai-staging",
        "apimanga_preprod",
        "preproduction",
    )
    # 0.1.3 : le monitorage est levé dans les deux cibles.
    assert (s.port_application, s.port_catalogue, s.avec_monitorage) == (
        8021,
        8001,
        True,
    )
    assert s.compose == (cibles.COMPOSE_11, cibles.COMPOSE_12, cibles.COMPOSE_13)
    assert (p.projet, p.base, p.port_application, p.port_catalogue) == (
        "api-modele",
        "apimanga",
        8020,
        8000,
    )
    assert p.avec_monitorage and p.compose[-1] == cibles.COMPOSE_13
    assert (s.autre, p.autre) == ("production", "staging")


def test_le_staging_coupe_le_controle_des_modeles_au_demarrage():
    v = cibles.valeurs(VALIDE)
    assert v["API_MODELE_VERIFIER_MODELES"] == "false"


def test_la_sonde_du_staging_ne_lit_pas_la_base_ni_n_ecrit_le_journal_de_production():
    """La sonde du 13, en staging : aucune lecture de base, journal à /dev/null ; la
    production ne pose aucune de ces variables (les défauts du 13 valent)."""
    v = cibles.valeurs(VALIDE)
    assert v["MONITORAGE_LECTURE_BASE"] == "0"
    assert v["MONITORAGE_DSN_LECTURE"] == ""
    assert v["MONITORAGE_JOURNAL_SONDE"] == "/dev/null"
    production = (MODULE / "cibles" / "production.env").read_text(encoding="utf-8")
    assert not set(cibles.valeurs(production)) & (
        cibles.FACULTATIVES - {"API_MODELE_VERIFIER_MODELES"}
    )
    assert cibles.lire("production").avec_monitorage


def test_un_dsn_de_lecture_de_la_sonde_vise_la_base_de_la_cible(tmp_path):
    texte = VALIDE.replace(
        "MONITORAGE_DSN_LECTURE=\n",
        "MONITORAGE_DSN_LECTURE=postgresql://verif_lecture@host.docker.internal:5432/apimanga\n",
    )
    with pytest.raises(
        Arret, match="MONITORAGE_DSN_LECTURE doit viser apimanga_preprod"
    ):
        cibles.lire("staging", ecrire(tmp_path, "staging", texte))
    juste = texte.replace("/apimanga\n", "/apimanga_preprod\n")
    assert cibles.lire("staging", ecrire(tmp_path, "staging", juste))


@pytest.mark.parametrize(
    ("texte", "motif"),
    [
        (VALIDE + "API_KEYS=x\n", "non admises"),
        (VALIDE.replace("DB_NAME=apimanga_preprod\n", ""), "manquent DB_NAME"),
        (VALIDE.replace("DB_NAME=apimanga_preprod", "DB_NAME=apimanga"), "n'admet pas"),
        (
            VALIDE.replace("modele_api@", "modele_api:secret@"),
            "sans mot de passe",
        ),
        (
            VALIDE.replace(
                "/apimanga_preprod\nAPPLICATION_ENV", "/apimanga\nAPPLICATION_ENV"
            ),
            "doit viser",
        ),
        (VALIDE.replace("8021", "huit"), "port illisible"),
        (VALIDE + "ligne sans egal\n", "ligne illisible"),
    ],
)
def test_un_fichier_de_cible_fautif_est_refuse(tmp_path, texte, motif):
    with pytest.raises(Arret, match=motif) as e:
        cibles.lire("staging", ecrire(tmp_path, "staging", texte))
    assert e.value.code == Code.PREREQUIS


def test_une_cible_inconnue_ou_absente_est_refusee(tmp_path):
    with pytest.raises(Arret, match="staging ou production"):
        cibles.lire("serveur")
    with pytest.raises(Arret, match="absent"):
        cibles.lire("staging", tmp_path)


def noms_des_exemples() -> set[str]:
    noms: set[str] = set()
    for m in ("02_api_manga", "11_api_modele", "12_application", "13_monitorage"):
        texte = (DEPOT / m / ".env.example").read_text(encoding="utf-8")
        noms |= set(re.findall(r"^\s*#?\s*([A-Z][A-Z0-9_]+)=", texte, re.M))
    return noms


@pytest.mark.parametrize("nom", cibles.NOMS)
def test_aucune_variable_secrete_dans_les_fichiers_de_cible(nom):
    """Les noms des secrets sont lus dans les fichiers d'exemple des modules."""
    secrets = {n for n in noms_des_exemples() if MOTIF_SECRET.search(n)}
    assert secrets, "aucun nom de secret lu : les fichiers d'exemple ont changé ?"
    v = cibles.valeurs((MODULE / "cibles" / f"{nom}.env").read_text(encoding="utf-8"))
    assert not set(v) & secrets
    assert not [n for n in v if MOTIF_SECRET.search(n)]


@pytest.mark.parametrize("nom", ["production", "staging"])
def test_les_cibles_ne_portent_ni_l_interrupteur_des_traces_ni_langfuse(nom):
    """Les traces par requête ne sont jamais allumées sur une cible (E3, étape 7) : ni
    leur interrupteur ni une variable du client de Langfuse, même en commentaire."""
    assert nom in cibles.NOMS
    texte = (MODULE / "cibles" / f"{nom}.env").read_text(encoding="utf-8")
    assert not re.findall(r"API_MODELE_TRACES|LANGFUSE_\w*", texte)


@pytest.mark.parametrize("nom", cibles.NOMS)
def test_les_fichiers_de_cible_passent_les_motifs_du_hook(tmp_path, nom):
    texte = (MODULE / "cibles" / f"{nom}.env").read_text(encoding="utf-8")
    assert relecture_reelle(tmp_path)(texte) == []


def test_l_ordre_des_fichiers_d_environnement(o: Outils):
    s = cibles.lire("staging")
    (o.racine / "12_application/.env.staging").write_text("", encoding="utf-8")
    (o.racine / "13_monitorage").mkdir()
    (o.racine / "13_monitorage/.env").write_text("", encoding="utf-8")
    assert [
        f.relative_to(o.racine).as_posix()
        for f in cibles.fichiers_env(s, o.racine)[:-1]
    ] == [
        "11_api_modele/.env",
        "12_application/.env",
        "02_api_manga/.env",
        "13_monitorage/.env",
        "12_application/.env.staging",
    ]
    p = cibles.lire("production")
    fichiers = cibles.fichiers_env(p, o.racine)
    assert fichiers[3] == o.racine / "13_monitorage/.env"
    assert fichiers[-1] == p.fichier_env


def test_la_commande_compose_passe_le_fichier_de_cible_en_dernier(o: Outils):
    o.environ = {"PREPROD_PGPASS_CONTENEUR": "/ailleurs/pgpass"}
    c = cibles.commande_compose(cibles.lire("staging"), o, "up", "-d")
    a = list(c.argv)
    fichiers_env = [a[i + 1] for i, x in enumerate(a) if x == "--env-file"]
    assert fichiers_env[-1].endswith("cibles/staging.env")
    assert a[a.index("-p") + 1] == "senpai-staging"
    assert [a[i + 1] for i, x in enumerate(a) if x == "-f"] == [
        str(o.racine / cibles.COMPOSE_11),
        str(o.racine / cibles.COMPOSE_12),
        str(o.racine / cibles.COMPOSE_13),
    ]
    assert a[-2:] == ["up", "-d"]
    assert a.index("-p") > a.index("--env-file")
    assert c.env == {"API_MODELE_PGPASS": "/ailleurs/pgpass"}
    assert "--project-directory" not in a


def test_la_commande_compose_d_une_etiquette_garde_les_chemins_du_depot(
    o: Outils, tmp_path
):
    f = (tmp_path / "x" / "11_api_modele/docker-compose.yml",)
    c = cibles.commande_compose(
        cibles.lire("production"), o, "down", fichiers_compose=f
    )
    a = list(c.argv)
    assert a[a.index("--project-directory") + 1] == str(o.racine / "11_api_modele")
    assert a[a.index("-f") + 1] == str(f[0])
    assert c.env == {}


# --------------------------------------------------------------------------- #
#  Le profil d'hôte (0.2.0) : la cible dit quoi, l'hôte sur quel matériel
# --------------------------------------------------------------------------- #


def fichiers_f(argv: tuple[str, ...]) -> list[str]:
    a = list(argv)
    return [a[i + 1] for i, x in enumerate(a) if x == "-f"]


@pytest.mark.parametrize("nom", cibles.NOMS)
def test_1_l_hote_serveur_ajoute_ses_deux_fichiers_en_dernier_dans_l_ordre(
    o: Outils, nom: str
):
    c = cibles.lire(nom, hote="serveur")
    assert c.hote == "serveur"
    assert c.compose == (
        cibles.COMPOSE_11,
        cibles.COMPOSE_12,
        cibles.COMPOSE_13,
        cibles.COMPOSE_CPU,
        cibles.COMPOSE_SERVEUR,
    )
    up = cibles.commande_compose(c, o, "up", "-d")
    assert fichiers_f(up.argv) == [str(o.racine / f) for f in c.compose]
    # Les deux fichiers ajoutés existent dans le dépôt.
    assert all((DEPOT / f).is_file() for f in cibles.HOTES["serveur"])


@pytest.mark.parametrize("nom", cibles.NOMS)
def test_2_l_hote_poste_produit_la_commande_d_avant(o: Outils, nom: str):
    """Le poste n'ajoute rien : la commande est celle de la 0.1.4, à l'octet près (les
    essais de la commande, plus haut, ne changent pas)."""
    o.environ = {"PREPROD_PGPASS_CONTENEUR": "/ailleurs/pgpass"}
    defaut, poste = cibles.lire(nom), cibles.lire(nom, hote="poste")
    assert defaut == poste and poste.hote == "poste" and cibles.HOTES["poste"] == ()
    assert poste.compose == (cibles.COMPOSE_11, cibles.COMPOSE_12, cibles.COMPOSE_13)
    assert cibles.commande_compose(defaut, o, "up", "-d") == cibles.commande_compose(
        poste, o, "up", "-d"
    )


def test_3_un_hote_inconnu_est_refuse_et_les_admis_nommes():
    with pytest.raises(Arret, match="hôte 'nuage' : poste ou serveur seulement") as e:
        cibles.lire("production", hote="nuage")
    assert e.value.code == Code.PREREQUIS


def test_4_l_hote_serveur_exige_le_monitorage(tmp_path):
    sans = VALIDE.replace("LIVRER_MONITORAGE=oui", "LIVRER_MONITORAGE=non")
    dossier = ecrire(tmp_path, "staging", sans)
    assert cibles.lire("staging", dossier).compose == (
        cibles.COMPOSE_11,
        cibles.COMPOSE_12,
    )
    with pytest.raises(Arret, match="doit lever le monitorage") as e:
        cibles.lire("staging", dossier, hote="serveur")
    assert e.value.code == Code.PREREQUIS


@pytest.mark.parametrize(
    ("option", "environ", "attendu"),
    [
        ("serveur", {"LIVRER_HOTE": "poste"}, "serveur"),
        ("poste", {"LIVRER_HOTE": "serveur"}, "poste"),
        (None, {"LIVRER_HOTE": "serveur"}, "serveur"),
        (None, {"LIVRER_HOTE": ""}, "poste"),
        (None, {}, "poste"),
    ],
)
def test_5_l_option_l_emporte_sur_la_variable_la_variable_sur_le_defaut(
    option, environ, attendu
):
    assert cibles.hote_choisi(option, environ) == attendu


# --------------------------------------------------------------------------- #
#  0.6.1 : l'encodage que juge la sonde, réglé par la cible
# --------------------------------------------------------------------------- #

ECHANTILLON_PREPROD = (
    "../09_service_embedding/mesures/equivalence_preprod/encodage_4.json"
)


def sans_lignes(texte: str, *cles: str) -> str:
    return "".join(
        ligne
        for ligne in texte.splitlines(keepends=True)
        if not ligne.startswith(tuple(f"{c}=" for c in cles))
    )


def test_la_sonde_du_staging_juge_l_encodage_4_de_la_preproduction():
    s = cibles.lire("staging")
    assert (s.encodage_sonde, s.echantillon_sonde) == (4, ECHANTILLON_PREPROD)
    assert cibles.fichiers_sonde(s, Path("/r"))[0] == Path(
        "/r/09_service_embedding/mesures/equivalence_preprod/encodage_4.json"
    )


def test_sans_les_deux_variables_la_sonde_juge_l_encodage_3_comme_avant(tmp_path):
    """La production, et toute cible qui ne les pose pas : l'encodage 3 et son
    échantillon, les défauts du Compose du 13 — rien ne change, un retour arrière
    non plus."""
    assert cibles.ECHANTILLON_SONDE == (
        "09_service_embedding/mesures/equivalence/encodage_3.json"
    )
    production = cibles.lire("production")
    sans = cibles.lire(
        "staging",
        ecrire(
            tmp_path,
            "staging",
            sans_lignes(
                VALIDE, "MONITORAGE_ENCODAGE_SONDE", "MONITORAGE_ECHANTILLON_SONDE"
            ),
        ),
    )
    for c in (production, sans):
        assert (c.encodage_sonde, c.echantillon_sonde) == (None, None)
        assert cibles.fichiers_sonde(c, Path("/r"))[0] == Path(
            "/r/09_service_embedding/mesures/equivalence/encodage_3.json"
        )
    assert cibles.fichiers_sonde(production, Path("/r")) == [
        Path("/r") / cibles.ECHANTILLON_SONDE,
        Path("/r") / cibles.JOURNAL_SONDE_DEFAUT,
    ]


@pytest.mark.parametrize(
    "retiree", ["MONITORAGE_ENCODAGE_SONDE", "MONITORAGE_ECHANTILLON_SONDE"]
)
def test_l_une_sans_l_autre_est_refusee(tmp_path, retiree: str):
    with pytest.raises(Arret, match="vont ensemble") as e:
        cibles.lire(
            "staging", ecrire(tmp_path, "staging", sans_lignes(VALIDE, retiree))
        )
    assert e.value.code == Code.PREREQUIS


@pytest.mark.parametrize(
    ("encodage", "echantillon", "motif"),
    [
        ("3", ECHANTILLON_PREPROD, "s'appelle encodage_3.json"),
        ("4", "../09_service_embedding/mesures/equivalence/encodage_3.json", "4"),
        ("quatre", ECHANTILLON_PREPROD, "identifiant d'encodage"),
        ("0", "../x/encodage_0.json", "identifiant d'encodage"),
    ],
    ids=["autre-encodage", "autre-echantillon", "illisible", "zero"],
)
def test_un_echantillon_qui_n_est_pas_celui_de_l_encodage_est_refuse(
    tmp_path, encodage: str, echantillon: str, motif: str
):
    texte = sans_lignes(
        VALIDE, "MONITORAGE_ENCODAGE_SONDE", "MONITORAGE_ECHANTILLON_SONDE"
    ) + (
        f"MONITORAGE_ENCODAGE_SONDE={encodage}\n"
        f"MONITORAGE_ECHANTILLON_SONDE={echantillon}\n"
    )
    with pytest.raises(Arret, match=motif) as e:
        cibles.lire("staging", ecrire(tmp_path, "staging", texte))
    assert e.value.code == Code.PREREQUIS


# --------------------------------------------------------------------------- #
#  0.7.0 : l'option `--swagger`, sur l'hôte `serveur` seul
# --------------------------------------------------------------------------- #

#: Les fichiers Compose de chaque hôte, écrits en toutes lettres : ce que `livrer`
#: passait avant l'option (0.6.1).
AVANT = {
    "poste": (
        "11_api_modele/docker-compose.yml",
        "12_application/compose.yaml",
        "13_monitorage/compose.yaml",
    ),
    "serveur": (
        "11_api_modele/docker-compose.yml",
        "12_application/compose.yaml",
        "13_monitorage/compose.yaml",
        "11_api_modele/compose.cpu.yml",
        "15_livraison/hotes/serveur.compose.yaml",
    ),
}
PROJETS = {"staging": "senpai-staging", "production": "api-modele"}


def commande_avant(o: Outils, nom: str, hote: str) -> tuple[str, ...]:
    """La commande de la 0.6.1, recomposée sans rien lire de `cibles`."""
    argv = ["docker", "compose"]
    for module in ("11_api_modele", "12_application", "02_api_manga"):
        argv += ["--env-file", str(o.racine / module / ".env")]
    argv += ["--env-file", str(MODULE / "cibles" / f"{nom}.env")]
    argv += ["-p", PROJETS[nom]]
    for f in AVANT[hote]:
        argv += ["-f", str(o.racine / f)]
    return (*argv, "up", "-d", "--no-build", "--remove-orphans")


@pytest.mark.parametrize("hote", ["poste", "serveur"])
@pytest.mark.parametrize("nom", cibles.NOMS)
def test_swagger_sans_l_option_la_commande_est_celle_d_avant(
    o: Outils, nom: str, hote: str
):
    """À l'octet près, pour chaque cible et chaque hôte."""
    c = cibles.lire(nom, hote=hote)
    up = cibles.commande_compose(c, o, "up", "-d", "--no-build", "--remove-orphans")
    assert up.argv == commande_avant(o, nom, hote)
    assert c.swagger is False and c.documentation == "fermée"


@pytest.mark.parametrize("nom", cibles.NOMS)
def test_swagger_son_fichier_passe_en_dernier_apres_le_profil_d_hote(
    o: Outils, nom: str
):
    c = cibles.lire(nom, hote="serveur", swagger=True)
    up = cibles.commande_compose(c, o, "up", "-d")
    assert fichiers_f(up.argv) == [
        str(o.racine / f)
        for f in (*AVANT["serveur"], "15_livraison/options/swagger.compose.yaml")
    ]
    assert c.documentation == "ouverte (127.0.0.1:8010)"
    assert (DEPOT / cibles.COMPOSE_SWAGGER).is_file()


@pytest.mark.parametrize("nom", cibles.NOMS)
def test_swagger_est_refusee_sur_le_poste(nom: str):
    for hote in ({}, {"hote": "poste"}):
        with pytest.raises(
            Arret, match="hôte serveur seulement.*make demo-direct"
        ) as e:
            cibles.lire(nom, swagger=True, **hote)
        assert e.value.code == Code.PREREQUIS
