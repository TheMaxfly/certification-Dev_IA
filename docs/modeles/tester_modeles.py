"""Essais des modeles de donnees (`docs/modeles/`) — sans base.

    uv run --no-project python -I docs/modeles/tester_modeles.py

Joues par la tache `statique` de `verification/verifier.sh`. Ils lisent
`schema.json` et les fichiers versionnes ; ils n'ecrivent rien.

1. perimetre : les tables de `manga` sont exactement PLANCHE1 + EXCLUES_PLANCHE1 ;
2. planches a jour : les tables nommees dans `mpd_coeur.svg`, l'onglet 1 du
   `.drawio` et le `.mmd` sont celles de PLANCHE1 ; tout `staging` est sur la
   planche 2 ;
   et les fichiers generes sont ceux que le generateur produit aujourd'hui ;
3. README : le nombre de tables du staging, le nombre de tables exclues, le
   nombre de cles etrangeres de `manga` et le nombre d'entites et
   d'associations du MCD qu'il ecrit sont ceux de `schema.json` et du
   generateur ; chaque table exclue y est nommee  ; sa rédaction porte ses
   accents (mots courants relus hors code) ;
4. routes : les traces ecrits dans le SVG et le `.drawio` sont ceux que le
   controle calcule, et le zero se mesure sur ce qui est ecrit (traversees,
   croisements, superpositions de traces) ;
5. etiquettes : aucune n'en touche une autre, ni ne recouvre une boite, un
   cadre ou un trait qu'elle ne nomme pas — boite englobante estimee (7 px par
   caractere, 18 px de haut), mesuree sur le SVG ;
6. Merise : chaque entite du MCD a au moins un attribut souligne ; chaque
   association a deux pattes, chacune avec sa cardinalite `[01],[1n]`, ecrite
   pres de son entite ;
7. nullabilité : l'étiquette d'un lien réel de la planche du cœur porte `1,1`
   côté référencé si toutes les colonnes de sa clé étrangère sont `NOT NULL`,
   `0,1` sinon — lu dans `schema.json`, comparé au SVG et au Mermaid écrits ;
8. cadres : la légende et l'encadré de notes sont au même endroit, de la même
   taille, dans le SVG et dans le `.drawio` ;
9. pointes : chaque lien du modèle physique porte sa pointe de flèche dans le
   SVG (pleine pour une clé étrangère, ouverte pour un lien applicatif), aucune
   patte du MCD n'en porte, et aucune étiquette ne touche une pointe ;
10. impression : les figures d'impression du MCD (`impression/`) sont celles que
    `generer_impression.py` produit ; leur contenu est celui de `mcd.svg`
    (entités, attributs, identifiants, associations, cardinalités, rôles), avec
    toutes les associations dont les entités sont présentes ; leur largeur et
    leur hauteur d'impression sont tenues ; aucun texte sous 7 points, ni
    attribut ni cardinalité sous 8, à la largeur d'impression — calculé depuis
    le SVG écrit ; trois associations accentuées, d'un trait deux fois plus
    épais ; rapport de contrôle à zéro.

Code 0 si tout passe.
"""

from __future__ import annotations

import importlib.util
import json
import re
import sys
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ICI = Path(__file__).resolve().parent
# `python -I` n'ajoute pas le dossier du script au chemin : le generateur importe
# `layout` depuis son dossier, on l'y met nous-memes.
sys.path.insert(0, str(ICI))
_spec = importlib.util.spec_from_file_location(
    "generer_diagrammes", ICI / "generer_diagrammes.py"
)
assert _spec is not None and _spec.loader is not None
gd = importlib.util.module_from_spec(_spec)
sys.modules["generer_diagrammes"] = gd
_spec.loader.exec_module(gd)
import generer_impression as gi  # noqa: E402
import layout  # noqa: E402

SCHEMA = gd.Schema(ICI / "schema.json")
PRODUITS, RAPPORT = gd.produire(SCHEMA)
IMPRESSIONS, RAPPORT_IMPRESSION = gi.produire()
PLANCHES = {
    "mpd_coeur": "MPD cœur — référentiel d'identité manga",
    "mpd_staging": "MPD staging (annexe) — tables jetables",
    "mcd": "MCD — modèle conceptuel (Merise)",
}


def lire(nom: str) -> str:
    return (ICI / nom).read_text(encoding="utf-8")


# ------------------------------------------------------------ lecture SVG ---
Point = tuple[int, int]


def boites_svg(svg: str) -> dict[str, tuple[int, int, int, int]]:
    """Boites dessinees : corps, puis entete de 30, puis titre en gras."""
    motif = re.compile(
        r'<rect x="(\d+)" y="(\d+)" width="(\d+)" height="(\d+)" fill="#[0-9A-F]+" '
        r'stroke="#37474F" stroke-width="1.5"(?: stroke-dasharray="6,4")?/>\n'
        r'<rect x="\1" y="\2" width="\3" height="30"[^>]*/>\n'
        r'<text[^>]*font-weight="bold"[^>]*>([^<]+)</text>'
    )
    boites = {}
    for m in motif.finditer(svg):
        x, y, w, h = map(int, m.groups()[:4])
        boites[m.group(5)] = (x, y, x + w, y + h)
    return boites


def noeuds_svg(svg: str) -> list[tuple[str, tuple[int, int, int, int]]]:
    """Associations du MCD : forme arrondie, puis leur nom en gras italique."""
    motif = re.compile(
        r'<rect x="(\d+)" y="(\d+)" width="(\d+)" height="(\d+)" rx="18" ry="18" '
        r'fill="#FFFFFF" stroke="#37474F" stroke-width="1.5"/>\n'
        r'<text[^>]*font-weight="bold" font-style="italic"[^>]*>([^<]+)</text>'
    )
    noeuds = []
    for m in motif.finditer(svg):
        x, y, w, h = map(int, m.groups()[:4])
        noeuds.append((m.group(5), (x, y, x + w, y + h)))
    return noeuds


def formes_svg(svg: str) -> dict[str, tuple[int, int, int, int]]:
    """Tout ce qu'un trait relie : boites et associations (cle unique)."""
    formes = dict(boites_svg(svg))
    for k, (nom, r) in enumerate(noeuds_svg(svg)):
        formes[f"association {k + 1} : {nom}"] = r
    return formes


def traits_svg(svg: str) -> list[list[Point]]:
    traits = []
    for m in re.finditer(r'<polyline points="([^"]+)"', svg):
        traits.append(
            [tuple(int(v) for v in p.split(",")) for p in m.group(1).split()]  # type: ignore[misc]
        )
    return traits


def traits_pointilles_svg(svg: str) -> list[bool]:
    """Pour chaque trait, dans l'ordre : est-il pointillé (lien applicatif) ?"""
    return [
        'stroke-dasharray="8,5"' in ligne
        for ligne in svg.splitlines()
        if ligne.startswith("<polyline ")
    ]


def etiquettes_textes_svg(
    svg: str,
) -> list[tuple[int, tuple[int, int, int, int], str]]:
    """(indice du trait nomme, rectangle, texte) : le fond blanc qui suit le trait."""
    etiquettes, trait = [], -1
    for ligne in svg.splitlines():
        if ligne.startswith("<polyline "):
            trait += 1
        m = re.match(
            r'<rect x="(-?\d+)" y="(-?\d+)" width="(\d+)" height="(\d+)" '
            r'fill="#FFFFFF" opacity="0.9"/><text[^>]*>([^<]*)</text>',
            ligne,
        )
        if m:
            x, y, w, h = map(int, m.groups()[:4])
            etiquettes.append((trait, (x, y, x + w, y + h), m.group(5)))
    return etiquettes


def etiquettes_svg(svg: str) -> list[tuple[int, tuple[int, int, int, int]]]:
    return [(i, r) for i, r, _ in etiquettes_textes_svg(svg)]


def pointes_svg(svg: str) -> list[tuple[int, bool, tuple[int, int, int, int], Point]]:
    """(indice du trait, pleine ?, rectangle englobant, bout) de chaque pointe."""
    pointes, trait = [], -1
    for ligne in svg.splitlines():
        if ligne.startswith("<polyline "):
            trait += 1
        m = re.match(
            r'<path d="M(-?\d+),(-?\d+) L(-?\d+),(-?\d+) L(-?\d+),(-?\d+)( Z)?"',
            ligne,
        )
        if m:
            x1, y1, bx, by, x2, y2 = map(int, m.groups()[:6])
            rect = (min(x1, bx, x2), min(y1, by, y2), max(x1, bx, x2), max(y1, by, y2))
            pointes.append((trait, m.group(7) is not None, rect, (bx, by)))
    return pointes


def soulignes_svg(svg: str) -> list[tuple[int, int, int]]:
    """Soulignements traces : (x1, x2, y)."""
    return [
        (int(a), int(b), int(y))
        for a, y, b in re.findall(
            r'<line x1="(\d+)" y1="(\d+)" x2="(\d+)" y2="\2" stroke="#000000" '
            r'stroke-width="1"/>',
            svg,
        )
    ]


def cadres_svg(svg: str) -> list[tuple[int, int, int, int]]:
    """Legende et notes : les cadres poses en haut de page."""
    cadres = []
    for m in re.finditer(
        r'<rect x="(\d+)" y="60" width="(\d+)" height="(\d+)" fill="#[0-9A-F]+" '
        r'stroke="#(?:37474F|F9A825)" stroke-width="1.5"/>',
        svg,
    ):
        x, w, h = map(int, m.groups())
        cadres.append((x, 60, x + w, 60 + h))
    return cadres


def _rects(a: tuple, b: tuple) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def _rect_segment(r: tuple, s: tuple[Point, Point]) -> bool:
    (xa, ya), (xb, yb) = s
    return (
        min(xa, xb) <= r[2]
        and max(xa, xb) >= r[0]
        and min(ya, yb) <= r[3]
        and max(ya, yb) >= r[1]
    )


def defauts_etiquettes_svg(svg: str) -> list[str]:
    boites = formes_svg(svg)
    traits = traits_svg(svg)
    etiquettes = etiquettes_svg(svg)
    defauts = []
    for k, (i, r) in enumerate(etiquettes):
        for j, r2 in etiquettes[k + 1 :]:
            if _rects(r, r2):
                defauts.append(f"etiquette du trait {i} / etiquette du trait {j}")
        for nom, b in boites.items():
            if _rects(r, b):
                defauts.append(f"etiquette du trait {i} / boite {nom}")
        for c in cadres_svg(svg):
            if _rects(r, c):
                defauts.append(f"etiquette du trait {i} / cadre {c}")
        for j, t in enumerate(traits):
            if j != i and any(_rect_segment(r, s) for s in _segments(t)):
                defauts.append(f"etiquette du trait {i} / trait {j}")
        for j, _, p, _ in pointes_svg(svg):
            if _rects(r, p):
                defauts.append(f"etiquette du trait {i} / pointe du trait {j}")
    return defauts


def _sur(p: Point, b: tuple[int, int, int, int]) -> bool:
    return b[0] <= p[0] <= b[2] and b[1] <= p[1] <= b[3]


def extremites(trait: list[Point], boites: dict) -> set[str]:
    return {n for n, b in boites.items() if _sur(trait[0], b) or _sur(trait[-1], b)}


def _segments(trait: list[Point]) -> list[tuple[Point, Point]]:
    return [(a, b) for a, b in zip(trait, trait[1:], strict=False) if a != b]


def defauts_svg(svg: str) -> dict[str, list]:
    """Mesure ce que le SVG DESSINE, sans le generateur."""
    return defauts_traces(formes_svg(svg), traits_svg(svg))


def defauts_traces(boites: dict, traits: list) -> dict[str, list]:
    """Traversées, croisements et superpositions de tracés lus dans un SVG."""
    bouts = [extremites(t, boites) for t in traits]
    traversees, croisements, superpositions = [], [], []
    for i, t in enumerate(traits):
        for (xa, ya), (xb, yb) in _segments(t):
            for nom, (x1, y1, x2, y2) in boites.items():
                if nom in bouts[i]:
                    continue
                if ya == yb and y1 < ya < y2 and min(xa, xb) < x2 and x1 < max(xa, xb):
                    traversees.append((i, nom))
                elif (
                    xa == xb and x1 < xa < x2 and min(ya, yb) < y2 and y1 < max(ya, yb)
                ):
                    traversees.append((i, nom))
    for i in range(len(traits)):
        for j in range(i + 1, len(traits)):
            if bouts[i] & bouts[j]:
                continue  # meme boite : contact, pas croisement (regle du generateur)
            for a, b in _segments(traits[i]):
                for c, d in _segments(traits[j]):
                    h1, h2 = a[1] == b[1], c[1] == d[1]
                    if h1 != h2:
                        (p, q), (r, s) = ((a, b), (c, d)) if h1 else ((c, d), (a, b))
                        if min(p[0], q[0]) < r[0] < max(p[0], q[0]) and min(
                            r[1], s[1]
                        ) < p[1] < max(r[1], s[1]):
                            croisements.append((i, j))
                    elif h1 and a[1] == c[1]:
                        if min(max(a[0], b[0]), max(c[0], d[0])) > max(
                            min(a[0], b[0]), min(c[0], d[0])
                        ):
                            superpositions.append((i, j))
                    elif not h1 and a[0] == c[0]:
                        if min(max(a[1], b[1]), max(c[1], d[1])) > max(
                            min(a[1], b[1]), min(c[1], d[1])
                        ):
                            superpositions.append((i, j))
    return {
        "traversees": sorted(set(traversees)),
        "croisements": sorted(set(croisements)),
        "superpositions": sorted(set(superpositions)),
    }


# --------------------------------------------------------- lecture drawio ---
def onglets_drawio(texte: str | None = None) -> dict[str, ET.Element]:
    racine = ET.fromstring(
        texte if texte is not None else lire("modele_donnees.drawio")
    )
    return {d.get("name", ""): d for d in racine.iter("diagram")}


def boites_drawio(onglet: ET.Element) -> dict[str, dict]:
    cellules = {}
    for c in onglet.iter("mxCell"):
        style = c.get("style") or ""
        if (
            c.get("vertex") == "1"
            and c.get("parent") == "1"
            and ("swimlane" in style or "rounded=1" in style)
        ):
            g = c.find("mxGeometry")
            assert g is not None
            cellules[c.get("id")] = {
                "titre": c.get("value"),
                "x": float(g.get("x", 0)),
                "y": float(g.get("y", 0)),
                "l": float(g.get("width", 0)),
                "h": float(g.get("height", 0)),
            }
    return cellules


def traits_drawio(onglet: ET.Element) -> list[tuple[str, str, list[Point]]]:
    """(source, cible, points) : sortie, points de passage, entree."""
    boites = boites_drawio(onglet)
    traits = []
    for c in onglet.iter("mxCell"):
        if c.get("edge") != "1":
            continue
        style = dict(
            kv.split("=", 1) for kv in (c.get("style") or "").split(";") if "=" in kv
        )
        a, b = boites[c.get("source")], boites[c.get("target")]
        sortie = (
            a["x"] + float(style["exitX"]) * a["l"],
            a["y"] + float(style["exitY"]) * a["h"],
        )
        entree = (
            b["x"] + float(style["entryX"]) * b["l"],
            b["y"] + float(style["entryY"]) * b["h"],
        )
        passages = [
            (float(p.get("x", 0)), float(p.get("y", 0))) for p in c.iter("mxPoint")
        ]
        points = [sortie, *passages, entree]
        traits.append(
            (a["titre"], b["titre"], [(round(x), round(y)) for x, y in points])
        )
    return traits


# ------------------------------------------------------------- reference ---
def planches_calculees() -> dict[str, tuple[dict, list]]:
    return {
        "mpd_coeur": gd.batir_planche1(SCHEMA),
        "mpd_staging": gd.batir_planche2(SCHEMA),
        "mcd": gd.batir_planche3(),
    }


def routes_calculees(boites: dict, liens: list) -> list[tuple[str, str, list[Point]]]:
    routes = []
    for lien in liens:
        if lien.source in boites and lien.cible in boites:
            pts = layout.route(boites[lien.source], boites[lien.cible], lien)
            routes.append(
                (lien.source, lien.cible, [(round(x), round(y)) for x, y in pts])
            )
    return routes


# ---------------------------------------------------------------- essais ----
class Perimetre(unittest.TestCase):
    """1. Une table de `manga` est dessinee, ou exclue avec son motif."""

    def test_tables_manga_dessinees_ou_exclues(self) -> None:
        tables = {
            k
            for k, t in SCHEMA.tables.items()
            if k.startswith("manga.") and t == "BASE TABLE"
        }
        dessinees = {k for cles in gd.PLANCHE1.values() for k in cles}
        exclues = set(gd.EXCLUES_PLANCHE1)
        manquantes = sorted(tables - dessinees - exclues)
        self.assertEqual(manquantes, [], f"ni dessinees ni exclues : {manquantes}")
        self.assertEqual(sorted(dessinees & exclues), [], "dessinees ET exclues")
        self.assertEqual(
            sorted((dessinees | exclues) - set(SCHEMA.tables)), [], "hors schema.json"
        )

    def test_chaque_exclusion_a_son_motif(self) -> None:
        for table, motif in gd.EXCLUES_PLANCHE1.items():
            self.assertTrue(motif.strip(), f"{table} : exclue sans motif")

    def test_le_generateur_applique_la_meme_regle(self) -> None:
        self.assertEqual(gd.verifier_perimetre(SCHEMA), [])


class PlanchesAJour(unittest.TestCase):
    """2. Une liste modifiee sans regeneration se voit."""

    def setUp(self) -> None:
        self.attendues = {k for cles in gd.PLANCHE1.values() for k in cles}

    def test_svg_du_coeur(self) -> None:
        nommees = set(boites_svg(lire("mpd_coeur.svg")))
        self.assertEqual(sorted(nommees ^ self.attendues), [])

    def test_onglet_1_du_drawio(self) -> None:
        onglet = onglets_drawio()[PLANCHES["mpd_coeur"]]
        nommees = {b["titre"] for b in boites_drawio(onglet).values()}
        self.assertEqual(sorted(nommees ^ self.attendues), [])

    def test_mermaid(self) -> None:
        nommees = set(re.findall(r"^    (\w+) \{$", lire("modele_donnees.mmd"), re.M))
        self.assertEqual(
            sorted(nommees ^ {k.split(".", 1)[1] for k in self.attendues}), []
        )

    def test_tout_le_staging_sur_la_planche_2(self) -> None:
        staging = {k for k in SCHEMA.tables if k.startswith("staging.")}
        nommees = set(boites_svg(lire("mpd_staging.svg")))
        self.assertEqual(sorted(nommees ^ staging), [])

    def test_fichiers_generes_egaux_a_ce_que_produit_le_generateur(self) -> None:
        for nom, contenu in PRODUITS.items():
            with self.subTest(fichier=nom):
                self.assertTrue(
                    lire(nom) == contenu,
                    f"{nom} differe de ce que produit generer_diagrammes.py : "
                    "regenerer (README, « Regenerer »)",
                )


class Readme(unittest.TestCase):
    """3. Les nombres du README sont ceux de la base et du generateur."""

    def setUp(self) -> None:
        self.texte = lire("README.md")

    def nombre(self, motif: str) -> int:
        m = re.search(motif, self.texte)
        self.assertIsNotNone(m, f"README : phrase introuvable ({motif})")
        assert m is not None
        return int(m.group(1))

    def test_tables_du_staging(self) -> None:
        staging = sum(1 for k in SCHEMA.tables if k.startswith("staging."))
        self.assertEqual(self.nombre(r"Les (\d+) tables `staging\.\*`"), staging)

    def test_tables_exclues(self) -> None:
        self.assertEqual(
            self.nombre(r"(\d+) tables `manga` ne figurent pas sur la planche 1"),
            len(gd.EXCLUES_PLANCHE1),
        )

    def test_chaque_table_exclue_est_nommee(self) -> None:
        section = self.texte.split("## Périmètre exclu", 1)[-1].split("\n## ", 1)[0]
        absentes = [
            k for k in gd.EXCLUES_PLANCHE1 if f"`{k.split('.', 1)[1]}`" not in section
        ]
        self.assertEqual(absentes, [], f"exclues non nommees au README : {absentes}")

    def test_cles_etrangeres_de_manga(self) -> None:
        fk = [f for f in SCHEMA.fk if f["schema_source"] == "manga"]
        reflexives = [f for f in fk if f["table_source"] == f["table_cible"]]
        self.assertEqual(
            self.nombre(r"(\d+) clés étrangères dans `manga`, une seule réflexive"),
            len(fk),
        )
        self.assertEqual(len(reflexives), 1, "« une seule réflexive » n'est plus vrai")

    def test_entites_et_associations_du_mcd(self) -> None:
        boites, _ = gd.batir_planche3()
        entites = sum(1 for b in boites.values() if not b.association)
        associations = sum(1 for b in boites.values() if b.association)
        self.assertEqual(self.nombre(r"(\d+) entités métier"), entites)
        self.assertEqual(self.nombre(r"et (\d+) associations"), associations)

    def test_redaction_accentuee(self) -> None:
        """Hors code et identifiants, les mots courants portent leurs accents."""
        prose = re.sub(r"```.*?```", " ", self.texte, flags=re.S)
        prose = re.sub(r"`[^`]*`", " ", prose)
        courants = (
            "modele",
            "entite",
            "cle",
            "etrangere",
            "cardinalite",
            "reel",
            "deja",
            "numero",
        )
        trouves = sorted(
            {
                m.group(0).lower()
                for m in re.finditer(r"(?<![^\W\d_])[A-Za-z]+(?![^\W\d_])", prose)
                if m.group(0).lower().rstrip("s") in courants
            }
        )
        self.assertEqual(trouves, [], f"mots sans accent au README : {trouves}")


class Routes(unittest.TestCase):
    """4. Ce qui est ecrit est ce qui est controle."""

    def test_svg_trace_les_routes_controlees(self) -> None:
        for base, (boites, liens) in planches_calculees().items():
            with self.subTest(planche=base):
                ecrites = sorted(traits_svg(PRODUITS[f"{base}.svg"]))
                calculees = sorted(p for _, _, p in routes_calculees(boites, liens))
                self.assertEqual(ecrites, calculees)

    def test_drawio_trace_les_routes_controlees(self) -> None:
        onglets = onglets_drawio(PRODUITS["modele_donnees.drawio"])
        for base, (boites, liens) in planches_calculees().items():
            with self.subTest(planche=base):
                ecrites = sorted(
                    p for _, _, p in traits_drawio(onglets[PLANCHES[base]])
                )
                calculees = sorted(p for _, _, p in routes_calculees(boites, liens))
                self.assertEqual(ecrites, calculees)

    def test_zero_mesure_sur_le_svg_ecrit(self) -> None:
        for base in PLANCHES:
            with self.subTest(planche=base):
                defauts = defauts_svg(PRODUITS[f"{base}.svg"])
                self.assertEqual(
                    {k: v for k, v in defauts.items() if v}, {}, json.dumps(defauts)
                )

    def test_rapport_de_controle_a_zero(self) -> None:
        for planche in ("planche1", "planche2", "planche3"):
            with self.subTest(planche=planche):
                self.assertEqual(
                    {k: v for k, v in RAPPORT[planche].items() if v}, {}, planche
                )


class Etiquettes(unittest.TestCase):
    """5. Une etiquette se lit : rien ne la touche."""

    def test_aucune_etiquette_ne_touche_rien(self) -> None:
        for base in PLANCHES:
            with self.subTest(planche=base):
                self.assertEqual(defauts_etiquettes_svg(PRODUITS[f"{base}.svg"]), [])

    def test_chaque_trait_nomme_a_son_etiquette(self) -> None:
        for base in ("mpd_coeur", "mcd"):
            with self.subTest(planche=base):
                svg = PRODUITS[f"{base}.svg"]
                nommes = {i for i, _ in etiquettes_svg(svg)}
                self.assertEqual(nommes, set(range(len(traits_svg(svg)))))


CARDINALITE = re.compile(r"^[01],[1n](?: |$)")


class Merise(unittest.TestCase):
    """6. Le MCD respecte le formalisme : identifiant souligne, une cardinalite
    par patte, pres de son entite."""

    def setUp(self) -> None:
        self.svg = PRODUITS["mcd.svg"]
        self.entites = boites_svg(self.svg)
        self.noeuds = noeuds_svg(self.svg)

    def test_chaque_entite_a_un_identifiant_souligne(self) -> None:
        traits = soulignes_svg(self.svg)
        sans = [
            nom
            for nom, (x1, y1, x2, y2) in self.entites.items()
            if not any(x1 < a < x2 and y1 < y < y2 for a, _, y in traits)
        ]
        self.assertEqual(sans, [], f"entites sans identifiant souligne : {sans}")

    def test_chaque_association_a_deux_pattes_avec_leur_cardinalite(self) -> None:
        traits = traits_svg(self.svg)
        etiquettes = {i: (r, texte) for i, r, texte in etiquettes_textes_svg(self.svg)}
        ecarts = []
        for nom, r in self.noeuds:
            pattes = [
                (i, t) for i, t in enumerate(traits) if _sur(t[0], r) or _sur(t[-1], r)
            ]
            if len(pattes) != 2:
                ecarts.append(f"{nom} : {len(pattes)} pattes")
            for i, t in pattes:
                cote_entite = t[-1] if _sur(t[0], r) else t[0]
                cote_noeud = t[0] if _sur(t[0], r) else t[-1]
                if not any(_sur(cote_entite, b) for b in self.entites.values()):
                    ecarts.append(f"{nom} : patte {i} sans entite")
                if i not in etiquettes or not CARDINALITE.match(etiquettes[i][1]):
                    ecarts.append(f"{nom} : patte {i} sans cardinalite [01],[1n]")
                    continue
                er = etiquettes[i][0]
                cx, cy = (er[0] + er[2]) / 2, (er[1] + er[3]) / 2
                d_entite = abs(cote_entite[0] - cx) + abs(cote_entite[1] - cy)
                d_noeud = abs(cote_noeud[0] - cx) + abs(cote_noeud[1] - cy)
                if d_entite >= d_noeud:
                    ecarts.append(
                        f"{nom} : cardinalite de la patte {i} loin de l'entite"
                    )
        self.assertEqual(ecarts, [])

    def test_comptes(self) -> None:
        self.assertEqual(len(self.entites), 13)
        self.assertEqual(len(self.noeuds), 15)
        cardinalites = [
            texte
            for _, _, texte in etiquettes_textes_svg(self.svg)
            if CARDINALITE.match(texte)
        ]
        self.assertEqual(len(cardinalites), 30)


class Nullabilite(unittest.TestCase):
    """7. Le côté référencé d'une clé étrangère dit si elle accepte le vide."""

    def attendues(self) -> list[tuple[str, str]]:
        """(étiquette, cardinalité côté référencé) de chaque FK dessinée."""
        dessinees = {k for cles in gd.PLANCHE1.values() for k in cles}
        attendues = []
        for f in SCHEMA.fk:
            source = f"{f['schema_source']}.{f['table_source']}"
            cible = f"{f['schema_cible']}.{f['table_cible']}"
            if source not in dessinees or cible not in dessinees:
                continue
            nullables = {
                c["column_name"]
                for c in SCHEMA.colonnes[source]
                if c["is_nullable"] == "YES"
            }
            vide = any(c in nullables for c in f["colonnes_source"])
            attendues.append(
                (", ".join(f["colonnes_source"]), "0,1" if vide else "1,1")
            )
        return attendues

    def test_etiquettes_des_liens_reels(self) -> None:
        svg = PRODUITS["mpd_coeur.svg"]
        pointilles = traits_pointilles_svg(svg)
        ecrites = sorted(
            texte for i, _, texte in etiquettes_textes_svg(svg) if not pointilles[i]
        )
        attendues = sorted(f"{nom} (0,n→{card})" for nom, card in self.attendues())
        self.assertEqual(ecrites, attendues)

    def test_comptes_de_la_planche_du_coeur(self) -> None:
        cardinalites = [card for _, card in self.attendues()]
        self.assertEqual(len(cardinalites), 18)
        self.assertEqual(cardinalites.count("1,1"), 11)
        self.assertEqual(cardinalites.count("0,1"), 7)
        self.assertEqual(sum(traits_pointilles_svg(PRODUITS["mpd_coeur.svg"])), 4)

    def test_mermaid(self) -> None:
        texte = PRODUITS["modele_donnees.mmd"]
        cardinalites = [card for _, card in self.attendues()]
        self.assertEqual(texte.count(" ||--o{ "), cardinalites.count("1,1"))
        self.assertEqual(texte.count(" |o--o{ "), cardinalites.count("0,1"))
        self.assertEqual(texte.count(" |o..o{ "), 4)


def cadres_drawio(onglet: ET.Element) -> list[tuple[int, int, int, int]]:
    """Légende et notes du `.drawio` : (x1, y1, x2, y2)."""
    cadres = []
    for c in onglet.iter("mxCell"):
        if c.get("id") in ("legende", "notes"):
            g = c.find("mxGeometry")
            assert g is not None
            x, y = int(g.get("x", 0)), int(g.get("y", 0))
            cadres.append(
                (x, y, x + int(g.get("width", 0)), y + int(g.get("height", 0)))
            )
    return cadres


class Cadres(unittest.TestCase):
    """8. La légende et les notes sont au même endroit dans les deux formats."""

    def test_memes_cadres_dans_le_svg_et_le_drawio(self) -> None:
        onglets = onglets_drawio(PRODUITS["modele_donnees.drawio"])
        for base, nom in PLANCHES.items():
            with self.subTest(planche=base):
                svg = sorted(cadres_svg(PRODUITS[f"{base}.svg"]))
                self.assertEqual(svg, sorted(cadres_drawio(onglets[nom])))
                self.assertEqual(len(svg), 1 if base == "mpd_staging" else 2)


class Pointes(unittest.TestCase):
    """9. Une pointe par lien du modèle physique, et rien ne la recouvre."""

    def test_chaque_lien_du_modele_physique_a_sa_pointe(self) -> None:
        svg = PRODUITS["mpd_coeur.svg"]
        traits, pointilles = traits_svg(svg), traits_pointilles_svg(svg)
        pointes = pointes_svg(svg)
        self.assertEqual([i for i, _, _, _ in pointes], list(range(len(traits))))
        for i, pleine, _, bout in pointes:
            with self.subTest(trait=i):
                self.assertEqual(bout, traits[i][-1], "la pointe n'est pas au bout")
                self.assertEqual(pleine, not pointilles[i])
        self.assertEqual(sum(1 for _, pleine, _, _ in pointes if pleine), 18)
        self.assertEqual(sum(1 for _, pleine, _, _ in pointes if not pleine), 4)

    def test_aucune_patte_du_mcd_ne_porte_de_pointe(self) -> None:
        self.assertEqual(pointes_svg(PRODUITS["mcd.svg"]), [])

    def test_aucune_etiquette_ne_touche_une_pointe(self) -> None:
        svg = PRODUITS["mpd_coeur.svg"]
        touchees = [
            (i, j)
            for i, r in etiquettes_svg(svg)
            for j, _, p, _ in pointes_svg(svg)
            if _rects(r, p)
        ]
        self.assertEqual(touchees, [])

    def test_le_controle_voit_une_etiquette_posee_sur_une_pointe(self) -> None:
        """Le zéro du rapport n'a de sens que si le contrôle sait compter."""
        boites = {
            "a": layout.Boite("a", "a", "ms", 0, 0, 200),
            "b": layout.Boite("b", "b", "ms", 0, 200, 200),
        }
        liens = [layout.Lien("a", "b", "colonne", "0,n", "1,1")]
        bout = layout.route(boites["a"], boites["b"], liens[0])[-1]
        sur_la_pointe = {0: (bout[0], bout[1] - 30)}
        defauts = layout.defauts_etiquettes(boites, liens, sur_la_pointe, [])
        self.assertEqual(defauts, [])
        sur_la_pointe = {0: (bout[0], bout[1] - 20)}
        defauts = layout.defauts_etiquettes(boites, liens, sur_la_pointe, [])
        self.assertEqual([d for _, d in defauts], ["pointe a->b"])


# ------------------------------------------------------ lecture impression ---
POINT_MM = 25.4 / 72
ROLE = re.compile(r"^[01],[1n] .+")


def _attributs(balise: str) -> dict[str, str]:
    return dict(re.findall(r'([\w-]+)="([^"]*)"', balise))


def lire_impression(svg: str) -> dict:
    """Ce qu'une figure d'impression DESSINE, lu ligne à ligne dans le SVG."""
    tete = re.search(
        r'<svg [^>]*width="([\d.]+)mm" height="([\d.]+)mm" '
        r'viewBox="0 0 ([\d.]+) ([\d.]+)"',
        svg,
    )
    echelle = re.search(r'<g transform="scale\(([\d.]+)\)">', svg)
    corps = re.search(r"font-size:([\d.]+)px", svg)
    assert tete is not None and echelle is not None and corps is not None
    largeur_mm, hauteur_mm, vue_l, vue_h = map(float, tete.groups())
    lu: dict = {
        "largeur_mm": largeur_mm,
        "hauteur_mm": hauteur_mm,
        "vue": (vue_l, vue_h),
        # millimètres imprimés par unité de dessin
        "mm_par_unite": float(echelle.group(1)) * largeur_mm / vue_l,
        "rects": {"entite": [], "association": []},
        "textes": [],
        "pattes": [],
        "soulignes": [],
    }
    for balise in re.findall(
        r"<(?:rect|polyline|line|text) [^>]*>(?:[^<]*</text>)?", svg
    ):
        a = _attributs(balise)
        classe = a.get("class", "")
        if balise.startswith("<rect") and classe in lu["rects"]:
            x, y = float(a["x"]), float(a["y"])
            rect = (x, y, x + float(a["width"]), y + float(a["height"]))
            lu["rects"][classe].append((rect, a["stroke"], float(a["stroke-width"])))
        elif balise.startswith("<polyline") and classe == "patte":
            points = [
                tuple(float(v) for v in pt.split(",")) for pt in a["points"].split()
            ]
            lu["pattes"].append((points, a["stroke"], float(a["stroke-width"])))
        elif balise.startswith("<line") and classe == "souligne":
            lu["soulignes"].append((float(a["x1"]), float(a["y1"])))
        elif balise.startswith("<text"):
            contenu = re.search(r">([^<]*)</text>", balise)
            assert contenu is not None
            lu["textes"].append(
                {
                    "classe": classe,
                    "x": float(a["x"]),
                    "y": float(a["y"]),
                    "taille": float(a.get("font-size", corps.group(1))),
                    "texte": _desechapper(contenu.group(1)),
                }
            )
    return lu


def _desechapper(texte: str) -> str:
    for code, signe in (("&#x27;", "'"), ("&quot;", '"'), ("&lt;", "<"), ("&gt;", ">")):
        texte = texte.replace(code, signe)
    return texte.replace("&amp;", "&")


def _dans(x: float, y: float, r: tuple) -> bool:
    return r[0] <= x <= r[2] and r[1] <= y <= r[3]


def modele_impression(lu: dict) -> tuple[dict, list]:
    """(entités, associations) d'une figure d'impression.

    entités : nom -> (identifiants, autres attributs) ; associations :
    (verbe, attributs propres, pattes triées (entité, cardinalité)).
    """
    noms: dict[tuple, str] = {}
    entites: dict[str, tuple] = {}
    for rect, _, _ in lu["rects"]["entite"]:
        dedans = [t for t in lu["textes"] if _dans(t["x"], t["y"], rect)]
        nom = "".join(t["texte"] for t in dedans if t["classe"] == "nom")
        noms[rect] = nom
        entites[nom] = (
            tuple(t["texte"] for t in dedans if t["classe"] == "identifiant"),
            tuple(t["texte"] for t in dedans if t["classe"] == "attribut"),
        )
    cardinalites = [t["texte"] for t in lu["textes"] if t["classe"] == "cardinalite"]
    associations = []
    for rect, _, _ in lu["rects"]["association"]:
        dedans = [t for t in lu["textes"] if _dans(t["x"], t["y"], rect)]
        pattes = []
        for k, (points, _, _) in enumerate(lu["pattes"]):
            if _dans(*points[0], rect):
                cibles = [n for r, n in noms.items() if _dans(*points[-1], r)]
                pattes.append((cibles[0] if len(cibles) == 1 else "?", cardinalites[k]))
        associations.append(
            (
                "".join(t["texte"] for t in dedans if t["classe"] == "verbe"),
                tuple(t["texte"] for t in dedans if t["classe"] == "propre"),
                tuple(sorted(pattes)),
            )
        )
    return entites, sorted(associations)


def modele_planche() -> tuple[dict, list]:
    """Le même modèle, lu dans `mcd.svg` tel qu'il est versionné."""
    svg = lire("mcd.svg")
    entites_r = boites_svg(svg)
    soulignes = {(a, y) for a, _, y in soulignes_svg(svg)}
    lignes = re.findall(
        r'^<text x="(\d+)" y="(\d+)" font-size="11">([^<]+)</text>$', svg, re.M
    )
    entites = {}
    for nom, r in entites_r.items():
        dedans = [(int(x), int(y), _desechapper(t)) for x, y, t in lignes]
        dedans = [(x, y, t) for x, y, t in dedans if x == r[0] + 8 and _dans(x, y, r)]
        entites[nom] = (
            tuple(t for x, y, t in dedans if (x, y + 2) in soulignes),
            tuple(t for x, y, t in dedans if (x, y + 2) not in soulignes),
        )
    propres = re.findall(
        r'^<text x="([\d.]+)" y="(\d+)" font-size="11" text-anchor="middle">'
        r"([^<]+)</text>$",
        svg,
        re.M,
    )
    traits = traits_svg(svg)
    textes = {i: _desechapper(t) for i, _, t in etiquettes_textes_svg(svg)}
    associations = []
    for nom, r in noeuds_svg(svg):
        pattes = []
        for i, trait in enumerate(traits):
            if _sur(trait[0], r):
                cibles = [n for n, b in entites_r.items() if _sur(trait[-1], b)]
                pattes.append((cibles[0] if len(cibles) == 1 else "?", textes[i]))
        associations.append(
            (
                nom,
                tuple(
                    _desechapper(t)
                    for x, y, t in propres
                    if _dans(float(x), float(y), r)
                ),
                tuple(sorted(pattes)),
            )
        )
    return entites, sorted(associations)


# Ce que chaque figure doit contenir : (entités, associations, cardinalités, rôles).
CONTENU_IMPRESSION = {
    "figure2_mcd_noyau": (8, 9, 18, 2),
    # Quatre rôles : série à rapprocher, fiche retenue, enfant, parent.
    "annexe_mcd_complet": (13, 15, 30, 4),
}


class Impression(unittest.TestCase):
    """10. Les figures d'impression disent le MCD de la planche, lisiblement."""

    def figures(self):
        for figure in gi.FIGURES:
            nom = f"{gi.DOSSIER}/{figure.fichier}.svg"
            yield figure, lire_impression(IMPRESSIONS[nom])

    def test_fichiers_egaux_a_ce_que_produit_le_generateur(self) -> None:
        self.assertEqual(
            sorted(f.fichier for f in gi.FIGURES), sorted(CONTENU_IMPRESSION)
        )
        for nom, contenu in IMPRESSIONS.items():
            with self.subTest(fichier=nom):
                self.assertTrue(
                    lire(nom) == contenu,
                    f"{nom} differe de ce que produit generer_impression.py",
                )

    def test_fidelite_au_mcd_de_la_planche(self) -> None:
        entites_p, associations_p = modele_planche()
        self.assertEqual(len(entites_p), 13)
        self.assertEqual(len(associations_p), 15)
        for figure, lu in self.figures():
            with self.subTest(figure=figure.fichier):
                entites, associations = modele_impression(lu)
                self.assertEqual(entites, {n: entites_p[n] for n in entites}, "entités")
                attendues = [
                    a for a in associations_p if all(e in entites for e, _ in a[2])
                ]
                self.assertEqual(associations, attendues, "associations")

    def test_contenu(self) -> None:
        for figure, lu in self.figures():
            with self.subTest(figure=figure.fichier):
                entites, associations = modele_impression(lu)
                cardinalites = [c for a in associations for _, c in a[2]]
                roles = [c for c in cardinalites if ROLE.match(c)]
                self.assertEqual(
                    (len(entites), len(associations), len(cardinalites), len(roles)),
                    CONTENU_IMPRESSION[figure.fichier],
                )
                for c in cardinalites:
                    self.assertRegex(c, CARDINALITE)
                for nom, (identifiants, _) in entites.items():
                    self.assertTrue(identifiants, f"{nom} : aucun identifiant")
                soulignes = set(lu["soulignes"])
                for t in lu["textes"]:
                    if t["classe"] == "identifiant":
                        self.assertIn(
                            (t["x"], t["y"] + 2),
                            soulignes,
                            f"{t['texte']} non souligné",
                        )

    def test_format(self) -> None:
        for figure, lu in self.figures():
            with self.subTest(figure=figure.fichier):
                self.assertEqual(lu["largeur_mm"], figure.largeur_mm)
                self.assertLessEqual(lu["hauteur_mm"], figure.hauteur_max_mm)
                self.assertEqual(lu["vue"], (lu["largeur_mm"], lu["hauteur_mm"]))

    def test_taille_minimale_du_texte(self) -> None:
        for figure, lu in self.figures():
            with self.subTest(figure=figure.fichier):
                points = {
                    t["classe"]: t["taille"] * lu["mm_par_unite"] / POINT_MM
                    for t in sorted(lu["textes"], key=lambda t: -t["taille"])
                }
                self.assertGreaterEqual(min(points.values()), 7.0, points)
                for classe in ("identifiant", "attribut", "propre", "cardinalite"):
                    if classe in points:
                        self.assertGreaterEqual(points[classe], 8.0, classe)

    def test_accent(self) -> None:
        for figure, lu in self.figures():
            with self.subTest(figure=figure.fichier):
                accentuees = []
                for rect, trait, epaisseur in lu["rects"]["association"]:
                    verbe = "".join(
                        t["texte"]
                        for t in lu["textes"]
                        if t["classe"] == "verbe" and _dans(t["x"], t["y"], rect)
                    )
                    pattes = [
                        (c, e) for pts, c, e in lu["pattes"] if _dans(*pts[0], rect)
                    ]
                    if trait == gi.ACCENT:
                        accentuees.append(verbe)
                        attendu = (gi.ACCENT, 2 * gi.TRAIT)
                    else:
                        attendu = (gi.GRIS, gi.TRAIT)
                    self.assertEqual((trait, epaisseur), attendu, verbe)
                    self.assertEqual(set(pattes), {attendu}, f"pattes de {verbe}")
                self.assertEqual(sorted(accentuees), ["concerne", "désigne", "retient"])

    def test_zero_mesure_sur_le_svg_ecrit(self) -> None:
        for figure, lu in self.figures():
            with self.subTest(figure=figure.fichier):
                formes = {
                    f"{classe} {k}": r
                    for classe, rects in lu["rects"].items()
                    for k, (r, _, _) in enumerate(rects)
                }
                defauts = defauts_traces(formes, [p for p, _, _ in lu["pattes"]])
                self.assertEqual({k: v for k, v in defauts.items() if v}, {})
                self.assertEqual(len(lu["pattes"]), 2 * len(lu["rects"]["association"]))

    def test_rapport_de_controle_a_zero(self) -> None:
        for nom, rapport in RAPPORT_IMPRESSION.items():
            with self.subTest(figure=nom):
                self.assertEqual(
                    {k: v for k, v in rapport["controle"].items() if v}, {}
                )


if __name__ == "__main__":
    unittest.main(verbosity=2)
