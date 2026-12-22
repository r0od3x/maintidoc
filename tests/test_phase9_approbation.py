"""Phase 9 — l'approbation humaine survit au processus (defaut 10, §13.3).

La phase 4 avait montre l'interruption, mais dans un seul processus : la CLI
persistait l'etat puis le reprenait aussitot par `input()`. L'interruption
etait donc decorative — rien ne prouvait qu'une approbation en attente
survivait a quoi que ce soit, et `MemorySaver` garantissait le contraire.

La propriete a prouver n'est pas « le graphe s'arrete », c'est : **aucun
ticket n'existe tant qu'un humain n'a pas tranche, et l'attente traverse
l'arret du processus**.
"""

from __future__ import annotations

from maintidoc.agent.checkpointing import build_checkpointer


def test_memory_is_never_passed_off_as_durable():
    """Une approbation perdue en silence est pire qu'une perte annoncee."""
    checkpointing = build_checkpointer(None)
    assert checkpointing.durable is False
    assert "memoire" in checkpointing.reason.lower()


def test_a_path_yields_a_durable_saver(tmp_path):
    checkpointing = build_checkpointer(tmp_path / "cp.sqlite3")
    assert checkpointing.durable is True
    assert (tmp_path / "cp.sqlite3").exists()


def test_the_saver_is_readable_by_a_second_saver(tmp_path):
    """Le coeur du defaut 10 : relire l'etat par une AUTRE instance.

    Deux `SqliteSaver` sur le meme fichier tiennent lieu ici des deux
    processus de la demonstration. Si l'etat ne traversait pas la frontiere,
    le second ne verrait rien.
    """
    path = tmp_path / "cp.sqlite3"
    first = build_checkpointer(path).saver
    config = {"configurable": {"thread_id": "fil-1", "checkpoint_ns": ""}}
    first.put(
        config,
        {
            "v": 1,
            "id": "chk-1",
            "ts": "2026-12-22T22:00:00+00:00",
            "channel_values": {"question": "voyant orange"},
            "channel_versions": {},
            "versions_seen": {},
        },
        {"source": "update", "step": 1},
        {},
    )

    second = build_checkpointer(path).saver
    restored = second.get(config)
    assert restored is not None
    assert restored["channel_values"]["question"] == "voyant orange"


def test_the_cli_exposes_a_separate_approval_command():
    """`approve` existe et ne demande ni recherche ni modele."""
    from maintidoc.agent.cli import build_parser

    args = build_parser().parse_args(["approve", "--thread", "fil-x", "--oui"])
    assert args.thread == "fil-x"
    assert args.oui is True
    # `approve` ne seme jamais la base : il tranche une decision deja prise.
    assert args.seed is False


def test_refusing_is_the_default_of_the_approval_command():
    """Sans `--oui`, on refuse. Le defaut d'un geste destructif doit etre non."""
    from maintidoc.agent.cli import build_parser

    args = build_parser().parse_args(["approve", "--thread", "fil-x"])
    assert args.oui is False
