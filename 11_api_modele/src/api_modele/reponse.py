"""La route de réponse : une question → une réponse rédigée, tirée des seuls passages.

1. Avant tout appel : le profil (déclaré, disponible) et les réglages qu'il n'expose
   pas (422) ; l'entrée elle-même est validée par sa forme (`DemandeReponse`).
Sur un refus de débit du fournisseur (`rate_limited`), et rien d'autre : un seul nouvel
essai de l'appel refusé, après `Retry-After` (sinon 2 s), tracé dans `appels` ; refusé
encore, ou `Retry-After` au-delà de 10 s, le 503 `fournisseur_refus`, qui porte alors
`Retry-After` (`erreur_api`), comme tout 503 qui enveloppe un 429 du fournisseur.

2. Reformulation, s'il y a un historique et que `reformuler` est vrai : un premier
   appel écrit une question autonome (température 0, 150 jetons, fixés). Plus de 500
   caractères : la recherche se fait sur la question d'origine
   (`reformulation_ignoree = "trop_longue"`). Un nom de membre : 503, et la recherche
   n'a pas lieu.
3. Recherche : la fonction interne de `/v1/recherche`, mêmes réglages, même classement.
4. Aucun passage : en strict, 200, refus `aucun_passage`, SANS appel au modèle
   (déterministe, gratuit) ; en enrichi (question 33), l'appel a lieu, contexte vide
   de passages, et la partie stricte doit être ce refus (`refus_incoherent` sinon).
5. Contexte : par série, dans l'ordre du classement, la ligne de titre (`[S:<serie_id>]
   <titre> — <type> — tomes : … — <statut> — public : … — disponibilité : …
   [F:<fragment_id>]`) puis le texte du passage tel quel ; la question, l'historique
   plié. Appel de réponse, sortie contrainte par un schéma JSON strict — un par mode :
   en enrichi, l'invite de base plus le bloc du complément (`complement.md`), et le
   schéma gagne `complement` et `complement_titres`.
6. Contrôles de sortie, dans cet ordre — `schema`, `serie_inconnue`,
   `fragment_inconnu`, `refus_incoherent`, `pseudonyme`, `disponibilite`,
   `demographie`, puis en enrichi ceux du complément (`api_modele.complement`) —
   chacun : 503 `sortie_modele_invalide`, son motif, son compteur ; la sortie fautive
   n'est ni rendue ni journalisée ; pas de second essai.
7. Réponse : les séries citées complétées par leur titre et leur rang (pris dans la
   recherche, jamais chez le modèle), les séries de la recherche, le `contexte`. Dans
   le texte, chaque `[S:<serie_id>]` sans le titre du catalogue juste avant ni juste
   après le reçoit devant lui (le modèle propose, une règle dispose).

L'historique, la question, la question reformulée et la réponse n'entrent jamais au
journal ; seuls leurs nombres et les codes, par la ligne de la requête.
"""

from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Mapping
from typing import Any

from psycopg import Error as ErreurBase
from psycopg.errors import QueryCanceled
from psycopg_pool import PoolTimeout
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from api_modele import __version__, affirmations, base, complement, recherche
from api_modele.configuration import RACINE_MODULE, Profil
from api_modele.erreurs import ErreurApi
from api_modele.etat import EtatApi
from api_modele.fournisseurs import (
    STATUT_DEBIT,
    Appliques,
    Demandes,
    ErreurFournisseur,
    Messages,
    Role,
    Sortie,
)
from api_modele.modeles import (
    SCHEMA_REFORMULATION,
    SCHEMA_SORTIE,
    SCHEMA_SORTIE_ENRICHI,
    AppelModele,
    ContexteReponse,
    DemandeReponse,
    Latences,
    Metadonnees,
    MotifRefus,
    Passage,
    Recherche,
    ReglagesAppliques,
    ReglagesReponseAppliques,
    Reponse,
    Resultat,
    Serie,
    SerieCitee,
    SortieModele,
    SortieModeleEnrichi,
    SortieReformulation,
    Tour,
)
from api_modele.traces import SANS_TRACE, Trace

INVITES = RACINE_MODULE / "config" / "invites"
INVITE_REPONSE = (INVITES / "reponse.md").read_text(encoding="utf-8").strip()
INVITE_REFORMULATION = (
    (INVITES / "reformulation.md").read_text(encoding="utf-8").strip()
)
#: Le bloc du mode enrichi, ajouté à l'invite de base, qui ne change pas d'un mot.
INVITE_COMPLEMENT = (INVITES / "complement.md").read_text(encoding="utf-8").strip()
PASSAGES_ABSENTS = "(aucun passage)"

#: L'appel de reformulation : fixé, pas exposé (décision de la spec 03).
TEMPERATURE_REFORMULATION = 0.0
LONGUEUR_REFORMULATION = 150
#: Au-delà, la question reformulée n'est pas envoyée à la recherche.
REFORMULATION_MAX = 500
#: Un refus de débit : le nouvel essai, après `Retry-After`, sinon après cette attente.
ATTENTE_DEBIT_S = 2.0
#: Au-delà, pas de nouvel essai : le 503, plutôt qu'une requête qui reste ouverte.
ATTENTE_DEBIT_MAX_S = 10.0
LIBELLES = {
    "critique": "critique de tome",
    "synopsis_kitsu": "synopsis",
    "resume_serie": "résumé de série",
}
#: Un passage de critique de libraire (corpus v3) est servi sous le type `critique` ;
#: le modèle de langage le reçoit sous son propre libellé, reconnu au début de sa clé
#: de document, telle que la construction la pose.
PREFIXE_LIBRAIRE = "critique_libraire:"
LIBELLE_LIBRAIRE = "critique d'un libraire du réseau"
STATUTS_DE_SERIE = {"termine": "terminé", "en_cours": "en cours"}
DISPONIBILITES = {
    "edite_en_france": "édité en France",
    "seulement_au_japon": "seulement au Japon",
    "inconnue": "inconnue",
}
ETIQUETTES = {"libraire": "Libraire", "assistant": "Assistant"}
PHRASE_AUCUN_PASSAGE = (
    "Les passages disponibles ne permettent pas de répondre à cette question."
)
#: Le code d'une erreur de la couche des fournisseurs → son statut HTTP.
STATUTS: Mapping[str, int] = {
    "profil_inconnu": 422,
    "profil_indisponible": 422,
    "reglage_non_expose": 422,
    "fournisseur_injoignable": 503,
    "fournisseur_delai": 503,
    "fournisseur_refus": 503,
}


def plier(tours: list[Tour]) -> str:
    """L'historique en lignes étiquetées, dans l'ordre."""
    return "\n".join(f"{ETIQUETTES[t.role]} : {t.contenu}" for t in tours)


def entete(serie: Serie) -> str:
    """`[S:<serie_id>] <titre>` ; une œuvre hors catalogue n'a pas de `serie_id` :
    `[K:<kitsu_id>]`, qu'aucune citation ne peut viser."""
    if serie.serie_id is not None:
        return f"[S:{serie.serie_id}] {serie.titre}"
    return f"[K:{serie.kitsu_id}] {serie.titre}"


def tomes(m: Metadonnees) -> str:
    """Le nombre, tel quel pour la source `champ` ; pour toute autre, un minimum."""
    if m.nb_volumes is None:
        return "inconnu"
    if m.nb_volumes_source == "champ":
        return f"{m.nb_volumes} (champ)"
    return f"au moins {m.nb_volumes}"


def ce_que_dit_la_ligne(m: Metadonnees) -> str:
    """Auteur, tomes, statut, public, disponibilité : une valeur absente se dit
    « inconnu »."""
    statut = "statut inconnu" if m.statut is None else STATUTS_DE_SERIE[m.statut]
    disponibilite = DISPONIBILITES[m.disponibilite or "inconnue"]
    return (
        f"auteur : {m.auteurs or 'inconnu'} — tomes : {tomes(m)} — {statut}"
        f" — public : {m.demographie or 'inconnu'} — disponibilité : {disponibilite}"
    )


def libelle(p: Passage) -> str:
    """Le libellé du passage dans le contexte : celui de son type, sauf pour un
    passage de libraire."""
    if p.doc_key.startswith(PREFIXE_LIBRAIRE):
        return LIBELLE_LIBRAIRE
    return LIBELLES[p.type_document]


def contexte_des_passages(series: list[Serie]) -> str:
    """Les passages, série par série dans l'ordre du classement, textes tels quels ;
    chacun sous sa ligne de titre, qui porte son identifiant `[F:<fragment_id>]`, que
    la sortie cite."""
    return "\n\n".join(
        f"{entete(s)} — {libelle(p)}"
        f" — {ce_que_dit_la_ligne(s.metadonnees)} [F:{p.fragment_id}]\n{p.extrait}"
        for s in series
        for p in s.passages
    )


MARQUE_SERIE = re.compile(r"\[S:(\d+)\]")


def plat(texte: str) -> str:
    """Le texte sans casse ni rien d'autre que lettres et chiffres : un titre se
    retrouve ainsi malgré espaces, emphase, guillemets et ponctuation."""
    return re.sub(r"\W+", "", texte.casefold())


def accole(titre: str, marque: re.Match[str]) -> bool:
    """Le titre juste avant ou juste après la marque : la règle de `titrer`, que la
    mesure applique aussi au texte du modèle."""
    cle = plat(titre)
    avant = plat(marque.string[: marque.start()])
    apres = plat(marque.string[marque.end() :])
    return avant.endswith(cle) or apres.startswith(cle)


def titre_marque(serie_id: int, titre: str, texte: str) -> bool | None:
    """Le titre accolé à chaque marque de la série ; `None` si le texte ne la marque
    pas (rien à insérer, donc rien à juger)."""
    marques = [m for m in MARQUE_SERIE.finditer(texte) if int(m.group(1)) == serie_id]
    return all(accole(titre, m) for m in marques) if marques else None


def titrer(texte: str, series: list[Serie]) -> str:
    """Le titre du catalogue devant chaque `[S:<serie_id>]` qui ne l'a ni juste avant
    ni juste après ; une marque hors des séries rendues reste telle quelle."""
    titres = {s.serie_id: s.titre for s in series if s.serie_id is not None}

    def completer(m: re.Match[str]) -> str:
        titre = titres.get(int(m.group(1)))
        if titre is None or accole(titre, m):
            return m.group(0)
        return f"{titre} {m.group(0)}"

    return MARQUE_SERIE.sub(completer, texte)


def message_de_reponse(historique: str, question: str, series: list[Serie]) -> str:
    debut = f"{historique}\n\n" if historique else ""
    passages = contexte_des_passages(series) or PASSAGES_ABSENTS
    return f"{debut}Question : {question}\n\nPASSAGES :\n\n{passages}"


def invite_de(mode: str) -> str:
    """L'invite de base ; en enrichi, le bloc du complément à sa suite."""
    if mode == "enrichi":
        return f"{INVITE_REPONSE}\n\n{INVITE_COMPLEMENT}"
    return INVITE_REPONSE


def schema_de(mode: str) -> Mapping[str, object]:
    return SCHEMA_SORTIE_ENRICHI if mode == "enrichi" else SCHEMA_SORTIE


def sortie_invalide(
    etat: EtatApi, motif: str, role: Role, serie_id: int | None = None
) -> ErreurApi:
    """503 ; le motif, le rôle de l'appel, la série qu'une ligne de titre contredit ;
    jamais la sortie elle-même."""
    etat.metriques.sortie_invalide.labels(motif=motif).inc()
    details: dict[str, object] = {"motif": motif, "role": role}
    if serie_id is not None:
        details["serie_id"] = serie_id
    return ErreurApi(
        503,
        "sortie_modele_invalide",
        "La sortie du modèle ne tient pas le contrat de la réponse.",
        details,
    )


#: Les contrôles de sens de `controler`, et ceux du complément
#: (`controler_complement`, puis `complement.fautif`), dans l'ordre où la route les
#: joue : la trace dit le verdict de chacun (`api_modele.traces`).
CONTROLES_DE_SENS = (
    "serie_inconnue",
    "fragment_inconnu",
    "refus_incoherent",
    "pseudonyme",
    "disponibilite",
    "demographie",
)
CONTROLES_DU_COMPLEMENT = (
    "complement_pseudonyme",
    "complement_disponibilite",
    "complement_metadonnee",
    "complement_marque",
)


def controler(
    etat: EtatApi, modele: SortieModele, series: list[Serie], question: str
) -> list[SerieCitee]:
    """Les contrôles de sens, dans l'ordre ; les séries citées, complétées.
    `question` : celle de la requête (un homonyme admis peut en venir)."""
    index = {s.serie_id: s for s in series if s.serie_id is not None}
    for citee in modele.series_citees:
        if citee.serie_id not in index:
            raise sortie_invalide(etat, "serie_inconnue", "reponse")
    for citee in modele.series_citees:
        connus = {p.fragment_id for p in index[citee.serie_id].passages}
        if any(f not in connus for f in citee.fragment_ids):
            raise sortie_invalide(etat, "fragment_inconnu", "reponse")
    if modele.refus:
        coherent = not modele.series_citees and modele.motif_refus is not None
    else:
        coherent = bool(modele.series_citees) and modele.motif_refus is None
    if not coherent:
        raise sortie_invalide(etat, "refus_incoherent", "reponse")
    envoyes = [(p.doc_key, p.extrait) for s in series for p in s.passages]
    if etat.pseudonymes.fautifs(modele.reponse, envoyes, question):
        raise sortie_invalide(etat, "pseudonyme", "reponse")
    contredite = affirmations.contredite(
        modele.reponse, series, [c.serie_id for c in modele.series_citees]
    )
    if contredite is not None:
        raise sortie_invalide(etat, contredite[0], "reponse", contredite[1])
    return [
        SerieCitee(
            serie_id=c.serie_id,
            titre=index[c.serie_id].titre,
            rang=index[c.serie_id].rang,
            fragment_ids=c.fragment_ids,
        )
        for c in modele.series_citees
    ]


class Deroulement:
    """Ce qu'une requête de réponse a fait : ses appels, ses latences, ses traces
    (`suivi`, recopié dans la ligne de journal de la requête). `trace` : la trace par
    requête (Langfuse), qui ne fait rien quand les traces sont éteintes."""

    def __init__(self, suivi: dict[str, object], trace: Trace = SANS_TRACE) -> None:
        self.sorties: list[tuple[Role, Sortie]] = []
        self.traces: list[AppelModele] = []
        self.latence_reformulation: float | None = None
        self.latence_modele: float | None = None
        self.suivi = suivi
        self.trace = trace

    def noter_sortie(self, role: Role, s: Sortie) -> None:
        self.sorties.append((role, s))
        self.traces.append(
            AppelModele(
                role=role,
                jetons_entree=s.jetons.entree,
                jetons_sortie=s.jetons.sortie,
                jetons_raisonnement=s.jetons.raisonnement,
                estimes=s.jetons.estimes,
                latence_ms=s.latence_ms,
            )
        )

    def noter_refus_de_debit(self, role: Role, latence_ms: float) -> None:
        """Un appel refusé pour débit : aucun jeton, rien au coût."""
        self.traces.append(
            AppelModele(
                role=role,
                jetons_entree=0,
                jetons_sortie=0,
                jetons_raisonnement=0,
                estimes=False,
                latence_ms=latence_ms,
                statut="refus_debit",
            )
        )

    def cout(self) -> float | None:
        couts = [s.cout_estime_usd for _, s in self.sorties]
        if any(c is None for c in couts):
            return None
        return sum((c for c in couts if c is not None), 0.0)


async def dormir(secondes: float) -> None:
    await asyncio.sleep(secondes)


def attente_de_debit(exc: ErreurFournisseur) -> float | None:
    """L'attente avant le nouvel essai ; None s'il n'y en a pas : un autre refus, ou
    un `Retry-After` au-delà de `ATTENTE_DEBIT_MAX_S`."""
    if not exc.refus_de_debit:
        return None
    attente = ATTENTE_DEBIT_S if exc.retry_after_s is None else exc.retry_after_s
    return attente if attente <= ATTENTE_DEBIT_MAX_S else None


def erreur_api(exc: ErreurFournisseur) -> ErreurApi:
    """Le code et les détails de la couche, tels quels ; le 503 d'un 429 du fournisseur,
    nouvel essai ou non, porte en plus `Retry-After` : sa valeur si elle est entière et
    d'au moins 1 s, sinon l'attente du nouvel essai."""
    entetes = None
    if exc.details.get("statut") == STATUT_DEBIT:
        secondes = exc.retry_after_s
        if secondes is None or secondes < 1 or not secondes.is_integer():
            secondes = ATTENTE_DEBIT_S
        entetes = {"Retry-After": str(int(secondes))}
    return ErreurApi(STATUTS[exc.code], exc.code, exc.message, exc.details, entetes)


async def appeler(
    etat: EtatApi,
    profil: Profil,
    identifiant: str,
    role: Role,
    messages: Messages,
    demandes: Demandes,
    schema: Mapping[str, object],
    deroulement: Deroulement,
    mode: str = "strict",
) -> Sortie:
    """Un appel de la couche des fournisseurs ; son refus devient son code. Sur un
    refus de débit, un seul nouvel essai, le refus tracé dans `appels`."""
    couche = etat.fournisseurs
    arguments = (profil.nom, identifiant, role, messages, demandes, schema, mode)
    deroulement.trace.debut_appel(role, messages, profil.modele)
    debut = time.perf_counter()
    try:
        sortie = await couche.appeler(*arguments)
    except ErreurFournisseur as exc:
        latence_echec = round((time.perf_counter() - debut) * 1000, 1)
        deroulement.trace.echec_appel(exc.code, latence_echec)
        attente = attente_de_debit(exc)
        if attente is None:
            raise erreur_api(exc) from exc
        latence_refus = round((time.perf_counter() - debut) * 1000, 1)
        deroulement.noter_refus_de_debit(role, latence_refus)
        await dormir(attente)
        deroulement.trace.debut_appel(role, messages, profil.modele)
        debut = time.perf_counter()
        try:
            sortie = await couche.appeler(*arguments)
        except ErreurFournisseur as seconde:
            latence_echec = round((time.perf_counter() - debut) * 1000, 1)
            deroulement.trace.echec_appel(seconde.code, latence_echec)
            raise erreur_api(seconde) from seconde
    latence = round((time.perf_counter() - debut) * 1000, 1)
    if role == "reformulation":
        deroulement.latence_reformulation = latence
    else:
        deroulement.latence_modele = latence
    deroulement.noter_sortie(role, sortie)
    deroulement.trace.fin_appel(sortie)
    return sortie


def choisir_profil(etat: EtatApi, corps: DemandeReponse) -> Profil:
    """Avant tout appel : un profil déclaré, disponible, qui expose ce qu'on lui
    demande."""
    couche = etat.fournisseurs
    nom = corps.profil or couche.profil_actif
    profil = couche.profils.get(nom)
    if profil is None:
        raise ErreurApi(
            422,
            "profil_inconnu",
            f"Profil inconnu : « {nom} ».",
            {"profil": nom, "profils": list(couche.profils)},
        )
    if not profil.disponible:
        raise ErreurApi(
            422,
            "profil_indisponible",
            f"Le profil « {nom} » est indisponible.",
            {"profil": nom},
        )
    for reglage in ("temperature", "longueur_max"):
        if reglage in corps.model_fields_set and reglage in profil.reglages_absents:
            raise ErreurApi(
                422,
                "reglage_non_expose",
                f"Le profil « {nom} » n'expose pas « {reglage} ».",
                {"reglage": reglage, "profil": nom},
            )
    return profil


async def reformuler(
    etat: EtatApi,
    profil: Profil,
    corps: DemandeReponse,
    identifiant: str,
    deroulement: Deroulement,
) -> tuple[str | None, str | None]:
    """(question reformulée, motif d'abandon) ; (None, None) sans reformulation."""
    if not corps.historique or not corps.reformuler:
        deroulement.suivi["reformulation"] = "sans"
        return None, None
    absents = profil.reglages_absents
    demandes = Demandes(
        temperature=None if "temperature" in absents else TEMPERATURE_REFORMULATION,
        longueur_max=None if "longueur_max" in absents else LONGUEUR_REFORMULATION,
    )
    messages = Messages(
        INVITE_REFORMULATION,
        f"{plier(corps.historique)}\n\nQuestion : {corps.question}",
    )
    sortie = await appeler(
        etat,
        profil,
        identifiant,
        "reformulation",
        messages,
        demandes,
        SCHEMA_REFORMULATION,
        deroulement,
        corps.mode,
    )
    deroulement.trace.controles("reformulation", ("schema",))
    try:
        question = SortieReformulation.model_validate_json(sortie.texte).question
    except ValidationError:
        raise sortie_invalide(etat, "schema", "reformulation") from None
    if len(question) > REFORMULATION_MAX:
        deroulement.suivi["reformulation"] = "ignoree"
        deroulement.trace.reformulation_ignoree("trop_longue")
        return None, "trop_longue"
    deroulement.trace.controles("reformulation", ("pseudonyme",))
    if etat.pseudonymes.fautifs(question, [], corps.question):
        raise sortie_invalide(etat, "pseudonyme", "reformulation")
    deroulement.suivi["reformulation"] = "faite"
    deroulement.trace.reformulee(question)
    return question, None


def titres_du_catalogue(etat: EtatApi, titres: list[str]) -> set[str]:
    """Les titres du complément que le catalogue porte (clés comparables), dans une
    transaction bornée, en lecture seule ; la base en défaut : le 503 de la
    recherche."""
    try:
        with base.transaction(etat.pool, etat.reglages) as cx:
            return base.lire_titres_du_catalogue(cx, titres)
    except QueryCanceled as exc:
        raise ErreurApi(
            503,
            "base_indisponible",
            "La base n'a pas répondu dans le délai.",
            {"cause": "delai_depasse", "delai_s": etat.reglages.delai_base_s},
        ) from exc
    except (ErreurBase, PoolTimeout) as exc:
        raise ErreurApi(
            503, "base_indisponible", "Base injoignable.", {"cause": "injoignable"}
        ) from exc


async def controler_complement(
    etat: EtatApi, modele: SortieModeleEnrichi, series: list[Serie], question: str
) -> tuple[str, list[str]] | None:
    """Les contrôles du complément (`api_modele.complement`), après ceux de la partie
    stricte ; (texte, titres), ou None s'il est vide (valide : rien n'est rendu)."""
    texte = (modele.complement or "").strip()
    if not texte:
        return None
    titres = [t.strip() for t in modele.complement_titres or [] if t.strip()]
    envoyes = [(p.doc_key, p.extrait) for s in series for p in s.passages]
    if etat.pseudonymes.fautifs("\n".join([texte, *titres]), envoyes, question):
        raise sortie_invalide(etat, "complement_pseudonyme", "reponse")
    du_catalogue: set[str] = (
        await run_in_threadpool(titres_du_catalogue, etat, titres) if titres else set()
    )
    motif = complement.fautif(
        texte,
        titres,
        [s.titre for s in series if s.serie_id is not None],
        du_catalogue,
    )
    if motif is not None:
        raise sortie_invalide(etat, motif, "reponse")
    return texte, titres


def reglages_appliques(
    corps: DemandeReponse, appliques: Appliques
) -> ReglagesReponseAppliques:
    return ReglagesReponseAppliques(
        temperature=appliques.temperature,
        longueur_max=appliques.longueur_max,
        mode=corps.mode,
        top_p=appliques.top_p,
        reasoning_effort=appliques.reasoning_effort,
    )


async def repondre(
    etat: EtatApi,
    corps: DemandeReponse,
    identifiant: str,
    debut: float,
    suivi: dict[str, object],
    trace: Trace = SANS_TRACE,
) -> Reponse:
    deroulement = Deroulement(suivi, trace)
    suivi["nb_tours_historique"] = len(corps.historique)
    suivi["taille_historique"] = sum(len(t.contenu) for t in corps.historique)
    profil = choisir_profil(etat, corps)
    suivi["profil"] = profil.nom
    fournis = corps.model_fields_set
    demandes = Demandes(
        temperature=corps.temperature if "temperature" in fournis else None,
        longueur_max=corps.longueur_max if "longueur_max" in fournis else None,
    )
    appliques = etat.fournisseurs.appliques(profil, demandes)

    reformulee, ignoree = await reformuler(
        etat, profil, corps, identifiant, deroulement
    )
    question = reformulee or corps.question
    trace.debut_recherche(question)
    debut_recherche = time.perf_counter()
    resultat: Resultat = await run_in_threadpool(
        recherche.rechercher,
        etat,
        Recherche(
            question=question,
            nombre_series=corps.nombre_series,
            passages_par_serie=corps.passages_par_serie,
            catalogue_seul=corps.catalogue_seul,
        ),
        identifiant,
        debut_recherche,
    )
    latence_recherche = round((time.perf_counter() - debut_recherche) * 1000, 1)
    series = resultat.series
    trace.fin_recherche(series, latence_recherche)

    refus, texte = True, PHRASE_AUCUN_PASSAGE
    motif: MotifRefus | None = "aucun_passage"
    citees: list[SerieCitee] = []
    ajout: tuple[str, list[str]] | None = None
    enrichi = corps.mode == "enrichi"
    avec_passages = any(s.passages for s in series)
    if avec_passages or enrichi:
        messages = Messages(
            invite_de(corps.mode),
            message_de_reponse(plier(corps.historique), question, series),
        )
        sortie = await appeler(
            etat,
            profil,
            identifiant,
            "reponse",
            messages,
            demandes,
            schema_de(corps.mode),
            deroulement,
            corps.mode,
        )
        lecteur = SortieModeleEnrichi if enrichi else SortieModele
        trace.controles("reponse", ("schema",))
        try:
            modele = lecteur.model_validate_json(sortie.texte)
        except ValidationError:
            raise sortie_invalide(etat, "schema", "reponse") from None
        if not avec_passages:
            trace.controles("reponse", ("refus_incoherent",))
        if not avec_passages and not (
            modele.refus
            and modele.motif_refus == "aucun_passage"
            and not modele.series_citees
        ):
            raise sortie_invalide(etat, "refus_incoherent", "reponse")
        trace.controles("reponse", CONTROLES_DE_SENS)
        citees = controler(etat, modele, series, corps.question)
        if isinstance(modele, SortieModeleEnrichi):
            if (modele.complement or "").strip():  # vide : rien n'est contrôlé
                trace.controles("reponse", CONTROLES_DU_COMPLEMENT)
            ajout = await controler_complement(etat, modele, series, corps.question)
        refus, motif = modele.refus, modele.motif_refus
        texte = titrer(modele.reponse, series)

    cout = deroulement.cout()
    suivi.update(refus=refus, nb_series_citees=len(citees), cout_estime_usd=cout)
    if enrichi:  # en strict, la ligne de journal reste celle de 1.3.1
        suivi["complement"] = ajout is not None
    etat.metriques.reponses.labels(
        refus="vrai" if refus else "faux", motif=motif or "aucun"
    ).inc()
    totale = round((time.perf_counter() - debut) * 1000, 1)
    derniere = deroulement.sorties[-1][1].date_appel if deroulement.sorties else None
    c = resultat.contexte
    contexte: dict[str, Any] = {
        "reglages": ReglagesAppliques(
            nombre_series=corps.nombre_series,
            passages_par_serie=corps.passages_par_serie,
            catalogue_seul=corps.catalogue_seul,
        ),
        "modele": c.modele,
        "revision": c.revision,
        "precision": c.precision,
        "corpus_id": c.corpus_id,
        "encodage_id": c.encodage_id,
        "identifiant_requete": identifiant,
        "duree_ms": totale,
        "version_api": __version__,
    }
    return Reponse(
        refus=refus,
        motif_refus=motif,
        reponse=texte,
        series_citees=citees,
        series=series,
        complement=ajout[0] if ajout else None,
        complement_titres=ajout[1] if ajout else None,
        complement_etiquette=complement.ETIQUETTE if ajout else None,
        contexte=ContexteReponse(
            **contexte,
            profil=profil.nom,
            fournisseur=profil.fournisseur,
            modele_langage=profil.modele,
            statut_profil="apercu" if profil.statut == "apercu" else "stable",
            date_appel=(
                derniere.isoformat(timespec="seconds") if derniere is not None else None
            ),
            reglages_appliques=reglages_appliques(corps, appliques),
            reglages_absents=list(profil.reglages_absents),
            question_reformulee=reformulee,
            reformulation_ignoree="trop_longue" if ignoree else None,
            appels=deroulement.traces,
            cout_estime_usd=cout,
            latences_ms=Latences(
                recherche=latence_recherche,
                reformulation=deroulement.latence_reformulation,
                modele=deroulement.latence_modele,
                totale=totale,
            ),
        ),
    )
