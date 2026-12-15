"""`outils/fidelite.sh` — la fidélité du schéma, hors des migrations attendues en
attente (corpus v3, spec 02 ; décision de Max du 9 décembre 2026, option (a) de
l'arrêt 1).

Le script rejoue le dépôt sur une base jetable et compare son schéma à une référence.
Les migrations déclarées en attente en production
(`verification/migrations_en_attente.tsv`, la liste de l'état d'apimanga) ne sont pas
rejouées ; une migration absente de la référence sans être listée l'est toujours, et
fait échouer la comparaison.

Le script est joué pour de vrai (Docker, `pg_dump`, `psql`), contre une base de
RÉFÉRENCE jetable du harnais, toujours nommée : jamais `apimanga`. La liste est lue par
`verification/migrations_en_attente.py`, chargé par `CONTROLE_ATTENTES` comme dans
l'état d'apimanga ; le test pointe cette variable sur une copie du module, posée à côté
d'une liste à lui. Les migrations sont prises dans le dépôt : le test suit les
migrations à venir sans changer.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest
from conftest import RACINE, harnais, migrate

SCRIPT = RACINE / "outils" / "fidelite.sh"
MODULE_ATTENTES = RACINE.parent / "verification" / "migrations_en_attente.py"
#: Une migration qui change le schéma `manga` (fonction `manga.normaliser`, index de
#: trigrammes) : sa présence ou son absence se voit au diff. Une migration appliquée
#: est immuable : ce repère ne bouge pas.
TEMOIN = "028"


def versions() -> list[str]:
    return [m.version for m in migrate.decouvrir()]


def liste(dossier: Path, attendues: list[str]) -> Path:
    """Une copie du module de l'état d'apimanga, et sa liste à côté ; rend le module."""
    dossier.mkdir()
    module = dossier / MODULE_ATTENTES.name
    shutil.copyfile(MODULE_ATTENTES, module)
    (dossier / "migrations_en_attente.tsv").write_text(
        "# version\tmotif\tappliquée en production par\n"
        + "".join(f"{v}\tessai\tessai\n" for v in attendues),
        encoding="utf-8",
    )
    return module


def jouer(reference: str, module: Path) -> subprocess.CompletedProcess:
    for outil in ("docker", "pg_dump", "psql", "uv"):
        if shutil.which(outil) is None:
            pytest.fail(f"{outil} introuvable : la fidélité ne peut pas être éprouvée")
    env = {
        "PATH": os.environ["PATH"],
        "HOME": os.environ.get("HOME", "/tmp"),
        "CONTROLE_ATTENTES": str(module),
    }
    env |= {k: v for k, v in os.environ.items() if k.startswith(("UV_", "DOCKER_"))}
    return subprocess.run(
        ["bash", str(SCRIPT), reference],
        cwd=RACINE,
        env=env,
        capture_output=True,
        text=True,
        timeout=600,
    )


@pytest.fixture
def reference_avant_temoin(conteneur_postgres) -> str:
    """La référence : une base jetable migrée jusqu'à la migration qui précède le
    témoin."""
    precedente = versions()[versions().index(TEMOIN) - 1]
    with harnais.base_vide(conteneur_postgres) as dsn:
        harnais.migrer(dsn, precedente)
        yield dsn


def test_une_migration_en_attente_n_est_pas_comparee(reference_avant_temoin, tmp_path):
    """Le témoin et tout ce qui le suit sont listés en attente : rien n'est rejoué
    au-delà de la référence, le diff est vide."""
    attendues = [v for v in versions() if v >= TEMOIN]
    r = jouer(reference_avant_temoin, liste(tmp_path / "attentes", attendues))
    assert r.returncode == 0, r.stdout + r.stderr
    assert "DIFF VIDE" in r.stdout
    assert f"non rejouées : {', '.join(attendues)}" in r.stdout


def test_une_migration_absente_et_non_listee_fait_echouer(
    reference_avant_temoin, tmp_path
):
    """Tout ce qui suit le témoin est listé, pas le témoin : il est rejoué, la
    référence ne le porte pas, la fidélité échoue et le diff le montre."""
    attendues = [v for v in versions() if v > TEMOIN]
    r = jouer(reference_avant_temoin, liste(tmp_path / "attentes", attendues))
    assert r.returncode == 1, r.stdout + r.stderr
    assert "ÉCARTS" in r.stdout and "normaliser" in r.stdout


def test_une_attente_qui_n_est_pas_en_fin_de_liste_est_refusee(
    reference_avant_temoin, tmp_path
):
    """Le témoin seul en attente, suivi de migrations rejouées : `--target` ne peut
    pas l'écarter ; refus, avant toute base jetable."""
    assert versions()[-1] > TEMOIN, "témoin : des migrations suivent la 028"
    r = jouer(reference_avant_temoin, liste(tmp_path / "attentes", [TEMOIN]))
    assert r.returncode != 0
    assert "ne sont pas les dernières du dépôt" in r.stderr
    assert "base jetable" not in r.stdout, "refus avant le conteneur"
