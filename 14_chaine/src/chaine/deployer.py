"""Les gestes de Max, en préproduction : promouvoir, revenir, lire l'état.

DÉPLOYER = PROMOUVOIR PUIS RECHARGER. L'API charge les fragments de l'encodage en
service au démarrage : une ligne au journal ne change ce qu'elle sert qu'après un
lever. Le déploiement est fait quand `/v1/info` désigne l'encodage promu ; la
vérification suit, selon l'encodage : 3 → équivalence de l'API contre `a3b7f0e0`
(69 / 69) ; 2 → mesure 8 rejouée contre `28aa0e60` (104 / 104) ; un autre → la mesure
de son rapport de livraison rejouée sur lui, identique à son run — pour une version
dérivée, sur l'instance levée par l'image processeur, et l'égalité de l'API dite non
jouée (spec 05). La vérification est choisie AVANT toute écriture : sans elle, rien
n'est écrit (20), à la promotion comme au retour arrière (corpus v3, spec 04, point
12 : le retour arrière écrivait au journal avant de constater qu'il ne savait pas
vérifier l'encodage remis en service). La promotion par la chaîne passe la règle du
rapport au journal (`--regle`, hors règle par défaut) et refuse une démonstration non
tenue (P2).

UNE INSTANCE À LA FOIS SUR LA CARTE. L'ordre : préalables (aucune écriture) → ligne au
journal → instances du 09 arrêtées → API de préproduction levée (son propre service
d'embedding) → `/v1/sante`, `/v1/info` → API arrêtée → instance du 09 levée pour la
vérification → vérification → instance arrêtée. L'API de préproduction réutilise le nom
de conteneur et le sous-réseau de la pile : pile arrêtée, sinon refus.

LA CLÉ DE L'API est lue dans `API_MODELE_CLES` du `.env` du 11, envoyée dans
`X-API-Key`, jamais affichée ni écrite. Le fichier de mots de passe du conteneur est la
copie à part de Max : son chemin vient de `PREPROD_PGPASS_CONTENEUR`, jamais du dépôt,
et le fichier n'est jamais ouvert ici.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from chaine import etapes
from chaine.candidat import REGLE_PAR_DEFAUT
from chaine.codes import Arret, Code
from chaine.environnement import (
    RACINE_DEPOT,
    RACINE_MODULE,
    Cible,
    Commande,
    chemin_lisible,
    cible,
    lignes,
    pile_en_marche,
    pousse,
    psql,
    uv_run,
)
from chaine.executer import Outils

COMPOSE_09 = etapes.M09 / "compose.yml"
#: La surcharge du 09 : l'instance sur l'image processeur du serveur (P3).
COMPOSE_PROCESSEUR = etapes.M09 / "compose.processeur.yml"
ENV_11 = etapes.M11 / ".env"
PORT_PREPROD = 8011
VARIABLE_PGPASS = "PREPROD_PGPASS_CONTENEUR"
JOURNAL = RACINE_MODULE / ".journal" / "execution.jsonl"
DELAI_SANTE_S = 300.0
DELAI_INSTANCE_S = 180.0


@dataclass(frozen=True)
class Verification:
    nature: str  # « api » ou « rejeu »
    run: str
    libelle: str
    mesure: int = 8
    instance: str = "embeddinggemma"
    #: L'instance levée sur l'image processeur : une version dérivée (point 7).
    processeur: bool = False
    #: Après le rejeu, l'égalité de l'API avec le banc, sur le run du rapport : une
    #: version dérivée (spec 06 ; le module 11 la sait jouer depuis la spec 05).
    egalite: bool = False


VERIFICATIONS: dict[int, Verification] = {
    3: Verification(
        "api", "a3b7f0e025e4476ea4b60e7d0498876b", "équivalence de l'API, 69 / 69"
    ),
    2: Verification(
        "rejeu", "28aa0e60e8014b078bf48f5c7c2ce78a", "mesure 8 rejouée, 104 / 104"
    ),
}
VARIABLE_RUN_EGALITE = "API_MODELE_EGALITE_RUN"


def verification_de(encodage: int, d: dict[str, Any] | None) -> Verification | None:
    """La vérification d'un encodage, choisie avant toute écriture : 3 et 2, les
    leurs ; un autre, la mesure de son rapport de livraison `d` rejouée sur lui,
    identique à son run, sur l'instance de son passage ; pour une version dérivée,
    sur l'image processeur, puis l'égalité de l'API avec ce run. Sans rapport qui la
    porte : aucune."""
    if encodage in VERIFICATIONS:
        return VERIFICATIONS[encodage]
    if d is None or d.get("encodage") != encodage:
        return None
    candidat: dict[str, Any] = d.get("candidat") or {}
    mesure, run = candidat.get("mesure"), d.get("run")
    etapes_du_rapport: list[dict[str, Any]] = d.get("etapes") or []
    vide: dict[str, Any] = {}
    etape_0 = next((e for e in etapes_du_rapport if e.get("numero") == 0), vide)
    details: dict[str, Any] = etape_0.get("details") or {}
    instance = details.get("instance")
    if not isinstance(mesure, int) or not run or not isinstance(instance, str):
        return None
    derivee = bool(d.get("version_derivee"))
    libelle = (
        f"mesure {mesure} du rapport rejouée sur l'encodage {encodage}, identique à"
        " son run"
    )
    return Verification(
        "rejeu",
        str(run),
        libelle + (" ; égalité de l'API avec le banc sur ce run" if derivee else ""),
        mesure=mesure,
        instance=instance,
        processeur=derivee,
        egalite=derivee,
    )


def rapport_du_run(o: Outils, encodage: int, run: str | None) -> dict[str, Any] | None:
    """Le rapport de livraison qui porte cet encodage et ce run, s'il y en a un."""
    if not run:
        return None
    for js in sorted(o.livraisons.glob("*.json"), reverse=True):
        d: dict[str, Any] = json.loads(js.read_text(encoding="utf-8"))
        if d.get("encodage") == encodage and d.get("run") == run:
            return d
    return None


# --------------------------------------------------------------------------- #
#  Les préalables
# --------------------------------------------------------------------------- #


def cle_api(fichier: Path | None = None) -> str:
    """Un secret du trousseau `API_MODELE_CLES` (`nom:secret,…`) — jamais affiché.
    Le chemin est lu à l'appel (jamais figé à la définition) : un test le remplace."""
    fichier = fichier or ENV_11
    try:
        texte = fichier.read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise Arret(Code.PREREQUIS, "le .env du module 11 est absent") from exc
    for ligne in texte.splitlines():
        cle, _, valeur = ligne.strip().removeprefix("export ").partition("=")
        if cle.strip() == "API_MODELE_CLES":
            paires = valeur.strip().strip("'\"").split(",")
            secrets = [p.partition(":")[2].strip() for p in paires if ":" in p]
            if secrets and secrets[0]:
                return secrets[0]
    raise Arret(Code.PREREQUIS, "API_MODELE_CLES absente du .env du module 11")


def pgpass_conteneur(environ: Mapping[str, str]) -> str:
    chemin = environ.get(VARIABLE_PGPASS, "")
    if not chemin or not Path(chemin).is_file():
        raise Arret(
            Code.PREREQUIS,
            f"{VARIABLE_PGPASS} : le chemin de la copie à part du fichier de mots de"
            " passe"
            " du conteneur (point d'arrêt 2 b) — absente, ou le fichier n'existe pas",
        )
    return chemin


def prealables_communs(environ: Mapping[str, str], o: Outils) -> tuple[Cible, str, str]:
    cb = cible(environ)
    pile = pile_en_marche(o.lanceur)
    if pile:
        raise Arret(
            Code.PREREQUIS,
            "la pile du monitorage tourne : make monitorage-arret d'abord (l'API de"
            " préproduction reprend son nom de conteneur et son sous-réseau)",
        )
    return cb, pgpass_conteneur(environ), cle_api()


# --------------------------------------------------------------------------- #
#  Les instances, l'API de préproduction
# --------------------------------------------------------------------------- #


def arreter_instances() -> Commande:
    return Commande(
        "09.instances.arret",
        (
            "docker",
            "compose",
            "-f",
            str(COMPOSE_09),
            "--profile",
            "bge-m3",
            "--profile",
            "embeddinggemma",
            "down",
        ),
        dossier=etapes.M09,
    )


def lever_instance(instance: str) -> Commande:
    return Commande(
        f"09.instance.{instance}",
        ("docker", "compose", "-f", str(COMPOSE_09), "--profile", instance, "up", "-d"),
        dossier=etapes.M09,
    )


def lever_instance_processeur(instance: str) -> Commande:
    """L'instance sur l'image processeur : la surcharge du 09 par-dessus son Compose
    (même conteneur, même port ; l'image est lue chez le 11)."""
    return Commande(
        f"09.instance.{instance}.processeur",
        (
            "docker",
            "compose",
            "-f",
            str(COMPOSE_09),
            "-f",
            str(COMPOSE_PROCESSEUR),
            "--profile",
            instance,
            "up",
            "-d",
        ),
        dossier=etapes.M09,
    )


def compose_api(cb: Cible, pgpass: str, *action: str) -> Commande:
    return Commande(
        f"11.api.{action[0]}",
        etapes.compose_preprod(*action),
        dossier=etapes.M11,
        env={
            "API_MODELE_DSN_CONTENEUR": f"postgresql://modele_api@host.docker.internal:5432/{cb.base}",
            "API_MODELE_PGPASS": pgpass,
            "API_MODELE_PORT_PUBLIE": str(PORT_PREPROD),
            **etapes.env_image(),
        },
    )


def attendre(
    o: Outils, url: str, delai: float, entetes: Mapping[str, str] | None = None
) -> str:
    debut = o.horloge()
    while True:
        statut, corps = o.http(url, entetes or {})
        if statut == 200:
            return corps
        if o.horloge() - debut > delai:
            raise Arret(
                Code.PACKAGING,
                f"{url.split('/', 3)[-1]} ne répond pas après {int(delai)} s",
            )
        o.dormir(3.0)


def image_presente(o: Outils, attendue: str | None = None) -> str:
    """L'empreinte de l'image de l'API de préproduction, présente sur le poste, et, si
    une est attendue, celle-là ; sinon refus (un préalable : rien n'est écrit)."""
    nom = etapes.image_de_preproduction()
    s = o.lanceur(etapes.empreinte_image())
    lu = s.stdout.strip()
    if s.code != 0 or not lu:
        raise Arret(
            Code.PREREQUIS,
            f"l'image de préproduction {nom} est absente du poste : un passage de la"
            " chaîne jusqu'à l'étape 7 la construit",
        )
    if attendue is not None and lu != attendue:
        raise Arret(
            Code.PREREQUIS,
            f"l'image de préproduction {nom} ({lu[:19]}…) n'est pas celle du rapport"
            f" ({attendue[:19]}…) : elle a été reconstruite ou étiquetée depuis (par"
            " un passage plus récent, par exemple) ; relancer ce passage, ou promouvoir"
            " le rapport qui la désigne",
        )
    return lu


def deployer(
    o: Outils, cb: Cible, pgpass: str, cle: str, encodage: int, image: str | None
) -> dict[str, Any]:
    """Instances arrêtées, API de préproduction levée, `/v1/info` lu, API arrêtée."""
    o.lanceur(arreter_instances())
    image_presente(o, image)
    s = o.lanceur(compose_api(cb, pgpass, "up", "-d", "--no-build"))
    try:
        if s.code != 0:
            raise Arret(
                Code.PACKAGING, "l'API de préproduction ne se lève pas", s.stderr
            )
        sante = attendre(o, f"http://127.0.0.1:{PORT_PREPROD}/v1/sante", DELAI_SANTE_S)
        statut, corps = o.http(
            f"http://127.0.0.1:{PORT_PREPROD}/v1/info", {"X-API-Key": cle}
        )
        info = etapes.json_de(corps) or {}
        if statut != 200 or info.get("encodage_id") != encodage:
            raise Arret(
                Code.PACKAGING,
                f"/v1/info désigne l'encodage {info.get('encodage_id')}"
                f" (statut {statut}), pas {encodage}",
            )
    finally:
        o.lanceur(compose_api(cb, pgpass, "down"))
    return {
        "sante": (etapes.json_de(sante) or {}).get("statut"),
        "info": {
            k: info.get(k)
            for k in ("encodage_id", "corpus_id", "nb_fragments", "version_api")
        },
        "image": o.lanceur(etapes.empreinte_image()).stdout.strip(),
    }


def commande_egalite(cb: Cible, run: str | None) -> Commande:
    """L'égalité de l'API avec le banc (module 11), exigée. Sur l'encodage 3, sans run :
    le module 11 tient le sien. Sur un autre, le run du rapport, dont la pièce doit
    désigner l'encodage, le corpus et la mesure servis."""
    env = {
        "API_MODELE_EGALITE_DSN": cb.dsn("modele_api"),
        "API_MODELE_EGALITE_EXIGEE": "1",
    }
    if run is not None:
        env[VARIABLE_RUN_EGALITE] = run
    return Commande(
        "11.egalite",
        uv_run(
            "pytest",
            "-q",
            "-p",
            "no:cacheprovider",
            "tests/test_egalite_banc.py",
            extra_dev=True,
        ),
        dossier=etapes.M11,
        env=env,
    )


def verifier(o: Outils, cb: Cible, encodage: int, v: Verification) -> dict[str, Any]:
    """La vérification de l'encodage déployé, sur l'instance du 09, levée puis
    arrêtée ; pour une version dérivée, le rejeu puis l'égalité, sur la même
    instance."""
    if v.processeur:
        o.lanceur(lever_instance_processeur(v.instance))
    else:
        o.lanceur(lever_instance(v.instance))
    try:
        attendre(
            o,
            f"http://127.0.0.1:{etapes.port_instance(v.instance)}/health",
            DELAI_INSTANCE_S,
        )
        if v.nature == "api":
            s = o.lanceur(commande_egalite(cb, None))
            tenue = s.code == 0
        else:
            travail = o.travail / "verification"
            travail.mkdir(parents=True, exist_ok=True)
            s = o.lanceur(
                Commande(
                    "10.executer.rejeu",
                    uv_run(
                        "python",
                        "-m",
                        "mesures_recherche.executer",
                        str(v.mesure),
                        "--encodage",
                        str(encodage),
                        "--rejeu-de",
                        str(etapes.piece_du_run(v.run)),
                        "--sortie",
                        str(travail / f"rejeu_{encodage}.json"),
                    ),
                    dossier=etapes.M10,
                    env={
                        "DATABASE_URL": cb.dsn("postgres"),
                        "MLFLOW_DISABLE_AGENT_HINT": "1",
                    },
                )
            )
            tenue = etapes.lire_rejeu(s)
            if v.egalite and tenue:
                s = o.lanceur(commande_egalite(cb, v.run))
                tenue = s.code == 0
    finally:
        o.lanceur(arreter_instances())
    if not tenue:
        raise Arret(
            Code.MESURE,
            f"vérification non tenue : {v.libelle} attendue (référence {v.run[:8]})",
            s.stderr,
        )
    return {"verification": v.libelle, "reference": v.run, "tenue": True}


def journaliser(o: Outils, entree: dict[str, Any], journal: Path | None = None) -> None:
    """Une ligne au journal d'exécution (hors dépôt, ignoré par git)."""
    journal = journal or JOURNAL
    journal.parent.mkdir(parents=True, exist_ok=True)
    ligne = {"date": o.maintenant().strftime("%Y-%m-%dT%H:%M:%SZ")} | entree
    with journal.open("a", encoding="utf-8") as f:
        f.write(json.dumps(ligne, ensure_ascii=False, default=str) + "\n")


def journal_des_promotions(cb: Cible, *arguments: str) -> Commande:
    return Commande(
        f"10.journal.{arguments[0]}",
        uv_run("python", "-m", "mesures_recherche.journal_promotions", *arguments),
        dossier=etapes.M10,
        env={"DATABASE_URL": cb.dsn("postgres"), "MLFLOW_DISABLE_AGENT_HINT": "1"},
        ecrit="une ligne au journal des promotions (préproduction)"
        if arguments[0] != "etat"
        else "rien",
    )


# --------------------------------------------------------------------------- #
#  Les trois gestes
# --------------------------------------------------------------------------- #


#: Le motif d'un geste de Max dit pourquoi : dix caractères au moins, sans les blancs.
MOTIF_MINIMUM = 10


def exiger_motif(motif: str) -> str:
    """Le motif de Max, contrôlé avant toute commande, pour la promotion comme pour le
    retour arrière : ni vide, ni un texte d'exemple (un chevron est la marque d'un
    gabarit, `<…>`), ni trop court pour dire pourquoi. Rend le motif sans ses blancs
    de bord ; sinon 20."""
    m = motif.strip()
    if not m:
        raise Arret(
            Code.PREREQUIS, 'le motif est obligatoire (MOTIF="…"), et il est de Max'
        )
    if "<" in m or ">" in m:
        raise Arret(
            Code.PREREQUIS,
            "le motif porte un chevron : c'est un texte d'exemple, pas le motif de Max",
        )
    if len("".join(m.split())) < MOTIF_MINIMUM:
        raise Arret(
            Code.PREREQUIS,
            f"le motif est trop court ({MOTIF_MINIMUM} caractères au moins, blancs non"
            " comptés) : il dit pourquoi",
        )
    return m


def fichier_livraison(nom: str, dossier: Path) -> Path:
    base = nom.removesuffix(".json").removesuffix(".md")
    return dossier / f"{Path(base).name}.json"


def promouvoir(
    livraison: str, motif: str, environ: Mapping[str, str], o: Outils
) -> Code:
    """La promotion de Max : le rapport commité et poussé, au verdict « promotion
    proposée » ; puis l'API de préproduction et la vérification."""
    motif = exiger_motif(motif)
    js = fichier_livraison(livraison, o.livraisons)
    if not js.is_file():
        raise Arret(Code.PREREQUIS, f"rapport de livraison introuvable : {js.name}")
    d: dict[str, Any] = json.loads(js.read_text(encoding="utf-8"))
    commit = pousse(o.lanceur, js)
    pousse(o.lanceur, js.with_suffix(".md"))
    if d.get("verdict") != "promotion proposée":
        raise Arret(
            Code.PREREQUIS,
            f"verdict « {d.get('verdict')} » : la chaîne ne promeut que sur « promotion"
            " proposée » (une dérogation passe par le module 10, pas par la chaîne)",
        )
    if d.get("code") != int(Code.PROMOTION_PROPOSEE) or not d.get("image"):
        raise Arret(
            Code.PREREQUIS,
            f"le passage n'est pas allé au bout (code {d.get('code', '—')},"
            f" image {'désignée' if d.get('image') else 'absente'}) : la chaîne ne"
            " promeut qu'un passage au code 0 dont le rapport désigne une image ;"
            " relancer le passage",
        )
    encodage, run = d.get("encodage"), d.get("run")
    if not isinstance(encodage, int) or not run:
        raise Arret(
            Code.PREREQUIS,
            f"encodage {encodage} : aucune vérification connue pour lui (le rapport"
            " ne dit pas son encodage et son run)",
        )
    v = verification_de(encodage, d)
    if v is None:
        raise Arret(
            Code.PREREQUIS,
            f"encodage {encodage} : aucune vérification connue pour lui (ni 2 ni 3, et"
            " son rapport ne dit ni sa mesure, ni son run, ni son instance)",
        )
    derivee: dict[str, Any] = d.get("version_derivee") or {}
    demonstration: dict[str, Any] | None = derivee.get("demonstration")
    if demonstration is not None and demonstration.get("tenue") is not True:
        raise Arret(
            Code.PREREQUIS,
            "la démonstration du rapport n'est pas tenue : la chaîne ne promeut pas"
            " (P2 ; une dérogation passe par le module 10, pas par la chaîne)",
        )
    regle_du_rapport: dict[str, Any] = d.get("regle") or {}
    fichier_regle: str | None = regle_du_rapport.get("fichier")
    regle = (
        ("--regle", str(RACINE_DEPOT / fichier_regle))
        if fichier_regle and fichier_regle != REGLE_PAR_DEFAUT
        else ()
    )
    cb, pgpass, cle = prealables_communs(environ, o)
    image_presente(o, d.get("image"))
    complet = (
        f"{motif.strip()} — rapport 14_chaine/livraisons/{js.stem}.md ({commit[:12]})"
    )
    s = o.lanceur(
        journal_des_promotions(
            cb,
            "promouvoir",
            "--encodage",
            str(encodage),
            "--run",
            str(run),
            "--motif",
            complet,
            "--par",
            "Max",
            *regle,
        )
    )
    ligne = etapes.json_de(s.stdout)
    if s.code != 0 or ligne is None:
        raise Arret(Code.PREREQUIS, "le module 10 refuse la promotion", s.stderr)
    o.afficher(
        f"Journal : promotion de l'encodage {encodage} inscrite (préproduction)."
    )
    resultat = deployer(o, cb, pgpass, cle, encodage, d.get("image"))
    o.afficher(f"API de préproduction : /v1/info désigne l'encodage {encodage}.")
    resultat |= verifier(o, cb, encodage, v)
    o.afficher(f"Vérification tenue : {resultat['verification']}.")
    journaliser(
        o,
        {"geste": "promouvoir", "livraison": js.stem, "encodage": encodage, "run": run}
        | resultat,
    )
    return Code.PROMOTION_PROPOSEE


def retour_et_verification(o: Outils, cb: Cible) -> tuple[int, Verification]:
    """Avant toute écriture (point 12) : l'encodage que le retour arrière remettrait
    en service — le précédent de la décision en service, comme le module 10 le
    choisit — et sa vérification (pour un encodage ni 2 ni 3 : le run de sa ligne
    « promu » et le rapport de livraison qui le porte). Sinon 20, rien n'est écrit."""
    s = o.lanceur(journal_des_promotions(cb, "etat"))
    r = etapes.json_de(s.stdout)
    if s.code != 0 or r is None:
        raise Arret(Code.PREREQUIS, "journal des promotions illisible", s.stderr)
    en_service: dict[str, Any] = r.get("en_service") or {}
    journal: list[dict[str, Any]] = r.get("journal") or []
    vide: dict[str, Any] = {}
    decision = next(
        (x for x in journal if x.get("promotion_id") == en_service.get("promotion_id")),
        vide,
    )
    vers = decision.get("encodage_precedent_id")
    if not isinstance(vers, int):
        raise Arret(
            Code.PREREQUIS,
            "aucun encodage précédent à remettre en service — rien n'est écrit",
        )
    run = next(
        (
            x.get("run_id")
            for x in reversed(journal)
            if x.get("decision") == "promu" and x.get("encodage_id") == vers
        ),
        None,
    )
    verif = verification_de(vers, rapport_du_run(o, vers, run))
    if verif is None:
        raise Arret(
            Code.PREREQUIS,
            f"retour vers l'encodage {vers} : aucune vérification connue (ni 2 ni 3,"
            " et aucun rapport de livraison ne porte son run) — rien n'est écrit",
        )
    return vers, verif


def revenir(motif: str, environ: Mapping[str, str], o: Outils) -> Code:
    """Le retour arrière de Max : sa vérification choisie d'abord, puis une ligne au
    journal, l'API et la vérification."""
    motif = exiger_motif(motif)
    cb, pgpass, cle = prealables_communs(environ, o)
    vers, v = retour_et_verification(o, cb)
    image_presente(o)
    s = o.lanceur(
        journal_des_promotions(cb, "revenir", "--motif", motif.strip(), "--par", "Max")
    )
    r = etapes.json_de(s.stdout)
    apres: dict[str, Any] = (r or {}).get("apres") or {}
    encodage = apres.get("encodage_id")
    if s.code != 0 or not isinstance(encodage, int):
        raise Arret(Code.PREREQUIS, "le module 10 refuse le retour arrière", s.stderr)
    if encodage != vers:
        raise Arret(
            Code.INTERNE,
            f"le module 10 a remis l'encodage {encodage} en service ; la chaîne"
            f" attendait {vers}",
        )
    o.afficher(
        f"Journal : retour arrière inscrit, encodage {encodage} en service"
        " (préproduction)."
    )
    resultat = deployer(o, cb, pgpass, cle, encodage, None)
    o.afficher(f"API de préproduction : /v1/info désigne l'encodage {encodage}.")
    resultat |= verifier(o, cb, encodage, v)
    o.afficher(f"Vérification tenue : {resultat['verification']}.")
    journaliser(o, {"geste": "revenir", "encodage": encodage} | resultat)
    return Code.PROMOTION_PROPOSEE


def etat(environ: Mapping[str, str], o: Outils) -> Code:
    """Le journal des promotions de la préproduction, motifs compris, et les trois
    dernières livraisons."""
    cb = cible(environ)
    s = o.lanceur(journal_des_promotions(cb, "etat"))
    r = etapes.json_de(s.stdout)
    if s.code != 0 or r is None:
        raise Arret(Code.PREREQUIS, "journal des promotions illisible", s.stderr)
    motifs = dict(
        ligne.split("\t", 1)
        for ligne in lignes(
            o.lanceur(
                psql(
                    "psql.motifs",
                    cb.dsn("verif_lecture"),
                    sql="SELECT promotion_id, motif FROM bench.promotions ORDER BY 1",
                )
            )
        )
        if "\t" in ligne
    )
    en_service: dict[str, Any] = r.get("en_service") or {}
    o.afficher(
        f"Préproduction ({cb.base}) — encodage en service :"
        f" {en_service.get('encodage_id') or '—'}"
    )
    for ligne in r.get("journal", []):
        o.afficher(
            f"  n° {ligne['promotion_id']} · {str(ligne['decide_le'])[:19]}"
            f" · {ligne['decision']} · encodage {ligne['encodage_id']}"
            f" (précédent {ligne['encodage_precedent_id'] or '—'})"
            f" · run {str(ligne['run_id'] or '—')[:8]} · {ligne['decide_par']}"
            f" · {motifs.get(str(ligne['promotion_id']), '')}"
        )
    for js in sorted(o.livraisons.glob("*.json"), reverse=True)[:3]:
        d = json.loads(js.read_text(encoding="utf-8"))
        o.afficher(
            f"  livraison {chemin_lisible(js)} : {d.get('verdict') or '—'},"
            f" code {d.get('code', '—')}"
        )
    return Code.PROMOTION_PROPOSEE
