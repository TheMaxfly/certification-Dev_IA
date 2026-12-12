"""La collecte de pytest du module 05 est bornée à son dossier de tests (dette 9 du
corpus v3, spec 07).

Le 2026-12-11, un fichier `test_*.py` laissé hors dépôt sous `data/` a été ramassé par
`make verify` sur le poste (pas sur GitHub, où le dossier n'existe pas). Le test joue la
vraie configuration du module, recopiée dans un dossier jetable : un test sous `tests/`
est ramassé, un leurre sous `data/rapports/` ne l'est pas.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

MODULE = Path(__file__).resolve().parents[1]


def test_un_leurre_hors_du_dossier_des_tests_n_est_pas_ramasse(tmp_path: Path):
    shutil.copy(MODULE / "pyproject.toml", tmp_path / "pyproject.toml")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_ordinaire.py").write_text(
        "def test_ordinaire():\n    pass\n", encoding="utf-8"
    )
    leurre = tmp_path / "data" / "rapports"
    leurre.mkdir(parents=True)
    (leurre / "test_leurre.py").write_text(
        "def test_leurre():\n    pass\n", encoding="utf-8"
    )

    sortie = subprocess.run(  # noqa: S603 — l'interpréteur courant, sans shell
        [
            sys.executable,
            "-m",
            "pytest",
            "--collect-only",
            "-q",
            "-p",
            "no:cacheprovider",
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )

    assert sortie.returncode == 0, sortie.stdout + sortie.stderr
    assert "tests/test_ordinaire.py::test_ordinaire" in sortie.stdout
    assert "test_leurre" not in sortie.stdout
    assert "1 test collected" in sortie.stdout
