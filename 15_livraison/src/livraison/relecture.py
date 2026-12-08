"""`livrer relire` : chaque image construite, relue avant toute publication (0.6.0).

COUCHE PAR COUCHE. L'image est écrite par `docker save` dans un fichier temporaire
**local** (jamais un transfert), puis chaque couche est lue une à une, comme archive :

- le NOM de chaque entrée, effacements compris (`.wh.<nom>`), contre les noms
  interdits : `.env`, `.env.*`, `.pgpass*`, `id_rsa`, `id_dsa`, `id_ecdsa`,
  `id_ed25519` ;
- le CONTENU de chaque fichier, écrit dans un dossier temporaire, puis parcouru par
  `grep -r` avec les motifs **des hooks eux-mêmes** (`.githooks/cles-fournisseurs` :
  valeurs du poste quand elles existent, chaînes d'aspect ; `.githooks/pre-push` :
  mentions, lues comme le fait `controler-texte`), plus l'en-tête d'une clé privée.

Un fichier ajouté puis effacé par une couche suivante est relu dans la couche qui
l'ajoute. La configuration de l'image (variables, étiquettes, commande) et l'historique
des couches sont dans l'archive (JSON) : relus de même.

LIMITE : une archive contenue dans une couche (`.gz`, `.whl`, `.zip`) n'est pas ouverte.

LE TEXTE TROUVÉ NE SORT JAMAIS DU PROGRAMME. Pour une chaîne d'aspect ou une mention,
le programme rend l'empreinte SHA-256 du **texte exact** — la correspondance du motif,
étendue aux caractères visibles qui la touchent, octet pour octet —, calculée dans le
shell ; pour une valeur du poste ou un en-tête de clé, le seul fichier. Un constat
s'affiche par son image, son lieu, sa nature et cette empreinte : le dépôt et les
journaux de ses exécutions sont publics.

LA LISTE DES CONSTATS ADMIS (`15_livraison/relecture_admises.tsv`, lue à la référence
relue) : les motifs des hooks sont faits pour le texte du projet, et des bibliothèques
tierces portent des exemples de documentation et des noms de contributeurs qui leur
ressemblent. Une ligne admet un constat sur trois critères ensemble : le chemin dans
l'image (un motif qui nomme un paquet de `site-packages`), la nature
(`aspect:<VARIABLE>` ou `mention`), l'empreinte du texte exact. Ne s'admettent jamais :
un nom interdit, un en-tête de clé privée, une valeur du poste, une erreur, la
configuration et l'historique. Un constat non admis : code 90, rien n'est publié, et
l'image n'est pas notée « relue ».
"""

from __future__ import annotations

import fnmatch
import posixpath
import re
import shutil
import tarfile
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Literal

from livraison.codes import Arret, Code
from livraison.outils import Commande, Outils

NOMS_INTERDITS = re.compile(
    r"^(\.env|\.env\..+|\.pgpass.*|id_(rsa|dsa|ecdsa|ed25519))$"
)
EFFACEMENT = ".wh."
FICHIER_ADMISES = "15_livraison/relecture_admises.tsv"
#: Les seules natures qu'une ligne de la liste peut admettre.
NATURES_ADMISSIBLES = frozenset({"aspect", "mention"})
NATURE_ADMISE = re.compile(r"aspect:[A-Z][A-Z0-9_]*|mention")
EMPREINTE_TEXTE = re.compile(r"sha256:[0-9a-f]{64}")
#: Le chemin d'une ligne nomme un paquet de `site-packages`, jusqu'à son dossier :
#: jamais tout `site-packages`, jamais l'image.
MOTIF_DE_PAQUET = re.compile(r"(?:.*/)?site-packages/(?P<paquet>[^/]+)/.+")
NOM_DE_PAQUET = re.compile(r"[A-Za-z0-9_]+(?:-(?:[0-9][A-Za-z0-9.+_]*|\*)\.dist-info)?")
#: Le parcours par les motifs des hooks, sur le dossier des contenus (`$1`). Une ligne
#: par constat : « nature<TAB>libellé<TAB>chemin<TAB>empreinte du texte » (`-` sans
#: texte) ; « erreur » si grep échoue. Le texte trouvé ne quitte jamais le programme.
PROGRAMME = r"""
set -uo pipefail
dossier=$1
liste="$dossier.liste"
statut=0
. .githooks/cles-fournisseurs
eval "$(grep -E '^(MOTS|SIGNATURES)=' .githooks/pre-push)"
if [ -z "${MOTS:-}" ] || [ -z "${SIGNATURES:-}" ]; then
    printf 'erreur\tmotifs absents de .githooks/pre-push\t-\t-\n'
    exit 3
fi
jeton() { # <motif> : étendu aux caractères visibles qui touchent sa correspondance
    printf '[[:graph:]]*(%s)[[:graph:]]*' "$1"
}
trouver() { # <fichiers|textes> <nature> <libellé> <options de grep…>
    local mode=$1 nature=$2 libelle=$3 rc f t e
    shift 3
    if [ "$mode" = fichiers ]; then
        grep -rlZa "$@" -- "$dossier" >"$liste"
    else
        grep -rHoaZ "$@" -- "$dossier" >"$liste"
    fi
    rc=$?
    if [ "$rc" -gt 1 ]; then
        printf 'erreur\tgrep en échec (%s) : %s\t-\t-\n' "$rc" "$libelle"
        statut=3
        return
    fi
    if [ "$mode" = fichiers ]; then
        while IFS= read -r -d '' f; do
            printf '%s\t%s\t%s\t-\n' "$nature" "$libelle" "${f#"$dossier"/}"
        done <"$liste"
        return
    fi
    while IFS= read -r -d '' f && IFS= read -r t; do
        e=$(printf '%s' "$t" | sha256sum)
        printf '%s\t%s\t%s\tsha256:%s\n' "$nature" "$libelle" "${f#"$dossier"/}" \
            "${e%% *}"
    done <"$liste"
}
for variable in "${CLES_VARIABLES[@]}"; do
    libelle="${CLES_NATURE[$variable]:-clé} ${CLES_FOURNISSEUR[$variable]}"
    if [ -n "${CLES_VALEURS[$variable]}" ]; then
        trouver fichiers "valeur:$variable" "$libelle du poste en clair" -F \
            -f <(printf '%s\n' "${CLES_VALEURS[$variable]}")
    fi
    trouver textes "aspect:$variable" "chaîne d'aspect $libelle" -E \
        -e "$(jeton "${CLES_ASPECT[$variable]}")"
done
trouver textes mention "mention d'un assistant ou d'un co-auteur" -i -E \
    -e "$(jeton "$MOTS|$SIGNATURES")"
trouver fichiers cle "en-tête de clé privée" -F -e "PRIVATE KEY-----"
rm -f "$liste"
exit "$statut"
"""

DossierTemporaire = Callable[[], tempfile.TemporaryDirectory[str]]
#: Une couche se lit en flux, compressée ou non.
ModeCouche = Literal["r|gz", "r|"]


def dossier_temporaire() -> tempfile.TemporaryDirectory[str]:
    return tempfile.TemporaryDirectory(prefix="livrer_relire_")


@dataclass(frozen=True)
class Constat:
    """Ce que la relecture a trouvé : sa nature, où, et l'empreinte du texte exact —
    jamais le texte."""

    #: nom, cle, valeur:<VARIABLE>, aspect:<VARIABLE>, mention, erreur
    nature: str
    libelle: str
    lieu: str
    #: Le chemin dans l'image, sans « / » de tête ; vide hors d'une couche
    #: (configuration, manifestes, historique) et pour un nom ou une erreur.
    chemin: str = ""
    #: `sha256:…` du texte exact (aspect, mention) ; vide sinon.
    empreinte: str = ""

    @property
    def genre(self) -> str:
        return self.nature.partition(":")[0]


@dataclass(frozen=True)
class Admise:
    """Une ligne de la liste des constats admis."""

    ligne: int
    motif: str
    nature: str
    empreinte: str
    raison: str


@dataclass(frozen=True)
class Relue:
    """Une image relue : ses constats admis (avec leur ligne), et les autres."""

    ref: str
    admis: tuple[tuple[Constat, Admise], ...]
    refuses: tuple[Constat, ...]


def nature_de(tete: bytes) -> str:
    """La nature d'une entrée de l'archive, à ses premiers octets."""
    if tete[:2] == b"\x1f\x8b":
        return "gzip"
    if tete[:4] == b"\x28\xb5\x2f\xfd":
        return "zstd"
    if tete[257:262] == b"ustar" or (len(tete) == 512 and not tete.strip(b"\0")):
        return "tar"
    if not tete.strip() or tete.lstrip()[:1] in (b"{", b"["):
        return "json"
    return "inconnue"


def chemin_sur(nom: str) -> Path:
    """Un chemin d'archive, rendu relatif et sans remontée."""
    parties = [p for p in nom.split("/") if p not in ("", ".", "..")]
    return Path(*parties) if parties else Path("_")


def nom_interdit(nom: str) -> str | None:
    """Le libellé du constat si le nom est interdit (effacement compris)."""
    base = posixpath.basename(nom.rstrip("/"))
    efface = base.startswith(EFFACEMENT)
    if NOMS_INTERDITS.match(base.removeprefix(EFFACEMENT)):
        return "fichier interdit par son nom" + (" (effacé ensuite)" if efface else "")
    return None


def lire_couche(
    fichier: IO[bytes], mode: ModeCouche, dossier: Path, lieu: str
) -> list[Constat]:
    """Les noms d'une couche contrôlés, ses fichiers écrits sous `dossier`."""
    constats: list[Constat] = []
    try:
        with tarfile.open(fileobj=fichier, mode=mode) as couche:
            for m in couche:
                libelle = nom_interdit(m.name)
                if libelle is not None:
                    constats.append(Constat("nom", libelle, f"{lieu} : /{m.name}"))
                source = couche.extractfile(m) if m.isfile() else None
                if source is None:
                    continue
                cible = dossier / chemin_sur(m.name)
                cible.parent.mkdir(parents=True, exist_ok=True)
                with cible.open("wb") as sortie:
                    shutil.copyfileobj(source, sortie)
    except (tarfile.TarError, OSError, EOFError) as exc:
        constats.append(
            Constat("erreur", f"couche illisible ({type(exc).__name__})", lieu)
        )
    return constats


def lire_archive(archive: Path, dossier: Path) -> list[Constat]:
    """L'archive de `docker save` : chaque couche lue (`couches/NN_<blob>/…`), chaque
    autre entrée (JSON : index, manifestes, configuration, historique) copiée
    (`meta/…`) pour le parcours ; rend les constats de noms et de lecture."""
    constats: list[Constat] = []
    n = 0
    with tarfile.open(archive, "r:") as externe:
        for m in externe:
            source = externe.extractfile(m) if m.isfile() else None
            if source is None:
                continue
            tete = source.read(512)
            source.seek(0)
            nature = nature_de(tete)
            if nature in ("gzip", "tar"):
                n += 1
                blob = posixpath.basename(m.name)[:12]
                mode: ModeCouche = "r|gz" if nature == "gzip" else "r|"
                constats += lire_couche(
                    source,
                    mode,
                    dossier / "couches" / f"{n:02d}_{blob}",
                    f"couche {n:02d} ({blob})",
                )
            elif nature == "json":
                cible = dossier / "meta" / chemin_sur(m.name)
                cible.parent.mkdir(parents=True, exist_ok=True)
                with cible.open("wb") as sortie:
                    shutil.copyfileobj(source, sortie)
            else:
                constats.append(
                    Constat("erreur", f"entrée illisible ({nature})", m.name)
                )
    return constats


def constat_lu(ligne: str) -> Constat:
    """Une ligne du parcours : `couches/03_ab12…/usr/x` devient le lieu `couche 03
    (ab12…) : /usr/x` et le chemin `usr/x` ; `meta/…`, la configuration (sans chemin :
    jamais admise) ; une ligne d'une autre forme, une erreur."""
    champs = ligne.split("\t")
    if len(champs) != 4:
        return Constat("erreur", "ligne du parcours illisible", "-")
    nature, libelle, chemin, empreinte = champs
    empreinte = empreinte if EMPREINTE_TEXTE.fullmatch(empreinte) else ""
    tete, _, reste = chemin.partition("/")
    if tete == "couches":
        couche, _, dedans = reste.partition("/")
        numero, _, blob = couche.partition("_")
        lieu = f"couche {numero} ({blob}) : /{dedans}"
        return Constat(nature, libelle, lieu, dedans, empreinte)
    if tete == "meta":
        lieu = f"configuration et manifestes : {reste}"
        return Constat(nature, libelle, lieu, "", empreinte)
    return Constat(nature, libelle, chemin, "", empreinte)


def constats_du_parcours(sortie: str) -> list[Constat]:
    return [constat_lu(ligne) for ligne in sortie.splitlines() if ligne]


def relire_image(
    o: Outils, ref: str, temporaire: DossierTemporaire = dossier_temporaire
) -> list[Constat]:
    """Les constats de la relecture d'une image (vide : rien trouvé)."""
    with temporaire() as tmp:
        archive = Path(tmp) / "image.tar"
        s = o.lanceur(
            Commande(
                f"docker.save.{ref}",
                ("docker", "save", "-o", str(archive), ref),
                dossier=o.racine,
            )
        )
        if s.code != 0:
            raise Arret(
                Code.PREREQUIS,
                f"relecture de {ref} impossible : l'archive ne s'écrit pas",
                s.stderr,
            )
        contenu = Path(tmp) / "contenu"
        constats = lire_archive(archive, contenu)
        archive.unlink()
        contenu.mkdir(exist_ok=True)
        p = o.lanceur(
            Commande(
                "hook.relecture",
                ("bash", "-c", PROGRAMME, "relire", str(contenu)),
                dossier=o.racine,
            )
        )
        constats += constats_du_parcours(p.stdout)
        if p.code != 0 and not any(c.genre == "erreur" for c in constats):
            constats.append(
                Constat("erreur", f"parcours par les motifs en échec ({p.code})", ref)
            )
    return constats


def refus_de_liste(ligne: int, motif: str) -> Arret:
    return Arret(
        Code.PREREQUIS,
        f"{FICHIER_ADMISES}, ligne {ligne} : {motif} — la liste se corrige par une"
        " demande de fusion",
    )


def admises_de(texte: str) -> list[Admise]:
    """Les lignes de la liste ; refus de la liste entière à la première ligne
    invalide. Une ligne : chemin, nature, empreinte du texte exact, raison (TAB)."""
    admises: list[Admise] = []
    for n, ligne in enumerate(texte.splitlines(), start=1):
        if not ligne.strip() or ligne.lstrip().startswith("#"):
            continue
        champs = ligne.split("\t")
        if len(champs) != 4 or not all(c.strip() for c in champs):
            raise refus_de_liste(
                n,
                "quatre champs non vides attendus (chemin, nature, empreinte, raison)",
            )
        motif, nature, empreinte, raison = champs
        m = MOTIF_DE_PAQUET.fullmatch(motif)
        if m is None or not NOM_DE_PAQUET.fullmatch(m["paquet"]):
            raise refus_de_liste(
                n,
                f"le chemin {motif!r} ne nomme pas un paquet de site-packages, jusqu'à"
                " son dossier",
            )
        if not NATURE_ADMISE.fullmatch(nature):
            raise refus_de_liste(
                n,
                f"nature {nature!r} jamais admise (seules : aspect:<VARIABLE>,"
                " mention)",
            )
        if not EMPREINTE_TEXTE.fullmatch(empreinte):
            raise refus_de_liste(n, "empreinte du texte attendue : sha256:<64 hex>")
        admises.append(Admise(n, motif, nature, empreinte, raison.strip()))
    return admises


def admise_pour(c: Constat, admises: list[Admise]) -> Admise | None:
    """La ligne qui admet ce constat : même nature, même empreinte du texte exact,
    chemin couvert par le motif. Jamais un nom, une clé, une valeur du poste, une
    erreur, ni un constat hors d'une couche (configuration, historique)."""
    if c.genre not in NATURES_ADMISSIBLES or not c.chemin:
        return None
    for a in admises:
        if (
            a.nature == c.nature
            and a.empreinte == c.empreinte
            and fnmatch.fnmatchcase(c.chemin, a.motif)
        ):
            return a
    return None


def trier(ref: str, constats: list[Constat], admises: list[Admise]) -> Relue:
    admis: list[tuple[Constat, Admise]] = []
    refuses: list[Constat] = []
    for c in constats:
        a = admise_pour(c, admises)
        if a is None:
            refuses.append(c)
        else:
            admis.append((c, a))
    return Relue(ref, tuple(admis), tuple(refuses))


def cellule(texte: str) -> str:
    return texte.replace("|", "\\|")


def rendu(relues: list[Relue], admises: list[Admise]) -> list[str]:
    """Le compte rendu (Markdown) : par image, les constats admis et les autres ; par
    ligne de la liste, ce qu'elle admet (une ligne qui n'admet rien est signalée,
    sans refus) ; chaque constat non admis par son image, son lieu, sa nature et
    l'empreinte de son texte — jamais le texte."""
    sortie = ["| Image | Constats admis | Constats non admis |", "|---|---|---|"]
    sortie += [f"| `{r.ref}` | {len(r.admis)} | {len(r.refuses)} |" for r in relues]
    if admises:
        sortie += [
            "",
            f"Lignes de `{FICHIER_ADMISES}` :",
            "",
            "| Ligne | Chemin | Nature | Constats admis |",
            "|---|---|---|---|",
        ]
        for a in admises:
            n = sum(1 for r in relues for _, b in r.admis if b.ligne == a.ligne)
            compte = str(n) if n else "0 — ne sert plus dans les images relues ici"
            sortie.append(
                f"| {a.ligne} | `{cellule(a.motif)}` | {a.nature} | {compte} |"
            )
    refuses = [(r.ref, c) for r in relues for c in r.refuses]
    if refuses:
        sortie += ["", "Constats non admis (image, lieu, nature, empreinte) :", ""]
        sortie += [
            f"- `{ref}` — {cellule(c.lieu)} — {c.nature} ({c.libelle}) —"
            f" {c.empreinte or 'sans texte'}"
            for ref, c in refuses
        ]
    return sortie


def exiger_relues(relues: list[Relue]) -> None:
    n = sum(len(r.refuses) for r in relues)
    if n:
        raise Arret(
            Code.INTERNE,
            f"relecture : {n} constat(s) non admis — rien n'est publié"
            " (15_livraison/README.md, « Quand la relecture arrête la publication »)",
        )
