"""L'accès des testeurs : le proxy (`serveur/Caddyfile`, `serveur/installer_proxy.sh`).

Le proxy tourne sur le serveur, jamais sur le poste ni dans un test. Les gardes relisent
les vrais fichiers et fixent ce qu'ils ne doivent jamais faire : publier autre chose que
l'application, servir une page sans identifiant, garder la requête ou un en-tête au
journal, ouvrir un autre port que 80 et 443 en TCP, lire le fichier de l'accès, porter
un secret. La vérification du fichier de l'accès se joue pour de vrai : la fonction est
sourcée dans `bash`, `stat` remplacé par une doublure.
"""

from __future__ import annotations

import re
import subprocess  # nosec B404 — essai, commandes fixes
from pathlib import Path

import pytest
from conftest import MODULE
from outils_essai import relecture_reelle

SERVEUR = MODULE / "serveur"
CADDYFILE = SERVEUR / "Caddyfile"
INSTALLER = SERVEUR / "installer_proxy.sh"
ACCES = "/etc/caddy/senpai_acces.caddy"
#: Les ports locaux de la pile autres que l'application : jamais derrière le proxy.
AUTRES_PORTS = ("3000", "9090", "8000", "8010", "8082", "9108", "9100", "5432")


def actif(chemin: Path) -> str:
    """Le fichier sans ses commentaires (lignes qui commencent par #)."""
    return "\n".join(
        ligne
        for ligne in chemin.read_text(encoding="utf-8").splitlines()
        if ligne.strip() and not ligne.lstrip().startswith("#")
    )


def bloc(texte: str, entete: str) -> str:
    """Le bloc `entete {` … `}` de premier niveau, accolades équilibrées."""
    debut = texte.index(entete + " {")
    profondeur = 0
    for i in range(debut, len(texte)):
        if texte[i] == "{":
            profondeur += 1
        elif texte[i] == "}":
            profondeur -= 1
            if profondeur == 0:
                return texte[debut : i + 1]
    raise AssertionError(f"bloc {entete} non fermé")


def sites(texte: str) -> list[str]:
    """Les adresses des blocs de site (premier niveau, ni options ni extrait)."""
    return re.findall(r"^([^\s{(#][^\s{]*) \{$", texte, re.M)


def test_01_deux_adresses_en_https_le_nom_et_l_adresse_ip():
    t = actif(CADDYFILE)
    assert sites(t) == ["34-1-15-62.sslip.io", "34.1.15.62"]
    assert "http://" not in t
    assert not re.search(r"auto_https|tls internal|:80\b", t)
    ip = bloc(t, "34.1.15.62")
    assert re.search(r"issuer acme \{\s*profile shortlived\s*\}", ip)
    assert re.search(r"^\s*default_sni 34\.1\.15\.62$", t, re.M)
    assert re.search(r"^\s*protocols h1 h2$", t, re.M)


def test_02_le_proxy_ne_publie_que_l_application():
    t = actif(CADDYFILE)
    assert re.findall(r"^\s*reverse_proxy\s+(.+)$", t, re.M) == ["127.0.0.1:8020"]
    assert not re.search(r"\b(file_server|php_fastcgi|root|redir)\b", t)
    for port in AUTRES_PORTS:
        assert not re.search(rf"\b{port}\b", t), port
    assert re.search(r"handle /metrics\* \{\s*respond 404\s*\}", t)


def test_03_le_mot_de_passe_garde_tout_et_reste_hors_du_depot():
    t = actif(CADDYFILE)
    commun = bloc(t, "(senpai_acces)")
    garde = commun.index(f"import {ACCES}")
    assert garde < commun.index("handle"), "l'accès d'abord, avant toute réponse"
    for adresse in sites(t):
        assert "import senpai_acces" in bloc(t, adresse), adresse
    assert "basic_auth" not in t  # la paire n'est que dans le fichier de Max
    assert not re.search(r"\$2[aby]\$\d\d\$", CADDYFILE.read_text(encoding="utf-8"))


def test_04_non_referencement_sur_toutes_les_reponses():
    """Immédiat : ni suppression d'en-tête ni `defer` dans le bloc (essai du
    7 décembre : un bloc différé ne s'applique pas au 401 de `basic_auth`)."""
    commun = bloc(actif(CADDYFILE), "(senpai_acces)")
    entetes = re.findall(r"^\s*header\b.*$", commun, re.M)
    assert [e.strip() for e in entetes] == [
        'header X-Robots-Tag "noindex, nofollow, noarchive"'
    ]
    assert "defer" not in commun
    assert commun.index("header X-Robots-Tag") < commun.index(f"import {ACCES}")


def test_05_le_journal_ne_garde_ni_requete_ni_en_tete_et_reste_borne():
    journal = bloc(bloc(actif(CADDYFILE), "(senpai_acces)"), "log")
    assert "output file /var/log/caddy/senpai_acces.log" in journal
    for ligne in (
        "roll_size 10MiB",
        "roll_keep 5",
        "roll_keep_for 720h",
        "wrap json",
        'request>uri regexp "[?].*" ""',
        "request>headers delete",
        "resp_headers delete",
    ):
        assert re.search(rf"^\s*{re.escape(ligne)}$", journal, re.M), ligne


def test_06_l_installeur_n_ouvre_que_80_et_443_en_tcp():
    regles = [
        ligne.strip()
        for ligne in actif(INSTALLER).splitlines()
        if re.match(r"\s*(regle_ufw|ufw)\s", ligne)
    ]
    assert regles == ["regle_ufw allow 80/tcp", "regle_ufw allow 443/tcp"]


def test_07_l_installeur_ne_lit_jamais_le_fichier_de_l_acces():
    usages = [
        ligne.strip()
        for ligne in actif(INSTALLER).splitlines()
        if "$ACCES" in ligne or ACCES in ligne
    ]
    assert usages
    for ligne in usages:
        assert not re.search(r"\b(cat|head|tail|less|grep|sed|awk|source|cp)\b", ligne)
        assert not re.search(r"<\s*\"?\$ACCES", ligne), ligne


def test_08_le_caddy_est_epingle_et_sa_cle_verifiee():
    t = INSTALLER.read_text(encoding="utf-8")
    assert re.search(r'^CADDY_VERSION="2\.11\.9"$', t, re.M)
    assert re.search(
        r'^CADDY_CLE_EMPREINTE="65760C51EDEA2017CEA2CA15155B6D79CA56EA34"$', t, re.M
    )
    assert "retenir caddy" in t
    # Masqué avant l'installation : le paquet ne démarre rien avant la phase `acces`.
    paquet = t[t.index("phase_paquet() {") : t.index("phase_acces() {")]
    assert paquet.index("systemctl mask caddy.service") < paquet.index("apt_installer")


def jouer_verifier_acces(
    tmp: Path, *, present: bool, etat: str
) -> subprocess.CompletedProcess[str]:
    fichier = tmp / "senpai_acces.caddy"
    if present:
        fichier.write_text(
            "contenu factice qui ne doit jamais sortir\n", encoding="utf-8"
        )
    script = (
        f"source {INSTALLER}\n"
        f"ACCES={fichier}\n"
        f"stat() {{ echo '{etat}'; }}\n"
        "verifier_acces\n"
    )
    return subprocess.run(  # nosec B603 B607 — bash, chemin du dépôt
        ["bash", "-c", script], capture_output=True, text=True, check=False
    )


@pytest.mark.parametrize(
    ("present", "etat", "code"),
    [
        (False, "600 caddy:caddy", 1),
        (True, "644 caddy:caddy", 1),
        (True, "600 root:root", 1),
        (True, "600 caddy:caddy", 0),
    ],
    ids=["absent", "lisible-de-tous", "mauvais-proprietaire", "conforme"],
)
def test_09_le_fichier_de_l_acces_verifie_sans_etre_lu(
    tmp_path: Path, present: bool, etat: str, code: int
):
    r = jouer_verifier_acces(tmp_path, present=present, etat=etat)
    assert r.returncode == code, r.stderr
    assert "contenu factice" not in r.stdout + r.stderr


def test_10_les_scripts_se_lisent_sans_erreur_de_syntaxe():
    r = subprocess.run(  # nosec B603 B607 — bash, chemin du dépôt
        ["bash", "-n", str(INSTALLER)], capture_output=True, text=True, check=False
    )
    assert r.returncode == 0, r.stderr


def test_11_aucun_motif_que_les_hooks_refusent(tmp_path: Path):
    relire = relecture_reelle(tmp_path)
    for chemin in (CADDYFILE, INSTALLER):
        assert relire(chemin.read_text(encoding="utf-8")) == [], chemin.name
