"""Trois agents, un orchestrateur — et le moindre privilege entre eux.

Ce que ces tests fixent :

* le graphe est bien compose de trois sous-graphes, pas d'un seul decoupe en
  commentaires ;
* chaque agent ne tient que les outils de son role : l'agent documentaire ne
  peut pas creer de ticket, l'agent redacteur n'a aucun outil externe ;
* la passation se fait dans l'ordre, et l'agent maintenance — le seul qui
  ecrit — n'est appele que sur une reponse qui a tenu ;
* l'interruption humaine, levee **a l'interieur** du sous-graphe maintenance,
  traverse toujours l'arret du processus.
"""

from __future__ import annotations

import json

import pytest

from maintidoc.agent import BudgetTracker, MaintiDocGraph, initial_state
from maintidoc.agent.agents import ReadOnlyMaintenance
from maintidoc.agent.checkpointing import build_checkpointer
from maintidoc.contracts import Principal
from maintidoc.mcp_server import (
    ApprovalSigner,
    MaintenanceRepository,
    MaintenanceService,
    seed,
)
from test_phase7 import CITE, SAN, TECH, THERMAL, FakeRetriever, _answer_json, _answerer

AGENTS = ("agent_documentaire", "agent_redacteur", "agent_maintenance")


@pytest.fixture
def service():
    repository = MaintenanceRepository()
    seed(repository)
    yield MaintenanceService(repository, ApprovalSigner("secret-de-test"))
    repository.close()


def _state(principal: Principal = TECH, **overrides):
    base = initial_state("Que signifie le voyant orange fixe ?", principal, BudgetTracker())
    base.update(overrides)
    return base


def _agents_in(trace: list[str]) -> list[str]:
    return [entry.removeprefix("agent: ") for entry in trace if entry.startswith("agent: ")]


def test_le_graphe_est_compose_de_trois_sous_graphes(service):
    graph = MaintiDocGraph(FakeRetriever(), _answerer(), service=service)
    noeuds = set(graph.graph.get_graph().nodes)
    assert set(AGENTS) <= noeuds
    assert [agent.name for agent in graph.agents] == list(AGENTS)
    # Chaque agent porte son propre graphe compile, avec ses propres noeuds.
    assert {"check_access", "retrieve", "consult_history"} <= set(
        graph.documentaire.build().get_graph().nodes
    )
    assert {"compose", "verify"} <= set(graph.redacteur.build().get_graph().nodes)
    assert {"draft_ticket", "await_approval", "create_ticket"} <= set(
        graph.maintenance.build().get_graph().nodes
    )


def test_l_agent_documentaire_ne_peut_pas_ecrire(service):
    """Une injection « cree un ticket » arrive chez un agent sans ce moyen."""
    graph = MaintiDocGraph(FakeRetriever(), _answerer(), service=service)
    lecture = graph.documentaire.history
    assert isinstance(lecture, ReadOnlyMaintenance)
    for outil in ("create_ticket", "prepare_approval"):
        assert not hasattr(lecture, outil)
    assert "create_ticket" not in graph.documentaire.tools


def test_l_agent_redacteur_n_a_aucun_outil_externe(service):
    graph = MaintiDocGraph(FakeRetriever(), _answerer(), service=service)
    for attribut in ("retriever", "service", "history"):
        assert not hasattr(graph.redacteur, attribut)
    for attribut in ("retriever", "answerer", "history"):
        assert not hasattr(graph.maintenance, attribut)
    assert graph.maintenance.tools == ("prepare_approval", "create_ticket")


def test_la_passation_suit_l_ordre_des_trois_agents(service):
    graph = MaintiDocGraph(
        FakeRetriever(), _answerer(_answer_json(THERMAL, CITE)), service=service
    )
    graph.run(_state(equipment_id=SAN, wants_ticket=True), thread_id="passation")
    result = graph.resume({"approved": True}, thread_id="passation")

    assert _agents_in(result["trace"]) == list(AGENTS)
    assert result["outcome"]["status"] == "ticket_created"
    trace = result["trace"]
    # Chaque etape a lieu chez le bon agent : apres son entree, avant le suivant.
    debut = {nom: trace.index(f"agent: {nom}") for nom in AGENTS}
    historique = trace.index("consult_history (MCP)")
    assert debut["agent_documentaire"] < historique < debut["agent_redacteur"]
    assert debut["agent_redacteur"] < trace.index("compose") < debut["agent_maintenance"]
    assert debut["agent_maintenance"] < trace.index("create_ticket")


def test_une_clarification_n_atteint_jamais_l_agent_maintenance(service):
    clarification = json.dumps(
        {
            "status": "needs_clarification",
            "answer": "Le modele doit etre confirme.",
            "citations": [],
            "uncertainties": [],
            "clarification_question": "Pouvez-vous photographier la plaque ?",
            "proposed_action": None,
        }
    )
    graph = MaintiDocGraph(FakeRetriever(), _answerer(clarification), service=service)
    result = graph.run(_state(equipment_id=SAN, wants_ticket=True), thread_id="clarif")
    assert "agent_maintenance" not in _agents_in(result["trace"])
    assert graph.pending_approval(thread_id="clarif") is None
    assert result["outcome"]["detail"] == "Pouvez-vous photographier la plaque ?"


def test_un_acces_refuse_arrete_avant_l_agent_redacteur(service):
    retriever = FakeRetriever()
    graph = MaintiDocGraph(retriever, _answerer(), service=service)
    personne = Principal(user_id="intrus", groups=frozenset())
    result = graph.run(_state(personne), thread_id="refus")
    assert _agents_in(result["trace"]) == ["agent_documentaire"]
    assert result["outcome"]["status"] == "access_denied"
    assert retriever.calls == 0


class _NoRetriever:
    def retrieve(self, *args, **kwargs):  # pragma: no cover - ne doit pas servir
        raise AssertionError("la reprise ne doit rien rechercher")


def test_l_approbation_levee_dans_l_agent_maintenance_traverse_le_processus(
    service, tmp_path
):
    """Deux instances du graphe sur le meme fichier : celles de `agent ask
    --differer` puis de `agent approve`. La seconde n'a ni recherche ni modele."""
    path = tmp_path / "cp.sqlite3"
    premier = MaintiDocGraph(
        FakeRetriever(), _answerer(_answer_json(THERMAL, CITE)), service=service,
        checkpointer=build_checkpointer(path).saver,
    )
    avant = len(service.repository.open_tickets(SAN))
    premier.run(_state(equipment_id=SAN, wants_ticket=True), thread_id="fil-x")
    assert premier.pending_approval(thread_id="fil-x") is not None
    # Aucun ticket tant que l'humain n'a pas tranche.
    assert len(service.repository.open_tickets(SAN)) == avant

    second = MaintiDocGraph(
        _NoRetriever(), None, service=service,  # type: ignore[arg-type]
        checkpointer=build_checkpointer(path).saver,
    )
    attente = second.pending_approval(thread_id="fil-x")
    assert attente is not None and attente["action"] == "create_ticket"
    result = second.resume({"approved": True}, thread_id="fil-x")
    assert result["outcome"]["status"] == "ticket_created"
    assert _agents_in(result["trace"]) == list(AGENTS)
    assert len(service.repository.open_tickets(SAN)) == avant + 1


def test_chaque_agent_se_decrit(service):
    graph = MaintiDocGraph(FakeRetriever(), _answerer(), service=service)
    fiche = graph.describe_agents()
    assert [ligne["agent"] for ligne in fiche] == list(AGENTS)
    assert all(ligne["role"] for ligne in fiche)
    assert fiche[0]["outils"] == ["recherche_hybride", "get_equipment_history"]
    assert fiche[1]["outils"] == ["vlm", "verification_des_citations"]
    assert fiche[2]["outils"] == ["prepare_approval", "create_ticket"]
