"""Les traces par requête de `/v1/reponse` (E3, étape 7) : une enveloppe du client de
Langfuse, le seul module qui le connaisse.

Éteintes — le défaut, et toujours en production : `SANS_TRACES` et `SANS_TRACE` ne font
rien. Le client n'est pas importé ; aucune connexion, aucun fil de plus.

Allumées : une trace par requête qui entre dans la route, nommée `reponse`, et ses
étapes, dans l'ordre de la route : `reformulation` (génération, s'il y en a une),
`recherche` (recherche de documents), `generation` (génération, absente quand la route
refuse sans appeler le modèle), `controles` (le verdict de chaque contrôle de sortie).
Un nouvel essai après un refus de débit est une génération de plus. Les jetons et le
coût sont ceux que l'API a calculés : la trace ne recalcule rien.

L'envoi est hors du chemin de la réponse : le client met les étapes en file et les
envoie par lots, dans son fil, avec la borne du réglage (`[traces] delai_s`) ; à
l'arrêt, la file est vidée dans un fil à part, attendu au plus cette borne.

Le traçage ne fait jamais échouer une réponse : chaque appel au client est gardé. Une
erreur, comme un message du client (journaux `langfuse`, `opentelemetry`, `urllib3`,
`requests` : captés ici, jamais écrits), devient l'événement `traces_indisponibles`,
sans adresse, sans chemin, sans texte, au plus un par minute.

N'entre jamais dans une trace : une clé, un en-tête, un DSN, le libellé d'identité de
l'application, le nom de l'auteur d'une critique. Y entre, voulu : une sortie du modèle
refusée par les contrôles, le cas que la trace sert à comprendre.

Le client garde ses ressources par clé publique, pour tout le processus, même après son
arrêt : un processus ne crée qu'un client par clé (l'API, le banc) ; un test, une clé
factice à lui.
"""

from __future__ import annotations

import functools
import logging
import threading
import time
from collections.abc import Callable, Generator, Mapping, Sequence
from contextlib import contextmanager
from typing import TYPE_CHECKING, Concatenate, Literal

from api_modele import __version__, journal
from api_modele.configuration import CLES_TRACES, ReglagesTraces

if TYPE_CHECKING:
    from langfuse import (
        Langfuse,
        LangfuseGeneration,
        LangfuseRetriever,
        LangfuseSpan,
    )
    from langfuse.api import MapValue
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SpanExporter

    from api_modele.fournisseurs import Messages, Sortie
    from api_modele.modeles import Reponse, Serie

#: Le nom de la trace, et ceux de ses étapes (stables, documentés au README).
NOM_TRACE = "reponse"
ETAPE_REFORMULATION = "reformulation"
ETAPE_RECHERCHE = "recherche"
ETAPE_GENERATION = "generation"
ETAPE_CONTROLES = "controles"
#: Les journaux du client et de ce qu'il emploie : captés, jamais écrits.
JOURNAUX_DU_CLIENT = ("langfuse", "opentelemetry", "urllib3", "requests")
#: Au plus un événement `traces_indisponibles` par intervalle : une panne de Langfuse
#: pendant une mesure se lit en une ligne par minute, pas en une par étape.
INTERVALLE_INDISPONIBLE_S = 60.0

type Source = Literal["client", "enveloppe", "arret"]
type Verdict = Literal["tenu", "refus", "non_joue", "interrompu"]


class Trace:
    """La trace d'une requête. Celle-ci ne fait rien : les traces sont éteintes."""

    def debut_appel(self, role: str, messages: Messages, modele: str) -> None:
        """Un appel au modèle commence (reformulation ou réponse)."""

    def fin_appel(self, sortie: Sortie) -> None:
        """L'appel en cours a rendu sa sortie."""

    def echec_appel(self, code: str, latence_ms: float) -> None:
        """L'appel en cours a échoué ; son code (un refus de débit compris)."""

    def reformulee(self, question: str) -> None:
        """La question réécrite par la reformulation, admise."""

    def reformulation_ignoree(self, motif: str) -> None:
        """La reformulation écartée, et pourquoi (la recherche prend la question)."""

    def debut_recherche(self, question: str) -> None:
        """La recherche commence, sur cette question."""

    def fin_recherche(self, series: Sequence[Serie], latence_ms: float) -> None:
        """Les séries retenues, avec leurs passages."""

    def controles(self, role: str, noms: Sequence[str]) -> None:
        """La route aborde ce groupe de contrôles de sortie, dans cet ordre."""

    def fermer(self, reponse: Reponse) -> None:
        """La requête rend sa réponse."""

    def fermer_en_erreur(
        self,
        statut: int,
        code: str,
        details: Mapping[str, object] | None,
        suivi: Mapping[str, object],
    ) -> None:
        """La requête rend une erreur : son statut, son code, ses détails."""


class Traces:
    """Les traces du processus. Celles-ci ne font rien : elles sont éteintes."""

    actives = False

    def requete(
        self,
        *,
        identifiant: str,
        question: str,
        mode: str,
        reglages: Mapping[str, object],
    ) -> Trace:
        return SANS_TRACE

    def fermer(self) -> None:
        """Vider la file, borné ; rien à vider ici."""


SANS_TRACE = Trace()
SANS_TRACES = Traces()


def ouvrir(
    reglages: ReglagesTraces,
    environ: Mapping[str, str],
    *,
    exportateur: SpanExporter | None = None,
    horloge: Callable[[], float] = time.monotonic,
) -> Traces:
    """Les traces du processus : éteintes, `SANS_TRACES`, sans rien importer ;
    allumées, le client, sur l'adresse validée par la configuration. `exportateur` :
    une doublure de Langfuse (tests) ; par défaut, l'envoi du client."""
    if not reglages.actives:
        return SANS_TRACES
    return TracesLangfuse(reglages, environ, exportateur, horloge)


class Indisponibilite:
    """L'événement `traces_indisponibles`, au plus un par intervalle ; ce qui arrive
    entre deux événements est compté, jamais écrit."""

    def __init__(
        self,
        horloge: Callable[[], float],
        intervalle_s: float = INTERVALLE_INDISPONIBLE_S,
    ) -> None:
        self._horloge = horloge
        self._intervalle_s = intervalle_s
        self._verrou = threading.Lock()
        self._dernier: float | None = None
        self._comptes = 0

    def signaler(self, source: Source) -> None:
        with self._verrou:
            self._comptes += 1
            maintenant = self._horloge()
            if (
                self._dernier is not None
                and maintenant - self._dernier < self._intervalle_s
            ):
                return
            self._dernier = maintenant
            comptes, self._comptes = self._comptes, 0
        journal.evenement(
            "traces_indisponibles",
            {"source": source, "signalements": comptes},
            logging.WARNING,
        )


class Capteur(logging.Handler):
    """Un message du client (avertissement ou erreur) : un signalement, sans son
    texte."""

    def __init__(self, indisponibilite: Indisponibilite) -> None:
        super().__init__(logging.WARNING)
        self._indisponibilite = indisponibilite

    def emit(self, record: logging.LogRecord) -> None:
        self._indisponibilite.signaler("client")


type EtatJournal = tuple[list[logging.Handler], int, bool]


def capter(capteur: Capteur) -> dict[str, EtatJournal]:
    """Les journaux du client, vers le capteur seul, sans propagation ; rend leur état
    d'avant."""
    avant: dict[str, EtatJournal] = {}
    for nom in JOURNAUX_DU_CLIENT:
        j = logging.getLogger(nom)
        avant[nom] = (list(j.handlers), j.level, j.propagate)
        j.handlers[:] = [capteur]
        j.setLevel(logging.WARNING)
        j.propagate = False
    return avant


def rendre(avant: Mapping[str, EtatJournal]) -> None:
    for nom, (gestionnaires, niveau, propagation) in avant.items():
        j = logging.getLogger(nom)
        j.handlers[:] = gestionnaires
        j.setLevel(niveau)
        j.propagate = propagation


def importer_le_client() -> tuple[type[Langfuse], type[TracerProvider]]:
    """Le client, importé ici seulement. À son premier chargement, il ajoute au journal
    `httpx` un gestionnaire qui écrit en clair sur la sortie d'erreur, et le règle :
    l'un et l'autre sont rétablis."""
    httpx_journal = logging.getLogger("httpx")
    avant = (list(httpx_journal.handlers), httpx_journal.level)
    from langfuse import Langfuse
    from opentelemetry.sdk.trace import TracerProvider

    httpx_journal.handlers[:] = avant[0]
    httpx_journal.setLevel(avant[1])
    return Langfuse, TracerProvider


class TracesLangfuse(Traces):
    """Les traces allumées : le client, son fournisseur de traces à lui (rien de
    global), ses journaux captés."""

    actives = True

    def __init__(
        self,
        reglages: ReglagesTraces,
        environ: Mapping[str, str],
        exportateur: SpanExporter | None,
        horloge: Callable[[], float],
    ) -> None:
        self._delai_s = reglages.delai_s
        self._indisponibilite = Indisponibilite(horloge)
        self._journaux = capter(Capteur(self._indisponibilite))
        langfuse, fournisseur = importer_le_client()
        self._fournisseur = fournisseur()
        publique, secrete = (environ[nom] for nom in CLES_TRACES)
        self.client = langfuse(
            public_key=publique,
            secret_key=secrete,
            base_url=reglages.adresse,
            timeout=reglages.delai_s,
            tracer_provider=self._fournisseur,
            span_exporter=exportateur,
            tracing_enabled=True,
            debug=False,
            sample_rate=1.0,
        )

    def signaler(self, source: Source) -> None:
        self._indisponibilite.signaler(source)

    @contextmanager
    def nommer(self) -> Generator[None]:
        """Les étapes ouvertes ici portent le nom de la trace."""
        from langfuse import propagate_attributes

        with propagate_attributes(trace_name=NOM_TRACE):
            yield

    def requete(
        self,
        *,
        identifiant: str,
        question: str,
        mode: str,
        reglages: Mapping[str, object],
    ) -> Trace:
        try:
            return TraceLangfuse(
                self,
                identifiant=identifiant,
                question=question,
                mode=mode,
                reglages=reglages,
            )
        except Exception:  # le traçage ne fait jamais échouer une réponse
            self.signaler("enveloppe")
            return SANS_TRACE

    def fermer(self) -> None:
        """Vider la file et arrêter le client, dans un fil attendu au plus la borne ;
        au-delà, rendre la main (l'événement le dit). Les journaux ne sont rendus que
        si le fil a fini : sinon, ses messages resteraient captés."""
        fil = threading.Thread(target=self._vider, name="traces-arret", daemon=True)
        fil.start()
        fil.join(self._delai_s)
        if fil.is_alive():
            self.signaler("arret")
            return
        rendre(self._journaux)

    def _vider(self) -> None:
        try:
            self.client.flush()
            self.client.shutdown()
            self._fournisseur.shutdown()
        except Exception:  # un arrêt qui échoue ne retient pas celui de l'API
            self.signaler("arret")


type Observation = LangfuseSpan | LangfuseGeneration | LangfuseRetriever


def garde[T: TraceLangfuse, **P](
    methode: Callable[Concatenate[T, P], None],
) -> Callable[Concatenate[T, P], None]:
    """Une méthode de la trace : ce qu'elle lève devient un signalement, jamais une
    erreur de la route."""

    @functools.wraps(methode)
    def gardee(self: T, *args: P.args, **kwargs: P.kwargs) -> None:
        try:
            methode(self, *args, **kwargs)
        except Exception:  # le traçage ne fait jamais échouer une réponse
            self.traces.signaler("enveloppe")

    return gardee


class TraceLangfuse(Trace):
    """La trace d'une requête, étape par étape, au moment où la route les franchit."""

    def __init__(
        self,
        traces: TracesLangfuse,
        *,
        identifiant: str,
        question: str,
        mode: str,
        reglages: Mapping[str, object],
    ) -> None:
        self.traces = traces
        with traces.nommer():
            self._racine: LangfuseSpan = traces.client.start_observation(
                name=NOM_TRACE,
                as_type="span",
                input={"question": question},
                metadata={
                    "identifiant_requete": identifiant,
                    "version_api": __version__,
                    "mode": mode,
                    "reglages_demandes": dict(reglages),
                },
            )
        self._appel: LangfuseGeneration | None = None
        self._role_appel = ""
        self._tentatives = 0
        #: La reformulation reste ouverte jusqu'à ce que la route dise ce qu'elle en
        #: fait (réécrite ou ignorée), ou passe à l'étape suivante.
        self._reformulation: LangfuseGeneration | None = None
        self._recherche: LangfuseRetriever | None = None
        self._controles: LangfuseSpan | None = None
        self._groupes: list[tuple[str, tuple[str, ...]]] = []
        self._groupe_en_cours = False

    def _enfant_generation(
        self, nom: str, messages: Messages, modele: str, role: str
    ) -> LangfuseGeneration:
        with self.traces.nommer():
            return self._racine.start_observation(
                name=nom,
                as_type="generation",
                model=modele,
                input=[
                    {"role": "system", "content": messages.systeme},
                    {"role": "user", "content": messages.utilisateur},
                ],
                metadata={"role": role, "tentative": self._tentatives},
            )

    def _clore_la_reformulation(self) -> None:
        if self._reformulation is not None:
            self._reformulation.end()
            self._reformulation = None

    @garde
    def debut_appel(self, role: str, messages: Messages, modele: str) -> None:
        self._clore_la_reformulation()
        self._groupe_en_cours = False
        self._tentatives += 1
        nom = ETAPE_REFORMULATION if role == "reformulation" else ETAPE_GENERATION
        self._appel = self._enfant_generation(nom, messages, modele, role)
        self._role_appel = role

    @garde
    def fin_appel(self, sortie: Sortie) -> None:
        appel, self._appel = self._appel, None
        if appel is None:
            return
        j, a = sortie.jetons, sortie.appliques
        reglages: dict[str, MapValue] = {
            nom: valeur
            for nom, valeur in (
                ("temperature", a.temperature),
                ("longueur_max", a.longueur_max),
                ("top_p", a.top_p),
                ("reasoning_effort", a.reasoning_effort),
            )
            if valeur is not None
        }
        appel.update(
            output=sortie.texte,
            model_parameters=reglages,
            usage_details={
                "input": j.entree,
                "output": j.sortie,
                "reasoning": j.raisonnement,
            },
            cost_details=(
                None
                if sortie.cout_estime_usd is None
                else {"total": sortie.cout_estime_usd}
            ),
            metadata={
                "statut": "ok",
                "modele_rendu": sortie.modele_rendu,
                "jetons_estimes": j.estimes,
                "cout_estime_usd": sortie.cout_estime_usd,
                "latence_ms": sortie.latence_ms,
                "date_appel": sortie.date_appel.isoformat(timespec="seconds"),
            },
        )
        if self._role_appel == "reformulation":
            self._reformulation = appel
        else:
            appel.end()

    @garde
    def echec_appel(self, code: str, latence_ms: float) -> None:
        appel, self._appel = self._appel, None
        if appel is None:
            return
        appel.update(
            level="ERROR",
            status_message=code,
            metadata={"statut": code, "latence_ms": latence_ms},
        )
        appel.end()

    @garde
    def reformulee(self, question: str) -> None:
        if self._reformulation is not None:
            self._reformulation.update(metadata={"question_reecrite": question})
        self._clore_la_reformulation()

    @garde
    def reformulation_ignoree(self, motif: str) -> None:
        if self._reformulation is not None:
            self._reformulation.update(metadata={"reformulation_ignoree": motif})
        self._clore_la_reformulation()

    @garde
    def debut_recherche(self, question: str) -> None:
        self._clore_la_reformulation()
        self._groupe_en_cours = False
        with self.traces.nommer():
            self._recherche = self._racine.start_observation(
                name=ETAPE_RECHERCHE,
                as_type="retriever",
                input={"question": question},
            )

    @garde
    def fin_recherche(self, series: Sequence[Serie], latence_ms: float) -> None:
        recherche, self._recherche = self._recherche, None
        if recherche is None:
            return
        recherche.update(
            output={
                "passages": [
                    {
                        "serie_id": s.serie_id,
                        "fragment_id": p.fragment_id,
                        "rang": s.rang,
                        "score": p.score,
                        "texte": p.extrait,
                    }
                    for s in series
                    for p in s.passages
                ]
            },
            metadata={"series": len(series), "latence_ms": latence_ms},
        )
        recherche.end()

    @garde
    def controles(self, role: str, noms: Sequence[str]) -> None:
        if self._controles is None:
            with self.traces.nommer():
                self._controles = self._racine.start_observation(
                    name=ETAPE_CONTROLES, as_type="span"
                )
        self._groupes.append((role, tuple(noms)))
        self._groupe_en_cours = True

    def verdicts(
        self, refus: tuple[str, str] | None, interrompu: bool
    ) -> list[dict[str, str]]:
        """Chaque contrôle abordé, dans l'ordre : ceux d'un groupe passé sont tenus ;
        dans le groupe du refus, ce qui le précède est tenu, la suite non jouée ; le
        dernier groupe, interrompu par une autre erreur, interrompu."""
        dernier = len(self._groupes) - 1
        rendus: list[dict[str, str]] = []
        for i, (role, noms) in enumerate(self._groupes):
            coupe = (
                noms.index(refus[1])
                if refus is not None
                and i == dernier
                and refus[0] == role
                and refus[1] in noms
                else None
            )
            for j, nom in enumerate(noms):
                verdict: Verdict = "tenu"
                if coupe is not None:
                    verdict = (
                        "tenu" if j < coupe else "refus" if j == coupe else "non_joue"
                    )
                elif interrompu and i == dernier:
                    verdict = "interrompu"
                rendus.append({"role": role, "controle": nom, "verdict": verdict})
        return rendus

    def _clore_les_controles(
        self, refus: tuple[str, str] | None, interrompu: bool
    ) -> None:
        if self._controles is None:
            return
        self._controles.update(
            output={
                "verdicts": self.verdicts(refus, interrompu),
                "premier_refus": refus[1] if refus is not None else None,
            }
        )
        self._controles.end()

    def _clore_ce_qui_reste(self, code: str | None) -> None:
        self._clore_la_reformulation()
        for etape in (self._appel, self._recherche):
            if etape is not None:
                if code is not None:
                    etape.update(level="ERROR", status_message=code)
                etape.end()
        self._appel = self._recherche = None

    @garde
    def fermer(self, reponse: Reponse) -> None:
        self._clore_ce_qui_reste(None)
        self._clore_les_controles(None, False)
        c = reponse.contexte
        self._racine.update(
            output={
                "statut": 200,
                "refus": reponse.refus,
                "motif_refus": reponse.motif_refus,
                "reponse": reponse.reponse,
                "series_citees": [
                    s.model_dump(mode="json") for s in reponse.series_citees
                ],
                "complement": reponse.complement,
                "complement_titres": reponse.complement_titres,
            },
            metadata={
                "profil": c.profil,
                "fournisseur": c.fournisseur,
                "modele_langage": c.modele_langage,
                "corpus_id": c.corpus_id,
                "encodage_id": c.encodage_id,
                "reglages_appliques": c.reglages_appliques.model_dump(mode="json"),
                "question_reformulee": c.question_reformulee,
                "reformulation_ignoree": c.reformulation_ignoree,
                "cout_estime_usd": c.cout_estime_usd,
                "latences_ms": c.latences_ms.model_dump(mode="json"),
            },
        )
        self._racine.end()

    @garde
    def fermer_en_erreur(
        self,
        statut: int,
        code: str,
        details: Mapping[str, object] | None,
        suivi: Mapping[str, object],
    ) -> None:
        refus = None
        if code == "sortie_modele_invalide" and details is not None:
            role, motif = details.get("role"), details.get("motif")
            if isinstance(role, str) and isinstance(motif, str):
                refus = (role, motif)
        interrompu = refus is None and self._groupe_en_cours
        self._clore_ce_qui_reste(code)
        self._clore_les_controles(refus, interrompu)
        self._racine.update(
            level="ERROR",
            status_message=code,
            output={"statut": statut, "code": code, "details": dict(details or {})},
            metadata={"profil": suivi.get("profil"), "suivi": dict(suivi)},
        )
        self._racine.end()
