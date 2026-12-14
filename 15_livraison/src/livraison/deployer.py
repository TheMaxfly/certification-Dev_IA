"""`livrer deployer --cible <nom>`, `livrer arreter --cible <nom>`, `livrer etat`.

L'ORDRE D'UN DÉPLOIEMENT : préalables (aucune écriture) → relevé avant → `up -d
--no-build` (les images sont celles de `construire`) → attente de `/sante` → santé →
journal. **Une santé rouge n'arrête pas la pile** : on la regarde ; le code de sortie
est 1, le journal dit le verdict, et la suite est un retour arrière proposé à Max.

UNE CIBLE À LA FOIS SUR LE POSTE (décision 3 du cadre) : staging et production partagent
la carte graphique, le conteneur `tei-api-modele` (nom fixe) et les sous-réseaux fixes
admis par `pg_hba.conf`. `deployer` refuse si l'autre cible tourne — **et, depuis la
0.1.3, si elle a encore des conteneurs arrêtés ou des réseaux** : après une extinction
du poste, les conteneurs restent, arrêtés, avec leurs réseaux, aux mêmes sous-réseaux.
Le refus nomme le geste, `livrer arreter --cible <autre>`. Sur le serveur, deux
machines : la même commande, lancée sur chacune avec l'hôte `serveur` — jamais un
`DOCKER_HOST` distant (la santé interroge `127.0.0.1`, `psql` et `migrate.py` visent
`localhost`, les montages seraient cherchés sur l'autre machine).

LA COMMANDE NE MIGRE JAMAIS : des migrations en attente sur la base de la cible sont un
refus (geste de Max, après sa sauvegarde).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from livraison import cibles, depot, images, journal, registre, sante
from livraison.cibles import Cible
from livraison.codes import Arret, Code
from livraison.depot import Etiquette
from livraison.images import Image
from livraison.journal import Entree, Relecture
from livraison.outils import (
    Commande,
    Outils,
    commande_affichee,
    json_objet,
    lignes,
    liste,
    objet,
)

DELAI_S = 180.0
PAUSE_S = 3.0
PHRASE_UNE_CIBLE = (
    "une cible à la fois sur le poste : staging et production partagent la carte"
    " graphique, le conteneur tei-api-modele et les sous-réseaux de la base — la cible"
    " {autre} tourne ({n} conteneurs) ; arrêtez-la d'abord (livrer arreter --cible"
    " {autre})"
)
PHRASE_RESTES = (
    "une cible à la fois sur le poste : la cible {autre} est arrêtée mais pas retirée"
    " ({conteneurs} conteneurs arrêtés, {reseaux} réseaux — ils restent après une"
    " extinction du poste, et ses sous-réseaux sont ceux de la cible {cible}) ;"
    " retirez-la d'abord (livrer arreter --cible {autre})"
)
PHRASE_RETOUR = "proposer un retour arrière à Max (livrer retour), jamais sans lui"
#: `livrer etat`, une cible qui ne tourne pas mais a laissé des conteneurs ou des
#: réseaux (après une extinction du poste) : l'état, et le geste qui la retire.
PHRASE_NON_RETIREE = (
    "arrêtée, non retirée ({conteneurs} conteneurs arrêtés, {reseaux} réseaux) ;"
    " retirez-la : livrer arreter --cible {nom}"
)
NON_RELEVE_APRES = "non relevé (aucun relevé de l'API postérieur au lever)"
PROGRAMME_METRIQUES = """
import json, urllib.request as u
try:
    r = u.urlopen("http://127.0.0.1:8010/metrics", timeout=5)
    statut, texte = r.status, r.read().decode()
except Exception as e:
    statut, texte = getattr(e, "code", 0), ""
somme = lambda nom: sum(float(l.rsplit(" ", 1)[1]) for l in texte.splitlines()
                        if l.startswith(nom + "{") or l.startswith(nom + " "))
print(json.dumps({"statut": statut, "appels": somme("api_modele_llm_appels_total"),
                  "cout": somme("api_modele_llm_cout_usd_total")}))
"""


@dataclass(frozen=True)
class Plan:
    """Ce qu'un déploiement lève : la cible, l'étiquette, ses images, ses fichiers."""

    cible: Cible
    etiquette: Etiquette
    images: list[Image]


# --------------------------------------------------------------------------- #
#  Les préalables
# --------------------------------------------------------------------------- #


def en_marche(o: Outils, projet: str) -> list[str]:
    s = o.lanceur(
        Commande(
            f"docker.ps.{projet}",
            (
                "docker",
                "ps",
                "--filter",
                f"label=com.docker.compose.project={projet}",
                "--format",
                "{{.Names}}",
            ),
            dossier=o.racine,
        )
    )
    if s.code != 0:
        raise Arret(Code.PREREQUIS, "docker ne répond pas", s.stderr)
    return lignes(s)


def restes(o: Outils, projet: str) -> tuple[list[str], list[str]]:
    """Ce qu'un projet laisse sur le poste, en marche ou non : ses conteneurs (`docker
    ps -a`) et ses réseaux, par l'étiquette de projet de Compose."""
    s = o.lanceur(
        Commande(
            f"docker.ps.tous.{projet}",
            (
                "docker",
                "ps",
                "-a",
                "--filter",
                f"label=com.docker.compose.project={projet}",
                "--format",
                "{{.Names}}",
            ),
            dossier=o.racine,
        )
    )
    r = o.lanceur(
        Commande(
            f"docker.reseaux.{projet}",
            (
                "docker",
                "network",
                "ls",
                "--filter",
                f"label=com.docker.compose.project={projet}",
                "--format",
                "{{.Name}}",
            ),
            dossier=o.racine,
        )
    )
    if s.code != 0 or r.code != 0:
        raise Arret(Code.PREREQUIS, "docker ne répond pas", s.stderr + r.stderr)
    return lignes(s), lignes(r)


def exiger_autre_arretee(o: Outils, cible: Cible) -> None:
    """L'autre cible ne tourne pas, et n'a laissé ni conteneur ni réseau."""
    autre = cibles.lire(cible.autre, cible.fichier_env.parent, hote=cible.hote)
    tournent = en_marche(o, autre.projet)
    if tournent:
        raise Arret(
            Code.PREREQUIS, PHRASE_UNE_CIBLE.format(autre=autre.nom, n=len(tournent))
        )
    conteneurs, reseaux = restes(o, autre.projet)
    if conteneurs or reseaux:
        raise Arret(
            Code.PREREQUIS,
            PHRASE_RESTES.format(
                autre=autre.nom,
                cible=cible.nom,
                conteneurs=len(conteneurs),
                reseaux=len(reseaux),
            ),
        )


def exiger_fichiers(o: Outils, cible: Cible) -> None:
    """Les fichiers d'environnement existent (jamais ouverts) ; pour le staging, sa clé
    de session et le fichier de mots de passe de la préproduction ; avec le monitorage
    (0.2.0), les deux fichiers que la sonde monte, des fichiers — ni absents, ni des
    dossiers : absent, Docker créerait un dossier à sa place, sans erreur."""
    manquent = [f for f in cibles.ENV_MODULES if not (o.racine / f).is_file()]
    if cible.nom == "staging" and not (o.racine / cible.env_propre).is_file():
        manquent.append(
            f"{cible.env_propre} (la clé de session du staging, une ligne"
            " APPLICATION_CLE_SESSION=… : geste de Max)"
        )
    if manquent:
        raise Arret(Code.PREREQUIS, f"fichiers absents : {', '.join(manquent)}")
    if cible.nom == "staging":
        chemin = o.environ.get(cibles.VARIABLE_PGPASS_PREPROD, "")
        if not chemin or not (o.racine / chemin).is_file():
            raise Arret(
                Code.PREREQUIS,
                f"{cibles.VARIABLE_PGPASS_PREPROD} : le chemin du fichier de mots de"
                " passe de l'API pour la préproduction (celui de la chaîne) — absente,"
                " ou le fichier n'existe pas",
            )
    for f in cibles.fichiers_sonde(cible, o.racine):
        if not f.exists() or f.is_dir():
            nom = f.relative_to(o.racine) if f.is_relative_to(o.racine) else f
            raise Arret(
                Code.PREREQUIS,
                f"fichier de la sonde {'absent' if not f.exists() else 'en dossier'} :"
                f" {nom} — un fichier est attendu (monté par le Compose du 13 ; absent,"
                " Docker créerait un dossier à sa place)",
            )


def exiger_migrations_appliquees(o: Outils, cible: Cible) -> tuple[int, int]:
    appliquees, attente = sante.migrations(o, cible.base)
    if attente:
        raise Arret(
            Code.PREREQUIS,
            f"migrations en attente sur {cible.base} : {attente} ; appliquez-les"
            " d'abord (geste de Max, après sa sauvegarde) — livrer ne migre jamais",
        )
    return appliquees, attente


def texte_migrations(o: Outils, base: str) -> str:
    try:
        a, e = sante.migrations(o, base)
    except Arret as arret:
        return arret.motif
    return f"{a} appliquées, {e} en attente ({base})"


# --------------------------------------------------------------------------- #
#  Le compteur des appels facturés, l'attente
# --------------------------------------------------------------------------- #


def valeur_prometheus(o: Outils, requete: str) -> float | None:
    statut, corps = sante.lire_json(
        o, f"http://127.0.0.1:{sante.PORT_PROMETHEUS}/api/v1/query?query={requete}"
    )
    if statut != 200:
        return None
    resultat = liste(objet(corps.get("data")).get("result"))
    if not resultat:
        return 0.0
    valeur = liste(objet(resultat[0]).get("value"))
    return float(str(valeur[1])) if len(valeur) == 2 else None


def releve_api_posterieur(o: Outils, depuis: datetime) -> bool:
    """La cible `api` de Prometheus a-t-elle un relevé réussi, commencé après
    l'instant de référence ? Sinon, la valeur que Prometheus rend est la dernière du
    conteneur quitté (0.1.2, écart 28)."""
    api = [c for c in sante.lire_cibles(o) if c.job == "api"]
    return bool(api) and api[0].sante == "up" and sante.posterieur(api[0], depuis)


def compteur(o: Outils, cible: Cible, depuis: datetime | None = None) -> str:
    """Les appels au modèle de langage et leur coût, comptés par l'API depuis son
    démarrage : `/metrics` lu dans son conteneur, la voie du conteneur en marche ; en
    production (le 13 restreint `/metrics` au réseau de collecte : 404 dans le
    conteneur), par Prometheus.

    APRÈS UN LEVER (`depuis` : l'instant de référence), la valeur de Prometheus n'est
    acceptée que si l'API y a un relevé réussi postérieur ; sinon « non relevé » —
    jamais un chiffre de l'ancien conteneur. Le compteur « avant » (`depuis` absent) est
    lu sur ce qui tourne."""
    if not en_marche(o, cible.projet):
        return "non relevé (pile arrêtée)"
    s = o.lanceur(
        Commande(
            "docker.exec.metriques",
            (
                "docker",
                "exec",
                f"{cible.projet}-api-1",
                "python",
                "-c",
                PROGRAMME_METRIQUES,
            ),
            dossier=o.racine,
        )
    )
    lu = json_objet(s.stdout) if s.code == 0 else {}
    if lu.get("statut") == 200:
        appels, cout = float(str(lu.get("appels"))), float(str(lu.get("cout")))
    elif cible.avec_monitorage:
        if depuis is not None and not releve_api_posterieur(o, depuis):
            return NON_RELEVE_APRES
        a = valeur_prometheus(o, "sum(api_modele_llm_appels_total)")
        c = valeur_prometheus(o, "sum(api_modele_llm_cout_usd_total)")
        if a is None or c is None:
            return "non relevé (Prometheus ne répond pas)"
        appels, cout = a, c
    else:
        return "non relevé (/metrics de l'API illisible)"
    return f"{appels:.0f} appels, {cout:.6f} $"


def attendre(o: Outils, url: str, delai: float = DELAI_S) -> None:
    debut = o.horloge()
    while True:
        statut, _ = o.http(url)
        if statut == 200:
            return
        if o.horloge() - debut > delai:
            raise Arret(
                Code.DEPLOIEMENT,
                f"{url.split('/', 3)[-1]} ne répond pas après {int(delai)} s",
            )
        o.dormir(PAUSE_S)


# --------------------------------------------------------------------------- #
#  Lever, vérifier, journaliser
# --------------------------------------------------------------------------- #


def lever_et_verifier(
    o: Outils,
    entree: Entree,
    cible: Cible,
    at: sante.Attendus,
    leves: list[Commande],
    relire: Relecture | None,
) -> Code:
    """Lance les commandes Compose, attend, vérifie, journalise — dans tous les cas.

    Deux durées au journal : « Pile prête », du lancement des commandes Compose à
    `/sante` 200 ; « Durée », le geste entier, santé et attente de Prometheus comprises.
    L'instant de référence de la santé et du compteur « après » est celui où `/sante`
    a répondu ; si la pile n'a jamais répondu, celui du compteur est la fin des
    commandes Compose."""
    t0 = o.horloge()
    code = Code.OK
    reference: datetime | None = None
    try:
        for commande in leves:
            s = o.lanceur(commande)
            if s.code != 0:
                raise Arret(
                    Code.DEPLOIEMENT,
                    f"{commande.nom} : la pile ne se lève pas",
                    s.stderr,
                )
        reference = o.maintenant()
        attendre(o, f"http://127.0.0.1:{cible.port_application}/sante")
        entree.pile_prete_s = o.horloge() - t0
        depuis = reference = o.maintenant()
        entree.controles = sante.verifier(
            o, cible, at, depuis=depuis, notes=entree.notes
        )
        if sante.verte(entree.controles):
            entree.verdict = "santé verte"
        else:
            entree.verdict = "santé rouge"
            entree.notes.append(f"La pile n'est pas arrêtée : {PHRASE_RETOUR}.")
            code = Code.SANTE_ROUGE
    except Arret as arret:
        entree.verdict = f"échec : {arret.motif}"
        entree.notes.append(f"La pile est laissée telle quelle : {PHRASE_RETOUR}.")
        code = arret.code
    entree.migrations_apres = texte_migrations(o, cible.base)
    entree.compteur_apres = compteur(o, cible, reference or o.maintenant())
    entree.duree_s = o.horloge() - t0
    chemin = journal.ecrire(o, entree, relire=relire)
    for ligne in sante.lignes_verdict(entree.controles):
        o.afficher(f"  {ligne}")
    o.afficher(f"{entree.verdict} — journal : 15_livraison/journal/{chemin.name}")
    if code != Code.OK:
        o.afficher(PHRASE_RETOUR)
    return code


def nouvelle_entree(
    o: Outils, cible: Cible, etiquette: Etiquette, geste: str
) -> Entree:
    return Entree(
        cible=cible.nom,
        geste=geste,
        etiquette=etiquette.nom,
        commit=etiquette.commit,
        debut=o.maintenant(),
        utilisateur=o.utilisateur(),
        hote=cible.hote,
        fichiers_hote=cibles.HOTES[cible.hote],
        documentation=cible.documentation,
    )


def deployer(
    o: Outils,
    nom: str,
    *,
    a_blanc: bool = False,
    relire: Relecture | None = None,
    hote: str = cibles.HOTE_DEFAUT,
    secours: str | None = None,
    swagger: bool = False,
) -> Code:
    cible = cibles.lire(nom, hote=hote, swagger=swagger)
    if a_blanc:
        return a_blanc_deployer(o, cible)
    etiquette = depot.exiger_etiquette(o)
    liste = images.images_de(o, etiquette.nom)
    exiger_autre_arretee(o, cible)
    exiger_fichiers(o, cible)
    presentes = images.presentes(o, liste)
    derogation = registre.exiger_provenance(o, etiquette.nom, presentes, secours)
    exiger_migrations_appliquees(o, cible)
    at = sante.attendus(o, etiquette.nom, cible)
    entree = nouvelle_entree(o, cible, etiquette, "déploiement")
    entree.images = images.avec_construction(o, etiquette.nom, presentes)
    if derogation:
        entree.notes.append(derogation)
    entree.migrations_avant = texte_migrations(o, cible.base)
    entree.compteur_avant = compteur(o, cible)
    tournaient = en_marche(o, cible.projet)
    if tournaient:
        entree.notes.append(
            f"La cible tournait ({len(tournaient)} conteneurs) : servies avant —"
            f" {servies_texte(o, cible)}."
        )
    up = cibles.commande_compose(cible, o, "up", "-d", "--no-build", "--remove-orphans")
    o.afficher(
        f"Déploiement de {etiquette.nom} sur {cible.nom} ({cible.projet}, hôte"
        f" {cible.hote})."
    )
    o.afficher(texte_documentation(cible))
    return lever_et_verifier(o, entree, cible, at, [up], relire)


def texte_documentation(cible: Cible) -> str:
    """La ligne qui dit si l'option `--swagger` est demandée."""
    demandee = "demandée" if cible.swagger else "non demandée"
    return (
        f"Documentation de l'API : {cible.documentation} — option --swagger {demandee}."
    )


def servies_texte(o: Outils, cible: Cible) -> str:
    lues = sante.servies(o, cible.projet)
    return ", ".join(f"{s} {i}" for s, i in sorted(lues.items())) or "aucune"


def a_blanc_deployer(o: Outils, cible: Cible) -> Code:
    """Ce que `deployer` ferait : chaque préalable, son verdict ; les commandes, dans
    l'ordre. Rien n'est lancé que des lectures."""
    o.afficher(
        f"À blanc — déploiement sur {cible.nom} ({cible.projet}, {cible.base}, hôte"
        f" {cible.hote})."
    )
    o.afficher(texte_documentation(cible))
    reference = depot.etiquette_de_head(o) or "HEAD"
    verifs: list[tuple[str, Callable[[], object]]] = [
        ("étiquette", lambda: depot.exiger_etiquette(o)),
        ("autre cible arrêtée", lambda: exiger_autre_arretee(o, cible)),
        ("fichiers d'environnement", lambda: exiger_fichiers(o, cible)),
        (
            "images présentes",
            lambda: images.presentes(o, images.images_de(o, reference)),
        ),
        (
            "images venues du registre",
            lambda: registre.exiger_provenance(
                o,
                reference,
                images.presentes(o, images.images_de(o, reference)),
                None,
            ),
        ),
        ("migrations appliquées", lambda: exiger_migrations_appliquees(o, cible)),
    ]
    for libelle, verif in verifs:
        try:
            verif()
            o.afficher(f"  préalable tenu : {libelle}")
        except Arret as arret:
            o.afficher(f"  refuserait : {libelle} — {arret.motif}")
    up = cibles.commande_compose(cible, o, "up", "-d", "--no-build", "--remove-orphans")
    o.afficher("Commandes :")
    o.afficher(f"  {commande_affichee(up, o.racine)}")
    o.afficher(
        f"  attente de http://127.0.0.1:{cible.port_application}/sante (≤ 180 s)"
    )
    o.afficher(f"  livrer sante --cible {cible.nom} ; journal 15_livraison/journal/")
    return Code.OK


def reference_de_sante(
    o: Outils, cible: Cible, etiquette: str | None = None
) -> tuple[Etiquette, str]:
    """La référence de `livrer sante`, et d'où elle vient (0.1.2, écart 27) : ce qui
    est déployé, pas l'arbre de travail. L'étiquette demandée ; sinon celle du dernier
    journal de la cible, quel que soit son verdict (la dernière que `livrer` y a
    posée) ; sinon celle de HEAD ; sinon refus. L'étiquette retenue doit être annotée
    et connue."""
    if etiquette:
        nom, provenance = etiquette, "demandée"
    else:
        precedent = journal.dernier(o, cible.nom)
        if precedent is not None:
            nom = journal.etiquette_de(precedent, cible.nom)
            provenance = "dernier journal de la cible"
        else:
            tete = depot.etiquette_de_head(o)
            if tete is None:
                raise Arret(
                    Code.PREREQUIS,
                    f"aucun journal pour la cible {cible.nom}, et HEAD n'est à aucune"
                    " étiquette : nommer la référence (livrer sante --cible"
                    f" {cible.nom} --etiquette <étiquette>)",
                )
            nom, provenance = tete, "étiquette de HEAD, aucun journal pour la cible"
    return depot.etiquette_connue(o, nom), provenance


def verifier_sante(
    o: Outils,
    nom: str,
    etiquette: str | None = None,
    hote: str = cibles.HOTE_DEFAUT,
    swagger: bool = False,
) -> Code:
    """`livrer sante` : les contrôles, aux versions de ce qui a été déployé sur la cible
    (`reference_de_sante`)."""
    cible = cibles.lire(nom, hote=hote, swagger=swagger)
    reference, provenance = reference_de_sante(o, cible, etiquette)
    controles = sante.verifier(o, cible, sante.attendus(o, reference.nom, cible))
    for ligne in sante.lignes_verdict(controles):
        o.afficher(ligne)
    verte = sante.verte(controles)
    o.afficher(
        f"Santé {cible.nom} ({reference.nom} — {provenance}) :"
        f" {'verte' if verte else 'ROUGE'}."
    )
    return Code.OK if verte else Code.SANTE_ROUGE


def arreter(
    o: Outils,
    nom: str,
    *,
    relire: Relecture | None = None,
    hote: str = cibles.HOTE_DEFAUT,
) -> Code:
    """`docker compose down` de la cible : arrêtée **et retirée** — conteneurs, arrêtés
    compris, et réseaux. L'arrêt est ajouté à son dernier journal."""
    cible = cibles.lire(nom, hote=hote)
    marche = en_marche(o, cible.projet)
    conteneurs, reseaux = restes(o, cible.projet)
    t0 = o.horloge()
    s = o.lanceur(cibles.commande_compose(cible, o, "down", "--remove-orphans"))
    if s.code != 0:
        raise Arret(Code.DEPLOIEMENT, f"la cible {cible.nom} ne s'arrête pas", s.stderr)
    apres_c, apres_r = restes(o, cible.projet)
    bilan = (
        f"{len(conteneurs)} conteneurs (dont {len(marche)} en marche) et {len(reseaux)}"
        f" réseaux avant, {len(apres_c)} et {len(apres_r)} après"
    )
    o.afficher(f"Cible {cible.nom} arrêtée et retirée : {bilan}.")
    dernier = journal.dernier(o, cible.nom)
    if dernier is not None:
        journal.completer(
            o,
            dernier,
            f"Arrêt — {o.maintenant().strftime('%Y-%m-%d %H:%M:%S')} UTC",
            [
                f"`livrer arreter --cible {cible.nom}`, par `{o.utilisateur()}`",
                f"{bilan} ; {o.horloge() - t0:.0f} s",
            ],
            relire=relire,
        )
    return Code.OK if not (apres_c or apres_r) else Code.DEPLOIEMENT


def etat_de(o: Outils, cible: Cible) -> tuple[str, list[str]]:
    """Trois états : en marche ; arrêtée et retirée ; arrêtée, non retirée — des
    conteneurs arrêtés ou des réseaux restent (l'extinction du poste les laisse), avec
    le geste qui la retire. Rend aussi les conteneurs en marche."""
    tournent = en_marche(o, cible.projet)
    if tournent:
        return f"en marche, {len(tournent)} conteneurs", tournent
    conteneurs, reseaux = restes(o, cible.projet)
    if conteneurs or reseaux:
        texte = PHRASE_NON_RETIREE.format(
            conteneurs=len(conteneurs), reseaux=len(reseaux), nom=cible.nom
        )
        return texte, tournent
    return "arrêtée et retirée", tournent


def documentation_lue(o: Outils, cible: Cible) -> str:
    """L'état réel de la documentation d'une cible en marche, lu sur le port de l'API
    que Docker publie : ni l'option du terminal, ni le dernier journal. Une lecture qui
    échoue n'est pas une page fermée : « non lue », et la cause."""
    try:
        adresses = sante.adresses_api(o, cible.projet)
    except sante.PortNonLu as e:
        return f"non lue ({e})"
    return f"ouverte ({', '.join(adresses)})" if adresses else "fermée"


def etat(o: Outils, hote: str = cibles.HOTE_DEFAUT) -> Code:
    """Les deux cibles : leur état (en marche ; arrêtée et retirée ; arrêtée, non
    retirée, avec le geste), les images servies, le dernier journal ; en marche, la
    documentation de l'API : ouverte, fermée ou non lue."""
    for nom in cibles.NOMS:
        cible = cibles.lire(nom, hote=hote)
        texte, tournent = etat_de(o, cible)
        dernier = journal.dernier(o, nom)
        o.afficher(f"{nom} ({cible.projet}) : {texte}")
        if tournent:
            o.afficher(f"  servies : {servies_texte(o, cible)}")
        o.afficher(f"  dernier journal : {dernier.name if dernier else '—'}")
        if tournent:
            o.afficher(f"  documentation de l'API : {documentation_lue(o, cible)}")
    return Code.OK
