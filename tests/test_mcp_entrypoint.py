"""Le point d'entree du serveur MCP servait une base vide sans le dire.

`python -m maintidoc.mcp_server --user chef-maint` — l'invocation que donne la
docstring du module, moins son argument facultatif — ouvrait
`MaintenanceRepository(None)`. Le depot faisait `str(path)`, ce qui vaut
« None » : un nom de fichier parfaitement valide. Il creait donc une base
vide nommee `None` dans le repertoire courant, appliquait le schema, et
repondait a chaque appel d'outil :

    {"error": "Equipement inconnu ou acces non autorise"}

Un refus de securite credible, pour une base qui ne contenait rien. C'est le
pire mode de defaillance du depot : il **ressemble** a un controle d'acces qui
fonctionne. Les quatre cent douze tests passaient, parce qu'aucun n'appelait
le point d'entree sans `--database`.

Deux verrous ici : le defaut de l'analyseur d'arguments, et le refus du depot
d'interpreter `None` comme un chemin.
"""

from __future__ import annotations

import pytest

from maintidoc.mcp_server.repository import MaintenanceRepository


def test_the_repository_refuses_a_none_path() -> None:
    """`None` n'est pas un chemin : le dire, plutot que de le stringifier."""
    with pytest.raises(ValueError, match="None"):
        MaintenanceRepository(None)


def test_in_memory_is_still_accepted() -> None:
    """Le refus ne doit pas emporter le mode memoire, utilise par les tests."""
    repository = MaintenanceRepository(":memory:")
    try:
        assert repository.groups_of("personne") == frozenset()
    finally:
        repository.close()


def test_the_server_defaults_to_the_project_database() -> None:
    """Sans `--database`, le serveur vise la base du projet, pas « None ».

    Le defaut est compare aux trois autres appelants du depot, qui le
    calculent tous de la meme facon : une divergence ici signifie que l'un des
    quatre lit une autre base.
    """
    from maintidoc.config import CORPUS_DIR
    from maintidoc.mcp_server.__main__ import build_parser

    args = build_parser().parse_args(["--user", "chef-maint"])
    assert args.database is not None
    assert args.database == CORPUS_DIR / "derived" / "maintenance.sqlite3"
    assert args.database.name == "maintenance.sqlite3"


def test_an_explicit_database_still_wins() -> None:
    """Le defaut ne doit pas masquer un chemin donne a la main."""
    from pathlib import Path

    from maintidoc.mcp_server.__main__ import build_parser

    args = build_parser().parse_args(
        ["--user", "chef-maint", "--database", "autre.sqlite3"]
    )
    assert args.database == Path("autre.sqlite3")
