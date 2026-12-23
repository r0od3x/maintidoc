"""Orchestration LangGraph : un orchestrateur, trois agents.

    agent_documentaire  ->  agent_redacteur  ->  [agent_maintenance]  ->  finish
    (acces, recherche,      (reponse citee,       (brouillon, interruption
     historique MCP)         verification)         humaine, ticket MCP)

Chaque agent est un sous-graphe compile a part (`agents.py`) qui ne tient que
les outils de son role. L'orchestrateur ne fait que router : il appelle
l'agent maintenance seulement si la reponse a tenu (`answered`) et qu'un
ticket est demande — une reponse non sourcee ou ambigue ne devient jamais une
demande d'intervention.

LangGraph gere l'etat, les transitions et l'interruption ; les budgets sont
appliques dans les noeuds, parce qu'une arete ne peut pas refuser d'etre
prise. L'approbation humaine est une vraie interruption adossee au
checkpointer de l'orchestrateur, que les sous-graphes heritent : l'execution
s'arrete dans l'agent maintenance, l'etat est persiste, et rien ne reprend
avant une decision — y compris depuis un autre processus.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, StateGraph

from maintidoc.agent.agents import (
    DocumentaryAgent,
    MaintenanceAgent,
    ReadOnlyMaintenance,
    WriterAgent,
    describe,
)
from maintidoc.agent.state import AgentState
from maintidoc.contracts import AnswerStatus
from maintidoc.generation.answering import Answerer
from maintidoc.mcp_server.service import MaintenanceService
from maintidoc.retrieval.retriever import Retriever


class MaintiDocGraph:
    """L'orchestrateur : construit les trois agents et les enchaine."""

    def __init__(
        self,
        retriever: Retriever,
        answerer: Answerer,
        *,
        service: MaintenanceService | None = None,
        top_k: int = 6,
        release_encoders: bool = False,
        checkpointer: Any | None = None,
        equipment_codes: Iterable[str] = (),
    ) -> None:
        self.documentaire = DocumentaryAgent(
            retriever,
            ReadOnlyMaintenance(service) if service is not None else None,
            top_k=top_k,
            release_encoders=release_encoders,
            # Les codes du corpus indexe, pour reconnaitre le modele cite dans
            # la question. Vides : aucune preference, recherche inchangee.
            equipment_codes=equipment_codes,
        )
        self.redacteur = WriterAgent(answerer)
        self.maintenance = MaintenanceAgent(service)
        # Defaut 10 : `MemorySaver` perdait une approbation en attente au
        # redemarrage. Le CLI et l'API passent un `SqliteSaver`.
        self.checkpointer = checkpointer or MemorySaver()
        self.graph = self._build()

    @property
    def agents(self):
        return (self.documentaire, self.redacteur, self.maintenance)

    def describe_agents(self) -> list[dict[str, Any]]:
        return describe(self.agents)

    @staticmethod
    def finish(state: AgentState) -> AgentState:
        if state.get("outcome") is None:
            answer = state.get("answer")
            status = answer.status.value if answer else "failed"
            # Defaut 19 : une demande de clarification arrivait au technicien
            # **sans la question**. Le contrat exige une
            # `clarification_question` non vide pour ce statut : elle etait
            # produite, validee, puis jetee a l'affichage.
            detail = ""
            if answer is not None and answer.status is AnswerStatus.NEEDS_CLARIFICATION:
                detail = (answer.clarification_question or "").strip()
            state["outcome"] = {"status": status, "detail": detail}
        return state

    # --- routage entre agents ----------------------------------------------

    @staticmethod
    def _after_documentaire(state: AgentState) -> str:
        return "stop" if state.get("outcome") else "redacteur"

    @staticmethod
    def _after_redacteur(state: AgentState) -> str:
        """Route sur le statut de la reponse elle-meme.

        Un ticket n'est prepare que depuis une reponse qui a tenu : une reponse
        non sourcee ou ambigue ne doit pas devenir une demande d'intervention.
        """
        if state.get("outcome"):
            return "stop"
        answer = state.get("answer")
        if answer is None or answer.status is not AnswerStatus.ANSWERED:
            return "stop"
        if state.get("wants_ticket") and state.get("equipment_id"):
            return "maintenance"
        return "stop"

    def _build(self):
        graph = StateGraph(AgentState)
        graph.add_node(self.documentaire.name, self.documentaire.build())
        graph.add_node(self.redacteur.name, self.redacteur.build())
        graph.add_node(self.maintenance.name, self.maintenance.build())
        graph.add_node("finish", self.finish)

        graph.set_entry_point(self.documentaire.name)
        graph.add_conditional_edges(
            self.documentaire.name, self._after_documentaire,
            {"redacteur": self.redacteur.name, "stop": "finish"},
        )
        graph.add_conditional_edges(
            self.redacteur.name, self._after_redacteur,
            {"maintenance": self.maintenance.name, "stop": "finish"},
        )
        graph.add_edge(self.maintenance.name, "finish")
        graph.add_edge("finish", END)
        return graph.compile(checkpointer=self.checkpointer)

    # --- running ----------------------------------------------------------

    def run(self, state: AgentState, *, thread_id: str = "default") -> dict[str, Any]:
        config = {"configurable": {"thread_id": thread_id}}
        return self.graph.invoke(state, config=config)

    def resume(self, decision: dict[str, Any], *, thread_id: str = "default") -> dict[str, Any]:
        from langgraph.types import Command

        config = {"configurable": {"thread_id": thread_id}}
        return self.graph.invoke(Command(resume=decision), config=config)

    def pending_approval(self, *, thread_id: str = "default") -> dict[str, Any] | None:
        """The payload the human is being asked to decide on, if any."""
        config = {"configurable": {"thread_id": thread_id}}
        snapshot = self.graph.get_state(config)
        for task in snapshot.tasks:
            for request in getattr(task, "interrupts", ()) or ():
                return request.value
        return None
