"""Ce que chaque appelant doit attraper, confronte a ce que le service leve.

Le defaut 24 — tout refus d'acces ressortait en 500 — n'etait pas une faute de
logique mais un **ecart de contrat** : la route attrapait `PermissionError`,
le service levait une `AccessRefused` qui n'en etait pas une, et 426 tests
passaient parce que le faux du test, lui, levait `PermissionError`.

La garde compare les familles d'exceptions au lieu de les supposer parentes.
"""

from __future__ import annotations

import ast
import inspect
from pathlib import Path

from maintidoc.mcp_server.approvals import ApprovalError
from maintidoc.mcp_server.service import AccessRefused, MaintenanceService, ToolError


def test_a_refusal_is_a_permission_error_for_generalist_callers() -> None:
    """L'API attrape `PermissionError` ; elle ne connait pas `ToolError`."""
    assert issubclass(AccessRefused, PermissionError)
    assert issubclass(AccessRefused, ToolError)


def test_an_approval_error_is_not_a_tool_error() -> None:
    """Le fait qui a failli se reperdre dans l'interface.

    Les deux familles sont soeurs, pas parentes : tout appelant de
    `create_ticket` doit attraper les deux. `server.py` le fait deja ;
    l'onglet de maintenance ne le faisait pas quand il a ete ecrit.
    """
    assert not issubclass(ApprovalError, ToolError)
    assert not issubclass(ApprovalError, PermissionError)


def _noms_attrapes(handler: ast.ExceptHandler) -> set[str]:
    cible = handler.type
    if cible is None:
        return {"*"}
    noeuds = cible.elts if isinstance(cible, ast.Tuple) else [cible]
    return {n.id if isinstance(n, ast.Name) else getattr(n, "attr", "?") for n in noeuds}


def test_every_caller_of_create_ticket_handles_both_families() -> None:
    """Lecture de l'arbre syntaxique, pas du texte du fichier.

    Premiere version de cette garde : elle cherchait la **chaine**
    `ApprovalError` dans le fichier. Le defaut reintroduit, elle est restee au
    vert — parce que le commentaire qui explique le defaut contient le mot.
    Une garde satisfaite par sa propre documentation ne mesure rien, et c'est
    le troisieme piege de ce genre de la journee.

    On lit donc les clauses `except` qui enveloppent reellement l'appel.
    """
    racine = Path(inspect.getfile(MaintenanceService)).parents[1]
    manquants: list[str] = []

    for fichier in racine.rglob("*.py"):
        arbre = ast.parse(fichier.read_text(encoding="utf-8"))
        for noeud in ast.walk(arbre):
            if not isinstance(noeud, ast.Try):
                continue
            appelle = any(
                isinstance(sous, ast.Call)
                and getattr(sous.func, "attr", None) == "create_ticket"
                for corps in noeud.body
                for sous in ast.walk(corps)
            )
            if not appelle:
                continue
            attrapes = set().union(*(_noms_attrapes(h) for h in noeud.handlers))
            if "*" in attrapes or "Exception" in attrapes:
                continue
            if "ApprovalError" not in attrapes:
                manquants.append(f"{fichier.name}:{noeud.lineno} attrape {sorted(attrapes)}")

    assert manquants == [], (
        "ces appels a create_ticket n'attrapent pas ApprovalError, "
        f"donc un jeton rejoue y remonte en trace brute : {manquants}"
    )
