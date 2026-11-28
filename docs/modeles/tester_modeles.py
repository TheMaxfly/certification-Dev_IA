"""Essais des modeles de donnees (`docs/modeles/`) — sans base.

    uv run --no-project python -I docs/modeles/tester_modeles.py

Joues par la tache `statique` de `verification/verifier.sh`. Ils lisent
`schema.json` et les fichiers versionnes ; ils n'ecrivent rien.

1. perimetre : les tables de `manga` sont exactement PLANCHE1 + EXCLUES_PLANCHE1 ;
2. planches a jour : les tables nommees dans `mpd_coeur.svg`, l'onglet 1 du
   `.drawio` et le `.mmd` sont celles de PLANCHE1 ; tout `staging` est sur la
   planche 2 ;
   et les fichiers generes sont ceux que le generateur produit aujourd'hui ;
4. routes : les traces ecrits dans le SVG et le `.drawio` sont ceux que le
   controle calcule, et le zero se mesure sur ce qui est ecrit (traversees,
   croisements, superpositions de traces) ;
5. etiquettes : aucune n'en touche une autre, ni ne recouvre une boite, un
   cadre ou un trait qu'elle ne nomme pas — boite englobante estimee (7 px par
   caractere, 18 px de haut), mesuree sur le SVG.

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
import layout  # noqa: E402

SCHEMA = gd.Schema(ICI / "schema.json")
PRODUITS, RAPPORT = gd.produire(SCHEMA)
PLANCHES = {
    "mpd_coeur": "MPD coeur — referentiel d'identite manga",
    "mpd_staging": "MPD staging (annexe) — tables jetables",
    "mcd": "MCD — modele conceptuel (Merise)",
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


def traits_svg(svg: str) -> list[list[Point]]:
    traits = []
    for m in re.finditer(r'<polyline points="([^"]+)"', svg):
        traits.append(
            [tuple(int(v) for v in p.split(",")) for p in m.group(1).split()]  # type: ignore[misc]
        )
    return traits


def etiquettes_svg(svg: str) -> list[tuple[int, tuple[int, int, int, int]]]:
    """(indice du trait qu'elle nomme, rectangle) : le fond blanc qui suit le trait."""
    etiquettes, trait = [], -1
    for ligne in svg.splitlines():
        if ligne.startswith("<polyline "):
            trait += 1
        m = re.match(
            r'<rect x="(-?\d+)" y="(-?\d+)" width="(\d+)" height="(\d+)" '
            r'fill="#FFFFFF" opacity="0.9"/>',
            ligne,
        )
        if m:
            x, y, w, h = map(int, m.groups())
            etiquettes.append((trait, (x, y, x + w, y + h)))
    return etiquettes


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
    boites = boites_svg(svg)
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
    return defauts


def _sur(p: Point, b: tuple[int, int, int, int]) -> bool:
    return b[0] <= p[0] <= b[2] and b[1] <= p[1] <= b[3]


def extremites(trait: list[Point], boites: dict) -> set[str]:
    return {n for n, b in boites.items() if _sur(trait[0], b) or _sur(trait[-1], b)}


def _segments(trait: list[Point]) -> list[tuple[Point, Point]]:
    return [(a, b) for a, b in zip(trait, trait[1:], strict=False) if a != b]


def defauts_svg(svg: str) -> dict[str, list]:
    """Mesure ce que le SVG DESSINE, sans le generateur."""
    boites = boites_svg(svg)
    traits = traits_svg(svg)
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
        if (
            c.get("vertex") == "1"
            and c.get("parent") == "1"
            and "swimlane" in (c.get("style") or "")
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
                ecrites = sorted(traits_drawio(onglets[PLANCHES[base]]))
                calculees = sorted(routes_calculees(boites, liens))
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
        svg = PRODUITS["mpd_coeur.svg"]
        nommes = {i for i, _ in etiquettes_svg(svg)}
        self.assertEqual(nommes, set(range(len(traits_svg(svg)))))


if __name__ == "__main__":
    unittest.main(verbosity=2)
