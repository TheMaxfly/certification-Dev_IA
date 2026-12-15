"""La relecture des images (0.6.0) : couche par couche, par les motifs des hooks, et la
liste versionnée des constats admis (décisions du mainteneur du 8 décembre 2026).

Deux sortes d'essais :

- sur doubles : la lecture de l'archive, la liste et ses refus, l'admission sur trois
  critères, ce qui ne s'admet jamais, le compte rendu ;
- le VRAI programme de la relecture (bash, grep, les hooks copiés dans un dépôt
  jetable, HOME jetable), sur une archive fabriquée ici : `docker save` seul est doublé.
  Le texte trouvé n'apparaît dans aucune sortie — ni celle du programme, ni le compte
  rendu, ni le message de refus.

Les textes qui ressemblent à un secret ou à une mention sont assemblés à l'exécution :
ce fichier passe lui-même les hooks.
"""

from __future__ import annotations

import gzip
import hashlib
import io
import json
import tarfile
import tempfile
from pathlib import Path

import pytest
from outils_essai import DEPOT, depot_jetable

from livraison import relecture
from livraison.codes import Arret, Code
from livraison.outils import Commande, Outils, Sortie, lancer_reel
from livraison.relecture import Admise, Constat

LISTE = DEPOT / relecture.FICHIER_ADMISES
#: Les textes d'essai, assemblés : une chaîne d'aspect DSN, une mention, un en-tête de
#: clé, une valeur factice du poste (clé Mistral).
DSN = "postgres://" + "u:" + "motdepasse" + "@h/base"
JETON_DSN = '"' + DSN + '"'
MENTION = "Bonnefoy-" + "Cl" + "audet,"
ENTETE = "-----BEGIN RSA " + "PRIVATE" + " KEY-----"
VALEUR = "a1b2c3d4" * 4
TEXTES = (DSN, MENTION, "PRIVATE" + " KEY", VALEUR)


def sha(texte: str) -> str:
    return "sha256:" + hashlib.sha256(texte.encode("utf-8")).hexdigest()


def tar(fichiers: dict[str, bytes]) -> bytes:
    flux = io.BytesIO()
    with tarfile.open(fileobj=flux, mode="w") as t:
        for nom, contenu in fichiers.items():
            info = tarfile.TarInfo(nom)
            info.size = len(contenu)
            t.addfile(info, io.BytesIO(contenu))
        repertoire = tarfile.TarInfo("usr/share/vide")
        repertoire.type = tarfile.DIRTYPE
        t.addfile(repertoire)
    return flux.getvalue()


def archive(entrees: dict[str, bytes]) -> bytes:
    """Une archive de `docker save` : ses entrées, telles quelles."""
    return tar(entrees)


def image_d_essai() -> bytes:
    couche1 = tar(
        {
            "app/.env": b"",
            "app/config.py": f'url = "{DSN}"\n'.encode(),
            "usr/share/doc/x/AUTHORS": f"merci {MENTION} et d'autres\n".encode(),
            "root/cle.pem": f"{ENTETE}\nabc\n".encode(),
            "app/valeur.txt": f"cle {VALEUR}\n".encode(),
        }
    )
    couche2 = tar({"app/.wh..pgpass": b"", "app/propre.py": b"x = 1\n"})
    config = json.dumps({"config": {"Env": [f"DSN={DSN}"]}}).encode()
    return archive(
        {
            "blobs/sha256/" + "1" * 64: gzip.compress(couche1),
            "blobs/sha256/" + "2" * 64: couche2,
            "blobs/sha256/" + "3" * 64: config,
            "index.json": b'{"schemaVersion": 2}',
            "oci-layout": b'{"imageLayoutVersion": "1.0.0"}',
        }
    )


class Reel:
    """`docker save` doublé (il écrit l'archive donnée) ; le programme de la relecture
    réel, dans un dépôt jetable dont le `.env` porte une valeur factice. Chaque sortie
    du programme est gardée."""

    def __init__(self, tmp: Path, contenu: bytes, code_save: int = 0) -> None:
        self.depot = depot_jetable(tmp)
        (self.depot / ".env").write_text(f"MISTRAL_API_KEY={VALEUR}\n", "utf-8")
        self.maison = tmp / "maison"
        self.maison.mkdir()
        self.contenu = contenu
        self.code_save = code_save
        self.sorties: list[Sortie] = []

    def __call__(self, c: Commande) -> Sortie:
        if c.argv[:2] == ("docker", "save"):
            if self.code_save:
                return Sortie(self.code_save, stderr="image inconnue")
            Path(c.argv[3]).write_bytes(self.contenu)
            return Sortie(0)
        s = lancer_reel(
            Commande(c.nom, c.argv, self.depot, {"HOME": str(self.maison)}, c.entree)
        )
        self.sorties.append(s)
        return s

    def outils(self) -> Outils:
        return Outils(lanceur=self, http=lambda _u: (0, ""), racine=self.depot)


def relire_reel(tmp: Path, contenu: bytes) -> tuple[list[Constat], Reel]:
    r = Reel(tmp, contenu)
    return relecture.relire_image(r.outils(), "essai:1"), r


# --- La lecture de l'archive ------------------------------------------------------


@pytest.mark.parametrize(
    ("tete", "nature"),
    [
        (b"\x1f\x8b\x08", "gzip"),
        (b"\x28\xb5\x2f\xfd", "zstd"),
        (b"\0" * 257 + b"ustar", "tar"),
        (b"\0" * 512, "tar"),
        (b'  {"a": 1}', "json"),
        (b"[1]", "json"),
        (b"", "json"),
        (b"\x7fELF", "inconnue"),
    ],
)
def test_nature_d_une_entree(tete: bytes, nature: str):
    assert relecture.nature_de(tete) == nature


def test_chemin_sur_sans_remontee():
    assert relecture.chemin_sur("../../etc/./x") == Path("etc/x")
    assert relecture.chemin_sur("/") == Path("_")


@pytest.mark.parametrize(
    ("nom", "attendu"),
    [
        ("app/.env", "fichier interdit par son nom"),
        ("app/.env.production", "fichier interdit par son nom"),
        (".pgpass.conteneur", "fichier interdit par son nom"),
        ("root/.ssh/id_ed25519", "fichier interdit par son nom"),
        ("root/.ssh/id_rsa", "fichier interdit par son nom"),
        ("app/.wh..pgpass", "fichier interdit par son nom (effacé ensuite)"),
        ("app/.env/", "fichier interdit par son nom"),
        ("app/env.py", None),
        ("app/.envrc", None),
        ("root/.ssh/id_rsa.pub", None),
    ],
)
def test_noms_interdits(nom: str, attendu: str | None):
    assert relecture.nom_interdit(nom) == attendu


def test_archive_couches_meta_et_entrees_illisibles(tmp_path: Path):
    a = tmp_path / "image.tar"
    a.write_bytes(
        archive(
            {
                "blobs/sha256/" + "a" * 64: gzip.compress(tar({"x/.env": b"k"})),
                "blobs/sha256/" + "b" * 64: b"\x1f\x8b\x08 corrompue",
                "blobs/sha256/" + "c" * 64: b"\x7fELF",
                "index.json": b"{}",
            }
        )
    )
    constats = relecture.lire_archive(a, tmp_path / "c")
    assert [(c.nature, c.lieu) for c in constats] == [
        ("nom", "couche 01 (aaaaaaaaaaaa) : /x/.env"),
        ("erreur", "couche 02 (bbbbbbbbbbbb)"),
        ("erreur", "blobs/sha256/" + "c" * 64),
    ]
    assert constats[1].libelle.startswith("couche illisible")
    assert (tmp_path / "c/couches/01_aaaaaaaaaaaa/x/.env").read_bytes() == b"k"
    assert (tmp_path / "c/meta/index.json").exists()


@pytest.mark.parametrize(
    ("ligne", "attendu"),
    [
        (
            f"mention\tm\tcouches/03_ab12/usr/x\t{sha('t')}",
            Constat("mention", "m", "couche 03 (ab12) : /usr/x", "usr/x", sha("t")),
        ),
        (
            f"aspect:A\ta\tmeta/blobs/sha256/cc\t{sha('t')}",
            Constat(
                "aspect:A",
                "a",
                "configuration et manifestes : blobs/sha256/cc",
                "",
                sha("t"),
            ),
        ),
        ("cle\tc\tcouches/01_aa/k\t-", Constat("cle", "c", "couche 01 (aa) : /k", "k")),
        (
            "erreur\tgrep en échec (2) : x\t-\t-",
            Constat("erreur", "grep en échec (2) : x", "-"),
        ),
        (
            "mention\tm\tcouches/01_aa/x\ttexte",
            Constat("mention", "m", "couche 01 (aa) : /x", "x"),
        ),
        (
            "trois\tchamps\tseulement",
            Constat("erreur", "ligne du parcours illisible", "-"),
        ),
    ],
)
def test_ligne_du_parcours(ligne: str, attendu: Constat):
    assert relecture.constat_lu(ligne) == attendu


# --- Le vrai programme ------------------------------------------------------------


def test_programme_reel_chaque_motif_chaque_lieu(tmp_path: Path):
    constats, _ = relire_reel(tmp_path, image_d_essai())
    vus = {(c.nature, c.lieu, c.empreinte) for c in constats}
    c1, c2 = "couche 01 (111111111111)", "couche 02 (222222222222)"
    assert ("nom", f"{c1} : /app/.env", "") in vus
    assert ("nom", f"{c2} : /app/.wh..pgpass", "") in vus
    assert ("aspect:DSN_MOT_DE_PASSE", f"{c1} : /app/config.py", sha(JETON_DSN)) in vus
    assert ("mention", f"{c1} : /usr/share/doc/x/AUTHORS", sha(MENTION)) in vus
    assert ("cle", f"{c1} : /root/cle.pem", "") in vus
    assert ("valeur:MISTRAL_API_KEY", f"{c1} : /app/valeur.txt", "") in vus
    meta = [c for c in constats if c.lieu.startswith("configuration")]
    assert [c.nature for c in meta] == ["aspect:DSN_MOT_DE_PASSE"]
    assert meta[0].chemin == "" and meta[0].empreinte.startswith("sha256:")
    assert not any(c.lieu.endswith("propre.py") for c in constats)
    assert len(constats) == 7


def test_aucune_sortie_ne_porte_le_texte_trouve(tmp_path: Path):
    """Condition 2 du mainteneur (Q2) : ni la sortie du programme, ni le compte rendu,
    ni le refus ne portent le texte d'un constat — admis ou non."""
    constats, r = relire_reel(tmp_path, image_d_essai())
    admise = Admise(1, "*/x/*", "mention", sha(MENTION), "essai")
    relues = [relecture.trier("essai:1", constats, [admise])]
    with pytest.raises(Arret) as refus:
        relecture.exiger_relues(relues)
    sorties = [s.stdout + s.stderr for s in r.sorties]
    ecrit = "\n".join([*sorties, *relecture.rendu(relues, [admise]), refus.value.motif])
    for texte in TEXTES:
        assert texte not in ecrit
    assert "Cl" + "audet" not in ecrit and "motdepasse" not in ecrit


def test_image_propre_aucun_constat(tmp_path: Path):
    contenu = archive({"blobs/sha256/" + "4" * 64: tar({"app/a.py": b"x = 1\n"})})
    constats, _ = relire_reel(tmp_path, contenu)
    assert constats == []


def test_archive_qui_ne_s_ecrit_pas_refusee(tmp_path: Path):
    r = Reel(tmp_path, b"", code_save=1)
    with pytest.raises(Arret, match="l'archive ne s'écrit pas") as e:
        relecture.relire_image(r.outils(), "absente:1")
    assert e.value.code is Code.PREREQUIS


def test_programme_en_echec_devient_une_erreur(tmp_path: Path):
    def lanceur(c: Commande) -> Sortie:
        if c.argv[:2] == ("docker", "save"):
            Path(c.argv[3]).write_bytes(archive({}))
            return Sortie(0)
        return Sortie(2)

    o = Outils(lanceur=lanceur, http=lambda _u: (0, ""), racine=tmp_path)
    constats = relecture.relire_image(o, "x:1")
    assert [(c.nature, c.libelle) for c in constats] == [
        ("erreur", "parcours par les motifs en échec (2)")
    ]


def test_erreur_rendue_par_le_programme_gardee_seule(tmp_path: Path):
    def lanceur(c: Commande) -> Sortie:
        if c.argv[:2] == ("docker", "save"):
            Path(c.argv[3]).write_bytes(archive({}))
            return Sortie(0)
        return Sortie(3, "erreur\tgrep en échec (2) : x\t-\t-\n")

    o = Outils(lanceur=lanceur, http=lambda _u: (0, ""), racine=tmp_path)
    temporaires: list[str] = []

    def temporaire() -> tempfile.TemporaryDirectory[str]:
        d = tempfile.TemporaryDirectory(dir=tmp_path)
        temporaires.append(d.name)
        return d

    constats = relecture.relire_image(o, "x:1", temporaire)
    assert [c.libelle for c in constats] == ["grep en échec (2) : x"]
    assert temporaires and not Path(temporaires[0]).exists()


def test_le_dossier_temporaire_par_defaut():
    with relecture.dossier_temporaire() as d:
        assert Path(d).name.startswith("livrer_relire_")


# --- La liste des constats admis --------------------------------------------------

RAISON = "exemple de documentation"


def ligne(motif: str, nature: str = "mention", empreinte: str = sha("t")) -> str:
    return f"{motif}\t{nature}\t{empreinte}\t{RAISON}\n"


def test_liste_lue_commentaires_et_vides_ignores():
    texte = "# en-tête\n\n" + ligne("*/site-packages/pydantic/*networks.*")
    assert relecture.admises_de(texte) == [
        Admise(3, "*/site-packages/pydantic/*networks.*", "mention", sha("t"), RAISON)
    ]


@pytest.mark.parametrize(
    "motif",
    [
        "site-packages/pydantic/x.py",
        "*/site-packages/pydantic/*",
        "*/site-packages/python_dotenv-1.2.2.dist-info/METADATA",
        "*/site-packages/anyio-*.dist-info/scm_file_list.json",
        "usr/lib/python3/site-packages/a_b2/c",
    ],
)
def test_motif_qui_nomme_un_paquet_admis(motif: str):
    assert relecture.admises_de(ligne(motif))[0].motif == motif


@pytest.mark.parametrize(
    "motif",
    [
        "*",
        "*/*",
        "*/site-packages/*",
        "*/site-packages/*/networks.py",
        "*/site-packages/py*/networks.py",
        "*/site-packages/pydantic",
        "*/site-packages/pydantic/",
        "*site-packages/pydantic/x",
        "*/site-packages/[p]ydantic/x",
        "*/site-packages/pydantic-*/x",
        "usr/share/doc/pydantic/x",
    ],
)
def test_motif_trop_large_ou_sans_paquet_refuse(motif: str):
    with pytest.raises(Arret, match="ne nomme pas un paquet") as e:
        relecture.admises_de(ligne(motif))
    assert e.value.code is Code.PREREQUIS


@pytest.mark.parametrize(
    "nature", ["nom", "cle", "erreur", "valeur:MISTRAL_API_KEY", "aspect", "aspect:x"]
)
def test_nature_jamais_admise_refusee(nature: str):
    with pytest.raises(Arret, match="jamais admise"):
        relecture.admises_de(ligne("*/site-packages/p/x", nature))


@pytest.mark.parametrize(
    "texte",
    [
        "*/site-packages/p/x\tmention\tsha256:abc\traison\n",
        "*/site-packages/p/x\tmention\ttexte en clair\traison\n",
        "*/site-packages/p/x\tmention\t" + sha("t") + "\t \n",
        "*/site-packages/p/x\tmention\t" + sha("t") + "\n",
        "*/site-packages/p/x\tmention\t" + sha("t") + "\tr\tde trop\n",
    ],
)
def test_ligne_mal_formee_refusee(texte: str):
    with pytest.raises(Arret, match="ligne 1"):
        relecture.admises_de(texte)


# --- La vraie liste ---------------------------------------------------------------

#: Les constats relevés sur les images du poste le 2026-12-08 (rapport de la spec
#: 07 bis) : chemins et empreintes, jamais les textes.
PYDANTIC = (
    "sha256:8aeacaba4c52e6534e0676d1cd32e361ce3ec2619196204a591a946bc152148b",
    "sha256:c464ff5ac7adc53ed4c74397858244ed0eb2766dbdfff2ff37734709d082cd61",
    "sha256:7d1031f42475ab58228906c24e2ed7953e17189426954043763db76e0e4b7dbf",
    "sha256:4f20b08ec43336468f1f28b97c2d227ad61f35f9bdf3780a7d5ae6b1f4a5c7ee",
    "sha256:252321d4f371a233f6e47b173cc6c6eb788a37210f2e3e8f77ce6659555e649d",
)
SITE_02 = "usr/local/lib/python3.12/site-packages"
SITE_VENV = "opt/venv/lib/python3.12/site-packages"


def observes() -> list[Constat]:
    constats = [
        Constat("aspect:DSN_MOT_DE_PASSE", "a", "l", f"{site}/pydantic/{f}", e)
        for site in (SITE_02, SITE_VENV)
        for f in ("networks.py", "__pycache__/networks.cpython-312.pyc")
        for e in PYDANTIC
    ]
    return [
        *constats,
        Constat(
            "mention",
            "m",
            "l",
            f"{SITE_02}/python_dotenv-1.2.2.dist-info/METADATA",
            "sha256:2eda2533ab4f948b3a3c9c3d2ce24933a8432b623cb5b7a349058c81d8ede5f5",
        ),
        Constat(
            "mention",
            "m",
            "l",
            f"{SITE_02}/anyio-4.14.2.dist-info/scm_file_list.json",
            "sha256:e5f2eccbe54c072691e6ad3cbb3109a2f7d073d7efdae69dd25ea4e06525c5c1",
        ),
    ]


def test_la_vraie_liste_sept_lignes_chacune_sa_raison():
    admises = relecture.admises_de(LISTE.read_text(encoding="utf-8"))
    assert len(admises) == 7
    assert all(len(a.raison) >= 20 for a in admises)
    assert len({(a.motif, a.nature, a.empreinte) for a in admises}) == 7


def test_la_vraie_liste_admet_les_constats_releves_et_eux_seuls():
    admises = relecture.admises_de(LISTE.read_text(encoding="utf-8"))
    relue = relecture.trier("trois images", observes(), admises)
    assert relue.refuses == () and len(relue.admis) == 22
    assert {a.ligne for _, a in relue.admis} == {a.ligne for a in admises}
    for autre in (
        Constat(
            "aspect:DSN_MOT_DE_PASSE",
            "a",
            "l",
            f"{SITE_02}/pydantic/main.py",
            PYDANTIC[0],
        ),
        Constat(
            "aspect:DSN_MOT_DE_PASSE",
            "a",
            "l",
            f"{SITE_02}/autre/networks.py",
            PYDANTIC[0],
        ),
        Constat(
            "aspect:DSN_MOT_DE_PASSE",
            "a",
            "l",
            f"{SITE_02}/pydantic/networks.py",
            sha("x"),
        ),
        Constat("mention", "m", "l", f"{SITE_02}/pydantic/networks.py", PYDANTIC[0]),
        Constat(
            "aspect:API_KEYS", "a", "l", f"{SITE_02}/pydantic/networks.py", PYDANTIC[0]
        ),
    ):
        assert relecture.admise_pour(autre, admises) is None


# --- L'admission ------------------------------------------------------------------

TOUT = Admise(9, "*", "", sha("t"), "ligne construite hors de la liste, sans garde")


@pytest.mark.parametrize("nature", ["nom", "cle", "valeur:API_KEYS", "erreur"])
def test_jamais_admis_meme_par_une_ligne_qui_les_couvrirait(nature: str):
    """Condition 3 du mainteneur (Q1) : une ligne ne peut pas couvrir un nom interdit,
    un en-tête de clé, une valeur du poste, une erreur — ni la configuration."""
    c = Constat(nature, "x", "l", "usr/lib/site-packages/p/x", sha("t"))
    assert relecture.admise_pour(c, [Admise(9, "*", nature, sha("t"), "r")]) is None


def test_configuration_et_historique_jamais_admis():
    c = Constat("aspect:API_KEYS", "x", "configuration", "", sha("t"))
    assert (
        relecture.admise_pour(c, [Admise(9, "*", "aspect:API_KEYS", sha("t"), "r")])
        is None
    )
    assert relecture.admise_pour(c, [TOUT]) is None


def test_admis_sur_les_trois_criteres_ensemble():
    a = Admise(4, "*/site-packages/p/*", "mention", sha("t"), "r")
    bon = Constat("mention", "m", "l", "usr/site-packages/p/x", sha("t"))
    assert relecture.admise_pour(bon, [a]) is a
    for c in (
        Constat("mention", "m", "l", "usr/site-packages/q/x", sha("t")),
        Constat("mention", "m", "l", "usr/site-packages/p/x", sha("u")),
        Constat("aspect:A", "m", "l", "usr/site-packages/p/x", sha("t")),
    ):
        assert relecture.admise_pour(c, [a]) is None


# --- Le compte rendu --------------------------------------------------------------


def test_compte_rendu_par_image_par_ligne_et_lignes_qui_ne_servent_plus():
    a = Admise(21, "*/site-packages/p/*", "mention", sha("t"), "r")
    b = Admise(22, "*/site-packages/q|r/*", "mention", sha("u"), "r")
    admis = Constat("mention", "m", "l", "x/site-packages/p/y", sha("t"))
    refuse = Constat(
        "aspect:A", "chaîne d'aspect A", "couche 01 (ab) : /x|y", "x", sha("v")
    )
    cle = Constat("cle", "en-tête de clé privée", "couche 01 (ab) : /k", "k")
    relues = [
        relecture.trier("i:1", [admis, refuse], [a, b]),
        relecture.trier("j:2", [cle], [a, b]),
    ]
    texte = "\n".join(relecture.rendu(relues, [a, b]))
    assert "| `i:1` | 1 | 1 |" in texte and "| `j:2` | 0 | 1 |" in texte
    assert "| 21 | `*/site-packages/p/*` | mention | 1 |" in texte
    assert "| 22 | `*/site-packages/q\\|r/*` | mention | 0 — ne sert plus" in texte
    assert (
        f"- `i:1` — couche 01 (ab) : /x\\|y — aspect:A (chaîne d'aspect A) — {sha('v')}"
        in texte
    )
    assert (
        "- `j:2` — couche 01 (ab) : /k — cle (en-tête de clé privée) — sans texte"
        in texte
    )


def test_compte_rendu_sans_liste_ni_refus():
    texte = relecture.rendu([relecture.Relue("i:1", (), ())], [])
    assert texte == [
        "| Image | Constats admis | Constats non admis |",
        "|---|---|---|",
        "| `i:1` | 0 | 0 |",
    ]


def test_un_constat_non_admis_arrete_rien_n_est_publie():
    relecture.exiger_relues([relecture.Relue("i:1", (), ())])
    refuse = Constat("mention", "m", "l", "x", sha("t"))
    with pytest.raises(Arret, match="1 constat.s. non admis — rien n'est publié") as e:
        relecture.exiger_relues([relecture.Relue("i:1", (), (refuse,))])
    assert e.value.code is Code.INTERNE
