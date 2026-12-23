"""Toutes les interfaces en ligne de commande doivent au moins savoir s'expliquer.

`python -m maintidoc.evaluation --help` levait `TypeError: %d format: a real
number is required, not dict`. La cause : argparse interpole les chaines
d'aide (`help % params`), et « Le seuil de 90 % de citations » y est lu comme
la conversion `% d`. Un pour cent litteral doit s'ecrire `%%`.

Le defaut etait invisible : aucune campagne n'appelle `--help`, et les 412
tests passaient. Il ne se manifestait que devant quelqu'un qui demande au
programme ce qu'il sait faire — c'est-a-dire exactement un jury.

Ces tests enumerent la surface et verifient qu'elle repond. Ils ne chargent
aucun modele : `--help` sort avant toute construction.
"""

from __future__ import annotations

import subprocess
import sys

import pytest

#: Chaque module expose une interface en ligne de commande. La liste est
#: ecrite a la main plutot que decouverte : un module retire de la surface
#: doit casser un test, pas disparaitre silencieusement de la couverture.
MODULES = (
    "maintidoc.agent",
    "maintidoc.evaluation",
    "maintidoc.generation",
    "maintidoc.ingestion",
    "maintidoc.retrieval",
    "maintidoc.security",
    "maintidoc.synth",
)


def _help(target: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", target, "--help"],
        capture_output=True, text=True, timeout=180, encoding="utf-8", errors="replace",
    )


@pytest.mark.parametrize("module", MODULES)
def test_module_help_does_not_crash(module: str) -> None:
    """`--help` sort en code 0 et imprime quelque chose d'utilisable."""
    done = _help(module)
    assert done.returncode == 0, (
        f"{module} --help a echoue :\n{done.stderr[-800:]}"
    )
    assert "usage" in done.stdout.lower()
    # Une trace d'exception dans la sortie standard compte comme un echec,
    # meme si le code de retour est 0.
    assert "Traceback" not in done.stdout


def test_a_literal_percent_in_help_is_escaped() -> None:
    """Non-regression directe : la chaine qui a casse `evaluation --help`.

    Le test porte sur le source et non sur l'execution, parce qu'un pour cent
    non echappe n'echoue que si argparse formate *cette* action — un
    sous-analyseur jamais affiche passerait inapercu.
    """
    import pathlib
    import re

    faulty: list[str] = []
    for path in pathlib.Path("src/maintidoc").rglob("*.py"):
        for number, line in enumerate(
            path.read_text(encoding="utf-8").splitlines(), start=1
        ):
            if "help=" not in line:
                continue
            for text in re.findall(r'help="([^"]*)"', line):
                # Un `%` suivi d'autre chose qu'un `%` est une conversion aux
                # yeux d'argparse. `%(default)s` reste legitime.
                stripped = text.replace("%%", "").replace("%(", "\x00(")
                if "%" in stripped:
                    faulty.append(f"{path}:{number} -> {text}")
    assert not faulty, "pour cent non echappe dans une chaine d'aide :\n" + "\n".join(faulty)
