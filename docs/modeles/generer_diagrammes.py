"""Genere les planches (draw.io + PNG + Mermaid) a partir du schema REEL.

Entree : `schema.json`, produit par `extraire_schema.py` (lecture seule sur
apimanga). Aucune table, aucune colonne, aucune FK n'est ecrite a la main ici :
tout vient de l'extraction. Les seules decisions humaines sont la SELECTION des
tables a montrer et leur PLACEMENT.

    uv run --with cairosvg python docs/modeles/generer_diagrammes.py
"""

from __future__ import annotations

import hashlib
import html
import json
import sys
from pathlib import Path

from layout import (
    FAMILLES,
    HAUTEUR_ENTETE,
    HAUTEUR_LIGNE,
    LARGEUR_LEGENDE_FAMILLES,
    PAGE_H,
    PAGE_L,
    Boite,
    Colonne,
    Lien,
    Rect,
    ancres_du_lien,
    largeur_texte,
    obstacles_fixes,
    placer_etiquettes,
    pointe,
    route,
    texte_etiquette,
    verifier_disposition,
)

ICI = Path(__file__).resolve().parent

# ------------------------------------------------------------- perimetre ---
# Planche 1 : le coeur d'identite, les tables TYPEES des 4 sources, le
# referentiel de genres et les personnages (module 08). Les tables de `manga`
# absentes sont declarees dans EXCLUES_PLANCHE1, avec leur motif. Le schema
# `bench` n'est pas dessine : il porte la recherche (corpus versionnes,
# fragments, vecteurs, registre des encodages, jeu d'evaluation, mesures), lue
# par les modules 05, 10 et 11 — pas le referentiel du bloc 1 que ces planches
# decrivent.
PLANCHE1 = {
    "coeur": ["manga.work_identity", "manga.volume_identity"],
    "journal": ["manga.match_decision", "manga.v_match_current", "manga.llm_avis"],
    "ms": [
        "manga.ms_formes",
        "manga.ms_reviews_all",
        "manga.ms_series_enriched",
        "manga.ms_kitsu_map",
        "manga.ms_kitsu_ambiguous",
        "manga.ms_volumes_enriched",
    ],
    "wd": [
        "manga.wd_pivot",
        "manga.wd_formes",
        "manga.wd_auteurs",
        "manga.wd_auteurs_formes",
    ],
    "kitsu": [
        "manga.kitsu_series_core",
        "manga.kitsu_formes",
        "manga.kitsu_mappings",
        "manga.kitsu_staff",
        "manga.kitsu_meta",
        "manga.kitsu_series_authors",
        "manga.kitsu_weekly_snapshot",
    ],
    "mi": ["manga.mi_series", "manga.mi_sorties"],
    # Referentiel de genres : ilot sans lien vers le reste du schema. Il ne
    # decrit pas une source, il decrit le VOCABULAIRE CIBLE vers lequel les
    # libelles bruts des sources sont ramenes.
    "genre": ["manga.genre_ref", "manga.genre_mapping"],
    # Personnages (module 08, migration 015) : une fiche par source, sans moyeu
    # d'identite. `character_work` designe une serie d'une source par le couple
    # (oeuvre_source, oeuvre_id), SANS contrainte : trait pointille.
    "perso": [
        "manga.characters",
        "manga.character_forms",
        "manga.character_work",
        "manga.character_descriptions",
    ],
}

# Le perimetre est DECLARE : toute table de `manga` est dessinee (PLANCHE1) ou
# exclue ici, avec son motif — jamais ni l'un ni l'autre. Le generateur refuse
# d'ecrire si une table manque (`verifier_perimetre`), et la tache `statique`
# rejoue la meme regle (`tester_modeles.py`).
MOTIF_RAG = "héritage du corpus RAG"
MOTIF_STAGING = "staging hérité resté dans manga, sans rôle applicatif"
EXCLUES_PLANCHE1 = {
    "manga.rag_kitsu_docs": MOTIF_RAG,
    "manga.rag_reviews_docs": MOTIF_RAG,
    # 3 187 documents RAG : ce n'est pas le referentiel des critiques, qui est
    # `ms_reviews_all`, lui dessine.
    "manga.ms_reviews": MOTIF_RAG,
    "manga.kitsu_series_core_stg": MOTIF_STAGING,
    "manga.kitsu_series_core_stage": MOTIF_STAGING,
    "manga.kitsu_series_authors_stg": MOTIF_STAGING,
    "manga.kitsu_weekly_snapshot_stg": MOTIF_STAGING,
}


def verifier_perimetre(schema: Schema) -> list[str]:
    """Tables de `manga` = PLANCHE1 (tables) + EXCLUES_PLANCHE1, sans recouvrement.

    Rend la liste des ecarts, chacun nommant sa table ; vide si la regle tient.
    """
    tables = {
        k
        for k, t in schema.tables.items()
        if k.startswith("manga.") and t == "BASE TABLE"
    }
    dessinees = {k for cles in PLANCHE1.values() for k in cles}
    ecarts = [
        f"{k} : ni dessinee ni exclue"
        for k in sorted(tables - dessinees - set(EXCLUES_PLANCHE1))
    ]
    ecarts += [
        f"{k} : dessinee ET exclue" for k in sorted(dessinees & set(EXCLUES_PLANCHE1))
    ]
    ecarts += [
        f"{k} : declaree, absente de schema.json"
        for k in sorted((dessinees | set(EXCLUES_PLANCHE1)) - set(schema.tables))
    ]
    ecarts += [
        f"{k} : exclue, mais n'est pas une table"
        for k in sorted(set(EXCLUES_PLANCHE1) & set(schema.tables) - tables)
    ]
    return ecarts


# Placement : (x, y) pour le coeur et le journal (corridor central) ;
# grilles de famille pour les couronnes. Tout est multiple de 20.
# Placement EXPLICITE (page 2800 x 1980, grille 20). Disposition en moyeu :
# work_identity au centre, familles en couronnes, corridors libres entre elles.
#   MS haut/bas-gauche | Wikidata haut-droite | Kitsu bas-droite | MI bas-gauche
POSITIONS = {
    # --- corridor central : coeur puis journal, de haut en bas ---
    "manga.work_identity": (1240, 380),
    "manga.volume_identity": (1240, 700),
    "manga.match_decision": (1240, 940),
    "manga.v_match_current": (1240, 1280),
    "manga.llm_avis": (1240, 1540),
    # --- Manga Sanctuary : pivot en colonne interne, dependants en externe ---
    "manga.ms_series_enriched": (680, 820),
    "manga.ms_formes": (60, 340),
    "manga.ms_kitsu_map": (60, 580),
    "manga.ms_kitsu_ambiguous": (60, 820),
    "manga.ms_reviews_all": (60, 1060),
    "manga.ms_volumes_enriched": (60, 1300),
    # --- Referentiel de genres : ilot en haut, sous la legende ---
    "manga.genre_ref": (680, 340),
    "manga.genre_mapping": (680, 620),
    # --- Manga Insight : aucune FK ; deplacee en bas a droite (la seule
    # famille deplacee) pour laisser le bas a gauche aux personnages ---
    "manga.mi_series": (1800, 1720),
    "manga.mi_sorties": (2140, 1720),
    # --- Personnages : sous ms_series_enriched, que `character_work` designe ---
    "manga.character_work": (680, 1160),
    "manga.characters": (680, 1460),
    "manga.character_descriptions": (680, 1720),
    "manga.character_forms": (60, 1560),
    # --- Wikidata : pivot interne, dependants en colonne mediane ---
    "manga.wd_pivot": (1800, 420),
    "manga.wd_formes": (2140, 340),
    "manga.wd_auteurs": (2140, 580),
    "manga.wd_auteurs_formes": (2480, 340),
    # --- Kitsu : pivot interne, dependants medians, referentiels externes ---
    "manga.kitsu_series_core": (1800, 1240),
    "manga.kitsu_series_authors": (2140, 1020),
    "manga.kitsu_weekly_snapshot": (2140, 1260),
    "manga.kitsu_meta": (2140, 1500),
    "manga.kitsu_formes": (2480, 1020),
    "manga.kitsu_mappings": (2480, 1280),
    "manga.kitsu_staff": (2480, 1500),
}

LARGEUR_BOITE = 260

# Corridors imposes pour les liens longs : sans eux, le routage automatique
# ferait passer un lien a travers le corridor central (verifie par
# `verifier_disposition`, qui refuse toute traversee de boite).
GAUCHE, DROITE = (0.0, 0.5), (1.0, 0.5)
HAUT, BAS = (0.5, 0.0), (0.5, 1.0)


def _face_gauche(y_relatif: float) -> tuple[float, float]:
    return (0.0, y_relatif)


# Les cinq liens Manga Sanctuary entrent chacun a SA hauteur sur la face gauche
# de ms_series_enriched : un dernier segment par lien, pour y poser son
# etiquette. Couloirs (x = 500 + decalage) ordonnes pour qu'aucun lien n'en
# coupe un autre : ceux du haut d'autant plus a droite qu'ils partent haut,
# ceux du bas d'autant plus a droite qu'ils partent bas.
ROUTAGES = {
    ("manga.ms_formes", "manga.ms_series_enriched"): (None, _face_gauche(0.15), 120),
    ("manga.ms_kitsu_map", "manga.ms_series_enriched"): (None, _face_gauche(0.3), 0),
    ("manga.ms_kitsu_ambiguous", "manga.ms_series_enriched"): (
        None,
        _face_gauche(0.45),
        -120,
    ),
    ("manga.ms_reviews_all", "manga.ms_series_enriched"): (
        None,
        _face_gauche(0.6),
        -60,
    ),
    ("manga.ms_volumes_enriched", "manga.ms_series_enriched"): (
        None,
        _face_gauche(0.75),
        60,
    ),
    ("manga.match_decision", "manga.ms_series_enriched"): (GAUCHE, DROITE, -60),
    ("manga.llm_avis", "manga.ms_series_enriched"): (GAUCHE, DROITE, -110),
    ("manga.match_decision", "manga.wd_pivot"): (DROITE, GAUCHE, 0),
    # Wikidata : 80 px entre le pivot et ses dependants, trop peu pour une
    # etiquette ; les deux liens passent par le haut et par le bas.
    ("manga.wd_formes", "manga.wd_pivot"): (HAUT, HAUT, -80),
    ("manga.wd_auteurs", "manga.wd_pivot"): (BAS, BAS, 69),
    # Kitsu : meme raison ; le releve hebdomadaire sort par le bas et entre par
    # la face droite du pivot, sous les autres.
    ("manga.kitsu_weekly_snapshot", "manga.kitsu_series_core"): (
        BAS,
        (1.0, 220 / 236),
        18,
    ),
}

MAX_COLONNES_CENTRE = 12
MAX_COLONNES_PERIPHERIE = 6
# Les pivots de famille meritent plus de detail : ce sont eux qu'on lit.
PIVOTS = {
    "manga.ms_series_enriched",
    "manga.wd_pivot",
    "manga.kitsu_series_core",
    # `genre_ref` y figure pour une raison precise : `parent` est sa 7e
    # colonne. Au plafond peripherique (6), elle serait tronquee — et la
    # planche perdrait justement ce qu'elle doit montrer.
    "manga.genre_ref",
    # Le pivot des personnages : ses neuf colonnes se lisent toutes.
    "manga.characters",
}
MAX_COLONNES_PIVOT = 10

TYPES_COURTS = {
    "int2": "smallint",
    "int4": "int",
    "int8": "bigint",
    "float4": "real",
    "float8": "double",
    "bool": "bool",
    "text": "text",
    "varchar": "varchar",
    "bpchar": "char",
    "timestamptz": "timestamptz",
    "timestamp": "timestamp",
    "date": "date",
    "jsonb": "jsonb",
    "json": "json",
    "numeric": "numeric",
    "uuid": "uuid",
    "_text": "text[]",
}


def type_court(udt: str) -> str:
    return TYPES_COURTS.get(udt, udt.lstrip("_"))


# ----------------------------------------------------------- chargement ----
class Schema:
    def __init__(self, chemin: Path):
        brut = json.loads(chemin.read_text(encoding="utf-8"))
        self.comptes: dict[str, int] = brut["comptes"]
        self.colonnes: dict[str, list[dict]] = {}
        for c in brut["colonnes"]:
            self.colonnes.setdefault(
                f"{c['table_schema']}.{c['table_name']}", []
            ).append(c)
        self.tables = {
            f"{t['table_schema']}.{t['table_name']}": t["table_type"]
            for t in brut["tables"]
        }
        self.fk = brut["fk"]
        self.index = brut["index"]
        self.contraintes = brut["contraintes"]
        self.vues = brut["vues"]

        self.pk: dict[str, set[str]] = {}
        self.uniques: dict[str, set[str]] = {}
        for i in self.index:
            cle = f"{i['schema']}.{i['table']}"
            colonnes = _colonnes_d_index(i["definition"])
            if i["primaire"]:
                self.pk.setdefault(cle, set()).update(colonnes)
            elif i["unique"]:
                self.uniques.setdefault(cle, set()).update(colonnes)

        self.fk_colonnes: dict[str, set[str]] = {}
        for f in self.fk:
            cle = f"{f['schema_source']}.{f['table_source']}"
            self.fk_colonnes.setdefault(cle, set()).update(f["colonnes_source"])


def _colonnes_d_index(definition: str) -> list[str]:
    """Extrait les colonnes d'un `CREATE INDEX … USING btree (a, b) WHERE …`."""
    debut = definition.find("(")
    fin = definition.find(")", debut)
    if debut < 0 or fin < 0:
        return []
    return [c.strip().strip('"') for c in definition[debut + 1 : fin].split(",")]


def construire_colonnes(schema: Schema, cle: str, maximum: int) -> tuple[list, str]:
    """Colonnes affichees : les cles d'abord, puis les structurantes.

    La lisibilite prime sur l'exhaustivite : au-dela de `maximum`, on coupe et
    on annonce le reste. Le detail complet vit dans `schema_reel.md`.
    """
    toutes = schema.colonnes.get(cle, [])
    pk = schema.pk.get(cle, set())
    uniq = schema.uniques.get(cle, set())
    fks = schema.fk_colonnes.get(cle, set())

    imposees = COLONNES_IMPOSEES.get(cle, ())

    def rang(c: dict) -> tuple:
        nom = c["column_name"]
        structurante = nom in uniq or nom in imposees
        return (
            0 if nom in pk else 1 if nom in fks else 2 if structurante else 3,
            c["ordinal_position"],
        )

    ordonnees = sorted(toutes, key=rang)
    retenues = ordonnees[:maximum]
    # On reprend l'ordre physique pour la lecture, une fois la selection faite.
    retenues.sort(key=lambda c: c["ordinal_position"])
    colonnes = [
        Colonne(
            nom=c["column_name"],
            type_court=type_court(c["udt_name"]),
            pk=c["column_name"] in pk,
            fk=c["column_name"] in fks,
            unique=c["column_name"] in uniq,
            non_nul=c["is_nullable"] == "NO",
        )
        for c in retenues
    ]
    reste = len(toutes) - len(retenues)
    pluriel = "autres colonnes" if reste > 1 else "autre colonne"
    note = f"… ({reste} {pluriel})" if reste > 0 else ""
    return colonnes, note


# -------------------------------------------------------------- planche 1 ---
def batir_planche1(schema: Schema) -> tuple[dict[str, Boite], list[Lien]]:
    boites: dict[str, Boite] = {}
    for famille, cles in PLANCHE1.items():
        au_centre = famille in ("coeur", "journal")
        for cle in cles:
            if au_centre:
                maximum = MAX_COLONNES_CENTRE
            elif cle in PIVOTS:
                maximum = MAX_COLONNES_PIVOT
            else:
                maximum = MAX_COLONNES_PERIPHERIE
            x, y = POSITIONS[cle]
            cols, note = construire_colonnes(schema, cle, maximum)
            note = "\n".join([n for n in [note] if n] + NOTES_BOITES.get(cle, []))
            boites[cle] = Boite(
                cle=cle,
                titre=cle,
                famille=famille,
                x=x,
                y=y,
                largeur=LARGEUR_BOITE,
                colonnes=cols,
                note=note,
                est_vue=schema.tables.get(cle) == "VIEW",
            )

    liens = liens_reels(schema, set(boites)) + LIENS_APPLICATIFS
    for lien in liens:
        surcharge = ROUTAGES.get((lien.source, lien.cible))
        if surcharge:
            lien.ancre_source, lien.ancre_cible, lien.decalage = surcharge
    return boites, liens


# Liens SANS contrainte FK, traces en pointille : ils existent dans le code,
# pas dans le catalogue. Les inventer en trait plein serait un mensonge.
LIENS_APPLICATIFS = [
    Lien(
        "manga.match_decision",
        "manga.ms_series_enriched",
        "series_id",
        "0,n",
        "1,1",
        applicatif=True,
    ),
    Lien(
        "manga.match_decision",
        "manga.wd_pivot",
        "wikidata_qid",
        "0,n",
        "0,1",
        applicatif=True,
    ),
    Lien(
        "manga.v_match_current",
        "manga.match_decision",
        "vue sur",
        "",
        "",
        applicatif=True,
        vue=True,
    ),
    # `character_work (oeuvre_source = 'manga_sanctuary', oeuvre_id)` designe
    # `ms_series_enriched.series_id` : 13 703 lignes, toutes jointes (mesure du
    # 2026-11-28). Le lien vers Kitsu (`oeuvre_source = 'kitsu'`, 99,19 %
    # joint) n'est pas trace : il croiserait le corridor central ; la note de
    # la boite le dit (NOTES_BOITES).
    Lien(
        "manga.character_work",
        "manga.ms_series_enriched",
        "oeuvre_id [manga_sanctuary]",
        "0,n",
        "0,1",
        applicatif=True,
    ),
]

# Ce qu'une boite doit dire et que son trace ne peut pas montrer : une ligne de
# plus sous ses colonnes.
# Mesures : rapport des vérifications du 2026-11-28 (lecture seule, `verif_lecture`).
MESURE = "2026-11-28"
NOTES_BOITES = {
    "manga.character_work": [
        "œuvre manga_sanctuary → ms_series_enriched :",
        "13 703 lignes, 100 % joint (le pointillé)",
        "œuvre kitsu → kitsu_series_core.kitsu_id :",
        "99,19 % joint ; trait non tracé (croisement)",
    ],
    "manga.match_decision": [
        "details.avis_id → llm_avis :",
        "980 décisions, sans FK",
        "details.kitsu_id : fiche Kitsu retenue,",
        f"5 745 décisions, sans FK ({MESURE})",
    ],
    "manga.kitsu_formes": [
        "kitsu_id → kitsu_series_core :",
        f"71,27 % joint, sans FK ({MESURE})",
    ],
    "manga.kitsu_mappings": [
        "kitsu_id → kitsu_series_core :",
        f"72,08 % joint, sans FK ({MESURE})",
    ],
    "manga.kitsu_staff": [
        "kitsu_id → kitsu_series_core :",
        f"74,74 % joint, sans FK ({MESURE})",
    ],
    "manga.kitsu_meta": [
        "kitsu_id → kitsu_series_core :",
        f"70,59 % joint, sans FK ({MESURE})",
    ],
    "manga.wd_auteurs_formes": [
        "auteur_qid → wd_auteurs : 100 % joint,",
        f"clé composée, sans FK ({MESURE})",
    ],
    "manga.mi_sorties": [
        "ean → volume_identity.isbn13 : 82,86 % joint,",
        f"axe de jointure et non clé ({MESURE})",
    ],
    "manga.mi_series": ["aucun rattachement au référentiel"],
    "manga.volume_identity": [f"work_uid : vide sur 104 107 lignes ({MESURE})"],
    "manga.ms_series_enriched": [
        "series_genres_enriched : codes de genre_ref,",
        "sans FK",
    ],
}

# Colonnes affichées d'office, au rang des colonnes structurantes : la planche doit
# montrer celle qui porte un lien que rien ne trace.
COLONNES_IMPOSEES = {
    "manga.ms_series_enriched": ("series_genres_enriched",),
}


def liens_reels(schema: Schema, presentes: set[str]) -> list[Lien]:
    """Une FK dessinee = une FK du catalogue. Rien d'autre.

    Le côté référencé porte `1,1` si toutes les colonnes de la clé sont
    `NOT NULL`, `0,1` sinon : la structure du catalogue décide, pas la mesure.
    """
    liens = []
    for f in schema.fk:
        source = f"{f['schema_source']}.{f['table_source']}"
        cible = f"{f['schema_cible']}.{f['table_cible']}"
        if source in presentes and cible in presentes:
            non_nulles = {
                c["column_name"]
                for c in schema.colonnes[source]
                if c["is_nullable"] == "NO"
            }
            tout_non_nul = set(f["colonnes_source"]) <= non_nulles
            liens.append(
                Lien(
                    source=source,
                    cible=cible,
                    etiquette=", ".join(f["colonnes_source"]),
                    cardinalite_source="0,n",
                    cardinalite_cible="1,1" if tout_non_nul else "0,1",
                )
            )
    return liens


# -------------------------------------------------------------- planche 2 ---
def batir_planche2(schema: Schema) -> tuple[dict[str, Boite], list[Lien]]:
    """Staging : representation SIMPLIFIEE. Ces tables sont jetables ; lister
    leurs 39 colonnes n'apprendrait rien. On montre le nom, la nature
    tout-TEXT et les colonnes techniques."""
    cles = sorted(k for k in schema.tables if k.startswith("staging."))
    boites: dict[str, Boite] = {}
    x0, y0, ncols, largeur, gouttiere = 120, 320, 4, 300, 100
    colonne, y, hmax = 0, y0, 0
    for cle in cles:
        toutes = schema.colonnes.get(cle, [])
        techniques = [
            c
            for c in toutes
            if c["column_name"] in ("loaded_at", "source_file", "chargement_id")
        ]
        cols = [Colonne("(toutes colonnes en text)", "text")]
        cols += [
            Colonne(c["column_name"], type_court(c["udt_name"])) for c in techniques
        ]
        boite = Boite(
            cle=cle,
            titre=cle,
            famille="ms",
            x=x0 + colonne * (largeur + gouttiere),
            y=y,
            largeur=largeur,
            colonnes=cols,
            note=f"{len(toutes)} colonnes au total",
        )
        boites[cle] = boite
        hmax = max(hmax, boite.hauteur)
        colonne += 1
        if colonne >= ncols:
            colonne, y, hmax = 0, y + ((hmax + gouttiere) // 20 + 1) * 20, 0
    return boites, []


# -------------------------------------------------------------- planche 3 ---
# MCD au formalisme Merise : ENTITES (rectangle, nom, attributs, identifiant
# souligne) et ASSOCIATIONS (forme arrondie, nommee par un verbe, attributs
# propres dedans). Chaque PATTE porte sa cardinalite (min,max), ecrite pres de
# son entite : combien de fois UNE occurrence de cette entite participe a
# l'association. Ni type, ni cle technique. L'identifiant se lit dans la cle
# primaire de la table (schema.json) ; ce qui le fonde, et chaque cardinalite
# avec sa contrainte ou sa mesure, est dans le README (table des cardinalites).
# (nom, x, y, largeur, famille, [identifiant : un attribut, ou plusieurs s'il
# est compose], [autres attributs])
ENTITES_MCD = [
    (
        "ŒUVRE",
        1240,
        580,
        320,
        "coeur",
        ["numéro d'œuvre"],
        ["identité consolidée", "identifiants externes"],
    ),
    (
        "VOLUME",
        600,
        560,
        300,
        "coeur",
        ["url du volume"],
        ["numéro", "ISBN-13", "date de parution"],
    ),
    (
        "SÉRIE-SOURCE",
        1240,
        900,
        320,
        "ms",
        ["plateforme d'origine", "identifiant dans la source"],
        ["titre", "année"],
    ),
    (
        "FORME",
        300,
        780,
        300,
        "ms",
        ["numéro de forme"],
        ["libellé normalisé", "type de forme", "langue"],
    ),
    ("AUTEUR", 300, 960, 300, "ms", ["identifiant de l'auteur"], ["nom"]),
    (
        "CRITIQUE",
        60,
        560,
        300,
        "ms",
        ["numéro de critique"],
        ["texte", "note", "date"],
    ),
    (
        "DÉCISION-DE-RAPPROCHEMENT",
        2000,
        500,
        300,
        "journal",
        ["numéro de décision"],
        ["méthode", "score", "statut", "date"],
    ),
    (
        "AVIS-LLM",
        2000,
        860,
        300,
        "journal",
        ["numéro d'avis"],
        ["verdict", "confiance", "justification", "modèle"],
    ),
    (
        "PERSONNAGE",
        1180,
        1260,
        320,
        "perso",
        ["numéro de personnage"],
        ["nom canonique", "source d'origine"],
    ),
    (
        "FORME-DE-PERSONNAGE",
        300,
        1280,
        300,
        "perso",
        ["numéro de forme"],
        ["libellé normalisé", "type de forme", "langue"],
    ),
    (
        "DESCRIPTION-DE-PERSONNAGE",
        1180,
        1560,
        320,
        "perso",
        ["numéro de description"],
        ["texte", "langue", "licence", "provenance"],
    ),
    (
        "GENRE",
        1900,
        1260,
        300,
        "genre",
        ["code"],
        ["libellé", "nature (genre ou format)"],
    ),
    (
        "LIBELLÉ-DE-SOURCE",
        1820,
        1560,
        300,
        "genre",
        ["source", "libellé brut"],
        ["statut"],
    ),
]

# (nom, x, y, largeur, [attributs propres], [patte]) ; une patte :
# (entite, cardinalite) quand le trait est droit (l'association fait face a
# l'entite), sinon (entite, cardinalite, ancre_association, ancre_entite,
# decalage). La cardinalite d'une patte reflexive porte aussi son role.
ASSOCIATIONS_MCD = [
    ("désigne", 1340, 760, 120, [], [("SÉRIE-SOURCE", "0,1"), ("ŒUVRE", "1,n")]),
    # La chaîne critique -> tome -> série -> œuvre se lit de gauche à droite.
    ("commente", 420, 600, 120, [], [("CRITIQUE", "1,1"), ("VOLUME", "0,n")]),
    (
        "appartient à",
        960,
        600,
        140,
        [],
        [("VOLUME", "1,1"), ("SÉRIE-SOURCE", "0,n", BAS, (0.1, 0.0), 0)],
    ),
    (
        "se nomme",
        820,
        800,
        120,
        [],
        [("SÉRIE-SOURCE", "0,n", DROITE, (0.0, 0.2), 0), ("FORME", "1,1")],
    ),
    (
        "est signée par",
        820,
        940,
        160,
        ["rôle"],
        [("SÉRIE-SOURCE", "0,n"), ("AUTEUR", "1,n")],
    ),
    # Une décision touche deux fois SÉRIE-SOURCE : la série qu'elle rapproche
    # (« concerne ») et la fiche qu'elle retient, Wikidata ou Kitsu (« retient »).
    # Chaque patte vers SÉRIE-SOURCE porte son rôle, comme sur le genre.
    (
        "concerne",
        1680,
        540,
        100,
        [],
        [
            ("SÉRIE-SOURCE", "0,n série à rapprocher", BAS, (0.9, 0.0), 0),
            ("DÉCISION-DE-RAPPROCHEMENT", "1,1"),
        ],
    ),
    (
        "retient",
        1760,
        740,
        100,
        [],
        [
            ("SÉRIE-SOURCE", "0,n fiche retenue", GAUCHE, (1.0, 0.15), 0),
            ("DÉCISION-DE-RAPPROCHEMENT", "0,n", DROITE, (0.0, 0.8), 0),
        ],
    ),
    ("porte sur", 1680, 960, 120, [], [("SÉRIE-SOURCE", "0,n"), ("AVIS-LLM", "1,1")]),
    (
        "éclaire",
        2100,
        700,
        100,
        [],
        [("AVIS-LLM", "0,1"), ("DÉCISION-DE-RAPPROCHEMENT", "0,1")],
    ),
    (
        "se nomme",
        900,
        1280,
        120,
        [],
        [("PERSONNAGE", "1,n"), ("FORME-DE-PERSONNAGE", "1,1")],
    ),
    (
        "est décrit par",
        1260,
        1440,
        160,
        [],
        [("PERSONNAGE", "0,n"), ("DESCRIPTION-DE-PERSONNAGE", "1,1")],
    ),
    (
        "apparaît dans",
        1260,
        1120,
        160,
        ["rôle"],
        [("SÉRIE-SOURCE", "0,n"), ("PERSONNAGE", "1,n")],
    ),
    (
        "spécialise",
        2320,
        1280,
        160,
        [],
        [("GENRE", "0,1 enfant"), ("GENRE", "0,n parent", BAS, (0.75, 1.0), 65)],
    ),
    (
        "se ramène à",
        1900,
        1440,
        140,
        [],
        [("LIBELLÉ-DE-SOURCE", "0,1"), ("GENRE", "0,n")],
    ),
    (
        "est classée dans",
        1960,
        1120,
        180,
        [],
        [("SÉRIE-SOURCE", "0,n", HAUT, (0.75, 1.0), 0), ("GENRE", "1,n")],
    ),
]


def _ancres_droites(noeud: Boite, entite: Boite) -> tuple[tuple, tuple]:
    """Patte droite : l'association fait face a l'entite, sur un axe."""
    cx, cy = noeud.centre
    if entite.x < cx < entite.x2:
        fraction = (cx - entite.x) / entite.largeur
        if entite.y2 <= noeud.y:
            return HAUT, (fraction, 1.0)
        return BAS, (fraction, 0.0)
    if entite.y < cy < entite.y2:
        fraction = (cy - entite.y) / entite.hauteur
        if entite.x2 <= noeud.x:
            return GAUCHE, (1.0, fraction)
        return DROITE, (0.0, fraction)
    raise ValueError(f"{noeud.titre} -> {entite.titre} : ancres a donner")


def batir_planche3() -> tuple[dict[str, Boite], list[Lien]]:
    boites: dict[str, Boite] = {}
    for nom, x, y, largeur, famille, identifiant, attributs in ENTITES_MCD:
        boites[nom] = Boite(
            cle=nom,
            titre=nom,
            famille=famille,
            x=x,
            y=y,
            largeur=largeur,
            colonnes=[Colonne(a, "", identifiant=True) for a in identifiant]
            + [Colonne(a, "") for a in attributs],
        )
    liens: list[Lien] = []
    for k, (nom, x, y, largeur, attributs, pattes) in enumerate(ASSOCIATIONS_MCD):
        cle = f"association {k + 1} : {nom}"
        noeud = Boite(
            cle=cle,
            titre=nom,
            famille="coeur",
            x=x,
            y=y,
            largeur=largeur,
            colonnes=[Colonne(a, "") for a in attributs],
            association=True,
        )
        boites[cle] = noeud
        for patte in pattes:
            entite, cardinalite = patte[0], patte[1]
            if len(patte) == 2:
                ancre_n, ancre_e = _ancres_droites(noeud, boites[entite])
                decalage = 0
            else:
                ancre_n, ancre_e, decalage = patte[2], patte[3], patte[4]
            liens.append(
                Lien(
                    cle,
                    entite,
                    patte=cardinalite,
                    ancre_source=ancre_n,
                    ancre_cible=ancre_e,
                    decalage=decalage,
                )
            )
    return boites, liens


# ------------------------------------------------------------- rendu XML ----
def style_boite(boite: Boite) -> str:
    famille = FAMILLES[boite.famille]
    trait = "dashed=1;" if boite.est_vue else ""
    return (
        "swimlane;html=1;startSize=30;horizontal=1;childLayout=stackLayout;"
        "resizeParent=0;resizeLast=0;collapsible=0;marginBottom=0;"
        f"fillColor={famille.entete};swimlaneFillColor={famille.fond};"
        f"strokeColor=#37474F;fontStyle=1;fontSize=12;fontColor=#000000;{trait}"
    )


def style_lien(lien: Lien) -> str:
    base = (
        "edgeStyle=orthogonalEdgeStyle;rounded=0;html=1;jettySize=auto;"
        "orthogonalLoop=1;fontSize=11;fontColor=#000000;labelBackgroundColor=#FFFFFF;"
    )
    if lien.applicatif:
        return base + "dashed=1;strokeColor=#78909C;endArrow=open;endFill=0;"
    if lien.patte:  # patte d'association (MCD) : un trait, sans fleche
        return base + "strokeColor=#37474F;endArrow=none;endFill=0;"
    return base + "strokeColor=#37474F;endArrow=block;endFill=1;"


STYLE_ASSOCIATION = (
    "rounded=1;arcSize=50;whiteSpace=wrap;html=1;fillColor=#FFFFFF;"
    "strokeColor=#37474F;fontSize=12;fontColor=#000000;verticalAlign=top;"
    "spacingTop=4;"
)


def _identifiant(nom: str) -> str:
    """Identifiant d'onglet deterministe, derive du nom de la planche."""
    return hashlib.md5(nom.encode("utf-8"), usedforsecurity=False).hexdigest()[:12]


def cadres_planche(legende: str, notes: str, familles: bool = False) -> list[Rect]:
    """Les cadres de tête d'une planche : les mêmes dans le SVG et le `.drawio`."""
    lignes = len(legende.split("&#10;")) + (lignes_familles() if familles else 0)
    return obstacles_fixes(
        lignes,
        len(notes.split("&#10;")),
        LARGEUR_LEGENDE_FAMILLES if familles else 0,
    )


def xml_planche(
    nom: str,
    boites: dict[str, Boite],
    liens: list[Lien],
    legende: str,
    notes: str,
    familles: bool = False,
) -> str:
    parties = [
        # id STABLE : `hash()` est randomise par processus (PYTHONHASHSEED),
        # ce qui ferait varier le fichier a chaque regeneration.
        f'<diagram name="{html.escape(nom)}" id="{_identifiant(nom)}">',
        f'<mxGraphModel dx="1400" dy="900" grid="1" gridSize="20" guides="1" '
        f'tooltips="1" connect="1" arrows="1" fold="1" page="1" pageScale="1" '
        f'pageWidth="{PAGE_L}" pageHeight="{PAGE_H}" math="0" shadow="0">',
        "<root>",
        '<mxCell id="0" />',
        '<mxCell id="1" parent="0" />',
    ]
    ident = {cle: f"n{i}" for i, cle in enumerate(boites)}
    fixes = cadres_planche(legende, notes, familles)
    (x1, y1, x2, y2), (nx1, ny1, nx2, ny2) = fixes
    if familles:
        # Une pastille (carré de la couleur d'en-tête) devant chaque famille.
        rangees = [
            "   ".join(f'<font color="{f.entete}">■</font> {f.libelle}' for f in rangee)
            for rangee in _rangees_familles()
        ]
        legende += "".join("&#10;" + html.escape(r) for r in rangees)

    style_encadre = (
        "text;html=1;whiteSpace=wrap;align=left;verticalAlign=top;"
        "spacingLeft=10;spacingTop=8;fontSize=12;"
    )
    parties.append(
        f'<mxCell id="legende" value="{legende}" '
        f'style="{style_encadre}fillColor=#FFFFFF;strokeColor=#37474F;" '
        f'vertex="1" parent="1">'
        f'<mxGeometry x="{x1:.0f}" y="{y1:.0f}" width="{x2 - x1:.0f}" '
        f'height="{y2 - y1:.0f}" as="geometry" />'
        f"</mxCell>"
    )
    parties.append(
        f'<mxCell id="titre" value="{html.escape(nom)}" '
        f'style="text;html=1;align=center;verticalAlign=middle;fontSize=22;'
        f'fontStyle=1;" vertex="1" parent="1">'
        f'<mxGeometry x="950" y="80" width="900" height="50" as="geometry" />'
        f"</mxCell>"
    )
    if notes:
        parties.append(
            f'<mxCell id="notes" value="{notes}" '
            f'style="{style_encadre}fillColor=#FFFDE7;strokeColor=#F9A825;" '
            f'vertex="1" parent="1">'
            f'<mxGeometry x="{nx1:.0f}" y="{ny1:.0f}" width="{nx2 - nx1:.0f}" '
            f'height="{ny2 - ny1:.0f}" as="geometry" />'
            f"</mxCell>"
        )

    for cle, boite in boites.items():
        bid = ident[cle]
        if boite.association:
            contenu = f"<b><i>{boite.titre}</i></b>" + "".join(
                f"<br>{c.nom}" for c in boite.colonnes
            )
            parties.append(
                f'<mxCell id="{bid}" value="{html.escape(contenu)}" '
                f'style="{STYLE_ASSOCIATION}" vertex="1" parent="1">'
                f'<mxGeometry x="{boite.x}" y="{boite.y}" width="{boite.largeur}" '
                f'height="{boite.hauteur}" as="geometry" /></mxCell>'
            )
            continue
        parties.append(
            f'<mxCell id="{bid}" value="{html.escape(boite.titre)}" '
            f'style="{style_boite(boite)}" vertex="1" parent="1">'
            f'<mxGeometry x="{boite.x}" y="{boite.y}" width="{boite.largeur}" '
            f'height="{boite.hauteur}" as="geometry" /></mxCell>'
        )
        y = HAUTEUR_ENTETE
        for j, colonne in enumerate(boite.colonnes):
            parties.append(
                f'<mxCell id="{bid}c{j}" value="{html.escape(colonne.html())}" '
                f'style="text;html=1;strokeColor=none;fillColor=none;align=left;'
                f"verticalAlign=middle;spacingLeft=8;overflow=hidden;fontSize=11;"
                f'fontColor=#000000;" vertex="1" parent="{bid}">'
                f'<mxGeometry y="{y}" width="{boite.largeur}" '
                f'height="{HAUTEUR_LIGNE}" as="geometry" /></mxCell>'
            )
            y += HAUTEUR_LIGNE
        for j, ligne in enumerate(boite.lignes_note):
            suffixe = "" if j == 0 else str(j)
            parties.append(
                f'<mxCell id="{bid}note{suffixe}" value="{html.escape(ligne)}" '
                f'style="text;html=1;strokeColor=none;fillColor=none;align=left;'
                f"verticalAlign=middle;spacingLeft=8;fontSize=10;fontStyle=2;"
                f'fontColor=#455A64;" vertex="1" parent="{bid}">'
                f'<mxGeometry y="{y}" width="{boite.largeur}" '
                f'height="{HAUTEUR_LIGNE}" as="geometry" /></mxCell>'
            )
            y += HAUTEUR_LIGNE

    places = placer_etiquettes(boites, liens, fixes)
    for k, lien in enumerate(liens):
        if lien.source not in ident or lien.cible not in ident:
            continue
        a, b = boites[lien.source], boites[lien.cible]
        # Les ancres et les points de passage sont ceux de `route()`, celle que
        # le controle mesure : sans eux, draw.io choisirait son propre trace
        # et la planche editable ne montrerait plus ce qui a ete verifie. Les
        # extremites se deduisent des ancres.
        (sx, sy), (tx, ty) = ancres_du_lien(a, b, lien)
        trace = route(a, b, lien)
        points = "".join(f'<mxPoint x="{x:.0f}" y="{y:.0f}" />' for x, y in trace[1:-1])
        etiquette = texte_etiquette(lien)
        # Position relative de l'etiquette le long du trace (-1 a la source,
        # 1 a la cible) : la meme que dans le SVG.
        position = 0.0
        if k in places:
            position = 2 * _fraction_le_long(trace, places[k]) - 1
        geometrie = (
            f'<mxGeometry x="{position:.4f}" relative="1" as="geometry">'
            f'<Array as="points">{points}</Array>'
            "</mxGeometry>"
        )
        parties.append(
            f'<mxCell id="e{k}" value="{html.escape(etiquette)}" '
            f'style="{style_lien(lien)}exitX={sx};exitY={sy};exitDx=0;exitDy=0;'
            f'entryX={tx};entryY={ty};entryDx=0;entryDy=0;" edge="1" parent="1" '
            f'source="{ident[lien.source]}" target="{ident[lien.cible]}">'
            f"{geometrie}</mxCell>"
        )

    parties += ["</root>", "</mxGraphModel>", "</diagram>"]
    return "\n".join(parties)


def _fraction_le_long(
    trace: list[tuple[float, float]], point: tuple[float, float]
) -> float:
    """Part de la longueur du trace parcourue jusqu'a `point` (qui est sur lui)."""
    total, parcouru, trouve = 0.0, 0.0, False
    for a, b in zip(trace, trace[1:], strict=False):
        longueur = abs(b[0] - a[0]) + abs(b[1] - a[1])
        if not trouve:
            dedans = (
                min(a[0], b[0]) - 0.5 <= point[0] <= max(a[0], b[0]) + 0.5
                and min(a[1], b[1]) - 0.5 <= point[1] <= max(a[1], b[1]) + 0.5
            )
            if dedans:
                parcouru += abs(point[0] - a[0]) + abs(point[1] - a[1])
                trouve = True
            else:
                parcouru += longueur
        total += longueur
    return parcouru / total if total else 0.5


LEGENDE_MPD = html.escape(
    "LÉGENDE\n"
    "PK nom : type   clé primaire (gras + souligné)\n"
    "FK nom : type   clé étrangère (italique)\n"
    "U  nom : type   colonne membre d'un index UNIQUE\n"
    "nom : type *    colonne NOT NULL\n"
    "nom (0,n→1,1) sur un trait : à gauche le côté de la table qui porte la clé, "
    "à droite le côté de la table référencée\n"
    "(0,1 quand la colonne de la clé accepte le vide) ; la pointe désigne la "
    "table référencée\n"
    "trait plein, pointe pleine : contrainte FK réelle du catalogue — pointillé, "
    "pointe ouverte : lien applicatif, sans contrainte FK\n"
    "boucle sur la boîte : FK d'une table VERS ELLE-MÊME (hiérarchie)\n"
    "ligne en italique au bas d'une boîte : rattachement sans contrainte, "
    "avec sa mesure datée"
).replace("\n", "&#10;")

# Les familles de tables : une pastille de couleur devant chaque nom, sur
# COLONNES_FAMILLES colonnes, à la suite des lignes de la légende.
COLONNES_FAMILLES = 3
PAS_FAMILLES = 245


def lignes_familles() -> int:
    return -(-len(FAMILLES) // COLONNES_FAMILLES)


def _notes_mpd() -> str:
    """HORS PÉRIMÈTRE : nourrie par EXCLUES_PLANCHE1, motif par motif."""
    lignes = [
        f"HORS PÉRIMÈTRE : {len(EXCLUES_PLANCHE1)} tables manga (EXCLUES_PLANCHE1)"
    ]
    for motif in dict.fromkeys(EXCLUES_PLANCHE1.values()):
        tables = [k.split(".", 1)[1] for k, m in EXCLUES_PLANCHE1.items() if m == motif]
        lignes.append(f"- {motif} :")
        ligne = "  "
        for i, nom in enumerate(tables):
            morceau = nom + (", " if i < len(tables) - 1 else "")
            if len(ligne) + len(morceau) > 62:
                lignes.append(ligne.rstrip())
                ligne = "  "
            ligne += morceau
        lignes.append(ligne.rstrip())
    lignes += [
        "  (ms_reviews : 3 187 documents RAG ; le référentiel est ms_reviews_all)",
        "Manga-News : collectée (module 01), aucune table dans la base.",
        "Schéma bench (recherche : corpus, vecteurs, jeu d'évaluation,",
        "mesures) : hors du référentiel du bloc 1 que décrit cette planche.",
        "Détail complet des colonnes : schema_reel.md.",
    ]
    return html.escape("\n".join(lignes)).replace("\n", "&#10;")


NOTES_MPD = _notes_mpd()

LEGENDE_STAGING = html.escape(
    "LÉGENDE\n"
    "Les tables staging.* sont JETABLES : elles reçoivent le fichier brut\n"
    "en TOUT-TEXT, sans typage et sans rejet. Le typage a lieu ensuite,\n"
    "en SQL, vers les tables manga.*.\n"
    "On ne détaille donc pas leurs colonnes : seules comptent leur\n"
    "existence et leurs colonnes techniques de traçabilité."
).replace("\n", "&#10;")

LEGENDE_MCD = html.escape(
    "LÉGENDE — MCD (Merise)\n"
    "Entité : rectangle, nom en tête, attributs, IDENTIFIANT SOULIGNÉ.\n"
    "Association : forme arrondie, nommée par un verbe ; ses attributs\n"
    "propres dedans (rôle).\n"
    "LECTURE : la cardinalité d'une patte, écrite près de son entité,\n"
    "dit combien de fois UNE occurrence de cette entité participe à\n"
    "l'association (min,max). SÉRIE-SOURCE 0,1 — désigne — 1,n ŒUVRE :\n"
    "une série désigne au plus une œuvre ; une œuvre est désignée par\n"
    "une série au moins, plusieurs au plus, de sources différentes.\n"
    "La chaîne critique → tome → série → œuvre : une critique commente\n"
    "un tome (1,1), qui appartient à une série (1,1), qui désigne au\n"
    "plus une œuvre (0,1)."
).replace("\n", "&#10;")

NOTES_MCD = html.escape(
    "DEUX DÉCISIONS DE CONCEPTION\n"
    "- Le nom est séparé du personnage : une forme par écriture, par\n"
    "  langue et par source (FORME-DE-PERSONNAGE) — un parti pris sur\n"
    "  ce qu'est un nom.\n"
    "- Pas d'identité consolidée du personnage : un personnage est la\n"
    "  fiche d'UNE source ; aucun moyeu comme pour les œuvres.\n"
    "Hors du modèle : Manga Insight (chargée, sans rattachement au\n"
    "  référentiel) et Manga-News (collectée, non chargée).\n"
    "Identifiant de SÉRIE-SOURCE : sa plateforme et la clé de sa table.\n"
    "Fondement de chaque cardinalité : README, table des cardinalités."
).replace("\n", "&#10;")


def texte_drawio(planches: list[str]) -> str:
    return (
        '<mxfile host="app.diagrams.net" agent="generer_diagrammes.py" '
        'version="24.0.0">\n' + "\n".join(planches) + "\n</mxfile>\n"
    )


# ------------------------------------------------------------- rendu SVG ----
def _rangees_familles() -> list[list]:
    familles = list(FAMILLES.values())
    return [
        familles[i : i + COLONNES_FAMILLES]
        for i in range(0, len(familles), COLONNES_FAMILLES)
    ]


def svg_planche(
    nom: str,
    boites: dict[str, Boite],
    liens: list[Lien],
    legende: str,
    notes: str,
    familles: bool = False,
) -> str:
    """Meme geometrie que le .drawio — c'est la garantie que le PNG montre
    exactement la planche editable."""
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{PAGE_L}" '
        f'height="{PAGE_H}" viewBox="0 0 {PAGE_L} {PAGE_H}">',
        f'<rect width="{PAGE_L}" height="{PAGE_H}" fill="#FFFFFF"/>',
        "<style>text{font-family:Helvetica,Arial,sans-serif;fill:#000}</style>",
        f'<text x="{PAGE_L / 2}" y="110" font-size="30" font-weight="bold" '
        f'text-anchor="middle">{html.escape(nom)}</text>',
    ]

    def bloc_texte(x, y, w, h, contenu, fond, bord, taille=13):
        out.append(
            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="{fond}" '
            f'stroke="{bord}" stroke-width="1.5"/>'
        )
        for i, ligne in enumerate(contenu.split("&#10;")):
            out.append(
                f'<text x="{x + 12}" y="{y + 24 + i * (taille + 5)}" '
                f'font-size="{taille}">{ligne}</text>'
            )

    fixes = cadres_planche(legende, notes, familles)
    (x1, y1, x2, y2), (nx1, ny1, nx2, ny2) = fixes
    bloc_texte(x1, y1, x2 - x1, y2 - y1, legende, "#FFFFFF", "#37474F", 12)
    if familles:
        debut = len(legende.split("&#10;"))
        for r, rangee in enumerate(_rangees_familles()):
            base = y1 + 24 + (debut + r) * 17
            for c, famille in enumerate(rangee):
                x = x1 + 12 + c * PAS_FAMILLES
                out.append(
                    f'<rect x="{x:.0f}" y="{base - 10:.0f}" width="12" height="12" '
                    f'fill="{famille.entete}" stroke="#37474F" stroke-width="1"/>'
                    f'<text x="{x + 18:.0f}" y="{base:.0f}" font-size="12">'
                    f"{html.escape(famille.libelle)}</text>"
                )
    if notes:
        bloc_texte(nx1, ny1, nx2 - nx1, ny2 - ny1, notes, "#FFFDE7", "#F9A825", 11)

    places = placer_etiquettes(boites, liens, fixes)
    for k, lien in enumerate(liens):
        if lien.source not in boites or lien.cible not in boites:
            continue
        points = route(boites[lien.source], boites[lien.cible], lien)
        chemin = " ".join(f"{x:.0f},{y:.0f}" for x, y in points)
        style = (
            'stroke="#78909C" stroke-dasharray="8,5"'
            if lien.applicatif
            else 'stroke="#37474F"'
        )
        out.append(
            f'<polyline points="{chemin}" fill="none" {style} stroke-width="2"/>'
        )
        if not lien.patte:
            # Pointe de flèche, du même cas que le `.drawio` (`style_lien`) :
            # ouverte pour un lien applicatif, pleine pour une FK réelle.
            sommets = " L".join(f"{x:.0f},{y:.0f}" for x, y in pointe(points))
            if lien.applicatif:
                out.append(
                    f'<path d="M{sommets}" fill="none" stroke="#78909C" '
                    f'stroke-width="2"/>'
                )
            else:
                out.append(
                    f'<path d="M{sommets} Z" fill="#37474F" stroke="#37474F" '
                    f'stroke-width="1"/>'
                )
        etiquette = texte_etiquette(lien)
        if etiquette:
            mx, my = places[k]
            largeur = 7 * len(etiquette)
            out.append(
                f'<rect x="{mx - largeur / 2:.0f}" y="{my - 11:.0f}" '
                f'width="{largeur}" height="18" fill="#FFFFFF" opacity="0.9"/>'
                f'<text x="{mx:.0f}" y="{my + 3:.0f}" font-size="11" '
                f'text-anchor="middle">{html.escape(etiquette)}</text>'
            )

    for boite in boites.values():
        if boite.association:
            cx = boite.x + boite.largeur / 2
            out.append(
                f'<rect x="{boite.x}" y="{boite.y}" width="{boite.largeur}" '
                f'height="{boite.hauteur}" rx="18" ry="18" fill="#FFFFFF" '
                f'stroke="#37474F" stroke-width="1.5"/>'
            )
            out.append(
                f'<text x="{cx}" y="{boite.y + 23}" font-size="13" font-weight="bold" '
                f'font-style="italic" text-anchor="middle">'
                f"{html.escape(boite.titre)}</text>"
            )
            for j, colonne in enumerate(boite.colonnes):
                out.append(
                    f'<text x="{cx}" y="{boite.y + 23 + (j + 1) * HAUTEUR_LIGNE}" '
                    f'font-size="11" text-anchor="middle">'
                    f"{html.escape(colonne.nom)}</text>"
                )
            continue
        famille = FAMILLES[boite.famille]
        tirets = ' stroke-dasharray="6,4"' if boite.est_vue else ""
        out.append(
            f'<rect x="{boite.x}" y="{boite.y}" width="{boite.largeur}" '
            f'height="{boite.hauteur}" fill="{famille.fond}" stroke="#37474F" '
            f'stroke-width="1.5"{tirets}/>'
        )
        out.append(
            f'<rect x="{boite.x}" y="{boite.y}" width="{boite.largeur}" '
            f'height="{HAUTEUR_ENTETE}" fill="{famille.entete}" stroke="#37474F" '
            f'stroke-width="1.5"{tirets}/>'
        )
        out.append(
            f'<text x="{boite.x + boite.largeur / 2}" y="{boite.y + 20}" '
            f'font-size="13" font-weight="bold" text-anchor="middle">'
            f"{html.escape(boite.titre)}</text>"
        )
        y = boite.y + HAUTEUR_ENTETE + 13
        for colonne in boite.colonnes:
            gras = ' font-weight="bold"' if colonne.pk else ""
            italique = ' font-style="italic"' if colonne.fk else ""
            out.append(
                f'<text x="{boite.x + 8}" y="{y}" font-size="11"{gras}{italique}>'
                f"{html.escape(colonne.libelle())}</text>"
            )
            if colonne.pk or colonne.identifiant:
                # Soulignement TRACE : cairosvg ignore `text-decoration`.
                fin = boite.x + 8 + largeur_texte(colonne.libelle(), 11, colonne.pk)
                out.append(
                    f'<line x1="{boite.x + 8}" y1="{y + 2}" x2="{fin:.0f}" '
                    f'y2="{y + 2}" stroke="#000000" stroke-width="1"/>'
                )
            y += HAUTEUR_LIGNE
        for ligne in boite.lignes_note:
            out.append(
                f'<text x="{boite.x + 8}" y="{y}" font-size="10" font-style="italic" '
                f'fill="#455A64">{html.escape(ligne)}</text>'
            )
            y += HAUTEUR_LIGNE
    out.append("</svg>")
    return "\n".join(out)


# ----------------------------------------------------------------- mermaid --
def mermaid(schema: Schema, boites: dict[str, Boite], liens: list[Lien]) -> str:
    lignes = [
        "%% MPD cœur — version Mermaid (SECONDAIRE).",
        "%% La mise en page est AUTOMATIQUE ici : Mermaid place les entités",
        "%% lui-même, sans respecter la disposition en moyeu. La référence",
        "%% opposable reste modele_donnees.drawio (planche 1).",
        "%% Généré par docs/modeles/generer_diagrammes.py depuis schema.json.",
        "erDiagram",
    ]
    for lien in liens:
        if lien.source not in boites or lien.cible not in boites:
            continue
        a = lien.source.split(".")[1]
        b = lien.cible.split(".")[1]
        if lien.applicatif:
            relation = "|o..o{"
        else:  # `|o` : la clé étrangère accepte le vide
            relation = "|o--o{" if lien.cardinalite_cible == "0,1" else "||--o{"
        etiquette = lien.etiquette or "lien"
        for caractere in " ,[]":
            etiquette = etiquette.replace(caractere, "_")
        etiquette = etiquette.strip("_")
        # b = cible (parent, cote FK reference), a = source (enfant).
        lignes.append(f"    {b} {relation} {a} : {etiquette}")
    for cle, boite in boites.items():
        nom = cle.split(".")[1]
        lignes.append(f"    {nom} {{")
        for colonne in boite.colonnes:
            marque = "PK" if colonne.pk else "FK" if colonne.fk else ""
            type_m = (colonne.type_court or "text").replace(" ", "_")
            lignes.append(f"        {type_m} {colonne.nom} {marque}".rstrip())
        lignes.append("    }")
    return "\n".join(lignes) + "\n"


# --------------------------------------------------------------------- main --
TITRE_COEUR = "MPD cœur — référentiel d'identité manga"
TITRE_STAGING = "MPD staging (annexe) — tables jetables"
TITRE_MCD = "MCD — modèle conceptuel (Merise)"
FICHIERS_SVG = {
    TITRE_COEUR: "mpd_coeur.svg",
    TITRE_STAGING: "mpd_staging.svg",
    TITRE_MCD: "mcd.svg",
}


def produire(schema: Schema) -> tuple[dict[str, str], dict]:
    """Le contenu de chaque fichier genere, et le rapport de controle.

    Rien n'est ecrit ici : `main` ecrit, et les essais (`tester_modeles.py`)
    comparent ce contenu aux fichiers versionnes.
    """
    b1, l1 = batir_planche1(schema)
    b2, l2 = batir_planche2(schema)
    b3, l3 = batir_planche3()
    planches = [
        (TITRE_COEUR, b1, l1, LEGENDE_MPD, NOTES_MPD, True),
        (TITRE_STAGING, b2, l2, LEGENDE_STAGING, "", False),
        (TITRE_MCD, b3, l3, LEGENDE_MCD, NOTES_MCD, False),
    ]
    fichiers = {
        "modele_donnees.drawio": texte_drawio(
            [xml_planche(*planche) for planche in planches]
        ),
        "modele_donnees.mmd": mermaid(schema, b1, l1),
    }
    for planche in planches:
        fichiers[FICHIERS_SVG[planche[0]]] = svg_planche(*planche)
    rapport = {
        "planche1": verifier_disposition(
            b1, l1, cadres_planche(LEGENDE_MPD, NOTES_MPD, True)
        ),
        "planche2": verifier_disposition(b2, l2, cadres_planche(LEGENDE_STAGING, "")),
        "planche3": verifier_disposition(
            b3, l3, cadres_planche(LEGENDE_MCD, NOTES_MCD)
        ),
        "tables_planche1": len(b1),
        "tables_planche2": len(b2),
        "entites_planche3": sum(1 for b in b3.values() if not b.association),
        "associations_planche3": sum(1 for b in b3.values() if b.association),
        "cardinalites_planche3": sum(1 for x in l3 if x.patte),
        "liens_reels_planche1": sum(1 for x in l1 if not x.applicatif),
        "liens_applicatifs_planche1": sum(1 for x in l1 if x.applicatif),
    }
    return fichiers, rapport


def main() -> int:
    schema = Schema(ICI / "schema.json")

    ecarts = verifier_perimetre(schema)
    if ecarts:
        print(
            "Perimetre de la planche 1 non tenu — rien n'est ecrit :\n  "
            + "\n  ".join(ecarts),
            file=sys.stderr,
        )
        return 1

    fichiers, rapport = produire(schema)
    for nom, contenu in fichiers.items():
        (ICI / nom).write_text(contenu, encoding="utf-8")
    json.dump(rapport, sys.stdout, ensure_ascii=False, indent=2)
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
