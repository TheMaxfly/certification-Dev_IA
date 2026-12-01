"""La ligne de commande du banc (voir `api_modele.banc_reponse`).

    B="uv run --env-file .env python -m api_modele.banc_reponse"
    $B essai <profil> "<question>" [--temperature T] [--longueur-max N] [--mode M]
    $B estimer <profil> <jeu> [--mode M]
    $B estimer-scenarios <profil> <fichier.csv>
    DATABASE_URL=… $B mesurer <profil> <jeu> [--mode M] [--experience E] [--etape E]
    DATABASE_URL=… $B scenarios <profil> <fichier.csv> [--etape E]
    DATABASE_URL=… $B reprendre <dossier du run>
    $B relire <dossier du run>           # selon les règles d'aujourd'hui, sans appel
    $B etiqueter                         # les runs déjà faits, a posteriori
    $B registre <profil>=<run_id> …      # une version par profil, liée à son run

Codes de sortie : 0 fait ; 2 refusé avant tout appel (configuration, jeu, commit,
plafond, fichier) ; 3 run interrompu (plafond atteint, fournisseur en échec) ; 4 run
mesuré mais non enregistré (la charge reste dans son dossier : `reprendre`).
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import re
import secrets
import sys
from collections.abc import Callable, Generator, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

from fastapi.testclient import TestClient

from api_modele import base, journal
from api_modele.application import creer_application
from api_modele.banc_reponse import enregistrement, jeu
from api_modele.banc_reponse.espion import Espion
from api_modele.banc_reponse.mesure import (
    CRITERE,
    MODES,
    Banc,
    Estimation,
    PlafondDepasse,
    Run,
    Tour,
    essai_appel,
    estimer,
    estimer_scenarios,
    garder_plafond,
    mesurer,
    metriques,
    metriques_scenarios,
    relire,
    scenarios,
    verdict,
)
from api_modele.configuration import ConfigurationInvalide, Profil, charger
from api_modele.etat import EtatApi

SPEC = "E3-etape3-06"
COLONNES_SCENARIOS = (
    "scenario",
    "tour",
    "question_libraire",
    "question_autonome_attendue",
    "serie_attendue_id",
)
IDENTIFIANT_QUESTION = re.compile(r"^Q\d{3}$")


class BancRefuse(Exception):
    """Refus avant tout appel."""


def horodatage() -> str:
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")


def afficher(donnees: object) -> None:
    print(json.dumps(donnees, ensure_ascii=False, indent=1, default=str))


@contextmanager
def ouvrir(environ: Mapping[str, str]) -> Generator[Banc]:
    """L'API dans le processus, sous une clé de consommateur tirée pour ce seul
    lancement, sans limite de débit ; l'espion écoute les appels aux fournisseurs.
    L'API lit ses clés dans le même environnement que sa configuration : celles des
    fournisseurs, et celles des traces si `API_MODELE_TRACES` est vrai (chaque appel
    de la route est alors tracé, et la file des traces est vidée à la sortie, quand
    l'API dans le processus s'arrête)."""
    cle = secrets.token_urlsafe(32)
    reglages = replace(
        charger({**environ, "API_MODELE_CLES": f"banc:{cle}"}),
        debit_par_minute=100_000,
    )
    if reglages.modele_langage.verifier_modeles:
        raise BancRefuse(
            "API_MODELE_VERIFIER_MODELES doit valoir faux : le banc n'interroge pas"
            " la liste des modèles"
        )
    application = creer_application(reglages, environ=environ)
    espion = Espion()
    with espion.ecouter(), TestClient(application) as api:
        etat = cast(EtatApi, application.state.etat)
        yield Banc(
            api,
            cle,
            reglages.modele_langage,
            etat.pseudonymes,
            espion,
            catalogue=lambda: lire_le_catalogue(etat),
        )


def lire_le_catalogue(etat: EtatApi) -> list[str]:
    """Les titres du catalogue, par la connexion de l'API (lecture seule), pour le
    compte des titres que le complément nomme sans les déclarer."""
    with base.transaction(etat.pool, etat.reglages) as cx:
        return [str(t) for (t,) in cx.execute(base.SQL_TITRES_DU_CATALOGUE)]


def lire_scenarios(fichier: Path) -> tuple[list[Tour], str]:
    """Les tours des scénarios écrits par Max, dans l'ordre, et l'empreinte SHA-256
    du fichier. Premier tour : une question du jeu gelé, par son identifiant."""
    donnees = fichier.read_bytes()
    empreinte = hashlib.sha256(donnees).hexdigest()
    lecteur = csv.DictReader(donnees.decode("utf-8").splitlines())
    if tuple(lecteur.fieldnames or ()) != COLONNES_SCENARIOS:
        raise BancRefuse(f"colonnes attendues : {', '.join(COLONNES_SCENARIOS)}")
    tours: list[Tour] = []
    for ligne in lecteur:
        question = ligne["question_libraire"].strip()
        if not question or not ligne["question_autonome_attendue"].strip():
            raise BancRefuse(f"tour vide : {ligne['scenario']}-{ligne['tour']}")
        if IDENTIFIANT_QUESTION.fullmatch(question):
            question = jeu.texte_de(question)
        serie = ligne["serie_attendue_id"].strip()
        tours.append(
            Tour(
                scenario=ligne["scenario"].strip(),
                tour=int(ligne["tour"]),
                question=question,
                question_autonome_attendue=ligne["question_autonome_attendue"].strip(),
                serie_attendue_id=int(serie) if serie else None,
            )
        )
    tours.sort(key=lambda t: (t.scenario, t.tour))
    par_scenario: dict[str, list[int]] = {}
    for t in tours:
        par_scenario.setdefault(t.scenario, []).append(t.tour)
    if len(par_scenario) != 5 or any(
        not 2 <= len(n) <= 5 or n != list(range(1, len(n) + 1))
        for n in par_scenario.values()
    ):
        raise BancRefuse("5 scénarios de 2 à 5 tours, numérotés à partir de 1")
    return tours, empreinte


def parametres_du_run(
    run: Run,
    profil: Profil,
    designation: str,
    taille: int,
    empreinte_jeu: str,
    git: Mapping[str, str],
    estimation: Estimation,
    plafond: float,
    caracteres_par_jeton: float,
) -> dict[str, object]:
    c = run.contexte
    return {
        "profil": profil.nom,
        "fournisseur": profil.fournisseur,
        "modele_demande": profil.modele,
        "modele_rendu": ",".join(sorted(run.modeles_rendus)) or profil.modele,
        "statut_profil": profil.statut,
        "reglages": c.get("reglages"),
        "reglages_appliques": c.get("reglages_appliques"),
        "jeu": designation,
        "taille_jeu": str(taille),
        "jeu_empreinte": empreinte_jeu,
        "commit": git["commit"],
        "branche": git["branche"],
        "corpus_id": str(c.get("corpus_id")),
        "encodage_id": str(c.get("encodage_id")),
        "version_api": str(c.get("version_api")),
        "date_appel": str(c.get("date_appel")),
        "plafond_usd": str(plafond),
        "estimation_usd": str(round(estimation.cout_usd, 6)),
        "caracteres_par_jeton": str(caracteres_par_jeton),
        "critere": CRITERE,
        "statut_run": run.statut,
        "motif_interruption": str(run.motif_interruption),
        **enregistrement.empreintes_du_run(enregistrement.fichiers_du_run()),
    }


def enregistrer(
    banc_: Banc,
    run: Run,
    nom: str,
    parametres: dict[str, object],
    mesures: dict[str, float],
    resultat: dict[str, object],
    dsn: str,
    experience: str = enregistrement.EXPERIENCE,
) -> int:
    """Textes hors dépôt, run MLflow (dans `experience`), ligne `eval_runs` ; le code
    de sortie."""
    mode = str(parametres.get("mode", "strict"))
    dossier = enregistrement.dossier_du_run(nom)
    enregistrement.ecrire_textes(dossier, nom, run.textes)
    pieces: dict[str, object] = {
        "par_question.json": run.par_question,
        "resume.json": resultat,
    }
    for chemin, contenu in pieces.items():
        enregistrement.ecrire_json(dossier / chemin, contenu)
    charge = enregistrement.charge_mlflow(
        nom,
        {
            "spec": SPEC,
            "profil": run.profil,
            "statut_profil": str(parametres["statut_profil"]),
            "mode": mode,
            **enregistrement.etiquettes_du_run(
                run.profil,
                banc_.modele_langage.profil_actif,
                enregistrement.invite_version(str(parametres["commit"])),
                run.statut,
                run.motif_interruption,
                cast(Mapping[str, object] | None, resultat.get("verdict")),
                str(parametres["etape"]),
            ),
        },
        parametres,
        {k: float(v) for k, v in mesures.items()},
        pieces,
        fichiers=enregistrement.fichiers_du_run(),
        experience=experience,
    )
    code = 3 if run.statut == "interrompu" else 0
    try:
        run_id = enregistrement.journaliser_mlflow(charge, dossier)
        c = run.contexte
        enregistrement.inscrire_eval_run(
            dsn,
            run_id,
            str(c.get("corpus_id", "v2")),
            int(cast(int, c.get("encodage_id", 3))),
            enregistrement.note_eval_run(nom, mode),
        )
    except Exception as exc:  # la mesure est faite : la garder, dire comment reprendre
        print(
            f"run mesuré, NON enregistré ({type(exc).__name__}) ; tout est dans"
            f" {dossier} — reprendre : python -m api_modele.banc_reponse reprendre"
            f" {dossier}",
            file=sys.stderr,
        )
        return 4
    enregistrement.ecrire_json(dossier / "run_id.json", {"run_id": run_id, "nom": nom})
    afficher({"run_id": run_id, "dossier": str(dossier), **resultat})
    return code


def commande_essai(banc_: Banc, args: argparse.Namespace) -> int:
    profil = banc_.profil(args.profil)
    chiffres, appel = essai_appel(
        banc_, profil, args.question, args.temperature, args.longueur_max, args.mode
    )
    texte = appel.texte
    chiffres["git"] = enregistrement.etat_git()
    suffixe = "" if args.temperature is None else f"_t{args.temperature}"
    suffixe += "" if args.longueur_max is None else f"_l{args.longueur_max}"
    suffixe += "" if args.mode == "strict" else f"_{args.mode}"
    dossier = enregistrement.dossier_du_run(
        f"{horodatage()}_{profil.nom}{suffixe}", enregistrement.SORTIES / "essais"
    )
    enregistrement.ecrire_json(dossier / "essai.json", chiffres)
    if texte is not None:
        textes = {"reponse": texte}
        if appel.complement:
            textes["complement"] = appel.complement
        enregistrement.ecrire_textes(dossier, f"Essai — {profil.nom}", textes)
    afficher({"dossier": str(dossier), **chiffres})
    if texte is not None:
        print("\n--- réponse (contrôlée : aucun nom de membre) ---\n" + texte)
    if texte is not None and appel.complement:
        print(
            f"\n--- complément ({appel.corps.get('complement_etiquette')}) ---\n"
            + appel.complement
            + f"\ntitres : {', '.join(appel.corps.get('complement_titres') or [])}"
        )
    return 0 if chiffres["statut"] == 200 else 3


def commande_estimer(banc_: Banc, args: argparse.Namespace) -> int:
    profil = banc_.profil(args.profil)
    questions, empreinte = jeu.lire(args.jeu)
    estimation = estimer(banc_, profil, [q.texte for q in questions], mode=args.mode)
    plafond = banc_.modele_langage.plafond_run_usd
    afficher(
        {
            "profil": profil.nom,
            "mode": args.mode,
            "jeu": args.jeu,
            "jeu_empreinte": empreinte,
            **estimation.en_dict(),
            "plafond_usd": plafond,
            "sous_le_plafond": estimation.cout_usd <= plafond,
        }
    )
    return 0


def commande_estimer_scenarios(banc_: Banc, args: argparse.Namespace) -> int:
    profil = banc_.profil(args.profil)
    tours, empreinte = lire_scenarios(Path(args.fichier))
    estimation = estimer_scenarios(banc_, profil, tours)
    plafond = banc_.modele_langage.plafond_run_usd
    afficher(
        {
            "profil": profil.nom,
            "scenarios_empreinte": empreinte,
            **estimation.en_dict(),
            "plafond_usd": plafond,
            "sous_le_plafond": estimation.cout_usd <= plafond,
        }
    )
    return 0


def commande_relire(banc_: Banc, dossier: Path) -> int:
    """Un run mesuré, relu selon les règles d'aujourd'hui, sans appel à un fournisseur :
    le verdict d'alors reste dans `resume.json` et dans les métriques du run ; la
    relecture s'y ajoute (`relecture.json`, étiquettes, métriques `_relu`)."""
    resume = cast(
        dict[str, object],
        json.loads((dossier / "resume.json").read_text(encoding="utf-8")),
    )
    lignes = cast(
        list[dict[str, object]],
        json.loads((dossier / "par_question.json").read_text(encoding="utf-8")),
    )
    parametres = cast(dict[str, str], resume["parametres"])
    questions, _ = jeu.lire(parametres["jeu"])
    relues = relire(
        banc_,
        lignes,
        enregistrement.lire_textes(dossier),
        {q.question_id: q for q in questions},
    )
    avant = cast(dict[str, float], resume["metriques"])
    run = Run(
        parametres["profil"],
        par_question=relues,
        cout_reel_usd=float(avant["cout_usd"]),
    )
    apres = metriques(run)
    verdict_relu = verdict(apres)
    commit = enregistrement.etat_git()["commit"]
    relecture: dict[str, object] = {
        "commit": commit,
        "verdict_a_la_mesure": resume["verdict"],
        "verdict": verdict_relu,
        "refus_correct_hors_catalogue_a_la_mesure": avant[
            "refus_correct_hors_catalogue"
        ],
        "refus_correct_hors_catalogue": apres["refus_correct_hors_catalogue"],
        "catalogue_en_tort": apres["catalogue_en_tort"],
        "questions_changees": [
            r["question_id"] for r, x in zip(relues, lignes, strict=True) if r != x
        ],
    }
    enregistrement.ecrire_json(dossier / "relecture.json", relecture)
    run_id = str(
        json.loads((dossier / "run_id.json").read_text(encoding="utf-8"))["run_id"]
    )
    charge = enregistrement.charge_de_relecture(
        run_id,
        {
            "verdict": "tenu" if verdict_relu["tenu"] is True else "non_tenu",
            "verdict_a_la_mesure": (
                "tenu"
                if cast(dict[str, object], resume["verdict"])["tenu"] is True
                else "non_tenu"
            ),
            "relecture": commit[:7],
        },
        {
            "refus_correct_hors_catalogue_relu": float(
                apres["refus_correct_hors_catalogue"]
            ),
            "catalogue_en_tort": float(apres["catalogue_en_tort"]),
        },
        relecture,
    )
    fichier = enregistrement.ecrire_json(dossier / "mlflow_relecture.json", charge)
    print(enregistrement.par_le_module_10(fichier).strip().splitlines()[-1])
    afficher(relecture)
    return 0


def commande_mesurer(banc_: Banc, args: argparse.Namespace, dsn: str) -> int:
    git = enregistrement.exiger_commit()
    profil = banc_.profil(args.profil)
    questions, empreinte = jeu.lire(args.jeu)
    plafond = banc_.modele_langage.plafond_run_usd
    estimation = estimer(banc_, profil, [q.texte for q in questions], mode=args.mode)
    garder_plafond(estimation, plafond)
    run = mesurer(banc_, profil, questions, plafond, args.mode)
    mesures = metriques(run) | {"estimation_cout_usd": round(estimation.cout_usd, 6)}
    mode = "" if args.mode == "strict" else f"{args.mode}-"
    nom = f"{profil.nom}-{mode}{jeu.nom_court(args.jeu)}-{horodatage()}"
    parametres = parametres_du_run(
        run,
        profil,
        args.jeu,
        len(questions),
        empreinte,
        git,
        estimation,
        plafond,
        banc_.modele_langage.caracteres_par_jeton,
    ) | {"mode": args.mode, "experience": args.experience, "etape": args.etape}
    resultat: dict[str, object] = {
        "nom": nom,
        "statut": run.statut,
        "motif_interruption": run.motif_interruption,
        "metriques": mesures,
        "verdict": verdict(mesures),
        "parametres": parametres,
    }
    return enregistrer(
        banc_, run, nom, parametres, mesures, resultat, dsn, args.experience
    )


def commande_scenarios(banc_: Banc, args: argparse.Namespace, dsn: str) -> int:
    git = enregistrement.exiger_commit()
    profil = banc_.profil(args.profil)
    if jeu.empreinte() != jeu.EMPREINTE:
        raise jeu.JeuRefuse("empreinte du jeu : rien n'est mesuré")
    tours, empreinte = lire_scenarios(Path(args.fichier))
    plafond = banc_.modele_langage.plafond_run_usd
    estimation = estimer_scenarios(banc_, profil, tours)
    garder_plafond(estimation, plafond)
    run = scenarios(banc_, profil, tours, plafond)
    mesures = metriques_scenarios(run) | {
        "estimation_cout_usd": round(estimation.cout_usd, 6)
    }
    nom = f"{profil.nom}-scenarios-{horodatage()}"
    parametres = parametres_du_run(
        run,
        profil,
        "scenarios",
        len(tours),
        jeu.EMPREINTE,
        git,
        estimation,
        plafond,
        banc_.modele_langage.caracteres_par_jeton,
    ) | {"scenarios_empreinte": empreinte, "etape": args.etape}
    resultat: dict[str, object] = {
        "nom": nom,
        "statut": run.statut,
        "motif_interruption": run.motif_interruption,
        "metriques": mesures,
        "parametres": parametres,
    }
    return enregistrer(banc_, run, nom, parametres, mesures, resultat, dsn)


def commande_reprendre(dossier: Path, dsn: str) -> int:
    """Rejouer l'enregistrement d'un run mesuré (MLflow, puis `eval_runs`)."""
    charge = cast(
        dict[str, object],
        json.loads((dossier / "mlflow_charge.json").read_text(encoding="utf-8")),
    )
    resultat = cast(
        dict[str, object],
        json.loads((dossier / "resume.json").read_text(encoding="utf-8")),
    )
    parametres = cast(dict[str, object], resultat["parametres"])
    run_id = enregistrement.journaliser_mlflow(charge, dossier)
    enregistrement.inscrire_eval_run(
        dsn,
        run_id,
        str(parametres["corpus_id"]),
        int(str(parametres["encodage_id"])),
        enregistrement.note_eval_run(
            str(resultat["nom"]), str(parametres.get("mode", "strict"))
        ),
    )
    enregistrement.ecrire_json(
        dossier / "run_id.json", {"run_id": run_id, "nom": resultat["nom"]}
    )
    afficher({"run_id": run_id, "dossier": str(dossier)})
    return 0


def profil_actif_declare(environ: Mapping[str, str]) -> str:
    """Le profil actif de la configuration, sans ouvrir l'API : la clé de consommateur
    qu'elle exige n'a pas à exister pour ces commandes, on en tire une."""
    cle = secrets.token_urlsafe(32)
    return charger(
        {**environ, "API_MODELE_CLES": f"banc:{cle}"}
    ).modele_langage.profil_actif


def commande_etiqueter(environ: Mapping[str, str]) -> int:
    """Les étiquettes a posteriori des runs déjà faits. Pas leurs artefacts : leurs
    invites sont celles de leur commit, pas celles du dépôt."""
    runs = enregistrement.etiquettes_des_runs_faits(profil_actif_declare(environ))
    charge = enregistrement.charge_des_etiquettes(runs)
    fichier = enregistrement.ecrire_json(
        enregistrement.SORTIES / f"etiquettes_{horodatage()}.json", charge
    )
    print(enregistrement.par_le_module_10(fichier).strip().splitlines()[-1])
    return 0


def commande_registre(couples: Sequence[str], environ: Mapping[str, str]) -> int:
    """Une version par profil, chacune liée au run désigné (`<profil>=<run_id>`). Le
    registre ne contrôle rien : le profil actif reste celui de `reglages.toml`."""
    qualifiants: dict[str, str] = {}
    for couple in couples:
        profil, _, run_id = couple.partition("=")
        qualifiants[profil] = run_id
    manquants = set(enregistrement.STADES) - set(qualifiants)
    if manquants or any(
        not enregistrement.RUN_ID.fullmatch(r) for r in qualifiants.values()
    ):
        raise BancRefuse(
            "registre : un <profil>=<run_id> par profil, "
            + ", ".join(enregistrement.STADES)
        )
    charge = enregistrement.charge_du_registre(
        qualifiants, profil_actif_declare(environ)
    )
    fichier = enregistrement.ecrire_json(
        enregistrement.SORTIES / f"registre_{horodatage()}.json", charge
    )
    print(enregistrement.par_le_module_10(fichier).strip().splitlines()[-1])
    return 0


def etape_admise(valeur: str) -> str:
    if not enregistrement.FORME_ETAPE.fullmatch(valeur):
        raise argparse.ArgumentTypeError(
            "étape : lettres, chiffres, « . », « _ », « - », 32 au plus"
        )
    return valeur


def experience_admise(valeur: str) -> str:
    if not enregistrement.FORME_EXPERIENCE.fullmatch(valeur):
        raise argparse.ArgumentTypeError(
            "expérience : lettres, chiffres, « . », « _ », « - », 64 au plus"
        )
    return valeur


def ajouter_etape(p: argparse.ArgumentParser) -> None:
    p.add_argument(
        "--etape",
        type=etape_admise,
        default=enregistrement.ETAPE,
        help=f"l'étiquette `etape` du run (défaut : {enregistrement.ETAPE}, E3 étape 3"
        " spec 06) ; sans effet pour estimer, qui ne crée pas de run",
    )


def ajouter_mode(p: argparse.ArgumentParser) -> None:
    p.add_argument(
        "--mode",
        choices=MODES,
        default="strict",
        help="le mode de la route (défaut : strict) ; en enrichi, le complément est"
        " mesuré à part, le critère porte sur la partie stricte",
    )


def analyser(argv: Sequence[str]) -> argparse.Namespace:
    parseur = argparse.ArgumentParser(prog="python -m api_modele.banc_reponse")
    sous = parseur.add_subparsers(dest="commande", required=True)
    p = sous.add_parser("essai", help="un appel, coût affiché avant et après")
    p.add_argument("profil")
    p.add_argument("question")
    p.add_argument("--temperature", type=float, default=None)
    p.add_argument("--longueur-max", type=int, default=None)
    ajouter_mode(p)
    for nom in ("estimer", "mesurer"):
        p = sous.add_parser(nom)
        p.add_argument("profil")
        p.add_argument("jeu", help="famille:F7,issue:hors_catalogue,…")
        ajouter_etape(p)
        ajouter_mode(p)
        if nom == "mesurer":
            p.add_argument(
                "--experience",
                type=experience_admise,
                default=enregistrement.EXPERIENCE,
                help="l'expérience MLflow du run (défaut :"
                f" {enregistrement.EXPERIENCE})",
            )
    for nom in ("scenarios", "estimer-scenarios"):
        p = sous.add_parser(nom)
        p.add_argument("profil")
        p.add_argument("fichier", help="le CSV des scénarios écrits par Max")
        ajouter_etape(p)
    p = sous.add_parser("relire", help="un run mesuré, selon les règles d'aujourd'hui")
    p.add_argument("dossier")
    p = sous.add_parser("reprendre", help="enregistrer un run déjà mesuré")
    p.add_argument("dossier")
    sous.add_parser("etiqueter", help="les étiquettes des runs déjà faits")
    p = sous.add_parser("registre", help="le registre de modèles")
    p.add_argument("qualifiants", nargs="+", help="<profil>=<run_id>")
    return parseur.parse_args(argv)


type Ouvreur = Callable[[Mapping[str, str]], AbstractContextManager[Banc]]


def principal(
    argv: Sequence[str],
    environ: Mapping[str, str] = os.environ,
    ouvreur: Ouvreur = ouvrir,
) -> int:
    args = analyser(argv)
    dsn = environ.get("DATABASE_URL", "")
    try:
        if args.commande in ("mesurer", "scenarios", "reprendre") and not dsn:
            raise BancRefuse(
                "DATABASE_URL absente : le DSN qui écrit `bench.eval_runs` (module 10)"
            )
        if args.commande == "reprendre":
            return commande_reprendre(Path(args.dossier), dsn)
        if args.commande == "etiqueter":
            return commande_etiqueter(environ)
        if args.commande == "registre":
            return commande_registre(args.qualifiants, environ)
        with ouvreur(environ) as banc_:
            if args.commande == "essai":
                return commande_essai(banc_, args)
            if args.commande == "estimer":
                return commande_estimer(banc_, args)
            if args.commande == "estimer-scenarios":
                return commande_estimer_scenarios(banc_, args)
            if args.commande == "relire":
                return commande_relire(banc_, Path(args.dossier))
            if args.commande == "mesurer":
                return commande_mesurer(banc_, args, dsn)
            return commande_scenarios(banc_, args, dsn)
    except ConfigurationInvalide as exc:
        afficher({"refus": "configuration", "ecarts": exc.ecarts})
        return 2
    except (
        BancRefuse,
        jeu.JeuRefuse,
        enregistrement.CommitRefuse,
        PlafondDepasse,
        ValueError,
        FileNotFoundError,
    ) as exc:
        afficher({"refus": str(exc)})
        return 2


if __name__ == "__main__":
    journal.configurer()
    sys.exit(principal(sys.argv[1:]))
