"""Persistance de l'etat du graphe (defaut 10).

`MemorySaver` garde l'etat en memoire vive. Une approbation en attente — donc
un ticket de maintenance soumis a validation humaine — disparait avec le
processus. C'est le cas qui compte : quelqu'un suspend la decision justement
parce qu'il part demander un avis, et c'est a ce moment-la que l'etat doit
survivre.

Le module choisit un enregistreur durable quand il est disponible, et dit
clairement quand il ne l'est pas. Il ne feint jamais la durabilite : une
approbation perdue en silence est pire qu'une approbation qu'on sait volatile.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True, slots=True)
class Checkpointing:
    """L'enregistreur retenu, et la raison du choix."""

    saver: Any
    durable: bool
    reason: str


def build_checkpointer(path: Path | None = None) -> Checkpointing:
    """Rend un enregistreur durable si possible, sinon celui en memoire.

    `path` a None demande explicitement la memoire vive : c'est le cas des
    tests, ou la durabilite n'apporte rien et ou un fichier laisserait des
    traces entre les cas.
    """
    from langgraph.checkpoint.memory import MemorySaver

    if path is None:
        return Checkpointing(
            MemorySaver(), False, "memoire vive demandee explicitement"
        )

    try:
        from langgraph.checkpoint.sqlite import SqliteSaver
    except ImportError:
        return Checkpointing(
            MemorySaver(),
            False,
            "langgraph-checkpoint-sqlite absent : une approbation en attente "
            "ne survivra pas au redemarrage (defaut 10)",
        )

    path.parent.mkdir(parents=True, exist_ok=True)
    # `from_conn_string` rend un gestionnaire de contexte ; le graphe vit plus
    # longtemps qu'un bloc `with`, donc la connexion est ouverte directement.
    import sqlite3

    connection = sqlite3.connect(str(path), check_same_thread=False)
    saver = SqliteSaver(connection)
    saver.setup()
    return Checkpointing(saver, True, f"etat persiste dans {path}")
