"""Le test d'équivalence du service — E3, étape 1, bloc F.

    uv run python -m service_embedding.equivalence exporter --encodage 2
    uv run python -m service_embedding.equivalence comparer --encodage 2

Un échantillon FIXE de fragments d'un encodage — dix tranches de longueur, vingt
fragments par tranche, graine de la configuration — est réencodé par le service,
puis comparé aux vecteurs inscrits pour cet encodage. Seuils lus dans
`config/equivalence.toml` : cosinus minimal ≥ 0,999, équivalent ; de 0,99 à
0,999, le test passe et rapporte les fragments concernés ; sous 0,99, échec.

DEUX TEMPS, pour que le test ne touche jamais une base réelle :
  - `exporter` lit la base EN LECTURE SEULE et écrit l'échantillon (textes,
    vecteurs, ligne du registre) hors dépôt, sous `mesures/equivalence/` ;
  - `comparer`, et le test `tests/test_equivalence.py`, ne lisent que ce fichier
    et le service. Avant de comparer, ce que sert l'instance (`/info`) est
    confronté à la ligne de l'encodage : un écart arrête.

Les fragments où figure un pseudonyme sont écartés de l'échantillon : aucun
pseudonyme en clair dans un fichier.

UN ENCODAGE DÉRIVÉ (corpus v3, spec 04), en deux groupes. Les AJOUTS : tous les
fragments que l'encodage n'a pas repris de son parent — reconnus par la règle de la
reprise elle-même (`CORRESPONDANT` de l'encodeur) —, sans tirage ni filtre ; les
REPRIS : l'échantillon habituel, tiré parmi les autres, avec le filtre habituel. Un
pseudonyme dans un ajout n'est admis que s'il est un homonyme admis de ce document
(la liste versionnée unique, `database/donnees/corpus_homonymes_admis.csv`, lue,
jamais recopiée) ou, comme à la construction, le nom du libraire qui signe ce
document, à l'endroit de sa signature (la forme de l'en-tête est lue dans le fichier
de construction de la version, au module 05) ; sinon, l'export est refusé, nommé par
le document et l'empreinte, jamais le mot, et rien n'est écrit. Le fichier d'un
encodage dérivé porte donc, dans le texte de ses ajouts, les homonymes admis : c'est
la seule exception à la règle ci-dessus. Les seuils s'appliquent à chaque groupe, le
verdict d'ensemble est le plus bas ; le groupe des repris mesure la cohabitation des
vecteurs repris du parent (calculés ailleurs) avec l'instance en marche. Pour un
encodage ordinaire, l'export et la comparaison rendent ce qu'ils rendaient.

LE DOSSIER DES ÉCHANTILLONS (E3, étape 6, question 38). Par défaut, celui de la
production (`[export] dossier`), que lisent la sonde du monitorage et
`verify-poste`. La variable `EQUIVALENCE_DOSSIER` en donne un autre à `exporter` et
à `comparer` — celui de la préproduction : les fichiers suivent la base. Une
variable qui désigne le dossier de la production, ou un dossier qui s'y trouve, est
refusée avant toute écriture. Sans la variable, rien ne change.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import random
import re
import sys
import tomllib
from datetime import UTC, datetime
from pathlib import Path

from service_embedding.client import ClientService, confronter, cosinus
from service_embedding.configuration import RACINE as RACINE_MODULE
from service_embedding.configuration import charger
from service_embedding.encodage import CORRESPONDANT, TABLES

CONFIG = RACINE_MODULE / "config/equivalence.toml"
RACINE_DEPOT = RACINE_MODULE.parent
#: La liste versionnée unique des homonymes admis — celle de la construction, du
#: module 11 et de `verification/` : lue, jamais recopiée.
FICHIER_HOMONYMES = RACINE_DEPOT / "database/donnees/corpus_homonymes_admis.csv"
EN_TETE_HOMONYMES = ["doc_key", "empreinte_pseudo", "motif"]
#: Les fichiers de construction des versions (module 05, lus) : la forme de l'en-tête.
CONFIGS_CORPUS = RACINE_DEPOT / "05_nettoyage_agregation_bdd/config"
INSTANCE_DU_MODELE = {
    "google/embeddinggemma-300m": "embeddinggemma",
    "BAAI/bge-m3": "bge-m3",
}


def charger_config(chemin: Path = CONFIG) -> dict:
    brut = chemin.read_bytes()
    c = tomllib.loads(brut.decode("utf-8"))
    c["empreinte"] = hashlib.sha256(brut).hexdigest()
    return c


def verdict(cos_min: float, seuils: dict) -> str:
    if cos_min >= seuils["equivalent"]:
        return "equivalent"
    if cos_min >= seuils["echec"]:
        return "a_surveiller"
    return "echec"


VARIABLE_DOSSIER = "EQUIVALENCE_DOSSIER"


class DossierRefuse(RuntimeError):
    """Le dossier demandé est celui des échantillons de la production, ou s'y trouve."""


def dossier_production(config: dict) -> Path:
    """Le dossier des échantillons de la production : la sonde et `verify-poste` le
    lisent, et lui seul."""
    return RACINE_MODULE / config["export"]["dossier"]


def dossier_export(config: dict, environ: dict[str, str] | None = None) -> Path:
    """Le dossier d'`exporter` et de `comparer` : la variable `EQUIVALENCE_DOSSIER`
    (lue ici, et seulement ici), sinon celui de la production. Une variable qui
    désigne le dossier de la production — chemin relatif ou lien compris — ou un
    dossier qui s'y trouve est refusée : la préproduction a le sien."""
    valeur = (os.environ if environ is None else environ).get(VARIABLE_DOSSIER, "")
    production = dossier_production(config)
    if not valeur:
        return production
    demande = Path(valeur).expanduser().resolve()
    if demande.is_relative_to(production.resolve()):
        raise DossierRefuse(
            f"{VARIABLE_DOSSIER} désigne le dossier des échantillons de la production"
            f" ({config['export']['dossier']} du module 09), ou un dossier qui s'y"
            " trouve : refus — la préproduction a son propre dossier"
        )
    return demande


def chemin_export(config: dict, encodage_id: int, dossier: Path | None = None) -> Path:
    """L'échantillon d'un encodage : dans `dossier`, sinon dans celui de la
    production (la sonde et le test du service réel appellent sans dossier)."""
    racine = dossier_production(config) if dossier is None else dossier
    return racine / f"encodage_{encodage_id}.json"


# --------------------------------------------------------------------------- #
#  Les pseudonymes
# --------------------------------------------------------------------------- #


def empreinte(pseudo: str) -> str:
    """L'empreinte d'un pseudonyme dans les listes versionnées : les 16 premiers
    caractères hexadécimaux de son SHA-256 (UTF-8). C'est la définition du module 05
    (`corpus/pseudonymes.py`), qu'un test confronte à celle-ci."""
    return hashlib.sha256(pseudo.encode("utf-8")).hexdigest()[:16]


def motif(pseudo: str) -> re.Pattern[str]:
    """Le pseudonyme comme mot entier, casse ignorée."""
    return re.compile(r"(?<!\w)" + re.escape(pseudo) + r"(?!\w)", re.IGNORECASE)


def pseudonymes(cx) -> dict[str, re.Pattern[str]]:
    """Les pseudonymes des membres, par empreinte : en mémoire, jamais écrits."""
    return {
        empreinte(p): motif(p)
        for (p,) in cx.execute(
            "SELECT DISTINCT review_author FROM manga.ms_reviews_all"
            " WHERE review_author IS NOT NULL"
        )
    }


class AjoutRefuse(RuntimeError):
    """Un ajout porte un pseudonyme qui n'est ni un homonyme admis de son document ni
    la signature de son libraire : l'export est refusé, rien n'est écrit."""


def homonymes_admis(chemin: Path) -> frozenset[tuple[str, str]]:
    """Les couples (document, empreinte) de la liste versionnée des homonymes admis.
    Absente, ou d'un autre en-tête : refus."""
    if not chemin.is_file():
        raise AjoutRefuse(f"liste des homonymes admis introuvable : {chemin}")
    with chemin.open(encoding="utf-8", newline="") as f:
        lecteur = csv.DictReader(f)
        if lecteur.fieldnames != EN_TETE_HOMONYMES:
            raise AjoutRefuse(
                f"{chemin.name} : en-tête {lecteur.fieldnames},"
                f" attendu {EN_TETE_HOMONYMES}"
            )
        return frozenset((x["doc_key"], x["empreinte_pseudo"]) for x in lecteur)


def forme_de_l_entete(corpus_id: str, dossier: Path) -> str | None:
    """La forme de l'en-tête des critiques de libraires d'une version, lue dans son
    fichier de construction (`corpus_<version>.toml`, module 05) ; `None` sans
    fichier ou sans forme."""
    chemin = dossier / f"corpus_{corpus_id}.toml"
    if not chemin.is_file():
        return None
    c = tomllib.loads(chemin.read_text(encoding="utf-8"))
    return c.get("critiques_libraires", {}).get("entete")


def place_de_la_signature(
    doc_texte: str, libraire: str | None, entete: str | None
) -> tuple[int, int] | None:
    """La place du nom du libraire dans son document, là où la construction l'a posé :
    le nom des métadonnées, ses blancs réduits à une espace (l'en-tête tient sur une
    ligne), juste après la partie fixe de la forme de l'en-tête. `None` si la forme
    est inconnue, si une valeur variable précède le nom, ou si le document ne commence
    pas par cette signature."""
    if not libraire or not entete or "{libraire}" not in entete:
        return None
    fixe = entete.split("{libraire}", 1)[0]
    if "{" in fixe or "}" in fixe:
        return None
    nom = " ".join(libraire.split())
    if not nom or not doc_texte.startswith(fixe + nom):
        return None
    return len(fixe), len(fixe) + len(nom)


# --------------------------------------------------------------------------- #
#  Exporter — lecture seule
# --------------------------------------------------------------------------- #


def echantillon(
    cx, encodage_id: int, config: dict, ecartes: frozenset[int] = frozenset()
) -> tuple[dict, list[dict]]:
    """La ligne de l'encodage, et l'échantillon : (chunk_id, texte, vecteur). Les
    fragments `ecartes` (les ajouts d'un encodage dérivé) n'y entrent pas."""
    r = cx.execute(
        "SELECT encodage_id, corpus_id, modele, revision, precision_calcul,"
        " outil_version, prefixe_document, image_digest,"
        " termine_le IS NOT NULL AS termine"
        " FROM bench.encodages WHERE encodage_id = %s",
        (encodage_id,),
    )
    ligne = r.fetchone()
    if ligne is None:
        raise RuntimeError(f"encodage {encodage_id} inconnu du registre")
    e = dict(zip([c.name for c in r.description], ligne, strict=True))
    table = TABLES[e["modele"]]
    pseudos = list(pseudonymes(cx).values())
    candidats = [
        (c, t)
        for c, t in cx.execute(
            "SELECT k.chunk_id, k.chunk_text FROM bench.corpus_chunks k"
            " WHERE k.corpus_id = %s"
            f" AND EXISTS (SELECT 1 FROM {table} v"  # nosec B608 — table du registre
            "             WHERE v.encodage_id = %s AND v.chunk_id = k.chunk_id)"
            " ORDER BY length(k.chunk_text), k.chunk_id",
            (e["corpus_id"], encodage_id),
        )
        if c not in ecartes and not any(p.search(t) for p in pseudos)
    ]
    s = config["echantillon"]
    n = len(candidats)
    if n < s["tranches"] * s["par_tranche"]:
        raise RuntimeError(f"{n} fragments : trop peu pour l'échantillon")
    tirage = random.Random(s["graine"])  # nosec B311 — échantillon fixe, pas un secret
    choisis = []
    for i in range(s["tranches"]):
        tranche = candidats[i * n // s["tranches"] : (i + 1) * n // s["tranches"]]
        choisis += [
            (i, c, t) for c, t in sorted(tirage.sample(tranche, s["par_tranche"]))
        ]
    vecteurs = dict(
        cx.execute(
            f"SELECT chunk_id, embedding::text FROM {table}"  # nosec B608
            " WHERE encodage_id = %s AND chunk_id = ANY(%s)",
            (encodage_id, [c for _, c, _ in choisis]),
        ).fetchall()
    )
    return e, [
        {
            "tranche": i,
            "chunk_id": c,
            "longueur": len(t),
            "texte": t,
            "vecteur": json.loads(vecteurs[c]),
        }
        for i, c, t in choisis
    ]


def groupe_des_ajouts(
    cx,
    encodage_id: int,
    *,
    homonymes: Path | None = None,
    configs: Path | None = None,
) -> tuple[list[dict], dict | None]:
    """Les ajouts d'un encodage dérivé et leur bilan, en nombres ; `([], None)` pour
    un encodage ordinaire, inconnu, ou sur une base sans la migration 031 (le parent
    se lit par `to_jsonb`).

    Un ajout : un fragment de la version sans correspondant chez le parent par la
    règle de la reprise (même clé de document, même rang, `CORRESPONDANT`, un vecteur
    du parent) — tous, sans tirage, sans filtre. Chaque pseudonyme trouvé dans un
    ajout est admis s'il est, à sa place, la signature du libraire de ce document, ou
    si le couple (document, empreinte) figure aux homonymes admis ; sinon, refus qui
    nomme le document et l'empreinte, jamais le mot."""
    ligne = cx.execute(
        "SELECT e.corpus_id, e.modele, (to_jsonb(e) ->> 'encodage_parent_id')::bigint,"
        " p.corpus_id"
        " FROM bench.encodages e LEFT JOIN bench.encodages p"
        "   ON p.encodage_id = (to_jsonb(e) ->> 'encodage_parent_id')::bigint"
        " WHERE e.encodage_id = %s",
        (encodage_id,),
    ).fetchone()
    if ligne is None or ligne[2] is None:
        return [], None
    corpus_id, modele, parent, corpus_parent = ligne
    table = TABLES[modele]
    lignes = cx.execute(
        "SELECT c.chunk_id, c.doc_key, c.chunk_text, c.char_start, d.doc_text,"
        " d.metadata_json ->> 'libraire', v.embedding::text"
        " FROM bench.corpus_chunks c"
        " JOIN bench.corpus_docs d"
        "   ON d.corpus_id = c.corpus_id AND d.doc_key = c.doc_key"
        f" JOIN {table} v"  # nosec B608 — table du registre
        "   ON v.encodage_id = %(encodage)s AND v.chunk_id = c.chunk_id"
        " WHERE c.corpus_id = %(corpus)s"
        "   AND NOT EXISTS (SELECT 1 FROM bench.corpus_chunks pc"
        f"     JOIN {table} p"  # nosec B608 — table du registre
        "       ON p.encodage_id = %(parent)s AND p.chunk_id = pc.chunk_id"
        "     WHERE pc.corpus_id = %(corpus_parent)s"
        "       AND pc.doc_key = c.doc_key AND pc.chunk_index = c.chunk_index"
        + CORRESPONDANT
        + ") ORDER BY c.chunk_id",
        {
            "encodage": encodage_id,
            "corpus": corpus_id,
            "parent": parent,
            "corpus_parent": corpus_parent,
        },
    ).fetchall()
    motifs = pseudonymes(cx)
    admis = homonymes_admis(homonymes or FICHIER_HOMONYMES)
    entete = forme_de_l_entete(corpus_id, configs or CONFIGS_CORPUS)
    ajouts: list[dict] = []
    porteurs_homonyme = porteurs_signature = 0
    for chunk_id, doc_key, texte, debut, doc_texte, libraire, vecteur in lignes:
        signature = place_de_la_signature(doc_texte, libraire, entete)
        homonyme = signe = False
        for h, m in motifs.items():
            for o in m.finditer(texte):
                if (
                    signature is not None
                    and debut is not None
                    and signature[0] <= debut + o.start()
                    and debut + o.end() <= signature[1]
                ):
                    signe = True
                elif (doc_key, h) in admis:
                    homonyme = True
                else:
                    raise AjoutRefuse(
                        f"ajout {doc_key} (fragment {chunk_id}) : pseudonyme"
                        f" d'empreinte {h}, ni homonyme admis de ce document ni"
                        " signature de son libraire — export refusé, rien n'est écrit"
                    )
        porteurs_homonyme += homonyme
        porteurs_signature += signe
        ajouts.append(
            {
                "chunk_id": chunk_id,
                "longueur": len(texte),
                "texte": texte,
                "vecteur": json.loads(vecteur),
            }
        )
    return ajouts, {
        "encodage_id": parent,
        "corpus_id": corpus_parent,
        "ajouts": len(ajouts),
        "ajouts_porteurs_d_un_homonyme_admis": porteurs_homonyme,
        "ajouts_porteurs_de_la_signature": porteurs_signature,
    }


def exporter(
    dsn: str,
    encodage_id: int,
    config: dict,
    dossier: Path | None = None,
    *,
    homonymes: Path | None = None,
    configs: Path | None = None,
) -> Path:
    import psycopg

    with psycopg.connect(dsn, options="-c default_transaction_read_only=on") as cx:
        ajouts, bilan = groupe_des_ajouts(
            cx, encodage_id, homonymes=homonymes, configs=configs
        )
        e, ech = echantillon(
            cx, encodage_id, config, frozenset(a["chunk_id"] for a in ajouts)
        )
    chemin = chemin_export(config, encodage_id, dossier)
    chemin.parent.mkdir(parents=True, exist_ok=True)
    contenu = {
        "encodage": e,
        "config_empreinte": config["empreinte"],
        "exporte_le": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "echantillon": ech,
    }
    if bilan is not None:
        contenu |= {"parent": bilan, "ajouts": ajouts}
    chemin.write_text(
        json.dumps(contenu, ensure_ascii=False, default=str),
        encoding="utf-8",
    )
    return chemin


# --------------------------------------------------------------------------- #
#  Comparer — le service, contre le fichier
# --------------------------------------------------------------------------- #


def resume(cos: list[float], seuils: dict) -> dict:
    """Un groupe : son nombre, ses cosinus minimal et médian, son verdict."""
    if not cos:
        return {"n": 0}
    o = sorted(cos)
    return {
        "n": len(o),
        "cos_min": o[0],
        "cos_mediane": o[len(o) // 2],
        "verdict": verdict(o[0], seuils),
    }


COHABITATION = (
    "mesure de la cohabitation : les vecteurs repris du parent, calculés ailleurs,"
    " contre l'instance en marche"
)


def comparer(client: ClientService, export: dict, config: dict) -> dict:
    # Préfixe de document compris : l'échantillon est réencodé en rôle « document ».
    confronter(client, export["encodage"], "document")
    ech = export["echantillon"]
    ajouts = export.get("ajouts")
    tous = ech + (ajouts or [])
    lot = client.instance.taille_lot
    rendus = []
    for i in range(0, len(tous), lot):
        rendus += client.encoder(
            [f["texte"] for f in tous[i : i + lot]], role="document"
        )
    cos_tous = [cosinus(a, f["vecteur"]) for a, f in zip(rendus, tous, strict=True)]
    cos = cos_tous[: len(ech)]
    seuils = config["seuils"]
    ordonnes = sorted(cos)
    par_tranche = {
        str(t): min(c for c, f in zip(cos, ech, strict=True) if f["tranche"] == t)
        for t in sorted({f["tranche"] for f in ech})
    }
    if ajouts is None:
        return {
            "encodage_id": export["encodage"]["encodage_id"],
            "corpus_id": export["encodage"]["corpus_id"],
            "n": len(cos),
            "cos_min": ordonnes[0],
            "cos_mediane": ordonnes[len(ordonnes) // 2],
            "par_tranche": par_tranche,
            "sous_equivalent": [
                {"chunk_id": f["chunk_id"], "longueur": f["longueur"], "cos": c}
                for c, f in zip(cos, ech, strict=True)
                if c < seuils["equivalent"]
            ],
            "verdict": verdict(ordonnes[0], seuils),
            "seuils": seuils,
        }
    # Un encodage dérivé : les deux groupes, et l'ensemble au plus bas des deux.
    cos_ajouts = cos_tous[len(ech) :]
    ensemble = sorted(cos_tous)
    bilan = export["parent"]
    return {
        "encodage_id": export["encodage"]["encodage_id"],
        "corpus_id": export["encodage"]["corpus_id"],
        "n": len(ensemble),
        "cos_min": ensemble[0],
        "cos_mediane": ensemble[len(ensemble) // 2],
        "par_tranche": par_tranche,
        "sous_equivalent": [
            {
                "chunk_id": f["chunk_id"],
                "longueur": f["longueur"],
                "cos": c,
                "groupe": groupe,
            }
            for groupe, fragments, valeurs in (
                ("repris", ech, cos),
                ("ajouts", ajouts, cos_ajouts),
            )
            for c, f in zip(valeurs, fragments, strict=True)
            if c < seuils["equivalent"]
        ],
        "verdict": verdict(ensemble[0], seuils),
        "seuils": seuils,
        "groupes": {
            "ajouts": resume(cos_ajouts, seuils)
            | {
                "porteurs_d_un_homonyme_admis": bilan[
                    "ajouts_porteurs_d_un_homonyme_admis"
                ],
                "porteurs_de_la_signature": bilan["ajouts_porteurs_de_la_signature"],
            },
            "repris": resume(cos, seuils) | {"mesure": COHABITATION},
        },
        "parent": {
            "encodage_id": bilan["encodage_id"],
            "corpus_id": bilan["corpus_id"],
        },
    }


def client_de(encodage: dict) -> ClientService:
    return ClientService(charger(INSTANCE_DU_MODELE[encodage["modele"]]))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sous = parser.add_subparsers(dest="commande", required=True)
    for nom in ("exporter", "comparer"):
        p = sous.add_parser(nom)
        p.add_argument("--encodage", type=int, required=True)
    args = parser.parse_args(argv)
    config = charger_config()
    try:
        dossier = dossier_export(config)
    except DossierRefuse as refus:
        print(f"refus : {refus}", file=sys.stderr)
        return 2
    if args.commande == "exporter":
        dsn = os.environ.get("DATABASE_URL")
        if not dsn:
            raise SystemExit("DATABASE_URL absente")
        try:
            print(exporter(dsn, args.encodage, config, dossier))
        except AjoutRefuse as refus:
            print(f"refus : {refus}", file=sys.stderr)
            return 2
        return 0
    export = json.loads(
        chemin_export(config, args.encodage, dossier).read_text(encoding="utf-8")
    )
    r = comparer(client_de(export["encodage"]), export, config)
    print(json.dumps(r, ensure_ascii=False, indent=1))
    return 1 if r["verdict"] == "echec" else 0


if __name__ == "__main__":
    sys.exit(main())
