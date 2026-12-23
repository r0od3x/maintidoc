"""L'interface Streamlit n'est jamais exercee par les tests : elle ne tourne
que dans un navigateur, et une faute de nom d'attribut n'y apparait qu'au
clic, dans l'onglet concerne.

Trois defauts du meme genre ont ete trouves de cette facon, chacun par un
essai manuel : `Evidence.text` au lieu de `excerpt` (onglet Preuves),
`StaticGroupDirectory()` sans son `mapping` (mode jeton), et
`Finding.suspicious` au lieu de `suspected` (onglet Securite). Les trois
sont passes au travers de 385 tests verts, parce qu'aucun ne lit `app.py`.

Ce fichier lit `app.py` sans l'executer et verifie que chaque attribut lu
sur un objet de contrat existe reellement. Il ne remplace pas un essai au
navigateur : il attrape seulement la faute de nom, qui est precisement
celle qui s'est repetee.
"""

from __future__ import annotations

import ast
import dataclasses
from pathlib import Path

import pytest

from maintidoc.contracts.answer import AnswerV1, Citation
from maintidoc.contracts.evidence import Evidence
from maintidoc.contracts.principal import Principal
from maintidoc.generation.answering import AnsweringResult
from maintidoc.mcp_server.models import Equipment, Intervention, Ticket
from maintidoc.mcp_server.service import CreatedTicket
from maintidoc.security.injection import Finding

APP = Path(__file__).resolve().parents[1] / "src" / "maintidoc" / "ui" / "app.py"

# Le nom de variable tel qu'il est ecrit dans app.py -> la classe attendue.
# Une variable absente de cette table n'est pas verifiee : la table dit ce
# que l'on sait, elle ne pretend pas couvrir toute l'interface.
BOUND = {
    "principal": Principal,
    "suspicion": Finding,
    "finding": Finding,
    "item": Evidence,
    # Onglet Maintenance (MCP), points 3 et 4 du §14. Ajoutes apres que la
    # garde a relevé `item.technician` : `Intervention` porte `outcome`, pas
    # de technicien, et l'onglet aurait leve AttributeError au premier
    # affichage d'un historique.
    "fiche": Equipment,
    "intervention": Intervention,
    "ticket": Ticket,
    "created": CreatedTicket,
    # Onglet Reponse. Absents de la table, et donc non verifies, alors meme
    # que l'onglet lisait `.status` sur un `AnsweringResult` qui n'en a pas.
    # La branche n'avait jamais tourne : la generation ne demarrait pas.
    "resultat": AnsweringResult,
    "reponse": AnswerV1,
    "citation": Citation,
}


def _public_names(cls: type) -> set[str]:
    """Les noms lisibles sur une instance : champs, proprietes, methodes."""
    names: set[str] = set(dir(cls))
    model_fields = getattr(cls, "model_fields", None)
    if model_fields:
        names |= set(model_fields)
    elif dataclasses.is_dataclass(cls):
        names |= {f.name for f in dataclasses.fields(cls)}
    return names


def _reads() -> list[tuple[str, str, int]]:
    tree = ast.parse(APP.read_text(encoding="utf-8"))
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            if node.value.id in BOUND:
                found.append((node.value.id, node.attr, node.lineno))
    return found


def test_the_table_still_matches_the_interface():
    """Si l'interface cesse de nommer ces variables, le test ne verifie plus
    rien et doit le dire, au lieu de passer en silence."""
    seen = {variable for variable, _, _ in _reads()}
    missing = sorted(set(BOUND) - seen)
    assert not missing, (
        f"app.py ne lit plus d'attribut sur {missing} : "
        "mettre BOUND a jour, sinon ce test ne protege plus rien."
    )


@pytest.mark.parametrize(
    ("variable", "attribute", "line"),
    [pytest.param(v, a, n, id=f"{v}.{a}:L{n}") for v, a, n in _reads()],
)
def test_every_attribute_the_interface_reads_exists(variable, attribute, line):
    cls = BOUND[variable]
    assert attribute in _public_names(cls), (
        f"app.py:{line} lit `{variable}.{attribute}`, "
        f"absent de {cls.__name__}. Champs reels : "
        f"{sorted(_public_names(cls) - set(dir(object)))}"
    )
