"""Le registre des images (`ghcr.io`, 0.6.0) : construire pour lui, relire, publier,
tirer — une version, une construction, tenue par le registre.

LE WORKFLOW `images` (sur le push d'une étiquette) joue, dans l'ordre :
`construire --registre`, `relire`, `publier`. Le poste et le serveur jouent `tirer`,
puis `deployer`. Aucun workflow ne déploie.

- **`construire --registre`** : pour chaque image de l'étiquette, l'empreinte des
  sources (`sources.py`) et la version au registre. Présente : l'image est tirée par
  son empreinte, et l'empreinte des sources qu'elle porte (étiquette d'image
  `livraison.empreinte_sources`) doit être celle de l'étiquette — sinon refus, « montez
  la version », **avant toute construction**. Absente (ou refusée au jeton du workflow,
  qui ne lit pas un paquet qui n'existe pas encore) : construite par les recettes
  d'`images.py`. Une erreur du registre n'est jamais « absente ».
- **`relire`** : les images construites à l'étiquette (`relecture.py`) ; une image sans
  constat non admis est notée « relue ». `--image <réf>` relit une image locale
  nommée, pour le geste du mainteneur (README du 15).
- **`publier`** : seulement des images construites ET relues — toutes, avant la
  première poussée. `monitorage-sonde` d'abord. Avant chaque poussée, la version est
  relue au registre : présente, refus (**jamais de réécriture**). Après chaque
  poussée, l'empreinte rendue est relue, puis la **garde de visibilité** : une lecture
  sans identifiant (configuration Docker vide) doit être refusée ; lisible, le paquet
  est public — rouge, rien d'autre n'est poussé.
- **`tirer [--amorcer]`** : l'empreinte D de chaque image est lue au registre, l'image
  tirée par `…@D`, son empreinte des sources comparée à celle de l'étiquette.
  L'égalité locale = registre se lit par le même démon : l'identifiant de
  `<nom>:<version>` contre celui de `…@D`. Égales : inchangée ; locale absente :
  étiquetée ; différentes : refus avant toute réécriture — sauf `--amorcer`, une fois
  (l'ancienne image gardée sous `<version>-avant-registre`, réécriture notée avec
  l'ancienne empreinte ; un second amorçage est refusé).

`livrer` ne lit, n'affiche et n'écrit aucun jeton : il emploie la connexion que le
mainteneur a ouverte (`docker login ghcr.io`) ; refusé ou injoignable, code 20 et le
geste à faire.
"""

from __future__ import annotations

import re
import tempfile
from collections.abc import Callable
from dataclasses import dataclass

from livraison import depot, images, relecture, sources
from livraison.codes import Arret, Code
from livraison.depot import Etiquette
from livraison.images import Construite, Image
from livraison.outils import Commande, Outils, json_objet

DEPOT_IMAGES = "ghcr.io/themaxfly"
#: Le workflow qui publie : une étiquette qui le porte exige des images du registre.
WORKFLOW_IMAGES = ".github/workflows/images.yml"
PREMIERE = "monitorage-sonde"
SUFFIXE_GARDE = "-avant-registre"
EMPREINTE = re.compile(r"sha256:[0-9a-f]{64}")
REFUS = re.compile(r"\b40[13]\b|denied|unauthorized|forbidden", re.IGNORECASE)
PRESENTE, ABSENTE, REFUSEE, ERREUR = "présente", "absente", "refusée", "erreur"
GESTE_CONNEXION = (
    "jouez `docker login ghcr.io` (geste du mainteneur, 15_livraison/README.md)"
)
GESTE_SECOURS = 'secours : `transferer.sh images`, puis `deployer --secours "<motif>"`'

DossierVide = Callable[[], tempfile.TemporaryDirectory[str]]


def dossier_vide() -> tempfile.TemporaryDirectory[str]:
    return tempfile.TemporaryDirectory(prefix="livrer_anonyme_")


@dataclass(frozen=True)
class Lecture:
    """Une version lue au registre : présente (et son empreinte), absente, refusée
    (demande de jeton refusée), ou en erreur."""

    etat: str
    empreinte: str = ""
    detail: str = ""


def ref_registre(image: Image) -> str:
    return f"{DEPOT_IMAGES}/{image.recette.nom}:{image.version}"


def ref_empreinte(image: Image, empreinte: str) -> str:
    return f"{DEPOT_IMAGES}/{image.recette.nom}@{empreinte}"


def garde(image: Image) -> str:
    return f"{image.ref}{SUFFIXE_GARDE}"


def derniere_ligne(texte: str) -> str:
    lignes = [ligne.strip() for ligne in texte.splitlines() if ligne.strip()]
    return lignes[-1][:200] if lignes else "sans message"


def lire(o: Outils, ref: str, *, configuration: str | None = None) -> Lecture:
    """La version au registre ; `configuration` : un dossier de configuration de
    Docker (vide : une lecture sans identifiant)."""
    s = o.lanceur(
        Commande(
            f"registre.lire.{ref}" + (".anonyme" if configuration else ""),
            (
                "docker",
                "buildx",
                "imagetools",
                "inspect",
                ref,
                "--format",
                "{{json .Manifest}}",
            ),
            dossier=o.racine,
            env={"DOCKER_CONFIG": configuration} if configuration else {},
        )
    )
    if s.code == 0:
        lu = json_objet(s.stdout).get("digest")
        if isinstance(lu, str) and EMPREINTE.fullmatch(lu):
            return Lecture(PRESENTE, lu)
        return Lecture(ERREUR, detail="réponse sans empreinte")
    message = s.stderr.strip() or s.stdout.strip()
    detail = derniere_ligne(message)
    if any(ligne.rstrip().endswith(": not found") for ligne in message.splitlines()):
        return Lecture(ABSENTE, detail=detail)
    if REFUS.search(message):
        return Lecture(REFUSEE, detail=detail)
    return Lecture(ERREUR, detail=detail)


def tirer_ref(o: Outils, ref: str) -> None:
    s = o.lanceur(
        Commande(f"docker.pull.{ref}", ("docker", "pull", ref), dossier=o.racine)
    )
    if s.code != 0:
        raise Arret(
            Code.PREREQUIS,
            f"{ref} : tirage en échec — {GESTE_CONNEXION} ; {GESTE_SECOURS}",
            s.stderr,
        )


def sources_portees(o: Outils, ref: str) -> str | None:
    """L'empreinte des sources que porte une image locale (étiquette d'image)."""
    s = o.lanceur(
        Commande(
            f"docker.etiquettes.{ref}",
            ("docker", "image", "inspect", "--format", "{{json .Config.Labels}}", ref),
            dossier=o.racine,
        )
    )
    lu = (
        json_objet(s.stdout.strip()).get(sources.ETIQUETTE_IMAGE)
        if s.code == 0
        else None
    )
    return lu if isinstance(lu, str) else None


def sources_de(o: Outils, reference: str, image: Image) -> str:
    r = image.recette
    return sources.empreinte_sources(
        o, reference, r.dockerfile, r.contexte, r.cible_build
    ).empreinte


def docker_tag(o: Outils, source: str, cible: str) -> None:
    s = o.lanceur(
        Commande(
            f"docker.tag.{cible}", ("docker", "tag", source, cible), dossier=o.racine
        )
    )
    if s.code != 0:
        raise Arret(Code.PREREQUIS, f"étiquette {cible} non posée", s.stderr)


def tableau(faites: list[Construite]) -> list[str]:
    """Le résumé : par image, nom, version, empreinte au registre, empreinte des
    sources, statut."""
    t = [
        "| Image | Version | Empreinte au registre | Empreinte des sources | Statut |",
        "|---|---|---|---|---|",
    ]
    t += [
        f"| `{c.image.recette.nom}` | {c.image.version} | `{c.registre or '—'}` |"
        f" `{c.sources or '—'}` | {c.statut} |"
        for c in faites
    ]
    return t


# --- Le workflow : construire, relire, publier ------------------------------------


def construire(o: Outils, etiquette: Etiquette) -> list[Construite]:
    """`construire --registre` : la version présente au registre vérifiée sur ses
    sources (refus avant toute construction), l'absente construite."""
    liste = images.images_de(o, etiquette.nom)
    lus: list[tuple[Image, str, Lecture]] = []
    for image in liste:
        empreinte_sources = sources_de(o, etiquette.nom, image)
        lu = lire(o, ref_registre(image))
        if lu.etat == ERREUR:
            raise Arret(
                Code.PREREQUIS,
                f"registre injoignable pour {ref_registre(image)} : {lu.detail}",
            )
        lus.append((image, empreinte_sources, lu))
    deja: dict[str, Construite] = {}
    for image, empreinte_sources, lu in lus:
        if lu.etat != PRESENTE:
            continue
        ref = ref_empreinte(image, lu.empreinte)
        tirer_ref(o, ref)
        portee = sources_portees(o, ref)
        if portee != empreinte_sources:
            raise Arret(
                Code.PREREQUIS,
                f"sources changées sans montée de version : montez la version de"
                f" {image.recette.module} ({ref_registre(image)} porte"
                f" {portee or 'aucune empreinte des sources'}, les sources de"
                f" {etiquette.nom} donnent {empreinte_sources})",
            )
        deja[image.ref] = Construite(
            image, lu.empreinte, "déjà au registre", empreinte_sources, lu.empreinte
        )
    neuves = [(i, s) for i, s, lu in lus if lu.etat != PRESENTE]
    faites = images.construire(
        o,
        [i for i, _ in neuves],
        etiquettes={
            i.ref: images.etiquettes_oci(i, etiquette.commit, s) for i, s in neuves
        },
    )
    par_ref = deja | {f.image.ref: f for f in faites}
    return [par_ref[i.ref] for i in liste]


def relire(
    o: Outils,
    etiquette: Etiquette,
    temporaire: relecture.DossierTemporaire = relecture.dossier_temporaire,
) -> list[relecture.Relue]:
    """Les images construites à l'étiquette, relues ; « relue » notée pour celles sans
    constat non admis ; refus (code 90) s'il en reste un."""
    notes = images.lire_notes(o, etiquette.nom)
    refs = [ref for ref, n in notes.items() if n.get("statut") == "construite"]
    if not refs:
        o.afficher(f"Aucune image construite à {etiquette.nom} : rien à relire.")
        return []
    texte = depot.fichier_a(o, etiquette.nom, relecture.FICHIER_ADMISES) or ""
    admises = relecture.admises_de(texte)
    relues = [
        relecture.trier(ref, relecture.relire_image(o, ref, temporaire), admises)
        for ref in refs
    ]
    o.afficher(f"Relecture à l'étiquette {etiquette.nom} :")
    for ligne in relecture.rendu(relues, admises):
        o.afficher(ligne)
    for r in relues:
        notes[r.ref]["relue"] = not r.refuses
    images.ecrire_notes(o, etiquette.nom, notes)
    relecture.exiger_relues(relues)
    return relues


def relire_une(
    o: Outils,
    ref: str,
    temporaire: relecture.DossierTemporaire = relecture.dossier_temporaire,
) -> relecture.Relue:
    """Une image locale nommée, relue avec la liste de `HEAD` (le geste du mainteneur
    quand une empreinte nouvelle arrête la publication)."""
    admises = relecture.admises_de(
        depot.fichier_a(o, "HEAD", relecture.FICHIER_ADMISES) or ""
    )
    relue = relecture.trier(ref, relecture.relire_image(o, ref, temporaire), admises)
    for ligne in relecture.rendu([relue], admises):
        o.afficher(ligne)
    relecture.exiger_relues([relue])
    return relue


def garde_de_visibilite(o: Outils, ref: str, vide: DossierVide) -> None:
    """Une lecture sans identifiant doit être refusée : sinon le paquet est public."""
    with vide() as dossier:
        lu = lire(o, ref, configuration=dossier)
    if lu.etat == PRESENTE:
        raise Arret(
            Code.INTERNE,
            f"{ref} est lisible sans identifiant : le paquet est public — rien"
            " d'autre n'est poussé, le mainteneur décide (§ 7)",
        )
    if lu.etat != REFUSEE:
        raise Arret(
            Code.INTERNE,
            f"visibilité de {ref} non établie ({lu.etat} : {lu.detail}) — rien"
            " d'autre n'est poussé",
        )


def publier(
    o: Outils, etiquette: Etiquette, vide: DossierVide = dossier_vide
) -> list[Construite]:
    """Les images construites et relues, poussées une à une, la sonde d'abord ; jamais
    une version présente au registre."""
    liste = images.images_de(o, etiquette.nom)
    notes = images.lire_notes(o, etiquette.nom)
    a_publier = [i for i in liste if notes.get(i.ref, {}).get("statut") == "construite"]
    non_relues = [i.ref for i in a_publier if notes[i.ref].get("relue") is not True]
    if non_relues:
        raise Arret(
            Code.INTERNE,
            f"publication refusée : {', '.join(non_relues)} non relue(s) — rien n'est"
            " publié",
        )
    for image in sorted(a_publier, key=lambda i: i.recette.nom != PREMIERE):
        ref = ref_registre(image)
        avant = lire(o, ref)
        if avant.etat == PRESENTE:
            raise Arret(
                Code.PREREQUIS,
                f"{ref} est déjà au registre : une version au registre ne se réécrit"
                " jamais",
            )
        if avant.etat == ERREUR:
            raise Arret(
                Code.PREREQUIS, f"registre injoignable pour {ref} : {avant.detail}"
            )
        docker_tag(o, image.ref, ref)
        s = o.lanceur(
            Commande(f"docker.push.{ref}", ("docker", "push", ref), dossier=o.racine)
        )
        if s.code != 0:
            raise Arret(Code.PREREQUIS, f"poussée de {ref} en échec", s.stderr)
        apres = lire(o, ref)
        if apres.etat != PRESENTE:
            raise Arret(
                Code.INTERNE, f"{ref} poussée, mais illisible ensuite ({apres.etat})"
            )
        notes[image.ref].update(registre=apres.empreinte, statut="publiée")
        images.ecrire_notes(o, etiquette.nom, notes)
        garde_de_visibilite(o, ref, vide)
    faites = images.construites_notees(liste, notes)
    o.afficher(f"Publication à l'étiquette {etiquette.nom} ({etiquette.commit[:12]}) :")
    for ligne in tableau(faites):
        o.afficher(ligne)
    return faites


# --- Le poste et le serveur : tirer -----------------------------------------------


@dataclass(frozen=True)
class Tiree:
    image: Image
    registre: str
    identifiant: str
    locale: str | None
    sources: str


def lire_et_tirer(o: Outils, etiquette: Etiquette, image: Image) -> Tiree:
    ref = ref_registre(image)
    lu = lire(o, ref)
    if lu.etat == ABSENTE:
        raise Arret(
            Code.PREREQUIS,
            f"{ref} absente du registre : le workflow `images` n'a pas publié"
            f" {etiquette.nom}",
        )
    if lu.etat == REFUSEE:
        raise Arret(Code.PREREQUIS, f"registre refusé pour {ref} : {GESTE_CONNEXION}")
    if lu.etat == ERREUR:
        raise Arret(
            Code.PREREQUIS,
            f"registre injoignable pour {ref} ({lu.detail}) — {GESTE_SECOURS}",
        )
    par_empreinte = ref_empreinte(image, lu.empreinte)
    tirer_ref(o, par_empreinte)
    identifiant = images.empreinte(o, par_empreinte)
    if identifiant is None:
        raise Arret(Code.PREREQUIS, f"{par_empreinte} tirée, mais introuvable ensuite")
    attendues = sources_de(o, etiquette.nom, image)
    portee = sources_portees(o, par_empreinte)
    if portee != attendues:
        raise Arret(
            Code.PREREQUIS,
            f"{par_empreinte} porte {portee or 'aucune empreinte des sources'}, les"
            f" sources de {etiquette.nom} donnent {attendues} : image refusée",
        )
    return Tiree(
        image, lu.empreinte, identifiant, images.empreinte(o, image.ref), attendues
    )


def tirer(
    o: Outils, etiquette: Etiquette, *, amorcer: bool = False
) -> list[Construite]:
    """Les images de l'étiquette, tirées du registre par empreinte ; refus avant toute
    réécriture d'une image locale différente, sauf l'amorçage unique."""
    tirees = [
        lire_et_tirer(o, etiquette, i) for i in images.images_de(o, etiquette.nom)
    ]
    conflits = [t for t in tirees if t.locale is not None and t.locale != t.identifiant]
    if conflits and not amorcer:
        raise Arret(
            Code.PREREQUIS,
            "refus avant toute réécriture : "
            + " ; ".join(
                f"{t.image.ref} locale ({str(t.locale)[:19]}…) n'est pas celle du"
                f" registre ({t.registre[:19]}…)"
                for t in conflits
            )
            + " — `AMORCER=1`, une seule fois par hôte (l'ancienne image gardée)",
        )
    deja = [garde(t.image) for t in conflits if images.empreinte(o, garde(t.image))]
    if deja:
        raise Arret(
            Code.PREREQUIS,
            f"second amorçage refusé : {', '.join(deja)} existe déjà — l'amorçage ne"
            " se joue qu'une fois",
        )
    faites: list[Construite] = []
    for t in tirees:
        par_empreinte = ref_empreinte(t.image, t.registre)
        if t.locale == t.identifiant:
            statut = "inchangée"
        elif t.locale is None:
            docker_tag(o, par_empreinte, t.image.ref)
            statut = "tirée"
        else:
            docker_tag(o, t.image.ref, garde(t.image))
            docker_tag(o, par_empreinte, t.image.ref)
            statut = (
                f"amorcée (ancienne empreinte {t.locale}, gardée sous {garde(t.image)})"
            )
        faites.append(Construite(t.image, t.identifiant, statut, t.sources, t.registre))
    images.noter_construction(o, etiquette.nom, faites)
    o.afficher(f"Tirage à l'étiquette {etiquette.nom} ({etiquette.commit[:12]}) :")
    for ligne in tableau(faites):
        o.afficher(ligne)
    return faites


# --- Le déploiement : la provenance exigée ----------------------------------------


def exiger_provenance(
    o: Outils, etiquette: str, presentes: list[Construite], secours: str | None
) -> str | None:
    """À une étiquette qui porte le workflow `images`, chaque image locale doit être
    celle que `tirer` a notée depuis le registre. Sinon refus, sauf la dérogation de
    secours, rendue pour le journal. Les étiquettes d'avant sont exemptes."""
    if depot.fichier_a(o, etiquette, WORKFLOW_IMAGES) is None:
        return None
    notes = images.lire_notes(o, etiquette)
    hors = [
        c.image.ref
        for c in presentes
        if not notes.get(c.image.ref, {}).get("registre")
        or notes[c.image.ref].get("empreinte") != c.empreinte
    ]
    if not hors:
        return None
    if secours and secours.strip():
        return (
            f"Dérogation de secours : {', '.join(hors)} hors du registre (motif :"
            f" {secours.strip()})."
        )
    raise Arret(
        Code.PREREQUIS,
        f"images hors du registre à {etiquette} : {', '.join(hors)} — lancez `livrer"
        f" tirer` ; si le registre ne répond pas, {GESTE_SECOURS}",
    )
