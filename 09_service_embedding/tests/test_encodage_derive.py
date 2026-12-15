"""L'encodage dérivé (corpus v3, spec 02), sur base jetable, avec la doublure du
service.

Un corpus parent `v2`, encodé par `ecrire_vecteurs` avec des vecteurs que la doublure
ne rendrait JAMAIS (zéros signés, très petites valeurs : un vecteur ré-encodé, arrondi
ou relu en perdant le signe se verrait) ; une version `v3` « équivalente en données »
de `corpus.construire_version` : d'autres identifiants de fragments, le contenu du
parent recopié, deux critiques de libraire neuves, et quatre fragments qui ressemblent
à ceux du parent sans être les mêmes. La reprise se fait par le contenu : même clé de
document, même rang, même condensé, même texte.

Les points du § 4 D de la spec, dans l'ordre ; aucun test ne lit une base réelle ni
n'appelle un service réel.
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass, replace
from pathlib import Path

import psycopg
import pytest
from conftest import harnais
from test_encodage import DIGEST, Doublure, doublure, etat, vecteur_de  # noqa: F401

from service_embedding.client import ClientService, ErreurService
from service_embedding.configuration import Instance, charger
from service_embedding.encodage import (
    OUTIL,
    ArretSwap,
    EncodageRefuse,
    Service,
    ecrire_vecteurs,
    encoder_corpus,
)

RACINE_DEPOT = Path(__file__).resolve().parents[2]
TABLE = "bench.vecteurs_bge_m3"
IMAGE = "ghcr.io/huggingface/text-embeddings-inference:86-1.9.4"
#: Un autre digest, pour inscrire des encodages de mêmes paramètres côte à côte.
AUTRE_DIGEST = "sha256:" + "d" * 64

#: Le corpus parent : (chunk_id, doc_key, rang, texte, condensé).
PARENT = [
    (201, "ms_review:1", 0, "Une critique enthousiaste du premier tome.", "h-a"),
    (202, "ms_review:1", 1, "Le dessin reste inégal, mais le rythme tient.", "h-b"),
    (203, "kitsu:2", 0, "A young pirate sets sail to find a treasure.", "h-c"),
    (204, "kitsu:3", 0, "Un synopsis d'avant la correction.", "h-d"),
    (205, "kitsu:4", 0, "Un synopsis au condensé resté le même.", "h-e"),
    (206, "kitsu:5", 0, "Un synopsis recondensé.", "h-f"),
    (207, "kitsu:6", 0, "Un synopsis sans condensé.", None),
]
#: La version : d'autres identifiants ; le contenu recopié ou changé.
VERSION = [
    (301, "ms_review:1", 0, "Une critique enthousiaste du premier tome.", "h-a"),
    (302, "ms_review:1", 1, "Le dessin reste inégal, mais le rythme tient.", "h-b"),
    (303, "kitsu:2", 0, "A young pirate sets sail to find a treasure.", "h-c"),
    # Même clé, même rang ; texte et condensé changés.
    (304, "kitsu:3", 0, "Un synopsis d'après la correction.", "h-d2"),
    # Même condensé, texte changé.
    (305, "kitsu:4", 0, "Un synopsis au condensé resté le même, texte changé.", "h-e"),
    # Même texte, condensé changé.
    (306, "kitsu:5", 0, "Un synopsis recondensé.", "h-f2"),
    # Même texte, condensé nul des deux côtés : un condensé nul ne correspond à rien.
    (307, "kitsu:6", 0, "Un synopsis sans condensé.", None),
    (308, "critique_libraire:1", 0, "Une critique de libraire, toute neuve.", "h-l1"),
    (309, "critique_libraire:2", 0, "Une autre critique de libraire.", "h-l2"),
]
#: Fragment de la version → son correspondant chez le parent.
REPRIS = {301: 201, 302: 202, 303: 203}
ENCODES = [304, 305, 306, 307, 308, 309]
TEXTES = {c: t for c, _, _, t, _ in VERSION}


def vecteur_parent(axe: int, dimension: int) -> list[float]:
    """Unitaire, et que la doublure ne rendrait jamais."""
    v = [-0.0 if i % 2 else 0.0 for i in range(dimension)]
    v[axe] = 1.0
    v[axe + 1] = 3.6678424e-11
    v[axe + 2] = -1.0e-30
    return v


def inscrire(
    cx, instance: Instance, *, corpus_id: str = "v2", termine: bool = True, **champs
) -> int:
    """Un encodage au registre, terminé par défaut, aux paramètres de l'instance."""
    valeurs = {
        "corpus_id": corpus_id,
        "modele": instance.model_id,
        "revision": instance.revision,
        "dimension": instance.dimension,
        "precision_calcul": instance.dtype,
        "prefixe_document": instance.prefixe_document,
        "prefixe_requete": instance.prefixe_requete,
        "outil": OUTIL,
        "outil_version": "1.9.4",
        "image": IMAGE,
        "image_digest": DIGEST,
        "taille_lot": 2,
    } | champs
    colonnes = ", ".join(valeurs)
    marques = ", ".join(["%s"] * len(valeurs))
    encodage_id = cx.execute(
        f"INSERT INTO bench.encodages ({colonnes}) VALUES ({marques})"  # nosec B608 — noms de colonnes fixes
        " RETURNING encodage_id",
        list(valeurs.values()),
    ).fetchone()[0]
    if termine:
        cx.execute(
            "UPDATE bench.encodages SET termine_le = now(), nb_fragments ="
            " (SELECT count(*) FROM bench.corpus_chunks WHERE corpus_id = %s)"
            " WHERE encodage_id = %s",
            (corpus_id, encodage_id),
        )
    return encodage_id


@dataclass
class Versions:
    dsn: str
    instance: Instance
    client: ClientService
    service: Service
    parent: int

    def encoder(self, **options) -> dict:
        options.setdefault("corpus_id", "v3")
        return encoder_corpus(
            self.instance, self.client, self.service, self.dsn, **options
        )

    def deriver(self, **options) -> dict:
        return self.encoder(encodage_parent=self.parent, **options)


@pytest.fixture
def versions(base, doublure) -> Versions:  # noqa: F811
    instance, client, service = doublure("bge-m3")
    with psycopg.connect(base) as cx:
        parent = peupler(cx, instance)
    return Versions(base, instance, client, service, parent)


def peupler(cx, instance: Instance) -> int:
    """Les corpus `v2` et `v3` ; l'encodage parent du `v2`, terminé, rendu."""
    for corpus, fragments in (("v2", PARENT), ("v3", VERSION)):
        cx.execute(
            "INSERT INTO bench.corpus (corpus_id, regle, chunking_id)"
            " SELECT %s, 'essai', chunking_id FROM bench.chunking_strategies"
            " WHERE name = 'char_1200_overlap_200'",
            (corpus,),
        )
        for doc in sorted({d for _, d, *_ in fragments}):
            cx.execute(
                "INSERT INTO bench.corpus_docs (corpus_id, doc_key, source,"
                " doc_text) VALUES (%s, %s, %s, 'x')",
                (corpus, doc, doc.split(":")[0]),
            )
        cx.cursor().executemany(
            "INSERT INTO bench.corpus_chunks (corpus_id, chunk_id, doc_key,"
            " chunk_index, chunk_text, chunk_hash) VALUES (%s, %s, %s, %s, %s, %s)",
            [(corpus, *f) for f in fragments],
        )
    parent = inscrire(cx, instance)
    ecrire_vecteurs(
        cx,
        corpus_id="v2",
        encodage_id=parent,
        modele=instance.model_id,
        lignes=[
            (c, vecteur_parent(4 * i, instance.dimension))
            for i, (c, *_) in enumerate(PARENT)
        ],
    )
    return parent


class SwapAuPaquet:
    """La surveillance, sans cgroup : du swap continu à partir de la (n+1)-ième
    consultation — une par paquet repris, une par lot encodé."""

    secondes_continues = 10

    def __init__(self, n: int) -> None:
        self.n, self.lues = n, 0

    @property
    def swap_continu(self) -> bool:
        self.lues += 1
        return self.lues > self.n


def octets(dsn: str, encodage_id: int) -> dict[int, bytes]:
    with psycopg.connect(dsn) as cx:
        return dict(
            cx.execute(
                f"SELECT chunk_id, public.vector_send(embedding) FROM {TABLE}"  # nosec B608
                " WHERE encodage_id = %s",
                (encodage_id,),
            ).fetchall()
        )


def registre(dsn: str, encodage_id: int) -> tuple:
    with psycopg.connect(dsn) as cx:
        return cx.execute(
            "SELECT encodage_parent_id, nb_fragments, nb_vecteurs_repris,"
            " termine_le IS NOT NULL FROM bench.encodages WHERE encodage_id = %s",
            (encodage_id,),
        ).fetchone()


def envoyes() -> list[str]:
    return [t for lot in Doublure.recues for t in lot]


def derive_de(v: Versions) -> int:
    with psycopg.connect(v.dsn) as cx:
        return cx.execute(
            "SELECT encodage_id FROM bench.encodages WHERE corpus_id = 'v3'"
        ).fetchone()[0]


# --------------------------------------------------------------------------- #
#  1 à 4 — la reprise, par le contenu
# --------------------------------------------------------------------------- #
def test_les_herites_sont_repris_et_le_service_ne_recoit_que_les_autres(versions):
    bilan = versions.deriver()

    assert envoyes() == [TEXTES[c] for c in ENCODES]
    assert (bilan["vecteurs_repris"], bilan["vecteurs_encodes"]) == (3, 6)
    assert bilan["termine"] and bilan["encodage_parent_id"] == versions.parent


def test_chaque_vecteur_repris_egale_celui_du_parent_au_binaire(versions):
    bilan = versions.deriver()

    version = octets(versions.dsn, bilan["encodage_id"])
    parent = octets(versions.dsn, versions.parent)
    assert {c: version[c] for c in REPRIS} == {c: parent[p] for c, p in REPRIS.items()}
    with psycopg.connect(versions.dsn) as cx:
        texte = cx.execute(
            f"SELECT embedding::text FROM {TABLE}"  # nosec B608
            " WHERE encodage_id = %s AND chunk_id = 301",
            (bilan["encodage_id"],),
        ).fetchone()[0]
    assert texte.startswith("[1,3.6678424e-11,-1e-30,-0,0,-0"), "le zéro signé reste"


def test_vecteurs_de_la_version_egal_fragments_et_repris_plus_encodes_egal_total(
    versions,
):
    bilan = versions.deriver()

    assert sorted(octets(versions.dsn, bilan["encodage_id"])) == sorted(TEXTES)
    assert (
        bilan["vecteurs_ecrits"] == bilan["vecteurs_repris"] + bilan["vecteurs_encodes"]
    )
    assert bilan["vecteurs_ecrits"] == bilan["fragments_corpus"] == len(VERSION)
    assert bilan["vecteurs_de_l_encodage"] == len(VERSION)


@pytest.mark.parametrize(
    "fragment",
    [
        pytest.param(304, id="position"),
        pytest.param(305, id="texte"),
        pytest.param(306, id="condense"),
        pytest.param(307, id="condense_nul"),
    ],
)
def test_un_fragment_qui_ressemble_a_celui_du_parent_est_encode(versions, fragment):
    """Même clé et même rang, mais texte, condensé ou les deux différents — ou un
    condensé nul : encodé, avec le vecteur du service, pas celui du parent."""
    bilan = versions.deriver()

    assert TEXTES[fragment] in envoyes()
    with psycopg.connect(versions.dsn) as cx:
        texte = cx.execute(
            f"SELECT embedding::text FROM {TABLE}"  # nosec B608
            " WHERE encodage_id = %s AND chunk_id = %s",
            (bilan["encodage_id"], fragment),
        ).fetchone()[0]
    attendu = vecteur_de(TEXTES[fragment], versions.instance.dimension)
    assert json.loads(texte) == pytest.approx(attendu, abs=1e-6)


# --------------------------------------------------------------------------- #
#  5 — les conditions du parent, une par une
# --------------------------------------------------------------------------- #
GEMMA = charger("embeddinggemma")
CONDITIONS = {
    "inconnu": (None, "inconnu"),
    "non_termine": ({"termine": False}, "non terminé"),
    "modele": (
        {
            "modele": GEMMA.model_id,
            "revision": GEMMA.revision,
            "dimension": GEMMA.dimension,
            "prefixe_document": GEMMA.prefixe_document,
            "prefixe_requete": GEMMA.prefixe_requete,
        },
        "modèle",
    ),
    "revision": ({"revision": "0" * 40}, "révision"),
    "dimension": ({"dimension": 512}, "dimension"),
    "precision": ({"precision_calcul": "float16"}, "précision"),
    "prefixe_document": ({"prefixe_document": "passage: "}, "préfixe de document"),
    "prefixe_requete": ({"prefixe_requete": "query: "}, "préfixe de requête"),
    "meme_corpus": ({"corpus_id": "v3"}, "même corpus"),
}


@pytest.mark.parametrize("cas", list(CONDITIONS))
def test_une_condition_du_parent_manque(versions, cas):
    champs, motif = CONDITIONS[cas]
    with psycopg.connect(versions.dsn) as cx:
        parent = (
            999_999
            if champs is None
            else inscrire(
                cx, versions.instance, **({"image_digest": AUTRE_DIGEST} | champs)
            )
        )
    avant = etat(versions.dsn, TABLE)

    with pytest.raises(EncodageRefuse, match=motif):
        versions.encoder(encodage_parent=parent)

    assert etat(versions.dsn, TABLE) == avant, "refusé avant toute écriture"
    assert envoyes() == []


# --------------------------------------------------------------------------- #
#  6 — outil, version et image peuvent différer : admis, et dits
# --------------------------------------------------------------------------- #
def test_une_image_ou_une_version_differente_est_admise_et_dite(versions):
    autre = "sha256:" + "e" * 64
    versions.service = replace(
        versions.service, version="1.9.5", image=IMAGE + "-cpu", digest=autre
    )

    bilan = versions.deriver()

    assert bilan["termine"] and bilan["vecteurs_repris"] == 3
    assert bilan["ecarts_au_parent"] == {
        "outil_version": ["1.9.4", "1.9.5"],
        "image": [IMAGE, IMAGE + "-cpu"],
        "image_digest": [DIGEST, autre],
    }
    with psycopg.connect(versions.dsn) as cx:
        ligne = cx.execute(
            "SELECT outil_version, image, image_digest FROM bench.encodages"
            " WHERE encodage_id = %s",
            (bilan["encodage_id"],),
        ).fetchone()
    assert ligne == ("1.9.5", IMAGE + "-cpu", autre), "la ligne dit ce qui a encodé"


def test_sans_ecart_au_parent_le_bilan_le_dit(versions):
    assert versions.deriver()["ecarts_au_parent"] == {}


# --------------------------------------------------------------------------- #
#  7 — interruptions, puis relance par la même commande
# --------------------------------------------------------------------------- #
def test_arret_pendant_la_reprise_puis_relance_rien_n_est_repris_deux_fois(versions):
    with pytest.raises(ArretSwap, match="pendant la reprise"):
        versions.deriver(surveillance=SwapAuPaquet(1))
    derive = derive_de(versions)
    assert sorted(octets(versions.dsn, derive)) == [301, 302], "un paquet de deux"
    assert envoyes() == [], "rien n'est encodé avant la fin de la reprise"

    bilan = versions.deriver()

    assert (bilan["vecteurs_repris"], bilan["vecteurs_encodes"]) == (1, 6)
    assert envoyes() == [TEXTES[c] for c in ENCODES]
    assert registre(versions.dsn, derive) == (versions.parent, 9, 3, True)


def test_arret_pendant_l_encodage_puis_relance_seuls_les_restants_partent(versions):
    Doublure.panne_a = 2
    with pytest.raises(ErreurService):
        versions.deriver(validation=1)
    derive = derive_de(versions)
    deja = sorted(octets(versions.dsn, derive))
    assert deja == [301, 302, 303, 304, 305], "trois repris, un lot encodé"
    Doublure.recues, Doublure.panne_a = [], None

    bilan = versions.deriver()

    assert envoyes() == [TEXTES[c] for c in (306, 307, 308, 309)]
    assert (bilan["vecteurs_repris"], bilan["vecteurs_encodes"]) == (0, 4)
    assert registre(versions.dsn, derive) == (versions.parent, 9, 3, True)


# --------------------------------------------------------------------------- #
#  8 — un rejeu complet n'écrit rien
# --------------------------------------------------------------------------- #
def test_un_rejeu_complet_n_ecrit_rien(versions):
    versions.deriver()
    apres = etat(versions.dsn, TABLE)
    Doublure.recues = []

    rejeu = versions.deriver()

    assert etat(versions.dsn, TABLE) == apres
    assert (rejeu["vecteurs_ecrits"], rejeu["vecteurs_repris"]) == (0, 0)
    assert not rejeu["encodage_cree"] and not rejeu["encodage_mis_a_jour"]
    assert rejeu["termine"] and envoyes() == []


# --------------------------------------------------------------------------- #
#  9 — la parenté ne change pas
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "cas", ["sans_parent", "autre_parent", "parent_a_un_ordinaire"]
)
def test_la_parente_ne_change_pas(versions, cas):
    if cas == "parent_a_un_ordinaire":
        with pytest.raises(ArretSwap):
            versions.encoder(surveillance=SwapAuPaquet(0))
        relance = {"encodage_parent": versions.parent}
    else:
        with pytest.raises(ArretSwap):
            versions.deriver(surveillance=SwapAuPaquet(0))
        if cas == "sans_parent":
            relance = {}
        else:
            with psycopg.connect(versions.dsn) as cx:
                relance = {
                    "encodage_parent": inscrire(cx, versions.instance, corpus_id="v1")
                }
    avant = etat(versions.dsn, TABLE)

    with pytest.raises(EncodageRefuse, match="la parenté ne change pas"):
        versions.encoder(**relance)

    assert etat(versions.dsn, TABLE) == avant and envoyes() == []


# --------------------------------------------------------------------------- #
#  10 — un encodage ordinaire : le bilan et les écritures d'avant
# --------------------------------------------------------------------------- #
CLES_ORDINAIRE = [
    "instance",
    "table",
    "taille_lot",
    "vecteurs_ecrits",
    "encodage_cree",
    "encodage_mis_a_jour",
    "corpus_id",
    "fragments_corpus",
    "fragments_a_encoder",
    "encodage_id",
    "duree_encodage_s",
    "debit_fragments_s",
    "termine",
    "vecteurs_de_l_encodage",
]
DUREES = {"duree_encodage_s", "debit_fragments_s"}


def ordinaire(dsn: str, instance, client, service) -> tuple[dict, dict]:
    bilan = encoder_corpus(instance, client, service, dsn)
    rejeu = encoder_corpus(instance, client, service, dsn)
    return bilan, rejeu


def attendu_ordinaire(encodage_id: int) -> dict:
    return {
        "instance": "bge-m3",
        "table": TABLE,
        "taille_lot": 2,
        "vecteurs_ecrits": 3,
        "encodage_cree": True,
        "encodage_mis_a_jour": True,
        "corpus_id": "v1",
        "fragments_corpus": 3,
        "fragments_a_encoder": 3,
        "encodage_id": encodage_id,
        "termine": True,
        "vecteurs_de_l_encodage": 3,
    }


def test_un_encodage_ordinaire_rend_le_bilan_d_avant_cle_par_cle(base, doublure):  # noqa: F811
    instance, client, service = doublure("bge-m3")

    bilan, rejeu = ordinaire(base, instance, client, service)

    assert list(bilan) == CLES_ORDINAIRE, "ni champ gagné, ni ordre changé"
    assert {k: v for k, v in bilan.items() if k not in DUREES} == attendu_ordinaire(
        bilan["encodage_id"]
    )
    assert bilan["debit_fragments_s"] == round(
        3 / max(bilan["duree_encodage_s"], 1e-9), 1
    )
    assert list(rejeu) == [k for k in CLES_ORDINAIRE if k not in DUREES]
    assert rejeu["vecteurs_ecrits"] == 0 and not rejeu["encodage_mis_a_jour"]
    assert registre(base, bilan["encodage_id"]) == (None, 3, None, True)


def test_un_encodage_ordinaire_passe_sur_une_base_sans_la_031(conteneur, doublure):  # noqa: F811
    """La préproduction est une copie de la production, où la 031 attend : le chemin
    ordinaire n'y lit ni n'y écrit les colonnes de la 031."""
    instance, client, service = doublure("bge-m3")
    with harnais.base_vide(conteneur) as dsn:
        harnais.migrer(dsn, "030")
        with psycopg.connect(dsn) as cx:
            cx.execute(
                "INSERT INTO bench.corpus_docs (doc_key, source, doc_text) VALUES"
                " ('ms:1', 'ms_review', 'x'), ('kitsu:2', 'kitsu_synopsis', 'y')"
            )
            cx.execute(
                "INSERT INTO bench.corpus_chunks (chunk_id, doc_key, chunk_index,"
                " chunk_text) VALUES (101, 'ms:1', 0, 'Une critique.'),"
                " (102, 'ms:1', 1, 'Le dessin.'), (103, 'kitsu:2', 0, 'A pirate.')"
            )
            colonnes = cx.execute(
                "SELECT count(*) FROM pg_attribute"
                " WHERE attrelid = 'bench.encodages'::regclass"
                "   AND attname IN ('encodage_parent_id', 'nb_vecteurs_repris')"
            ).fetchone()[0]
        assert colonnes == 0, "une base d'avant la 031"

        bilan, rejeu = ordinaire(dsn, instance, client, service)
        apres = etat(dsn, TABLE)
        encoder_corpus(instance, client, service, dsn)
        inchange = etat(dsn, TABLE) == apres

    assert list(bilan) == CLES_ORDINAIRE
    assert {k: v for k, v in bilan.items() if k not in DUREES} == attendu_ordinaire(
        bilan["encodage_id"]
    )
    assert rejeu["vecteurs_ecrits"] == 0 and inchange


def test_un_encodage_derive_est_refuse_sur_une_base_sans_la_031(conteneur, doublure):  # noqa: F811
    """Dette 8 (spec 04 du corpus v3) : sans les colonnes de parenté, un encodage
    dérivé est refusé par un message qui nomme la migration, avant toute écriture —
    rien d'inscrit, rien d'écrit, rien d'envoyé au service."""
    instance, client, service = doublure("bge-m3")
    with harnais.base_vide(conteneur) as dsn:
        harnais.migrer(dsn, "030")
        with psycopg.connect(dsn) as cx:
            parent = peupler(cx, instance)
        avant = etat(dsn, TABLE)

        with pytest.raises(EncodageRefuse) as refus:
            encoder_corpus(
                instance, client, service, dsn, corpus_id="v3", encodage_parent=parent
            )
        apres = etat(dsn, TABLE)

    assert "migration 031 (031_encodages_derives.sql)" in str(refus.value)
    assert "encodage_parent_id, nb_vecteurs_repris" in str(refus.value)
    assert apres == avant and envoyes() == []


# --------------------------------------------------------------------------- #
#  11 — le bilan passe la lecture de la chaîne : la fonction réelle du module 14
# --------------------------------------------------------------------------- #
def lire_bilan_de_la_chaine():
    sys.path.insert(0, str(RACINE_DEPOT / "14_chaine" / "src"))
    try:
        from chaine.etapes import lire_bilan
    finally:
        sys.path.pop(0)
    return lire_bilan


def test_le_bilan_derive_passe_la_lecture_de_la_chaine(versions, tmp_path):
    lire_bilan = lire_bilan_de_la_chaine()
    bilan = versions.deriver()
    fichier = tmp_path / "encodage.json"
    fichier.write_text(json.dumps(bilan, ensure_ascii=False), "utf-8")

    lu = lire_bilan(fichier)

    assert lu["encodage_id"] == bilan["encodage_id"]
    assert lu["vecteurs_ecrits"] == lu["fragments_corpus"] == len(VERSION)


# --------------------------------------------------------------------------- #
#  12 — le registre : le parent dès l'inscription, le nombre repris à la clôture
# --------------------------------------------------------------------------- #
def test_le_registre_porte_le_parent_puis_le_nombre_repris_a_la_cloture(versions):
    with pytest.raises(ArretSwap):
        versions.deriver(surveillance=SwapAuPaquet(1))
    derive = derive_de(versions)
    assert registre(versions.dsn, derive) == (versions.parent, None, None, False)

    versions.deriver()

    assert registre(versions.dsn, derive) == (versions.parent, 9, 3, True)


# --------------------------------------------------------------------------- #
#  13 — les gardes existantes tiennent pour un encodage dérivé
# --------------------------------------------------------------------------- #
def test_un_autre_encodage_sur_la_version_refuse_le_derive(versions):
    with psycopg.connect(versions.dsn) as cx:
        autre = inscrire(
            cx, versions.instance, corpus_id="v3", image_digest=AUTRE_DIGEST
        )
        ecrire_vecteurs(
            cx,
            corpus_id="v3",
            encodage_id=autre,
            modele=versions.instance.model_id,
            lignes=[(301, vecteur_de("x", versions.instance.dimension))],
        )
    avant = etat(versions.dsn, TABLE)

    with pytest.raises(
        EncodageRefuse, match="un seul encodage par modèle et par corpus"
    ):
        versions.deriver()

    assert etat(versions.dsn, TABLE) == avant


def test_un_derive_termine_dont_la_version_a_change_est_refuse(versions):
    versions.deriver()
    with psycopg.connect(versions.dsn) as cx:
        cx.execute(
            "INSERT INTO bench.corpus_chunks (corpus_id, chunk_id, doc_key,"
            " chunk_index, chunk_text, chunk_hash)"
            " VALUES ('v3', 310, 'critique_libraire:2', 1, 'Une suite.', 'h-l3')"
        )
    with pytest.raises(EncodageRefuse, match="le corpus a changé"):
        versions.deriver()


# --------------------------------------------------------------------------- #
#  Le contrôle de clôture, au binaire, à chaque passage
# --------------------------------------------------------------------------- #
def test_la_cloture_refuse_un_repris_qui_ne_differe_que_par_un_zero_signe(versions):
    """Pour le `=` de pgvector, `-0` et `0` sont égaux : le contrôle compare les
    octets."""
    with pytest.raises(ArretSwap):
        versions.deriver(surveillance=SwapAuPaquet(0))
    derive = derive_de(versions)
    # Les zéros signés du vecteur du parent rendus positifs, rien d'autre.
    sans_signe = [0.0 if x == 0 else x for x in vecteur_parent(0, 1024)]
    assert sans_signe == vecteur_parent(0, 1024), "égaux pour l'égalité des flottants"
    with psycopg.connect(versions.dsn) as cx:
        ecrire_vecteurs(
            cx,
            corpus_id="v3",
            encodage_id=derive,
            modele=versions.instance.model_id,
            lignes=[(301, sans_signe)],
        )

    with pytest.raises(EncodageRefuse, match="octet pour octet"):
        versions.deriver()

    assert registre(versions.dsn, derive) == (versions.parent, None, None, False)


def test_le_controle_tourne_aussi_au_rejeu(versions):
    bilan = versions.deriver()
    with psycopg.connect(versions.dsn) as cx:
        # Une altération hors de l'encodeur, après la clôture.
        cx.execute(
            f"UPDATE {TABLE} SET embedding = %s"  # nosec B608
            " WHERE encodage_id = %s AND chunk_id = 302",
            (
                "[" + ",".join(map(repr, vecteur_de("x", 1024))) + "]",
                bilan["encodage_id"],
            ),
        )

    with pytest.raises(EncodageRefuse, match="octet pour octet"):
        versions.deriver()


# --------------------------------------------------------------------------- #
#  Le parent, après le passage : inchangé
# --------------------------------------------------------------------------- #
def test_le_parent_est_inchange(versions):
    with psycopg.connect(versions.dsn) as cx:
        ligne = (
            "SELECT xmin::text, termine_le, nb_fragments FROM bench.encodages"
            " WHERE encodage_id = %s"
        )
        avant = cx.execute(ligne, (versions.parent,)).fetchone()
    vecteurs = octets(versions.dsn, versions.parent)

    versions.deriver()

    with psycopg.connect(versions.dsn) as cx:
        assert cx.execute(ligne, (versions.parent,)).fetchone() == avant
    assert octets(versions.dsn, versions.parent) == vecteurs
