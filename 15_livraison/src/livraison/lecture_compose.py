"""Ce que `livrer` lit d'un fichier Compose, en texte, comme `images.images_de` : les
services, et pour chacun ses valeurs simples de premier niveau (`image`, `restart`…).

PAS DE BIBLIOTHÈQUE YAML : le module n'en dépend pas, et `docker compose config` ne
s'emploie pas (sa sortie porte les clés en clair). Les fichiers de la pile n'emploient
qu'un sous-ensemble du format : des blocs indentés, des tableaux associatifs en ligne
(`embedding: { restart: unless-stopped }`), et les étiquettes de fusion de Compose.
`!reset` remet une valeur à son défaut : elle se lit `None`. `!override` remplace : la
valeur qui suit est lue. Une valeur sur plusieurs lignes (liste, bloc) n'est pas lue :
seules les valeurs simples le sont.

LA FUSION suit Compose : les fichiers dans l'ordre, la dernière valeur l'emporte.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

#: Un service et ses valeurs simples ; `None` : remise au défaut par `!reset`.
Valeurs = dict[str, str | None]

CLE = re.compile(r"^(?P<retrait> *)(?P<cle>[A-Za-z0-9_.-]+):(?:[ \t]+(?P<valeur>.*))?$")
RESET = "!reset"
OVERRIDE = "!override"
#: Le défaut de Compose pour `restart`.
REDEMARRAGE_DEFAUT = "no"


def sans_commentaire(valeur: str) -> str:
    """La valeur, sans commentaire final ni guillemets (simples ou doubles)."""
    v = valeur.strip()
    if v[:1] in {'"', "'"}:
        fin = v.find(v[0], 1)
        return v[1:fin] if fin > 0 else v[1:]
    return re.split(r"\s+#", v, maxsplit=1)[0].strip()


def scalaire(valeur: str) -> str | None:
    """Une valeur simple : `None` pour `!reset`, la valeur qui suit `!override`."""
    v = sans_commentaire(valeur)
    if v == RESET or v.startswith(RESET + " "):
        return None
    if v.startswith(OVERRIDE + " "):
        return sans_commentaire(v.removeprefix(OVERRIDE))
    return v


def en_ligne(valeur: str) -> Valeurs | None:
    """`{ clé: valeur, … }` → ses valeurs ; `None` hors d'un tableau en ligne."""
    v = sans_commentaire(valeur)
    if not (v.startswith("{") and v.endswith("}")):
        return None
    lu: Valeurs = {}
    for paire in v[1:-1].split(","):
        cle, deux_points, reste = paire.partition(":")
        if deux_points and cle.strip():
            lu[cle.strip()] = scalaire(reste)
    return lu


def services(texte: str) -> dict[str, Valeurs]:
    """Les services d'un fichier Compose et leurs valeurs simples de premier niveau."""
    lus: dict[str, Valeurs] = {}
    dans_services = False
    retrait_service: int | None = None
    retrait_valeur: int | None = None
    courant: Valeurs | None = None
    for brute in texte.splitlines():
        if not brute.strip() or brute.lstrip().startswith("#"):
            continue
        m = CLE.match(brute)
        retrait = len(brute) - len(brute.lstrip(" "))
        if retrait == 0:
            dans_services = m is not None and m["cle"] == "services"
            retrait_service, courant = None, None
            continue
        if not dans_services or m is None:
            continue
        if retrait_service is None:
            retrait_service = retrait
        if retrait == retrait_service:
            courant = en_ligne(m["valeur"] or "") or {}
            lus[m["cle"]] = courant
            retrait_valeur = None
            continue
        if courant is None or retrait < retrait_service:
            continue
        if retrait_valeur is None:
            retrait_valeur = retrait
        if retrait == retrait_valeur and m["valeur"] is not None:
            courant[m["cle"]] = scalaire(m["valeur"])
    return lus


def fusion(textes: Iterable[str]) -> dict[str, Valeurs]:
    """Les fichiers dans l'ordre de Compose : la dernière valeur l'emporte."""
    lus: dict[str, Valeurs] = {}
    for texte in textes:
        for nom, valeurs in services(texte).items():
            lus.setdefault(nom, {}).update(valeurs)
    return lus


def redemarrage(lus: dict[str, Valeurs]) -> dict[str, str]:
    """Service → politique de redémarrage ; le défaut de Compose si rien ne la pose ou
    si `!reset` l'a remise."""
    return {nom: v.get("restart") or REDEMARRAGE_DEFAUT for nom, v in lus.items()}
