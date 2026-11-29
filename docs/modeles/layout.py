"""Modele de mise en page des planches — geometrie, familles, routage.

Un SEUL modele geometrique alimente le `.drawio` et les PNG : les deux sorties
ne peuvent pas diverger, puisqu'elles lisent les memes objets `Boite` et `Lien`.

Contraintes dures appliquees ici, et verifiees par `verifier_disposition()` :
  - toutes les positions sont alignees sur une grille de 20 px ;
  - au moins 60 px de gouttiere entre deux boites ;
  - aucun lien ne traverse une boite ;
  - liens orthogonaux, ancres explicites sur les bords.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass, field

GRILLE = 20
GOUTTIERE_MIN = 60

# A3 paysage a 144 dpi : 2380 x 1683. On dessine dans cette page, une planche
# par onglet, pour rester imprimable en A3 sans reduction illisible.
PAGE_L, PAGE_H = 2800, 1980

# Boucle reflexive : une FK d'une table VERS ELLE-MEME (genre_ref.parent).
# Elle sort du bord droit, contourne par le haut et rentre par le bord
# superieur. Ces deux marges reservent le couloir qu'elle emprunte ; aucune
# autre boite ne doit s'y trouver, et `verifier_disposition` le controle.
BOUCLE_DEPORT_X = 60
BOUCLE_DEPORT_Y = 50
BOUCLE_SORTIE = (1.0, 0.3)  # bord droit, au tiers superieur
BOUCLE_ENTREE = (0.7, 0.0)  # bord superieur, aux trois quarts

HAUTEUR_ENTETE = 30
HAUTEUR_LIGNE = 18
MARGE_BOITE = 8


@dataclass(frozen=True)
class Famille:
    cle: str
    libelle: str
    fond: str
    entete: str


FAMILLES: dict[str, Famille] = {
    "coeur": Famille("coeur", "Cœur d'identité", "#E8EAF6", "#9FA8DA"),
    "journal": Famille("journal", "Journal des décisions", "#F3E5F5", "#CE93D8"),
    "ms": Famille("ms", "Manga Sanctuary (socle catalogue)", "#E3F2FD", "#90CAF9"),
    "wd": Famille("wd", "Wikidata (pivot d'identifiants)", "#E8F5E9", "#A5D6A7"),
    "kitsu": Famille("kitsu", "Kitsu (enrichissement)", "#FFF8E1", "#FFD54F"),
    "mi": Famille("mi", "Manga Insight (corpus de comparaison)", "#FCE4EC", "#F48FB1"),
    "genre": Famille(
        "genre", "Référentiel de genres (vocabulaire cible)", "#EFEBE9", "#BCAAA4"
    ),
    "perso": Famille("perso", "Personnages (module 08)", "#E0F2F1", "#80CBC4"),
}

# Etiquettes des liens : boite englobante ESTIMEE, la meme que le fond blanc que
# le SVG dessine sous le texte (7 px par caractere a 11 px, 18 px de haut, ligne
# de base a +3). Le controle des etiquettes se mesure sur cette boite.
LARGEUR_CARACTERE = 7
HAUTEUR_ETIQUETTE = 18
MARGE_ETIQUETTE = 2

# Chasses de Helvetica (millièmes de corps, AFM d'Adobe), romain et gras, de
# l'espace (32) au tilde (126). Le moteur des PNG (cairosvg) ignore
# `text-decoration` : le soulignement des cles et des identifiants est donc un
# TRAIT, de la longueur du texte, que ces chasses estiment (police rendue :
# Helvetica ou une police aux memes metriques, Nimbus Sans, Liberation Sans).
_CHASSES_ROMAIN = (
    278,
    278,
    355,
    556,
    556,
    889,
    667,
    191,
    333,
    333,
    389,
    584,
    278,
    333,
    278,
    278,
    556,
    556,
    556,
    556,
    556,
    556,
    556,
    556,
    556,
    556,
    278,
    278,
    584,
    584,
    584,
    556,
    1015,
    667,
    667,
    722,
    722,
    667,
    611,
    778,
    722,
    278,
    500,
    667,
    556,
    833,
    722,
    778,
    667,
    778,
    722,
    667,
    611,
    722,
    667,
    944,
    667,
    667,
    611,
    278,
    278,
    278,
    469,
    556,
    333,
    556,
    556,
    500,
    556,
    556,
    278,
    556,
    556,
    222,
    222,
    500,
    222,
    833,
    556,
    556,
    556,
    556,
    333,
    500,
    278,
    556,
    500,
    722,
    500,
    500,
    500,
    334,
    260,
    334,
    584,
)
_CHASSES_GRAS = (
    278,
    333,
    474,
    556,
    556,
    889,
    722,
    238,
    333,
    333,
    389,
    584,
    278,
    333,
    278,
    278,
    556,
    556,
    556,
    556,
    556,
    556,
    556,
    556,
    556,
    556,
    333,
    333,
    584,
    584,
    584,
    611,
    975,
    722,
    722,
    722,
    722,
    667,
    611,
    778,
    722,
    278,
    556,
    722,
    611,
    833,
    722,
    778,
    667,
    778,
    722,
    667,
    611,
    722,
    667,
    944,
    667,
    667,
    611,
    333,
    278,
    333,
    584,
    556,
    333,
    556,
    611,
    556,
    611,
    556,
    333,
    611,
    611,
    278,
    278,
    556,
    278,
    889,
    611,
    611,
    611,
    611,
    389,
    556,
    333,
    611,
    556,
    778,
    556,
    556,
    500,
    389,
    280,
    389,
    584,
)


# Hors ASCII : une lettre accentuée a la chasse de sa lettre nue ; les ligatures
# et les signes ci-dessous ont la leur ; à défaut, la chasse du `n`.
_CHASSES_HORS_ASCII = {"œ": 944, "Œ": 1000, "→": 1000, "…": 1000, "—": 1000}


def _chasse(caractere: str, chasses: tuple[int, ...]) -> int:
    if 32 <= ord(caractere) <= 126:
        return chasses[ord(caractere) - 32]
    if caractere in _CHASSES_HORS_ASCII:
        return _CHASSES_HORS_ASCII[caractere]
    nue = unicodedata.normalize("NFD", caractere)[0]
    if 32 <= ord(nue) <= 126:
        return chasses[ord(nue) - 32]
    return chasses[ord("n") - 32]


def largeur_texte(texte: str, taille: float, gras: bool = False) -> float:
    """Largeur estimee d'un texte en Helvetica, accents compris."""
    chasses = _CHASSES_GRAS if gras else _CHASSES_ROMAIN
    return sum(_chasse(c, chasses) for c in texte) * taille / 1000


@dataclass
class Colonne:
    nom: str
    type_court: str
    pk: bool = False
    fk: bool = False
    unique: bool = False
    non_nul: bool = False
    # MCD (Merise) : l'attribut est l'identifiant de son entite, ou une partie
    # de lui ; il est SOULIGNE, sans marque de cle technique.
    identifiant: bool = False

    def libelle(self) -> str:
        """`PK`/`FK`/`U` en prefixe, ` *` en suffixe si NOT NULL."""
        marques = []
        if self.pk:
            marques.append("PK")
        if self.fk:
            marques.append("FK")
        if self.unique and not self.pk:
            marques.append("U")
        prefixe = " ".join(marques)
        prefixe = f"{prefixe} " if prefixe else ""
        etoile = " *" if self.non_nul else ""
        if not self.type_court:  # MCD : un attribut conceptuel n'a pas de type
            return f"{prefixe}{self.nom}{etoile}"
        return f"{prefixe}{self.nom} : {self.type_court}{etoile}"

    def html(self) -> str:
        """Meme libelle, avec la typographie des cles (gras/souligne, italique).

        Le texte est rendu BRUT : c'est l'ecriture dans l'attribut XML qui
        l'echappe une fois et une seule. Echapper ici produirait un `&amp;lt;b&amp;gt;`
        affiche tel quel dans draw.io.
        """
        texte = self.libelle()
        if self.pk:
            return f"<b><u>{texte}</u></b>"
        if self.identifiant:
            return f"<u>{texte}</u>"
        if self.fk:
            return f"<i>{texte}</i>"
        return texte


@dataclass
class Boite:
    cle: str  # schema.table
    titre: str
    famille: str
    x: int
    y: int
    largeur: int
    colonnes: list[Colonne] = field(default_factory=list)
    note: str = ""  # ex. "… (61 autres colonnes)"
    est_vue: bool = False
    # MCD : une ASSOCIATION (forme arrondie, nommee par un verbe), pas une entite.
    association: bool = False

    @property
    def lignes_note(self) -> list[str]:
        return self.note.split("\n") if self.note else []

    @property
    def hauteur(self) -> int:
        lignes = len(self.colonnes) + len(self.lignes_note)
        return HAUTEUR_ENTETE + lignes * HAUTEUR_LIGNE + MARGE_BOITE

    @property
    def x2(self) -> int:
        return self.x + self.largeur

    @property
    def y2(self) -> int:
        return self.y + self.hauteur

    @property
    def centre(self) -> tuple[float, float]:
        return (self.x + self.largeur / 2, self.y + self.hauteur / 2)

    def chevauche(self, autre: Boite, marge: int = 0) -> bool:
        return not (
            self.x2 + marge <= autre.x
            or autre.x2 + marge <= self.x
            or self.y2 + marge <= autre.y
            or autre.y2 + marge <= self.y
        )


@dataclass
class Lien:
    source: str
    cible: str
    etiquette: str = ""
    cardinalite_source: str = ""
    cardinalite_cible: str = ""
    applicatif: bool = False  # trait pointille : lien sans contrainte FK
    vue: bool = False
    # Surcharges de routage. La face de sortie choisie automatiquement est la
    # bonne dans la majorite des cas ; ces champs servent aux liens longs qui
    # doivent contourner le corridor central au lieu de le traverser.
    ancre_source: tuple[float, float] | None = None
    ancre_cible: tuple[float, float] | None = None
    decalage: float = 0  # decale le corridor (px) pour ne pas superposer 2 liens
    # MCD : une PATTE d'association (source = l'association, cible = l'entite) ;
    # son texte est la cardinalite, ecrite PRES DE L'ENTITE.
    patte: str = ""


def _echapper(texte: str) -> str:
    return (
        texte.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


# ---------------------------------------------------------------- routage ---
def ancres(a: Boite, b: Boite) -> tuple[tuple[float, float], tuple[float, float]]:
    """Bords d'attache : on sort par la face qui regarde la cible.

    Renvoie deux couples (x, y) en coordonnees relatives (0..1), tels que
    draw.io les attend dans exitX/exitY et entryX/entryY.
    """
    if a.cle == b.cle:  # boucle reflexive : pas de direction a deduire
        return BOUCLE_SORTIE, BOUCLE_ENTREE
    ax, ay = a.centre
    bx, by = b.centre
    dx, dy = bx - ax, by - ay
    if abs(dx) >= abs(dy):
        return ((1.0, 0.5), (0.0, 0.5)) if dx > 0 else ((0.0, 0.5), (1.0, 0.5))
    return ((0.5, 1.0), (0.5, 0.0)) if dy > 0 else ((0.5, 0.0), (0.5, 1.0))


def point_absolu(boite: Boite, ancre: tuple[float, float]) -> tuple[float, float]:
    return (boite.x + ancre[0] * boite.largeur, boite.y + ancre[1] * boite.hauteur)


def ancres_du_lien(
    a: Boite, b: Boite, lien: Lien | None = None
) -> tuple[tuple[float, float], tuple[float, float]]:
    """Ancres effectives : celles du lien si elles sont imposees, sinon
    celles que la geometrie suggere."""
    auto_a, auto_b = ancres(a, b)
    if lien is None:
        return auto_a, auto_b
    return (lien.ancre_source or auto_a, lien.ancre_cible or auto_b)


def route(a: Boite, b: Boite, lien: Lien | None = None) -> list[tuple[float, float]]:
    """Polyligne orthogonale en Z : sortie -> coude -> coude -> entree.

    C'est la route que draw.io produit avec `orthogonalEdgeStyle` et des ancres
    explicites ; la calculer ici permet de COMPTER les croisements au lieu de
    les affirmer.
    """
    if a.cle == b.cle:
        # Sortie a droite -> couloir vertical a droite -> retour par le haut.
        # Quatre segments orthogonaux, comme n'importe quel autre lien : les
        # controles de croisement et de traversee s'y appliquent a l'identique.
        sortie = point_absolu(a, BOUCLE_SORTIE)
        entree = point_absolu(a, BOUCLE_ENTREE)
        droite = a.x2 + BOUCLE_DEPORT_X
        haut = a.y - BOUCLE_DEPORT_Y
        return [sortie, (droite, sortie[1]), (droite, haut), (entree[0], haut), entree]
    anc_a, anc_b = ancres_du_lien(a, b, lien)
    decalage = lien.decalage if lien else 0
    p1 = point_absolu(a, anc_a)
    p2 = point_absolu(b, anc_b)
    if anc_a[0] in (0.0, 1.0):  # sortie horizontale -> corridor vertical
        milieu = (p1[0] + p2[0]) / 2 + decalage
        return [p1, (milieu, p1[1]), (milieu, p2[1]), p2]
    milieu = (p1[1] + p2[1]) / 2 + decalage  # sortie verticale -> corridor horizontal
    return [p1, (p1[0], milieu), (p2[0], milieu), p2]


def _segments(points: list[tuple[float, float]]) -> list[tuple]:
    return list(zip(points, points[1:], strict=False))


def _croisent(s1: tuple, s2: tuple) -> bool:
    """Intersection stricte de deux segments orthogonaux (l'un horizontal,
    l'autre vertical). Les contacts en extremite ne comptent pas : deux liens
    qui partent du meme bord se touchent sans se croiser."""
    (x1, y1), (x2, y2) = s1
    (x3, y3), (x4, y4) = s2
    h1, h2 = y1 == y2, y3 == y4
    if h1 == h2:
        return False
    if h2:
        (x1, y1), (x2, y2), (x3, y3), (x4, y4) = (x3, y3), (x4, y4), (x1, y1), (x2, y2)
    # s1 horizontal en y1 de x1..x2 ; s2 vertical en x3 de y3..y4
    xmin, xmax = sorted((x1, x2))
    ymin, ymax = sorted((y3, y4))
    return xmin < x3 < xmax and ymin < y1 < ymax


def compter_croisements(boites: dict[str, Boite], liens: list[Lien]) -> list[tuple]:
    """Paires de liens dont les traces se croisent reellement."""
    routes = {}
    for i, lien in enumerate(liens):
        if lien.source in boites and lien.cible in boites:
            routes[i] = _segments(route(boites[lien.source], boites[lien.cible], lien))
    croisements = []
    indices = sorted(routes)
    for pos, i in enumerate(indices):
        for j in indices[pos + 1 :]:
            if liens[i].source in (liens[j].source, liens[j].cible) or liens[
                i
            ].cible in (liens[j].source, liens[j].cible):
                continue  # liens partageant une boite : contact, pas croisement
            if any(_croisent(s1, s2) for s1 in routes[i] for s2 in routes[j]):
                croisements.append(
                    (
                        f"{liens[i].source}->{liens[i].cible}",
                        f"{liens[j].source}->{liens[j].cible}",
                    )
                )
    return croisements


def liens_traversant_une_boite(
    boites: dict[str, Boite], liens: list[Lien]
) -> list[tuple[str, str]]:
    """Un lien qui passe a travers une boite tierce est un defaut de mise en page."""
    fautifs = []
    for lien in liens:
        if lien.source not in boites or lien.cible not in boites:
            continue
        trace = _segments(route(boites[lien.source], boites[lien.cible], lien))
        for cle, boite in boites.items():
            if cle in (lien.source, lien.cible):
                continue
            for (xa, ya), (xb, yb) in trace:
                if ya == yb:  # segment horizontal
                    if (
                        boite.y < ya < boite.y2
                        and min(xa, xb) < boite.x2
                        and boite.x < max(xa, xb)
                    ):
                        fautifs.append((f"{lien.source}->{lien.cible}", cle))
                        break
                elif (
                    boite.x < xa < boite.x2
                    and min(ya, yb) < boite.y2
                    and boite.y < max(ya, yb)
                ):
                    fautifs.append((f"{lien.source}->{lien.cible}", cle))
                    break
            else:
                continue
            break
    return fautifs


# ------------------------------------------------------------- etiquettes ---
Rect = tuple[float, float, float, float]  # x1, y1, x2, y2


def texte_etiquette(lien: Lien) -> str:
    """Le texte ecrit sur le lien : son etiquette, et ses cardinalites."""
    if lien.patte:
        return lien.patte
    if lien.cardinalite_source or lien.cardinalite_cible:
        cardinalites = f"{lien.cardinalite_source}→{lien.cardinalite_cible}"
        return f"{lien.etiquette} ({cardinalites})" if lien.etiquette else cardinalites
    return lien.etiquette


def rect_etiquette(centre: tuple[float, float], texte: str) -> Rect:
    x, y = centre
    demi = LARGEUR_CARACTERE * len(texte) / 2
    return (x - demi, y - 11, x + demi, y - 11 + HAUTEUR_ETIQUETTE)


def _rects_se_touchent(a: Rect, b: Rect, marge: float = MARGE_ETIQUETTE) -> bool:
    return not (
        a[2] + marge <= b[0]
        or b[2] + marge <= a[0]
        or a[3] + marge <= b[1]
        or b[3] + marge <= a[1]
    )


def _rect_touche_segment(r: Rect, s: tuple, marge: float = MARGE_ETIQUETTE) -> bool:
    (xa, ya), (xb, yb) = s
    return not (
        max(xa, xb) < r[0] - marge
        or min(xa, xb) > r[2] + marge
        or max(ya, yb) < r[1] - marge
        or min(ya, yb) > r[3] + marge
    )


def _candidats(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Positions essayees, dans un ordre FIXE : le milieu du plus long segment
    d'abord, puis les autres milieux, puis des glissements de 20 px."""
    segments = [(a, b) for a, b in zip(points, points[1:], strict=False) if a != b]
    par_longueur = sorted(
        segments, key=lambda s: -(abs(s[1][0] - s[0][0]) + abs(s[1][1] - s[0][1]))
    )
    candidats = [((a[0] + b[0]) / 2, (a[1] + b[1]) / 2) for a, b in par_longueur]
    for a, b in par_longueur:
        longueur = abs(b[0] - a[0]) + abs(b[1] - a[1])
        pas = int(longueur // GRILLE)
        for k in range(1, pas):
            t = k / pas
            candidats.append((a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])))
    return candidats


def _candidats_pres_cible(
    points: list[tuple[float, float]], texte: str
) -> list[tuple[float, float]]:
    """Patte de MCD : le long du DERNIER segment, au plus pres de l'entite,
    puis de 2 px en 2 px en s'eloignant."""
    segments = [(a, b) for a, b in zip(points, points[1:], strict=False) if a != b]
    (xa, ya), (xb, yb) = segments[-1]
    demi_l = LARGEUR_CARACTERE * len(texte) / 2
    candidats = []
    for ecart in range(6, 80, 2):
        if xa == xb:  # entree verticale
            if yb > ya:  # par le haut de l'entite
                c = (xb, yb - 7 - ecart)
            else:  # par le bas
                c = (xb, yb + 11 + ecart)
        elif xb > xa:  # entree par la face gauche
            c = (xb - demi_l - ecart, yb)
        else:  # par la face droite
            c = (xb + demi_l + ecart, yb)
        dedans = (
            min(xa, xb) - 0.5 <= c[0] <= max(xa, xb) + 0.5
            and min(ya, yb) - 0.5 <= c[1] <= max(ya, yb) + 0.5
        )
        if dedans:
            candidats.append(c)
    return candidats or [((xa + xb) / 2, (ya + yb) / 2)]


# Cadres de tete de page : (x, y, largeur) et taille du texte. Leur hauteur suit
# le nombre de lignes (`hauteur_cadre`), jamais l'inverse : une ligne ajoutee ne
# deborde pas, elle agrandit le cadre, et le controle des etiquettes le voit.
# Le cadre de notes est le MEME dans le SVG et dans le `.drawio` : une seule
# constante, lue par les deux rendus et par le contrôle.
CADRE_LEGENDE = (60, 60, 460)
LARGEUR_LEGENDE_FAMILLES = 760  # légende qui porte les pastilles des familles
CADRE_NOTES = (2180, 60, 560)
TAILLE_LEGENDE = 12
TAILLE_NOTES = 11
HAUTEUR_CADRE_MIN = 200


def hauteur_cadre(lignes: int, taille: int) -> int:
    """Hauteur d'un cadre de `lignes` lignes : 200 au moins, multiple de 20."""
    utile = 24 + (lignes - 1) * (taille + 5) + 9
    return max(HAUTEUR_CADRE_MIN, -(-utile // GRILLE) * GRILLE)


def obstacles_fixes(
    lignes_legende: int = 0, lignes_notes: int = 0, largeur_legende: int = 0
) -> list[Rect]:
    """Cadres de legende et de notes d'une planche (SVG et `.drawio`)."""
    x, y, largeur = CADRE_LEGENDE
    largeur = largeur_legende or largeur
    cadres: list[Rect] = [
        (x, y, x + largeur, y + hauteur_cadre(lignes_legende, TAILLE_LEGENDE))
    ]
    x, y, largeur = CADRE_NOTES
    cadres.append((x, y, x + largeur, y + hauteur_cadre(lignes_notes, TAILLE_NOTES)))
    return cadres


# ---------------------------------------------------------------- pointes ---
# La pointe de flèche d'un lien du modèle physique, au bout de son tracé (côté
# de la table référencée). Une patte de MCD n'en a pas. Le SVG la dessine avec
# ces sommets ; le contrôle des étiquettes la compte parmi ses obstacles.
LONGUEUR_POINTE = 12
DEMI_POINTE = 5


def pointe(
    points: list[tuple[float, float]],
) -> tuple[tuple[float, float], tuple[float, float], tuple[float, float]]:
    """Sommets de la pointe : (aile, bout, aile), sur le dernier segment."""
    segments = [(a, b) for a, b in zip(points, points[1:], strict=False) if a != b]
    (xa, ya), (xb, yb) = segments[-1]
    if xa == xb:
        base = yb - (LONGUEUR_POINTE if yb > ya else -LONGUEUR_POINTE)
        return ((xb - DEMI_POINTE, base), (xb, yb), (xb + DEMI_POINTE, base))
    base = xb - (LONGUEUR_POINTE if xb > xa else -LONGUEUR_POINTE)
    return ((base, yb - DEMI_POINTE), (xb, yb), (base, yb + DEMI_POINTE))


def rects_pointes(boites: dict[str, Boite], liens: list[Lien]) -> dict[int, Rect]:
    """Rectangle englobant de la pointe de chaque lien qui en porte une."""
    rects: dict[int, Rect] = {}
    for i, lien in enumerate(liens):
        if lien.patte or lien.source not in boites or lien.cible not in boites:
            continue
        sommets = pointe(route(boites[lien.source], boites[lien.cible], lien))
        xs, ys = [p[0] for p in sommets], [p[1] for p in sommets]
        rects[i] = (min(xs), min(ys), max(xs), max(ys))
    return rects


def placer_etiquettes(
    boites: dict[str, Boite], liens: list[Lien], fixes: list[Rect] | None = None
) -> dict[int, tuple[float, float]]:
    """Centre de l'etiquette de chaque lien (indice dans `liens`).

    Premier candidat qui ne touche ni une boite, ni un cadre, ni une pointe de
    flèche, ni le trait d'un autre lien, ni une etiquette deja placee. A defaut,
    le milieu du plus long segment : le controle le signalera.
    """
    fixes = obstacles_fixes() if fixes is None else fixes
    routes = {
        i: route(boites[lien.source], boites[lien.cible], lien)
        for i, lien in enumerate(liens)
        if lien.source in boites and lien.cible in boites
    }
    rects_boites = [(b.x, b.y, b.x2, b.y2) for b in boites.values()]
    rects_boites += list(rects_pointes(boites, liens).values())
    places: dict[int, tuple[float, float]] = {}
    rects_places: list[Rect] = []
    for i, points in routes.items():
        texte = texte_etiquette(liens[i])
        if not texte:
            continue
        autres = [s for j, p in routes.items() if j != i for s in _segments(p)]
        choisi = None
        candidats = (
            _candidats_pres_cible(points, texte)
            if liens[i].patte
            else _candidats(points)
        )
        for c in candidats:
            r = rect_etiquette(c, texte)
            if any(
                _rects_se_touchent(r, o) for o in rects_boites + fixes + rects_places
            ):
                continue
            if any(_rect_touche_segment(r, s) for s in autres):
                continue
            choisi = c
            break
        places[i] = choisi or candidats[0]
        rects_places.append(rect_etiquette(places[i], texte))
    return places


def defauts_etiquettes(
    boites: dict[str, Boite],
    liens: list[Lien],
    places: dict[int, tuple[float, float]],
    fixes: list[Rect] | None = None,
) -> list[tuple[str, str]]:
    """Etiquettes qui en touchent une autre, ou une boite, un cadre, une pointe
    de flèche, un trait qu'elles ne nomment pas."""
    fixes = obstacles_fixes() if fixes is None else fixes
    routes = {
        i: route(boites[lien.source], boites[lien.cible], lien)
        for i, lien in enumerate(liens)
        if lien.source in boites and lien.cible in boites
    }
    rects = {i: rect_etiquette(c, texte_etiquette(liens[i])) for i, c in places.items()}
    nom = {i: f"{liens[i].source}->{liens[i].cible}" for i in rects}
    fleches = rects_pointes(boites, liens)
    defauts = []
    ordre = sorted(rects)
    for k, i in enumerate(ordre):
        for j in ordre[k + 1 :]:
            if _rects_se_touchent(rects[i], rects[j]):
                defauts.append((nom[i], f"etiquette {nom[j]}"))
        for cle, b in boites.items():
            if _rects_se_touchent(rects[i], (b.x, b.y, b.x2, b.y2)):
                defauts.append((nom[i], f"boite {cle}"))
        for f in fixes:
            if _rects_se_touchent(rects[i], f):
                defauts.append((nom[i], "cadre"))
        for j, fleche in fleches.items():
            if _rects_se_touchent(rects[i], fleche):
                defauts.append((nom[i], f"pointe {liens[j].source}->{liens[j].cible}"))
        for j, p in routes.items():
            if j != i and any(_rect_touche_segment(rects[i], s) for s in _segments(p)):
                defauts.append((nom[i], f"trait {nom[j]}"))
    return defauts


def verifier_disposition(
    boites: dict[str, Boite], liens: list[Lien], fixes: list[Rect] | None = None
) -> dict:
    """Controle les contraintes dures et rend un rapport exploitable."""
    valeurs = list(boites.values())
    hors_grille = [
        b.cle for b in valeurs if b.x % GRILLE or b.y % GRILLE or b.largeur % GRILLE
    ]
    chevauchements, gouttieres = [], []
    for i, a in enumerate(valeurs):
        for b in valeurs[i + 1 :]:
            if a.chevauche(b):
                chevauchements.append((a.cle, b.cle))
            elif a.chevauche(b, marge=GOUTTIERE_MIN):
                gouttieres.append((a.cle, b.cle))
    debordements = [
        b.cle for b in valeurs if b.x < 0 or b.y < 0 or b.x2 > PAGE_L or b.y2 > PAGE_H
    ]
    return {
        "hors_grille": hors_grille,
        "chevauchements": chevauchements,
        "gouttieres_insuffisantes": gouttieres,
        "debordements": debordements,
        "croisements": compter_croisements(boites, liens),
        "traversees": liens_traversant_une_boite(boites, liens),
        "etiquettes": defauts_etiquettes(
            boites, liens, placer_etiquettes(boites, liens, fixes), fixes
        ),
    }
