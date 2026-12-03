"""La trace d'essai de l'installation des traces : un contenu inventé, rien du projet.

    bash 13_monitorage/traces/traces.sh essai                    # envoyer, puis relire
    bash 13_monitorage/traces/traces.sh essai --sans-relecture   # envoyer seulement

Lancé par `traces.sh`, dans un environnement temporaire (`uv run --no-project --with
langfuse==…`), avec la paire de clés du projet que le script lit dans le `.env` des
traces : aucune clé, aucun en-tête n'est écrit ici ni affiché. L'adresse des traces est
refusée si elle n'est pas locale. Rend une ligne JSON : des comptes, des noms, des
durées.

La trace `essai-installation` porte une étape de recherche et une étape de génération,
sous sa racine. La relecture passe par l'API publique (`/api/public/v2/observations`,
la seule qui liste en version 4) : toutes les observations du projet, regroupées par
trace. Code 0 quand **sa** trace, reconnue par son identifiant, est relue complète (sa
racine et ses deux étapes), quel que soit le nombre d'autres traces du projet, rendu
comme un compte ; code 1 si elle ne l'est pas dans le délai.
"""

from __future__ import annotations

import json
import os
import sys
import time
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

NOM = "essai-installation"
ETAPES = ["generation", "recherche"]
HOTES_LOCAUX = {"127.0.0.1", "localhost", "::1"}
#: Toutes les observations du projet : il est né avec l'installation.
DEPUIS = "2026-01-01T00:00:00Z"
ATTENTE_RELECTURE_S = 120


def rendre(resultat: dict[str, Any], code: int) -> int:
    print(json.dumps(resultat, ensure_ascii=False))
    return code


def adresse_locale() -> str | None:
    base = os.environ.get("LANGFUSE_BASE_URL", "")
    morceaux = urlsplit(base)
    if morceaux.scheme == "http" and morceaux.hostname in HOTES_LOCAUX:
        return base.rstrip("/")
    return None


def envoyer(base: str, publique: str, secrete: str) -> tuple[str, float]:
    """La trace inventée, puis le vidage de la file du client. Rend son identifiant."""
    from langfuse import Langfuse, propagate_attributes

    debut = time.monotonic()
    client = Langfuse(public_key=publique, secret_key=secrete, base_url=base)
    with (
        propagate_attributes(trace_name=NOM),
        client.start_as_current_observation(
            name=NOM, input={"question": "Question inventée pour l'essai."}
        ) as racine,
    ):
        trace_id = client.get_current_trace_id() or ""
        with client.start_as_current_observation(
            name="recherche", as_type="retriever", input={"requete": "essai"}
        ) as recherche:
            recherche.update(output={"passages": ["Passage inventé pour l'essai."]})
        with client.start_as_current_observation(
            name="generation",
            as_type="generation",
            model="modele-invente",
            input=[{"role": "user", "content": "Invite inventée pour l'essai."}],
        ) as generation:
            generation.update(output="Réponse inventée pour l'essai.")
        racine.update(output={"verdict": "essai"})
    client.flush()
    client.shutdown()
    return trace_id, time.monotonic() - debut


def observations(base: str, publique: str, secrete: str) -> list[dict[str, Any]]:
    """Toutes les observations du projet, page après page."""
    import httpx

    rendues: list[dict[str, Any]] = []
    curseur: str | None = None
    while True:
        parametres: dict[str, str | int] = {
            "fromStartTime": DEPUIS,
            "limit": 100,
            "fields": "core,basic",
        }
        if curseur:
            parametres["cursor"] = curseur
        reponse = httpx.get(
            f"{base}/api/public/v2/observations",
            params=parametres,
            auth=(publique, secrete),
            timeout=10,
        )
        reponse.raise_for_status()
        corps = reponse.json()
        rendues.extend(corps.get("data", []))
        curseur = (corps.get("meta") or {}).get("cursor")
        if not curseur:
            return rendues


def sa_trace(vues: list[dict[str, Any]], trace_id: str) -> list[dict[str, Any]]:
    """Les observations de la trace envoyée, et d'elle seule."""
    return [o for o in vues if trace_id and o.get("traceId") == trace_id]


def complete(siennes: list[dict[str, Any]]) -> bool:
    """La racine de l'essai, seule sans parent, et ses deux étapes sous elle."""
    racines = [o.get("name") for o in siennes if not o.get("parentObservationId")]
    etapes = sorted(o.get("name", "") for o in siennes if o.get("parentObservationId"))
    return racines == [NOM] and etapes == ETAPES


def relire(
    base: str, publique: str, secrete: str, trace_id: str
) -> tuple[list[dict[str, Any]], float]:
    """Attendre que l'ingestion rende la trace envoyée, complète, deux minutes au plus :
    le worker traite les événements en différé. Les autres traces du projet n'y comptent
    pas."""
    debut = time.monotonic()
    while True:
        vues = observations(base, publique, secrete)
        if complete(sa_trace(vues, trace_id)):
            return vues, time.monotonic() - debut
        if time.monotonic() - debut > ATTENTE_RELECTURE_S:
            return vues, time.monotonic() - debut
        time.sleep(3)


def principal(arguments: list[str]) -> int:
    base = adresse_locale()
    if base is None:
        return rendre({"refus": "adresse des traces non locale : rien n'est envoyé"}, 2)
    publique = os.environ.get("LANGFUSE_INIT_PROJECT_PUBLIC_KEY", "")
    secrete = os.environ.get("LANGFUSE_INIT_PROJECT_SECRET_KEY", "")
    if not publique or not secrete:
        return rendre({"refus": "paire de clés du projet absente"}, 2)
    horodatage = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    trace_id, envoi_s = envoyer(base, publique, secrete)
    resultat: dict[str, Any] = {
        "debut": horodatage,
        "adresse": base,
        "envoi_et_vidage_s": round(envoi_s, 2),
        "trace_id": trace_id,
    }
    if "--sans-relecture" in arguments:
        return rendre(resultat, 0)
    vues, relecture_s = relire(base, publique, secrete, trace_id)
    siennes = sa_trace(vues, trace_id)
    resultat |= {
        "relecture_s": round(relecture_s, 2),
        # Un compte, pas une condition : le projet garde les traces d'avant.
        "traces_du_projet": len({o.get("traceId", "") for o in vues}),
        "observations": len(siennes),
        "racine": [o.get("name") for o in siennes if not o.get("parentObservationId")],
        "etapes": sorted(
            o.get("name", "") for o in siennes if o.get("parentObservationId")
        ),
        "types": sorted(str(o.get("type")) for o in siennes),
    }
    tenu = complete(siennes)
    resultat["tenu"] = tenu
    return rendre(resultat, 0 if tenu else 1)


if __name__ == "__main__":
    sys.exit(principal(sys.argv[1:]))
