"""Construire une version du corpus depuis sa version parente — corpus v3, spec 01.

    uv run python -m corpus.construire_version --config config/corpus_v3.toml --dry-run
    uv run python -m corpus.construire_version --config config/corpus_v3.toml

LA COMMANDE EST GÉNÉRALE, LA CONFIGURATION NOMME LA VERSION : l'identifiant de la
version à construire, celui de son parent, la règle inscrite dans `bench.corpus`, la
forme de l'en-tête. Une version suivante a pour parent celle qui la précède, sans
nouveau code. L'option `--config` est obligatoire : aucune version par défaut.

LA VERSION, c'est :
  1. tous les documents du parent dont la source n'est pas `critique_libraire`, et
     leurs fragments, RECOPIÉS EN BASE tels qu'ils sont — mêmes clés, mêmes textes,
     mêmes bornes, mêmes condensés ; ni relus depuis les fichiers bruts, ni
     redécoupés ;
  2. un document `critique_libraire:<id>` par critique de libraire PUBLIÉE, lue dans
     la seule vue `application.v_critiques_publiees` (migration 030) : l'en-tête
     (libraire, série, tome, note, label), un saut de ligne, puis le texte de la
     critique, INCHANGÉ ; découpé par `corpus.phrases`, comme le parent. Les
     `critique_libraire` du parent ne sont pas héritées : elles sont reconstruites
     depuis la vue — une critique retirée sort, le texte courant d'une critique
     modifiée entre.

ÉLÉVATION DÉCLARÉE : le module 05 lit ici, pour la première fois, une donnée du
schéma `application` — par la vue seule, sous le rôle qui construit (`postgres`, en
préproduction). Aucun droit n'est accordé à un rôle.

REFUS AVANT TOUTE ÉCRITURE : parent absent ou ouvert ; parent découpé autrement que
par `config/decoupage_phrases.toml` ; critique dont la série n'a pas de titre au
catalogue ; pseudonyme de membre hors de ce qui est admis.

LES PSEUDONYMES, pour le nouveau type seulement (les documents hérités l'ont été à
la construction du parent, et l'égalité des empreintes prouve qu'ils n'ont pas
changé). Dans le texte du libraire, dans l'en-tête et dans les métadonnées, une
occurrence n'est admise que si le couple (document, empreinte) figure aux homonymes
admis (`corpus_homonymes_admis.csv`, entrées `critique_libraire:`) ; une telle entrée
qui ne correspond plus à rien est une erreur. LA LISTE BLANCHE : le nom affiché du
libraire qui signe le document, pour ce document seul et à l'endroit de sa
signature (l'en-tête et le champ `libraire` des métadonnées) ; le bilan compte ces
signatures. Messages et bilan : des nombres et des empreintes.

UNE SEULE TRANSACTION, une seule porte d'écriture (`corpus.ecriture.ecrire_corpus`,
la version nommée). Contrôles en base avant validation, dont l'égalité des nombres
et des empreintes héritées avec celles du parent ; le parent est relu avant et
après. La version est CLOSE à la fin : un rejeu sans écart n'écrit rien ; une
publication, un retrait ou une modification sur une version close sont refusés par
la base — ils demandent la version suivante.
"""

from __future__ import annotations

import hashlib
import json
import sys
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

import psycopg
import typer

from corpus import ecriture, phrases, pseudonymes
from corpus.construire import (
    DONNEES_DEFAUT,
    SQL_EMPREINTE,
    SQL_TEMPORAIRES,
    ErreurChargement,
    dsn,
    dsn_affichable,
    verser_cible,
)
from corpus.construire_v2 import SQL_ETAT, charger_config, ecrire_rapport

MODULE = Path(__file__).resolve().parents[2]
RAPPORTS_DEFAUT = MODULE / "data/rapports"
SOURCE = "critique_libraire"
PREFIXE = f"{SOURCE}:"

app = typer.Typer(add_completion=False, help=__doc__)


# --------------------------------------------------------------------------- #
#  Les requêtes
# --------------------------------------------------------------------------- #

SQL_PARENT = """
SELECT clos_le IS NOT NULL, chunking_id FROM bench.corpus WHERE corpus_id = %s
"""

#: Les critiques publiées, par la vue seule (migration 030), et le titre de leur
#: série au catalogue — nul si la série en est absente.
SQL_CRITIQUES = """
SELECT v.id, v.series_id, s.series_title, v.nom_affiche, v.note, v.label,
       v.volume_libelle, v.texte, v.publie_le, v.modifie_le
FROM application.v_critiques_publiees v
LEFT JOIN manga.ms_series_enriched s ON s.series_id = v.series_id
ORDER BY v.id
"""

#: Le découpage du parent : la ligne de sa stratégie, comparée aux réglages.
SQL_STRATEGIE = """
SELECT name, chunk_size, chunk_overlap, notes FROM bench.chunking_strategies
WHERE chunking_id = %s
"""

#: L'héritage, en base, vers les tables temporaires de la cible : les documents du
#: parent qui ne sont pas des critiques de libraires, puis les fragments de ces
#: documents-là (ceux de la cible à ce moment), tels quels. Le filtre est en un
#: seul endroit.
SQL_HERITAGE_DOCS = """
INSERT INTO cible_docs (doc_key, source, series_id, kitsu_id, boost_score, doc_text,
                        metadata_json, title)
SELECT doc_key, source, series_id, kitsu_id, boost_score, doc_text, metadata_json,
       title
FROM bench.corpus_docs
WHERE corpus_id = %(parent)s AND source <> 'critique_libraire'
"""

SQL_HERITAGE_FRAGMENTS = """
INSERT INTO cible_chunks (doc_key, chunk_index, chunk_text, char_start, char_end,
                          chunk_hash)
SELECT k.doc_key, k.chunk_index, k.chunk_text, k.char_start, k.char_end, k.chunk_hash
FROM bench.corpus_chunks k
JOIN cible_docs c ON c.doc_key = k.doc_key
WHERE k.corpus_id = %(parent)s
"""

#: Ce qu'une version transmet (parent) ou a reçu (version) : nombres et empreintes
#: des documents qui ne sont pas des critiques de libraires, et de leurs fragments,
#: sous la forme de `construire.SQL_EMPREINTE`.
SQL_EMPREINTE_HERITEE = """
WITH d AS (
  SELECT * FROM bench.corpus_docs
  WHERE corpus_id = %(corpus)s AND source <> 'critique_libraire'
), k AS (
  SELECT k.* FROM bench.corpus_chunks k
  JOIN d ON d.doc_key = k.doc_key
  WHERE k.corpus_id = %(corpus)s
)
SELECT
  (SELECT count(*) FROM d),
  (SELECT md5(string_agg(ROW(doc_key, source, series_id, kitsu_id, boost_score,
                             doc_text, metadata_json, title)::text,
                         E'\\n' ORDER BY doc_key)) FROM d),
  (SELECT count(*) FROM k),
  (SELECT md5(string_agg(ROW(doc_key, chunk_index, chunk_text, char_start, char_end,
                             token_count, chunk_hash)::text,
                         E'\\n' ORDER BY doc_key, chunk_index)) FROM k)
"""

SQL_CONTROLES = """
SELECT
  (SELECT count(*) FROM bench.corpus_docs WHERE corpus_id = %(corpus)s
     AND source <> 'critique_libraire'
     AND source NOT IN (SELECT source FROM bench.corpus_docs
                        WHERE corpus_id = %(parent)s)),
  (SELECT count(*) FROM bench.corpus_docs WHERE corpus_id = %(corpus)s
     AND source = 'critique_libraire'
     AND (series_id IS NULL OR kitsu_id IS NOT NULL
          OR doc_key <> 'critique_libraire:' || (metadata_json ->> 'critique_id'))),
  (SELECT count(*) FROM bench.corpus_docs WHERE corpus_id = %(corpus)s
     AND source = 'critique_libraire'),
  (SELECT count(*) FROM bench.corpus_docs d WHERE corpus_id = %(corpus)s
     AND NOT EXISTS (SELECT 1 FROM bench.corpus_chunks k
                     WHERE k.corpus_id = d.corpus_id AND k.doc_key = d.doc_key)),
  (SELECT coalesce(max(length(chunk_text)), 0) FROM bench.corpus_chunks
     WHERE corpus_id = %(corpus)s)
"""


# --------------------------------------------------------------------------- #
#  Les documents des critiques de libraires
# --------------------------------------------------------------------------- #


def libelle_label(code: str) -> str:
    """Le label dans l'en-tête : son code, où chaque tiret bas devient une espace."""
    return code.replace("_", " ")


def une_ligne(valeur: str) -> str:
    """Toute suite de blancs — espaces, tabulations, sauts de ligne, séparateurs de
    ligne Unicode, espace insécable : ce que `str.split` coupe — devient une espace,
    et les bords tombent. Dans l'EN-TÊTE seulement (décision P1, 2026-12-10) : le
    texte de la critique et les métadonnées gardent les valeurs de la base."""
    return " ".join(valeur.split())


def entete(
    c: dict,
    *,
    libraire: str,
    titre: str,
    tome: str | None,
    note: int,
    label: str | None,
) -> str:
    """L'en-tête, sur une ligne ; sa forme est dans la configuration. Le tome et le
    label n'y paraissent que s'ils existent. Le nom affiché, le titre et le libellé du
    tome y passent par `une_ligne` : la base n'y interdit pas un saut de ligne."""
    libelle = une_ligne(tome) if tome else ""
    return c["entete"].format(
        libraire=une_ligne(libraire),
        titre=une_ligne(titre),
        tome=c["tome"].format(libelle=libelle) if libelle else "",
        note=note,
        label=c["label"].format(label=libelle_label(label)) if label else "",
    )


def utc(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat()


def documents_critiques(lignes: list[tuple], c: dict) -> list[dict]:
    """Un document par critique publiée. Les champs `libraire`, `texte` et
    `hors_signature` servent au contrôle des pseudonymes ; ils ne sont pas écrits."""
    docs = []
    for cid, sid, titre, libraire, note, label, tome, texte, publie, modifie in lignes:
        if titre is None:
            raise ErreurChargement(
                f"critique {cid} : série {sid} absente du catalogue, ou sans titre"
                " (manga.ms_series_enriched) — la construction s'arrête"
            )
        champs = {"titre": titre, "tome": tome, "note": note, "label": label}
        meta = {
            "critique_id": cid,
            "series_id": sid,
            "title": titre,
            "libraire": libraire,
            "note": note,
            "label": label,
            "tome": tome,
            "publie_le": utc(publie),
            "modifie_le": utc(modifie),
            "texte_len": len(texte),
        }
        sans_libraire = {k: v for k, v in meta.items() if k != "libraire"}
        docs.append(
            {
                "doc_key": f"{PREFIXE}{cid}",
                "source": SOURCE,
                "series_id": sid,
                "kitsu_id": None,
                "boost_score": None,
                "doc_text": entete(c, libraire=libraire, **champs) + "\n" + texte,
                "metadata_json": json.dumps(meta, ensure_ascii=False, sort_keys=True),
                "title": titre,
                "libraire": libraire,
                "texte": texte,
                "hors_signature": (
                    entete(c, libraire="", **champs),
                    titre,
                    json.dumps(sans_libraire, ensure_ascii=False, sort_keys=True),
                ),
            }
        )
    return docs


# --------------------------------------------------------------------------- #
#  Les pseudonymes — bloquant, avant toute écriture
# --------------------------------------------------------------------------- #


def controler_pseudonymes(
    docs: list[dict], pseudos: dict[str, str], donnees: Path
) -> dict:
    """Les occurrences de pseudonymes de membres dans les critiques de libraires,
    contre les homonymes admis ; la signature du libraire du document exceptée."""
    try:
        _, homonymes = pseudonymes.lire_listes(donnees)
    except pseudonymes.ListeInvalide as erreur:
        raise ErreurChargement(f"liste versionnée : {erreur}") from erreur
    attendus = {
        (e.doc_key, e.empreinte) for e in homonymes if e.doc_key.startswith(PREFIXE)
    }
    motifs = {h: pseudonymes.motif(p) for h, p in pseudos.items()}
    libraires = {d["libraire"] for d in docs}
    texte, hors_texte, signatures = set(), set(), set()
    for d in docs:
        k = d["doc_key"]
        for h, m in motifs.items():
            if m.search(d["texte"]):
                texte.add((k, h))
            if any(m.search(champ) for champ in d["hors_signature"]):
                hors_texte.add((k, h))
            # La liste blanche : le libraire qui signe CE document, à sa signature.
            if m.search(d["libraire"]):
                signatures.add((k, h))
    vus = texte | hors_texte
    en_trop = sorted(vus - attendus)
    manquants = sorted(attendus - vus)
    ecarts = {}
    if en_trop:
        ecarts["en_trop"] = en_trop
    if manquants:
        ecarts["manquants"] = manquants
    return {
        "ecarts": ecarts,
        "documents": len(docs),
        "libraires": len(libraires),
        "dans_le_texte": len(texte),
        "hors_du_texte": len(hors_texte),
        "homonymes_admis_rencontres": len(vus & attendus),
        "signatures_homonymes": len(signatures),
    }


# --------------------------------------------------------------------------- #
#  La construction
# --------------------------------------------------------------------------- #


def executer(
    url: str,
    config: dict,
    donnees: Path = DONNEES_DEFAUT,
    reglages: phrases.Reglages | None = None,
    dry_run: bool = False,
) -> dict:
    """La construction complète ; rend le rapport. Lève si une garde ou un
    contrôle échoue — la transaction est alors annulée."""
    debut = time.monotonic()
    reglages = reglages or phrases.charger_reglages()
    version = config["corpus"]["corpus_id"]
    parent = config["corpus"]["parent"]
    r: dict = {
        "mode": "dry-run" if dry_run else "construction",
        "horodatage": datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ"),
        "dsn": dsn_affichable(url),
        "corpus_id": version,
        "parent": parent,
        "config_empreinte": config["empreinte"],
        "decoupage": {"nom": reglages.nom, "empreinte": reglages.empreinte},
    }
    p = {"corpus": version, "parent": parent}
    with psycopg.connect(url) as connexion, connexion.cursor() as cur:
        cur.execute(
            "LOCK TABLE bench.corpus_docs, bench.corpus_chunks"
            " IN SHARE ROW EXCLUSIVE MODE"
        )

        # Le parent : présent, clos, découpé comme le seront les nouveaux documents.
        ligne = cur.execute(SQL_PARENT, (parent,)).fetchone()
        if ligne is None:
            raise ErreurChargement(f"parent {parent} : absent de bench.corpus")
        clos, chunking_parent = ligne
        if not clos:
            raise ErreurChargement(
                f"parent {parent} : ouvert — une version se construit sur un"
                " parent clos"
            )
        # Lu, jamais inscrit : rien n'est écrit avant le contrôle des pseudonymes.
        strategie = cur.execute(SQL_STRATEGIE, (chunking_parent,)).fetchone()
        attendue = (
            reglages.nom,
            reglages.taille,
            reglages.recouvrement,
            phrases.notes(reglages),
        )
        if strategie != attendue:
            raise ErreurChargement(
                f"parent {parent} : découpé autrement que par {reglages.nom}"
                " (config/decoupage_phrases.toml)"
            )
        r["parent_empreinte_avant"] = cur.execute(
            SQL_EMPREINTE, {"corpus": parent}
        ).fetchone()
        transmis = cur.execute(SQL_EMPREINTE_HERITEE, {"corpus": parent}).fetchone()

        # Les critiques publiées, par la vue ; les pseudonymes, avant d'écrire.
        docs = documents_critiques(
            cur.execute(SQL_CRITIQUES).fetchall(), config["critiques_libraires"]
        )
        pseudos = {
            pseudonymes.empreinte(a): a
            for (a,) in cur.execute(
                "SELECT DISTINCT review_author FROM manga.ms_reviews_all"
                " WHERE review_author IS NOT NULL"
            )
        }
        r["pseudonymes"] = controler_pseudonymes(docs, pseudos, donnees)
        ecarts = r["pseudonymes"]["ecarts"]
        if ecarts:
            # Des documents et des empreintes, jamais un pseudonyme en clair.
            detail = {x: [f"{k} {h}" for k, h in v] for x, v in ecarts.items()}
            raise ErreurChargement(f"pseudonymes hors de ce qui est admis : {detail}")

        # Le découpage des nouveaux documents : celui du parent.
        fragments, coupes = [], Counter()
        for d in sorted(docs, key=lambda d: d["doc_key"]):
            fr, b = phrases.decouper(d["doc_text"], reglages)
            coupes.update(b)
            for i, f in enumerate(fr):
                fragments.append(
                    (
                        d["doc_key"],
                        i,
                        f.texte,
                        f.debut,
                        f.fin,
                        hashlib.sha1(f.texte.encode("utf-8")).hexdigest(),
                    )  # nosec B324 — empreinte de contenu, comme le v1 et le v2
                )
        r["critiques_publiees"] = len(docs)
        r["coupes"] = dict(coupes)
        r["fragments_nouveaux"] = len(fragments)

        # La cible : l'héritage en base, puis les critiques des libraires.
        cur.execute(SQL_TEMPORAIRES)
        cur.execute(SQL_HERITAGE_DOCS, p)
        cur.execute(SQL_HERITAGE_FRAGMENTS, p)
        verser_cible(cur, {d["doc_key"]: d for d in docs}, fragments)

        # La version : inscrite si elle manque, avec le découpage de son parent.
        ligne = cur.execute(
            "SELECT chunking_id FROM bench.corpus WHERE corpus_id = %s", (version,)
        ).fetchone()
        if ligne is None:
            cur.execute(
                "INSERT INTO bench.corpus (corpus_id, regle, chunking_id)"
                " VALUES (%s, %s, %s)",
                (version, config["corpus"]["regle"], chunking_parent),
            )
        elif ligne[0] != chunking_parent:
            raise ErreurChargement(f"corpus {version} : autre découpage inscrit")

        r["empreinte_avant"] = cur.execute(
            SQL_EMPREINTE, {"corpus": version}
        ).fetchone()
        try:
            r["ecritures"] = ecriture.ecrire_corpus(cur, corpus_id=version)
        except psycopg.errors.RaiseException as erreur:
            if "est clos" not in str(erreur):
                raise
            raise ErreurChargement(
                f"le corpus {version} est clos et ses critiques de libraires ont"
                " changé (publication, retrait, modification, nom affiché ou titre"
                " de série) : ces changements demandent la version suivante"
            ) from erreur
        r["etat"] = dict(cur.execute(SQL_ETAT, {"corpus": version}).fetchall())
        r["empreinte_apres"] = cur.execute(
            SQL_EMPREINTE, {"corpus": version}
        ).fetchone()
        recu = cur.execute(SQL_EMPREINTE_HERITEE, {"corpus": version}).fetchone()
        r["heritage"] = {
            "documents": recu[0],
            "fragments": recu[2],
            "empreintes": (recu[1], recu[3]),
        }
        hors_type, mal_rattachees, n_critiques, sans_fragment, plus_long = cur.execute(
            SQL_CONTROLES, p
        ).fetchone()
        r["parent_empreinte_apres"] = cur.execute(
            SQL_EMPREINTE, {"corpus": parent}
        ).fetchone()
        r["controles"] = {
            "type hors règle": hors_type,
            "critiques de libraires mal rattachées": mal_rattachees,
            "critiques de libraires ≠ critiques publiées": int(
                n_critiques != len(docs)
            ),
            "héritage ≠ parent (nombres, empreintes)": int(recu != transmis),
            "parent modifié": int(
                r["parent_empreinte_apres"] != r["parent_empreinte_avant"]
            ),
            "documents sans fragment": sans_fragment,
            "fragment au-delà de la taille": int(plus_long > reglages.taille),
        }
        en_echec = [f"{k} = {v}" for k, v in r["controles"].items() if v]
        if en_echec:
            connexion.rollback()
            raise ErreurChargement(f"contrôles en échec : {en_echec}")

        # La clôture : une version construite et comptée ne bouge plus.
        cur.execute(
            "UPDATE bench.corpus SET clos_le = now(),"
            " nb_documents = (SELECT count(*) FROM bench.corpus_docs"
            "                 WHERE corpus_id = %(corpus)s),"
            " nb_fragments = (SELECT count(*) FROM bench.corpus_chunks"
            "                 WHERE corpus_id = %(corpus)s)"
            " WHERE corpus_id = %(corpus)s AND clos_le IS NULL",
            p,
        )
        r["clos_maintenant"] = cur.rowcount == 1
        if dry_run:
            connexion.rollback()
            r["issue"] = "contrôles verts — ANNULÉ (aucune écriture validée)"
        else:
            connexion.commit()
            r["issue"] = "contrôles verts — VALIDÉ"
    r["duree"] = round(time.monotonic() - debut, 1)
    return r


@app.command()
def construire(
    # noqa: B008 — `typer.Option()` en défaut est l'API de Typer, pas un oubli.
    config: Path = typer.Option(  # noqa: B008
        ...,
        "--config",
        exists=True,
        dir_okay=False,
        help="La configuration de la version (ex. config/corpus_v3.toml).",
    ),
    dry_run: bool = typer.Option(  # noqa: B008
        False, "--dry-run", help="Tout exécuter, contrôles compris, puis annuler."
    ),
    rapports: Path = typer.Option(  # noqa: B008
        RAPPORTS_DEFAUT, help="Dossier des rapports (hors dépôt)."
    ),
    donnees: Path = typer.Option(  # noqa: B008
        DONNEES_DEFAUT,
        file_okay=False,
        help="Dossier des listes versionnées des pseudonymes (database/donnees).",
    ),
) -> None:
    """Construit la version nommée par la configuration, la contrôle et la clôt."""
    r = executer(dsn(), charger_config(config), donnees=donnees, dry_run=dry_run)
    suffixe = "dryrun" if dry_run else "execution"
    chemin = rapports / f"corpus_{r['corpus_id']}_{suffixe}_{r['horodatage']}.md"
    ecrire_rapport(chemin, r)
    typer.echo(f"{r['issue']} — rapport : {chemin}")
    typer.echo(
        json.dumps(
            {
                k: r[k]
                for k in (
                    "etat",
                    "critiques_publiees",
                    "ecritures",
                    "clos_maintenant",
                )
            },
            ensure_ascii=False,
            default=str,
        )
    )


def main() -> int:
    try:
        app()
    except ErreurChargement as erreur:
        typer.echo(f"ERREUR : {erreur}", err=True)
        return 1
    except psycopg.Error as erreur:
        typer.echo(f"ERREUR SQL : {erreur}", err=True)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
