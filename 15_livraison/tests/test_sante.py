"""La santé : une ligne par contrôle ; chaque manque fait échouer le verdict."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime

import pytest
from conftest import (
    CIBLES,
    DEPUIS,
    E3,
    E4,
    IMAGE_TEI,
    IMAGE_TEI_CPU,
    IMAGE_TEI_SERVIE,
    JAMAIS,
    JOBS,
    RELEVE_AVANT,
    SERVIES,
    Bouclage,
    Poste,
    cible_prometheus,
    cibles_sauf,
    ouvrir_swagger,
    sante_application,
)
from conftest import cibles as cibles_reponse

from livraison import cibles, deployer, sante
from livraison.outils import Outils, Sortie

PRODUCTION = "production"


def verifier(
    o: Outils, nom: str = PRODUCTION, reference: str = E4
) -> list[sante.Controle]:
    cible = cibles.lire(nom)
    return sante.verifier(o, cible, sante.attendus(o, reference, cible))


def manques(controles: list[sante.Controle]) -> list[str]:
    return [f"{c.service} · {c.objet}" for c in controles if not c.tenu]


def test_la_production_saine_est_verte(o: Outils):
    c = verifier(o)
    assert manques(c) == [] and sante.verte(c)
    objets = {f"{x.service} · {x.objet}" for x in c}
    assert {
        "api · image servie",
        "catalogue · image servie",
        "application · image servie",
        "application · version",
        "application · cles_api",
        "catalogue · normalisation",
        "api · version_api",
        "api · encodage servi = encodage en service",
        "prometheus · cibles up",
    } <= objets
    assert any(x.objet.startswith("migrations en attente") for x in c)


@pytest.mark.parametrize(
    ("panne", "manque"),
    [
        (
            lambda p, b: p.en_marche["api-modele"].pop("catalogue"),
            "catalogue · image servie",
        ),
        (
            lambda p, b: p.en_marche["api-modele"].update(api="api-modele:1.4.0"),
            "api · image servie",
        ),
        (
            lambda p, b: b.reponses.update({"http://127.0.0.1:8020/sante": (0, "")}),
            "application · /sante",
        ),
        (
            lambda p, b: b.reponses.update(
                {
                    "http://127.0.0.1:8020/sante": (
                        200,
                        sante_application(version="0.9.0"),
                    )
                }
            ),
            "application · version",
        ),
        (
            lambda p, b: b.reponses.update(
                {
                    "http://127.0.0.1:8020/sante": (
                        200,
                        sante_application(api="indisponible"),
                    )
                }
            ),
            "application · api",
        ),
        (
            lambda p, b: b.reponses.update(
                {
                    "http://127.0.0.1:8020/sante": (
                        200,
                        sante_application(base="non_configuree"),
                    )
                }
            ),
            "application · base",
        ),
        (
            lambda p, b: b.reponses.update(
                {
                    "http://127.0.0.1:8020/sante": (
                        200,
                        sante_application(cles_api="une"),
                    )
                }
            ),
            "application · cles_api",
        ),
        (
            lambda p, b: b.reponses.update(
                {
                    "http://127.0.0.1:8020/sante": (
                        200,
                        sante_application(catalogue="indisponible"),
                    )
                }
            ),
            "application · catalogue",
        ),
        (
            lambda p, b: b.reponses.update(
                {
                    "http://127.0.0.1:8020/sante": (
                        200,
                        json.dumps(
                            {
                                "version": "0.9.1",
                                "api": "ok",
                                "base": "ok",
                                "catalogue": "ok",
                                "cles_api": "deux",
                            }
                        ),
                    )
                }
            ),
            "application · profil_actif",
        ),
        (
            lambda p, b: b.reponses.update(
                {
                    "http://127.0.0.1:8000/health": (
                        503,
                        json.dumps({"status": "degraded", "db": "error"}),
                    )
                }
            ),
            "catalogue · db",
        ),
        (
            lambda p, b: b.reponses.update(
                {
                    "http://127.0.0.1:8000/health": (
                        200,
                        json.dumps(
                            {"status": "ok", "db": "ok", "normalisation": "repli"}
                        ),
                    )
                }
            ),
            "catalogue · normalisation",
        ),
        (lambda p, b: p.api.update(statut="degrade"), "api · /v1/sante"),
        (lambda p, b: p.api.update(info=401), "api · /v1/info"),
        (lambda p, b: p.api.update(version_api="1.4.0"), "api · version_api"),
        (
            lambda p, b: p.api.update(encodage_id=2),
            "api · encodage servi = encodage en service",
        ),
        (
            lambda p, b: setattr(p, "encodage", ""),
            "api · encodage servi = encodage en service",
        ),
        (
            lambda p, b: setattr(p, "migrations", (27, 3)),
            "base · migrations en attente (apimanga)",
        ),
        (
            lambda p, b: b.reponses.update(
                {
                    "http://127.0.0.1:9090/api/v1/targets": (
                        200,
                        json.dumps(
                            {
                                "data": {
                                    "activeTargets": [
                                        {"labels": {"job": "api"}, "health": "down"}
                                    ]
                                }
                            }
                        ),
                    )
                }
            ),
            "prometheus · cibles up",
        ),
        (
            lambda p, b: b.reponses.update(
                {"http://127.0.0.1:9090/api/v1/targets": (0, "")}
            ),
            "prometheus · cibles up",
        ),
    ],
)
def test_chaque_manque_fait_echouer(
    o: Outils, poste: Poste, bouclage: Bouclage, panne, manque
):
    panne(poste, bouclage)
    c = verifier(o)
    assert manque in manques(c)
    assert not sante.verte(c)
    assert any(ligne.startswith("MANQUE") for ligne in sante.lignes_verdict(c))


def test_une_api_illisible_dans_son_conteneur(o: Outils, poste: Poste):
    poste.api = {}
    assert "api · version_api" in manques(verifier(o))


def test_migrate_illisible_est_un_manque(o: Outils, poste: Poste, monkeypatch):
    def illisible(c):
        if "migrate.py" in c.argv:
            return Sortie(1, "", "erreur")
        return Poste.__call__(poste, c)

    o.lanceur = illisible
    assert "base · migrations en attente" in manques(verifier(o))


def test_le_staging_admet_une_seule_cle_et_juge_prometheus(
    o: Outils, poste: Poste, bouclage: Bouclage
):
    """0.1.3 : le monitorage est levé en staging ; ses cibles se jugent comme en
    production (le même port : les deux cibles ne tournent jamais ensemble)."""
    poste.en_marche = {"senpai-staging": dict(SERVIES[E4])}
    bouclage.reponses = {
        k.replace(":8020/", ":8021/").replace(":8000/", ":8001/"): v
        for k, v in bouclage.reponses.items()
    }
    bouclage.reponses["http://127.0.0.1:8021/sante"] = (
        200,
        sante_application(cles_api="une"),
    )
    c = verifier(o, "staging")
    assert manques(c) == []
    (prom,) = [x for x in c if x.service == "prometheus"]
    assert prom.tenu and prom.constate == "5/5 up"
    bouclage.reponses[CIBLES] = cibles_sauf(api=cible_prometheus("api", "down"))
    assert "prometheus · cibles up" in manques(verifier(o, "staging"))


def test_aux_versions_d_une_etiquette_anterieure(
    o: Outils, poste: Poste, bouclage: Bouclage
):
    """chaine-livraison : API 1.4.0, application 0.1.0, ni catalogue ni comptes."""
    poste.en_marche = {"api-modele": dict(SERVIES[E3])}
    poste.api.update(version_api="1.4.0")
    bouclage.reponses["http://127.0.0.1:8020/sante"] = (
        200,
        json.dumps({"application": "ok", "api": "ok", "version": "0.1.0"}),
    )
    c = verifier(o, reference=E3)
    assert manques(c) == []
    objets = {f"{x.service} · {x.objet}" for x in c}
    assert "application · cles_api" not in objets
    assert not [x for x in c if x.service == "catalogue"]
    # La version 0.9.1 servie à la place de 0.1.0 est un échec.
    bouclage.reponses["http://127.0.0.1:8020/sante"] = (200, sante_application())
    assert "application · version" in manques(verifier(o, reference=E3))


def test_l_api_est_attendue_trois_fois(o: Outils, bouclage: Bouclage):
    bouclage.reponses["http://127.0.0.1:8020/sante"] = (0, "")
    verifier(o)
    assert bouclage.demandes.count("http://127.0.0.1:8020/sante") == sante.ESSAIS


def test_le_programme_de_l_api_ne_rend_jamais_la_cle():
    """Le programme lu dans le conteneur n'imprime que quatre champs de /v1/info."""
    imprime = sante.PROGRAMME_API.split("print(")[1]
    assert "cles" not in imprime and "API_MODELE_CLES" not in imprime
    assert deployer.PROGRAMME_METRIQUES.count("API_MODELE_CLES") == 0


def test_lire_json_tolere_un_corps_illisible(o: Outils, bouclage: Bouclage):
    bouclage.reponses["http://127.0.0.1:1/x"] = (200, "{pas du json")
    assert sante.lire_json(o, "http://127.0.0.1:1/x") == (200, {})


def test_docker_qui_ne_repond_pas(o: Outils):
    from livraison.codes import Arret

    o.lanceur = lambda c: Sortie(1, "", "docker absent")
    with pytest.raises(Arret, match="docker ne répond pas"):
        sante.servies(o, "api-modele")


# --------------------------------------------------------------------------- #
#  Écart 25 (0.1.2) : Prometheus jugé sur un relevé postérieur au lever
# --------------------------------------------------------------------------- #


def prometheus(
    o: Outils, depuis: datetime | None = DEPUIS, reference: str = E4
) -> tuple[sante.Controle, list[str]]:
    """Le contrôle « cibles up » d'une vérification, et les notes qu'elle laisse."""
    cible = cibles.lire(PRODUCTION)
    notes: list[str] = []
    c = sante.verifier(o, cible, sante.attendus(o, reference, cible), depuis, notes)
    (p,) = [x for x in c if x.service == "prometheus"]
    return p, notes


def lectures(bouclage: Bouclage) -> int:
    return bouclage.demandes.count(CIBLES)


def test_25a_des_cibles_down_avant_le_lever_puis_up_au_releve_suivant(
    o: Outils, bouclage: Bouclage
):
    bouclage.reponses[CIBLES] = [
        cibles_sauf(
            api=cible_prometheus("api", "down", RELEVE_AVANT),
            application=cible_prometheus("application", "down", RELEVE_AVANT),
        ),
        cibles_reponse(),
    ]
    p, notes = prometheus(o)
    assert p.tenu and p.constate == "5/5 up"
    assert lectures(bouclage) == 2
    (note,) = notes
    assert re.fullmatch(
        r"Prometheus : \d+ s d'attente d'un relevé postérieur au lever"
        r" \(borne 30 s, cibles de Prometheus\)",
        note,
    )


def test_25b_une_cible_down_sur_un_releve_posterieur_est_un_manque(
    o: Outils, bouclage: Bouclage
):
    bouclage.reponses[CIBLES] = [
        cibles_sauf(api=cible_prometheus("api", "down")),
        cibles_reponse(),
    ]
    p, _ = prometheus(o)
    assert not p.tenu and p.constate == "4/5 up (api:down)"
    assert lectures(bouclage) == 1


def test_25c_une_cible_jamais_relevee_apres_le_lever_jusqu_a_la_borne(
    o: Outils, bouclage: Bouclage
):
    bouclage.reponses[CIBLES] = cibles_sauf(
        application=cible_prometheus("application", "up", RELEVE_AVANT)
    )
    p, notes = prometheus(o)
    assert not p.tenu
    assert p.constate == f"4/5 up (application:{sante.NON_RELEVEE})"
    assert "non relevée depuis le lever" in p.constate and "down" not in p.constate
    assert lectures(bouclage) > 2
    assert re.match(r"Prometheus : (3\d) s d'attente", notes[0])


def test_25d_le_up_de_l_ancien_conteneur_ne_compte_pas(o: Outils, bouclage: Bouclage):
    bouclage.reponses[CIBLES] = [
        cibles_sauf(api=cible_prometheus("api", "up", RELEVE_AVANT)),
        cibles_sauf(api=cible_prometheus("api", "down")),
    ]
    p, _ = prometheus(o)
    assert not p.tenu and p.constate == "4/5 up (api:down)"
    assert lectures(bouclage) == 2


def test_25e_livrer_sante_seul_une_lecture_sans_attente(
    o: Outils, bouclage: Bouclage, ecran
):
    bouclage.reponses[CIBLES] = cibles_reponse(
        *[cible_prometheus(j, releve=RELEVE_AVANT) for j in JOBS]
    )
    p, notes = prometheus(o, depuis=None)
    assert p.tenu and notes == [] and lectures(bouclage) == 1
    bouclage.demandes.clear()
    assert deployer.verifier_sante(o, PRODUCTION) == 0
    assert lectures(bouclage) == 1


def test_25f_la_borne_est_le_plus_grand_intervalle_lu(o: Outils, bouclage: Bouclage):
    bouclage.reponses[CIBLES] = cibles_sauf(
        api=cible_prometheus("api", "up", RELEVE_AVANT, "1m", "10s"),
    )
    p, notes = prometheus(o)
    assert not p.tenu
    assert "(borne 75 s, cibles de Prometheus)" in notes[0]


def test_25f_sans_champs_la_borne_vient_de_la_configuration_a_l_etiquette(
    o: Outils, poste: Poste, bouclage: Bouclage
):
    sans = [cible_prometheus(j, intervalle=None, delai=None) for j in JOBS]
    sans[0] = cible_prometheus("api", "up", RELEVE_AVANT, None, None)
    bouclage.reponses[CIBLES] = cibles_reponse(*sans)
    poste.fichiers[E4][sante.CHEMIN_PROMETHEUS] = (
        "global:\n  scrape_interval: 15s\n  evaluation_interval: 15s\n"
    )
    p, notes = prometheus(o)
    assert not p.tenu
    # Aucun délai écrit : l'intervalle le borne (15 + 15 + la marge).
    assert f"(borne 35 s, {sante.CHEMIN_PROMETHEUS} à {E4})" in notes[0]
    poste.fichiers[E4][sante.CHEMIN_PROMETHEUS] = (
        "global:\n  scrape_interval: 15s\n  scrape_timeout: 5s\n"
    )
    _, notes = prometheus(o)
    assert "(borne 25 s," in notes[0]


def test_25f_sans_champs_ni_configuration_jugement_immediat_et_dit(
    o: Outils, bouclage: Bouclage
):
    bouclage.reponses[CIBLES] = cibles_reponse(
        *[cible_prometheus(j, "up", RELEVE_AVANT, None, None) for j in JOBS]
    )
    p, notes = prometheus(o)
    assert p.tenu and lectures(bouclage) == 1
    assert notes == [sante.PHRASE_SANS_BORNE]


def test_25g_les_heures_et_les_durees_de_prometheus():
    assert sante.heure("2026-11-12T22:41:20.450771275Z") == datetime(
        2026, 11, 12, 22, 41, 20, 450771, tzinfo=UTC
    )
    assert sante.heure(JAMAIS) is None
    assert sante.heure(None) is None and sante.heure("2026-11-12T22:41:20") is None
    assert sante.duree_s("15s") == 15.0 and sante.duree_s("1m30s") == 90.0
    assert sante.duree_s("500ms") == 0.5
    assert sante.duree_s(None) is None and sante.duree_s("15 s") is None


def test_25g_une_cible_jamais_relevee_se_lit_sans_erreur(o: Outils, bouclage: Bouclage):
    bouclage.reponses[CIBLES] = [
        cibles_sauf(qualite=cible_prometheus("qualite", "unknown", JAMAIS)),
        cibles_reponse(),
    ]
    (lue,) = [c for c in sante.lire_cibles(o) if c.job == "qualite"]
    assert lue.releve is None and lue.sante == "unknown"
    p, _ = prometheus(o)
    assert p.tenu and lectures(bouclage) == 2


def test_prometheus_muet_apres_le_lever_est_un_manque_sans_attente(
    o: Outils, bouclage: Bouclage
):
    bouclage.reponses[CIBLES] = (0, "")
    p, notes = prometheus(o)
    assert not p.tenu and p.constate == "0/0 up" and notes == []


# --------------------------------------------------------------------------- #
#  0.2.0 : l'image du service d'embedding, la politique de redémarrage
# --------------------------------------------------------------------------- #

EMBEDDING = "embedding · image servie"
REDEMARRAGE = "pile · politique de redémarrage"


def controle_de(c: list[sante.Controle], objet: str) -> sante.Controle:
    (x,) = [x for x in c if f"{x.service} · {x.objet}" == objet]
    return x


@pytest.mark.parametrize(
    ("servie", "tenu"),
    [
        (IMAGE_TEI_SERVIE, True),  # la forme du poste : sans empreinte
        (IMAGE_TEI, True),  # avec l'empreinte attendue
        (IMAGE_TEI_SERVIE + "@sha256:" + "0" * 64, False),  # une autre empreinte
        (IMAGE_TEI_CPU.split("@")[0], False),  # l'image processeur, sur le poste
        ("ghcr.io/huggingface/text-embeddings-inference:86-1.9.3", False),
        (None, False),  # aucun conteneur
    ],
)
def test_8_l_image_d_embedding_juge_depot_etiquette_et_empreinte(
    o: Outils, poste: Poste, servie, tenu
):
    if servie is None:
        poste.en_marche["api-modele"].pop("embedding")
    else:
        poste.en_marche["api-modele"]["embedding"] = servie
    c = verifier(o)
    x = controle_de(c, EMBEDDING)
    assert x.attendu == IMAGE_TEI and x.tenu is tenu
    assert sante.verte(c) is tenu
    assert (EMBEDDING in manques(c)) is not tenu


def test_8_sur_le_serveur_l_image_attendue_est_celle_du_mode_processeur(
    o: Outils, poste: Poste
):
    """La dernière valeur l'emporte : `compose.cpu.yml` passe après le Compose du 11."""
    cible = cibles.lire(PRODUCTION, hote="serveur")
    at = sante.attendus(o, E4, cible)
    assert at.image_embedding == IMAGE_TEI_CPU
    poste.en_marche["api-modele"]["embedding"] = IMAGE_TEI_CPU.split("@")[0]
    assert controle_de(sante.verifier(o, cible, at), EMBEDDING).tenu
    poste.en_marche["api-modele"]["embedding"] = IMAGE_TEI_SERVIE
    assert not controle_de(sante.verifier(o, cible, at), EMBEDDING).tenu


def test_9_une_politique_de_redemarrage_en_ecart_fait_echouer(o: Outils, poste: Poste):
    x = controle_de(verifier(o), REDEMARRAGE)
    assert x.tenu and (x.attendu, x.constate) == ("no", "4/4 conformes")
    # Une pile laissée en `unless-stopped` après un essai du serveur sur le poste.
    poste.politiques = {"api": "unless-stopped"}
    c = verifier(o)
    x = controle_de(c, REDEMARRAGE)
    assert not x.tenu and not sante.verte(c)
    assert x.constate == "3/4 conformes (api:unless-stopped)"
    # Un service sans conteneur est en écart, nommé.
    poste.politiques = {}
    poste.en_marche["api-modele"].pop("catalogue")
    x = controle_de(verifier(o), REDEMARRAGE)
    assert not x.tenu and "catalogue:absent" in x.constate


def test_9_sur_le_serveur_unless_stopped_partout(o: Outils, poste: Poste):
    cible = cibles.lire(PRODUCTION, hote="serveur")
    at = sante.attendus(o, E4, cible)
    assert dict(at.redemarrage) == dict.fromkeys(
        ("embedding", "api", "catalogue", "application"), "unless-stopped"
    )
    poste.politiques = dict(at.redemarrage)
    assert controle_de(sante.verifier(o, cible, at), REDEMARRAGE).tenu
    poste.politiques["sonde"] = "no"  # un conteneur hors des attendus : ignoré
    poste.politiques["embedding"] = "no"
    x = controle_de(sante.verifier(o, cible, at), REDEMARRAGE)
    assert not x.tenu and x.constate == "3/4 conformes (embedding:no)"


def test_9_une_politique_vide_se_lit_no_et_docker_muet_est_un_refus(
    o: Outils, poste: Poste
):
    from livraison.codes import Arret

    appel = Poste.__call__

    def vide(c):
        if c.argv[:2] == ("docker", "inspect"):
            return Sortie(0, "".join(f"{s}\t\n" for s in SERVIES[E4]))
        return appel(poste, c)

    o.lanceur = vide
    assert sante.politiques(o, "api-modele") == dict.fromkeys(SERVIES[E4], "no")
    assert sante.politiques(o, "projet-vide") == {}
    o.lanceur = lambda c: Sortie(1, "", "refus")
    with pytest.raises(Arret, match="docker ne répond pas"):
        sante.politiques(o, "api-modele")

    def inspect_muet(c):
        if c.argv[:2] == ("docker", "inspect"):
            return Sortie(1, "", "refus")
        return appel(poste, c)

    o.lanceur = inspect_muet
    with pytest.raises(Arret, match="docker ne répond pas"):
        sante.politiques(o, "api-modele")


def test_un_compose_de_la_cible_absent_a_la_reference_est_un_refus(
    o: Outils, poste: Poste
):
    from livraison.codes import Arret, Code

    del poste.fichiers[E4]["13_monitorage/compose.yaml"]
    with pytest.raises(Arret, match="13_monitorage/compose.yaml absent") as e:
        verifier(o)
    assert e.value.code == Code.PREREQUIS


def test_sans_image_ni_service_lus_les_deux_controles_manquent():
    at = sante.Attendus("x", {}, False, frozenset(), None, {})
    assert not sante.controle_image_embedding(at, IMAGE_TEI_SERVIE).tenu
    x = sante.controle_redemarrage(at, {"api": "no"})
    assert not x.tenu and (x.attendu, x.constate) == ("—", "0/0 conformes")
    mixte = sante.Attendus("x", {}, False, frozenset(), None, {"a": "no", "b": "x"})
    assert sante.controle_redemarrage(mixte, {"a": "no", "b": "x"}).attendu == (
        "a:no, b:x"
    )


# --------------------------------------------------------------------------- #
#  L'option `--swagger` (0.7.0)
# --------------------------------------------------------------------------- #

API_PUBLIEE = "http://127.0.0.1:8010"
SWAGGER = {
    "api · /v1/docs (port publié)",
    "api · port publié",
    "api · /v1/info sans clé (port publié)",
    "api · /metrics (port publié)",
}


def verifier_serveur(o: Outils, poste: Poste, *, swagger: bool) -> list[sante.Controle]:
    cible = cibles.lire(PRODUCTION, hote="serveur", swagger=swagger)
    at = sante.attendus(o, E4, cible)
    poste.politiques = dict.fromkeys(at.redemarrage, "unless-stopped")
    poste.en_marche["api-modele"]["embedding"] = IMAGE_TEI_CPU
    return sante.verifier(o, cible, at)


def objets(controles: list[sante.Controle]) -> set[str]:
    return {f"{c.service} · {c.objet}" for c in controles}


def test_swagger_quatre_controles_de_plus(o: Outils, poste: Poste, bouclage: Bouclage):
    ouvrir_swagger(poste, bouclage)
    sans = verifier_serveur(o, poste, swagger=False)
    avec = verifier_serveur(o, poste, swagger=True)
    assert len(avec) == len(sans) + 4
    assert objets(avec) - objets(sans) == SWAGGER
    assert manques(avec) == [] and sante.verte(avec)


def test_swagger_sans_l_option_rien_n_est_cherche(
    o: Outils, poste: Poste, bouclage: Bouclage
):
    """Page ouverte ou non, `sante` sans l'option ne juge que ses contrôles d'avant."""
    ouvrir_swagger(poste, bouclage)
    assert not objets(verifier_serveur(o, poste, swagger=False)) & SWAGGER
    assert not [u for u in bouclage.demandes if u.startswith(API_PUBLIEE)]
    assert "docker.port.api" not in poste.noms()


@pytest.mark.parametrize(
    ("chemin", "statut", "manque"),
    [
        ("/v1/docs", 404, "api · /v1/docs (port publié)"),
        ("/v1/info", 200, "api · /v1/info sans clé (port publié)"),
        ("/metrics", 200, "api · /metrics (port publié)"),
    ],
    ids=["page", "info", "metriques"],
)
def test_swagger_une_reponse_inattendue_fait_echouer(
    o: Outils,
    poste: Poste,
    bouclage: Bouclage,
    chemin: str,
    statut: int,
    manque: str,
):
    ouvrir_swagger(poste, bouclage)
    bouclage.reponses[f"{API_PUBLIEE}{chemin}"] = (statut, "{}")
    c = verifier_serveur(o, poste, swagger=True)
    assert manques(c) == [manque] and not sante.verte(c)


@pytest.mark.parametrize(
    ("publies", "constate"),
    [
        (["0.0.0.0:8010", "[::]:8010"], "adresse non locale:8010, " * 2),
        (
            ["127.0.0.1:8010", "10.0.0.2:8010"],
            "127.0.0.1:8010, adresse non locale:8010",
        ),
        (["127.0.0.1:8011"], "127.0.0.1:8011"),
        ([], "—"),
    ],
    ids=["partout", "deux adresses", "autre port", "non publié"],
)
def test_swagger_le_port_n_est_lie_qu_a_l_adresse_locale(
    o: Outils,
    poste: Poste,
    bouclage: Bouclage,
    publies: list[str],
    constate: str,
):
    """Une adresse non locale fait échouer, et n'est jamais recopiée."""
    ouvrir_swagger(poste, bouclage)
    poste.ports_api = publies
    c = verifier_serveur(o, poste, swagger=True)
    assert manques(c) == ["api · port publié"]
    assert controle_de(c, "api · port publié").constate == constate.removesuffix(", ")


def test_swagger_un_port_non_lu_fait_echouer(
    o: Outils, poste: Poste, bouclage: Bouclage
):
    """Une lecture qui échoue ne passe pas pour un port bien lié."""
    ouvrir_swagger(poste, bouclage)
    poste.port_refus = Sortie(1, stderr="No such container: api-modele-api-1")
    c = verifier_serveur(o, poste, swagger=True)
    assert manques(c) == ["api · port publié"]


def test_swagger_aucune_cle_n_est_envoyee(o: Outils, poste: Poste, bouclage: Bouclage):
    """Les requêtes passent par `o.http`, qui ne prend qu'une adresse : ni en-tête, ni
    clé ; chacune des trois adresses est demandée une fois."""
    ouvrir_swagger(poste, bouclage)
    verifier_serveur(o, poste, swagger=True)
    publiees = [u for u in bouclage.demandes if u.startswith(API_PUBLIEE)]
    assert publiees == [
        f"{API_PUBLIEE}/v1/docs",
        f"{API_PUBLIEE}/v1/info",
        f"{API_PUBLIEE}/metrics",
    ]
