"""Génère les variantes d'impression du MCD (SVG en millimètres).

Les figures sortent des MÊMES déclarations que la planche 3 — `ENTITES_MCD` et
`ASSOCIATIONS_MCD` de `generer_diagrammes.py` : rien n'y est redéclaré. Une
figure est une liste de noms d'entités ; la règle « toutes ses entités sont
présentes » choisit les associations. Ne sont propres à l'impression que les
positions, le style et le format.

    uv run python docs/modeles/generer_impression.py

Unité de dessin : le pixel de la planche (texte de 11, étiquettes de 7 par
caractère), pour que le placement et le contrôle des étiquettes de `layout.py`
servent tels quels. Le SVG est ensuite mis à l'échelle de sa largeur
d'impression : 620 unités sur 160 mm font un texte de 11 unités à 8 points.
"""

from __future__ import annotations

import html
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

import generer_diagrammes as gd
from layout import (
    Boite,
    Colonne,
    Lien,
    compter_croisements,
    defauts_etiquettes,
    largeur_texte,
    liens_traversant_une_boite,
    placer_etiquettes,
    route,
    texte_etiquette,
)

ICI = Path(__file__).resolve().parent
DOSSIER = "impression"

# ------------------------------------------------------------------ style ---
ENCRE = "#1B2430"  # textes, contours des entités
GRIS = "#5A6675"  # traits et associations ordinaires
FILET = "#AEB7C2"  # séparations internes
PANNEAU = "#F4F2EC"  # corps des entités
ACCENT = "#A8431A"  # les associations du rapprochement
# Le rapprochement : contour, verbe et pattes en couleur d'accent, et d'un trait
# deux fois plus épais — l'accent se lit aussi en noir et blanc.
ASSOCIATIONS_ACCENTUEES = ("désigne", "concerne", "retient")
TRAIT = 1.0
TRAIT_ACCENT = 2.0

# ---------------------------------------------------------------- mesures ---
TAILLE = 11  # tout le texte des figures : 8 points à la largeur d'impression
POINT_MM = 25.4 / 72
BANDEAU = 20  # bandeau du nom, une ligne
INTERLIGNE_NOM = 14  # ligne de nom supplémentaire (nom coupé à un trait d'union)
LIGNE = 15
FILET_H = 5  # entre l'identifiant et les autres attributs
PIED = 6
ASSOCIATION_H = 22
MARGE_TEXTE = 7


@dataclass
class BoiteImpression(Boite):
    """Une entité ou une association, aux mesures de l'impression."""

    lignes_nom: list[str] = field(default_factory=list)

    @property
    def bandeau(self) -> int:
        return BANDEAU + INTERLIGNE_NOM * (len(self.lignes_nom) - 1)

    @property
    def hauteur(self) -> int:
        if self.association:
            return ASSOCIATION_H + LIGNE * len(self.colonnes)
        return self.bandeau + LIGNE * len(self.colonnes) + FILET_H + PIED


def couper_nom(nom: str, largeur: int) -> list[str]:
    """Le nom sur une ligne s'il tient, sinon coupé après son dernier trait d'union."""
    if largeur_texte(nom, TAILLE, gras=True) <= largeur - 2 * MARGE_TEXTE:
        return [nom]
    tete, _, queue = nom.rpartition("-")
    return [tete + "-", queue] if tete else [nom]


# --------------------------------------------------------------- figures ---
# Une patte : (côté de l'association, face de l'entité, position, couloir).
#   côté : "G", "D", "H", "B", ou (côté, fraction) pour quitter ailleurs qu'au milieu ;
#   face : la face de l'entité où la patte arrive ;
#   position : abscisse (faces H et B) ou ordonnée (faces G et D) d'arrivée, en
#     unités de dessin ; None = en face du point de départ (patte droite) ;
#   couloir : pour une patte en Z, la coordonnée du segment du milieu.
# Les pattes sont données dans l'ordre de la déclaration (`ASSOCIATIONS_MCD`).
NOYAU = (
    "ŒUVRE",
    "SÉRIE-SOURCE",
    "VOLUME",
    "CRITIQUE",
    "FORME",
    "AUTEUR",
    "DÉCISION-DE-RAPPROCHEMENT",
    "AVIS-LLM",
)

# Positions du noyau : (x, y, largeur). ŒUVRE en haut, SÉRIE-SOURCE au centre ;
# à gauche la chaîne critique — tome — série, puis FORME et AUTEUR ; à droite la
# décision, ses deux associations, et l'avis dessous.
ENTITES_NOYAU = {
    "ŒUVRE": (261, 2, 130),
    "SÉRIE-SOURCE": (258, 156, 136),
    "CRITIQUE": (2, 2, 112),
    "VOLUME": (2, 171, 112),
    "FORME": (2, 294, 112),
    "AUTEUR": (2, 409, 124),
    "DÉCISION-DE-RAPPROCHEMENT": (502, 246, 116),
    "AVIS-LLM": (508, 444, 110),
}
# Les deux rôles s'écrivent sur la face droite de SÉRIE-SOURCE, chacun sur sa
# rangée ; « concerne », la rangée du haut, rejoint la décision par la droite de
# « retient » : aucune patte n'en croise une autre.
ASSOCIATIONS_NOYAU = {
    "désigne": (288, 106, 76, [("B", "H", None, None), ("H", "B", None, None)]),
    "commente": (20, 121, 76, [("H", "B", None, None), ("B", "H", None, None)]),
    "appartient à": (
        145,
        200,
        82,
        [("G", "D", None, None), ("D", "G", None, None)],
    ),
    "se nomme/FORME": (
        146,
        329,
        80,
        [("D", "B", 272, None), ("G", "D", None, None)],
    ),
    "est signée par": (
        158,
        421,
        100,
        [("D", "B", 300, None), ("G", "D", None, None)],
    ),
    "concerne": (
        558,
        159,
        60,
        [("G", "D", None, None), (("B", 46 / 60), "H", None, None)],
    ),
    "retient": (523, 195, 60, [("G", "D", None, None), ("B", "H", None, None)]),
    "porte sur": (342, 480, 84, [("H", "B", None, None), ("D", "G", None, None)]),
    "éclaire": (532, 394, 56, [("B", "H", None, None), ("H", "B", None, None)]),
}


# Positions de l'annexe (page en paysage, 960 unités sur 247 mm) : le noyau garde
# sa moitié gauche ; la décision passe à droite de ses deux associations, l'avis
# dessous ; les genres en haut à droite, les personnages en bas.
ENTITES_ANNEXE = {
    "ŒUVRE": (228, 2, 130),
    "SÉRIE-SOURCE": (258, 156, 136),
    "CRITIQUE": (2, 2, 112),
    "VOLUME": (2, 171, 112),
    "FORME": (2, 294, 112),
    "AUTEUR": (2, 409, 124),
    "DÉCISION-DE-RAPPROCHEMENT": (660, 140, 116),
    "AVIS-LLM": (663, 338, 110),
    "GENRE": (590, 2, 136),
    "LIBELLÉ-DE-SOURCE": (858, 155, 100),
    "PERSONNAGE": (277, 540, 130),
    "FORME-DE-PERSONNAGE": (2, 511, 112),
    "DESCRIPTION-DE-PERSONNAGE": (553, 496, 126),
}
ASSOCIATIONS_ANNEXE = {
    "désigne": (255, 106, 76, [("B", "H", None, None), ("H", "B", None, None)]),
    "commente": (20, 121, 76, [("H", "B", None, None), ("B", "H", None, None)]),
    "appartient à": (
        145,
        200,
        82,
        [("G", "D", None, None), ("D", "G", None, None)],
    ),
    "se nomme/FORME": (
        146,
        329,
        80,
        [("D", "B", 272, None), ("G", "D", None, None)],
    ),
    "est signée par": (
        158,
        421,
        100,
        [("D", "B", 300, None), ("G", "D", None, None)],
    ),
    "concerne": (558, 159, 60, [("G", "D", None, None), ("D", "G", None, None)]),
    "retient": (523, 195, 60, [("G", "D", None, None), ("D", "G", None, None)]),
    "porte sur": (480, 380, 84, [("G", "B", 384, None), ("D", "G", None, None)]),
    "éclaire": (690, 288, 56, [("B", "H", None, None), ("H", "B", None, None)]),
    "se nomme/FORME-DE-PERSONNAGE": (
        155,
        567,
        80,
        [("D", "G", None, None), ("G", "D", None, None)],
    ),
    "est décrit par": (
        438,
        567,
        84,
        [("G", "D", None, None), ("D", "G", None, None)],
    ),
    "apparaît dans": (
        294,
        475,
        96,
        [("H", "B", None, None), ("B", "H", None, None)],
    ),
    "spécialise": (
        806,
        9,
        70,
        [("G", "D", None, None), ("B", "B", 690, 104)],
    ),
    "se ramène à": (
        860,
        105,
        80,
        [("B", "H", None, None), ("G", "B", 630, None)],
    ),
    "est classée dans": (
        440,
        9,
        116,
        [("G", "H", 375, None), ("D", "G", None, None)],
    ),
}


@dataclass(frozen=True)
class Figure:
    fichier: str
    largeur_mm: int
    hauteur_max_mm: int
    largeur: int  # unités de dessin sur la largeur d'impression
    entites: dict[str, tuple[int, int, int]]
    associations: dict[str, tuple]


FIGURES = (
    Figure("figure2_mcd_noyau", 160, 150, 620, ENTITES_NOYAU, ASSOCIATIONS_NOYAU),
    Figure("annexe_mcd_complet", 247, 160, 960, ENTITES_ANNEXE, ASSOCIATIONS_ANNEXE),
)

_COTES = {"G": (0.0, 0.5), "D": (1.0, 0.5), "H": (0.5, 0.0), "B": (0.5, 1.0)}


def cle_association(nom: str, pattes: list) -> str:
    """Le verbe ; suivi de sa seconde entité quand deux associations le partagent."""
    homonymes = [a for a in gd.ASSOCIATIONS_MCD if a[0] == nom]
    return nom if len(homonymes) == 1 else f"{nom}/{pattes[1][0]}"


def _ancre_association(cote) -> tuple[float, float]:
    if isinstance(cote, str):
        return _COTES[cote]
    lettre, fraction = cote
    return (
        (fraction, _COTES[lettre][1])
        if lettre in "HB"
        else (_COTES[lettre][0], fraction)
    )


def _patte(noeud: Boite, entite: Boite, cardinalite: str, spec: tuple) -> Lien:
    """La patte d'une association vers une entité, routée par `layout.route`."""
    cote, face, position, couloir = spec
    ancre_n = _ancre_association(cote)
    depart = (
        noeud.x + ancre_n[0] * noeud.largeur,
        noeud.y + ancre_n[1] * noeud.hauteur,
    )
    horizontale = ancre_n[0] in (0.0, 1.0)
    if face in "HB":
        x = depart[0] if position is None else position
        ancre_e = ((x - entite.x) / entite.largeur, 0.0 if face == "H" else 1.0)
    else:
        y = depart[1] if position is None else position
        ancre_e = (0.0 if face == "G" else 1.0, (y - entite.y) / entite.hauteur)
    arrivee = (
        entite.x + ancre_e[0] * entite.largeur,
        entite.y + ancre_e[1] * entite.hauteur,
    )
    # `route` place le segment du milieu à mi-chemin, décalé de `decalage` :
    # on en déduit le décalage qui le met au couloir voulu (patte en Z) ou sur
    # l'arrivée (patte en L, dont le dernier segment est alors de longueur nulle).
    k = 0 if horizontale else 1
    milieu = (depart[k] + arrivee[k]) / 2
    if horizontale != (face in "GD"):  # L : le coude est à l'aplomb de l'arrivée
        voulu = arrivee[k]
    elif couloir is not None:  # Z : le segment du milieu au couloir demandé
        voulu = couloir
    elif position is None:  # patte droite : un seul segment, du départ à l'arrivée
        voulu = depart[k]
    else:
        voulu = milieu
    return Lien(
        noeud.cle,
        entite.cle,
        patte=cardinalite,
        ancre_source=ancre_n,
        ancre_cible=ancre_e,
        decalage=voulu - milieu,
    )


def batir(figure: Figure) -> tuple[dict[str, BoiteImpression], list[Lien]]:
    """Boîtes et pattes de la figure, lues dans les déclarations du MCD."""
    boites: dict[str, BoiteImpression] = {}
    for nom, _x, _y, _l, famille, identifiant, attributs in gd.ENTITES_MCD:
        if nom not in figure.entites:
            continue
        x, y, largeur = figure.entites[nom]
        boites[nom] = BoiteImpression(
            cle=nom,
            titre=nom,
            famille=famille,
            x=x,
            y=y,
            largeur=largeur,
            colonnes=[Colonne(a, "", identifiant=True) for a in identifiant]
            + [Colonne(a, "") for a in attributs],
            lignes_nom=couper_nom(nom, largeur),
        )
    liens: list[Lien] = []
    for nom, _x, _y, _l, attributs, pattes in gd.ASSOCIATIONS_MCD:
        if any(patte[0] not in figure.entites for patte in pattes):
            continue  # la règle : toutes ses entités sont dans la figure
        cle = cle_association(nom, pattes)
        x, y, largeur, specs = figure.associations[cle]
        noeud = BoiteImpression(
            cle=f"association : {cle}",
            titre=nom,
            famille="coeur",
            x=x,
            y=y,
            largeur=largeur,
            colonnes=[Colonne(a, "") for a in attributs],
            association=True,
        )
        boites[noeud.cle] = noeud
        for patte, spec in zip(pattes, specs, strict=True):
            entite, cardinalite = patte[0], patte[1]
            liens.append(_patte(noeud, boites[entite], cardinalite, spec))
    return boites, liens


def hauteur_dessin(boites: dict[str, BoiteImpression]) -> int:
    """Hauteur du dessin : le bas de la boîte la plus basse, plus la marge du haut."""
    return max(b.y2 for b in boites.values()) + min(b.y for b in boites.values())


# --------------------------------------------------------------- contrôle ---
def _segments(points: list) -> list[tuple]:
    return [(a, b) for a, b in zip(points, points[1:], strict=False) if a != b]


def superpositions(boites: dict, liens: list[Lien]) -> list[tuple[str, str]]:
    """Paires de pattes dont deux segments se recouvrent sur une longueur."""
    traces = [_segments(route(boites[li.source], boites[li.cible], li)) for li in liens]
    defauts = []
    for i in range(len(liens)):
        for j in range(i + 1, len(liens)):
            for (a, b), (c, d) in ((s, t) for s in traces[i] for t in traces[j]):
                for k in (0, 1):  # k = 1 : segments horizontaux ; 0 : verticaux
                    if a[k] == b[k] == c[k] == d[k]:
                        autre = 1 - k
                        debut = max(min(a[autre], b[autre]), min(c[autre], d[autre]))
                        fin = min(max(a[autre], b[autre]), max(c[autre], d[autre]))
                        if fin > debut:
                            defauts.append(
                                (
                                    f"{liens[i].source}->{liens[i].cible}",
                                    f"{liens[j].source}->{liens[j].cible}",
                                )
                            )
    return sorted(set(defauts))


def textes_trop_larges(boites: dict[str, BoiteImpression]) -> list[str]:
    """Boîtes dont un texte dépasse la largeur."""
    fautives = []
    for boite in boites.values():
        utile = boite.largeur - 2 * MARGE_TEXTE
        textes = [(c.nom, False) for c in boite.colonnes]
        if boite.association:  # le verbe, en italique maigre
            textes.append((boite.titre, False))
        else:  # le nom, en gras
            textes += [(ligne, True) for ligne in boite.lignes_nom]
        if any(largeur_texte(t, TAILLE, gras) > utile for t, gras in textes):
            fautives.append(boite.cle)
    return fautives


def verifier(figure: Figure, boites: dict, liens: list[Lien]) -> dict:
    """Le rapport de contrôle d'une figure : tout à vide quand elle est juste."""
    valeurs = list(boites.values())
    places = placer_etiquettes(boites, liens, [])
    return {
        "chevauchements": [
            (a.cle, b.cle)
            for i, a in enumerate(valeurs)
            for b in valeurs[i + 1 :]
            if a.chevauche(b)
        ],
        "debordements": [
            b.cle for b in valeurs if b.x < 0 or b.y < 0 or b.x2 > figure.largeur
        ],
        "textes_trop_larges": textes_trop_larges(boites),
        "croisements": compter_croisements(boites, liens),
        "traversees": liens_traversant_une_boite(boites, liens),
        "superpositions": superpositions(boites, liens),
        "etiquettes": defauts_etiquettes(boites, liens, places, []),
    }


# ------------------------------------------------------------------ rendu ---
def _n(valeur: float) -> str:
    """Un nombre sans zéros inutiles."""
    return f"{valeur:.2f}".rstrip("0").rstrip(".")


def svg_figure(figure: Figure, boites: dict, liens: list[Lien]) -> str:
    hauteur = hauteur_dessin(boites)
    echelle = figure.largeur_mm / figure.largeur
    hauteur_mm = hauteur * echelle
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{figure.largeur_mm}mm" '
        f'height="{_n(hauteur_mm)}mm" '
        f'viewBox="0 0 {figure.largeur_mm} {_n(hauteur_mm)}">',
        f"<style>text{{font-family:Helvetica,Arial,sans-serif;font-size:{TAILLE}px}}"
        "</style>",
        f'<rect width="{figure.largeur_mm}" height="{_n(hauteur_mm)}" fill="#FFFFFF"/>',
        f'<g transform="scale({echelle:.6f})">',
    ]
    accentuees = {
        cle
        for cle, b in boites.items()
        if b.association and b.titre in ASSOCIATIONS_ACCENTUEES
    }
    places = placer_etiquettes(boites, liens, [])
    for k, lien in enumerate(liens):
        points = route(boites[lien.source], boites[lien.cible], lien)
        chemin = " ".join(f"{_n(x)},{_n(y)}" for x, y in points)
        accent = lien.source in accentuees
        out.append(
            f'<polyline class="patte" points="{chemin}" fill="none" '
            f'stroke="{ACCENT if accent else GRIS}" '
            f'stroke-width="{_n(TRAIT_ACCENT if accent else TRAIT)}"/>'
        )
        etiquette = texte_etiquette(lien)
        mx, my = places[k]
        # Le fond blanc a la largeur du texte, pas celle de la boîte estimée du
        # contrôle (7 par caractère) : la patte reste visible de part et d'autre.
        largeur = largeur_texte(etiquette, TAILLE) + 8
        out.append(
            f'<rect class="fond" x="{_n(mx - largeur / 2)}" y="{_n(my - 11)}" '
            f'width="{_n(largeur)}" height="18" fill="#FFFFFF"/>'
            f'<text class="cardinalite" x="{_n(mx)}" y="{_n(my + 3)}" '
            f'text-anchor="middle" fill="{ENCRE}">{html.escape(etiquette)}</text>'
        )

    for cle, boite in boites.items():
        if boite.association:
            accent = cle in accentuees
            couleur = ACCENT if accent else GRIS
            cx = boite.x + boite.largeur / 2
            out.append(
                f'<rect class="association" x="{boite.x}" y="{boite.y}" '
                f'width="{boite.largeur}" height="{boite.hauteur}" rx="11" ry="11" '
                f'fill="#FFFFFF" stroke="{couleur}" '
                f'stroke-width="{_n(TRAIT_ACCENT if accent else TRAIT)}"/>'
            )
            out.append(
                f'<text class="verbe" x="{_n(cx)}" y="{boite.y + 15}" '
                f'text-anchor="middle" font-style="italic" '
                f'fill="{ACCENT if accent else ENCRE}">'
                f"{html.escape(boite.titre)}</text>"
            )
            for j, colonne in enumerate(boite.colonnes):
                out.append(
                    f'<text class="propre" x="{_n(cx)}" '
                    f'y="{boite.y + 15 + (j + 1) * LIGNE}" text-anchor="middle" '
                    f'fill="{ENCRE}">{html.escape(colonne.nom)}</text>'
                )
            continue
        out.append(
            f'<rect class="entite" x="{boite.x}" y="{boite.y}" '
            f'width="{boite.largeur}" height="{boite.hauteur}" fill="{PANNEAU}" '
            f'stroke="{ENCRE}" stroke-width="{_n(TRAIT)}"/>'
        )
        out.append(
            f'<rect class="bandeau" x="{boite.x}" y="{boite.y}" '
            f'width="{boite.largeur}" height="{boite.bandeau}" fill="{ENCRE}"/>'
        )
        for j, ligne in enumerate(boite.lignes_nom):
            out.append(
                f'<text class="nom" x="{_n(boite.x + boite.largeur / 2)}" '
                f'y="{boite.y + 14 + j * INTERLIGNE_NOM}" text-anchor="middle" '
                f'font-weight="bold" fill="#FFFFFF">{html.escape(ligne)}</text>'
            )
        y = boite.y + boite.bandeau + 13
        identifiants = sum(1 for c in boite.colonnes if c.identifiant)
        for j, colonne in enumerate(boite.colonnes):
            if j == identifiants:
                # Filet entre l'identifiant et les autres attributs.
                out.append(
                    f'<line class="filet" x1="{boite.x}" y1="{y - 9}" '
                    f'x2="{boite.x2}" y2="{y - 9}" stroke="{FILET}" stroke-width="1"/>'
                )
                y += FILET_H
            classe = "identifiant" if colonne.identifiant else "attribut"
            x = boite.x + MARGE_TEXTE
            out.append(
                f'<text class="{classe}" x="{x}" y="{y}" fill="{ENCRE}">'
                f"{html.escape(colonne.nom)}</text>"
            )
            if colonne.identifiant:
                # Soulignement TRACÉ : cairosvg ignore `text-decoration`.
                fin = x + largeur_texte(colonne.nom, TAILLE)
                out.append(
                    f'<line class="souligne" x1="{x}" y1="{y + 2}" x2="{_n(fin)}" '
                    f'y2="{y + 2}" stroke="{ENCRE}" stroke-width="0.8"/>'
                )
            y += LIGNE
    out += ["</g>", "</svg>"]
    return "\n".join(out) + "\n"


def produire() -> tuple[dict[str, str], dict]:
    """Le contenu de chaque SVG d'impression, et le rapport de contrôle.

    Rien n'est écrit ici : `main` écrit, les essais comparent.
    """
    fichiers, rapport = {}, {}
    for figure in FIGURES:
        boites, liens = batir(figure)
        fichiers[f"{DOSSIER}/{figure.fichier}.svg"] = svg_figure(figure, boites, liens)
        hauteur = hauteur_dessin(boites)
        echelle = figure.largeur_mm / figure.largeur
        rapport[figure.fichier] = {
            "controle": verifier(figure, boites, liens),
            "entites": sum(1 for b in boites.values() if not b.association),
            "associations": sum(1 for b in boites.values() if b.association),
            "cardinalites": len(liens),
            "largeur_mm": figure.largeur_mm,
            "hauteur_mm": round(hauteur * echelle, 2),
            "hauteur_max_mm": figure.hauteur_max_mm,
            "plus_petit_texte_pt": round(TAILLE * echelle / POINT_MM, 2),
        }
    return fichiers, rapport


def main() -> int:
    fichiers, rapport = produire()
    (ICI / DOSSIER).mkdir(exist_ok=True)
    for nom, contenu in fichiers.items():
        (ICI / nom).write_text(contenu, encoding="utf-8")
    json.dump(rapport, sys.stdout, ensure_ascii=False, indent=2)
    print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
