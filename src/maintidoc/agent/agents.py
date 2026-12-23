"""Les trois agents de MaintiDoc.

Le flux du cahier des charges (§6) se decoupe en trois responsabilites qui
n'ont pas besoin des memes droits :

    agent documentaire   verifier les acces, rechercher les sources,
                         consulter l'historique via MCP          LECTURE SEULE
    agent redacteur      construire et verifier la reponse        AUCUN OUTIL
    agent maintenance    preparer le ticket, attendre l'humain,
                         creer le ticket via MCP                  SEUL A ECRIRE

Chaque agent est un sous-graphe LangGraph compile a part, et ne recoit **que**
les outils de son role. Le moindre privilege est donc structurel, pas une
convention : l'agent documentaire tient une vue de lecture du service MCP qui
n'a pas de `create_ticket`, et l'agent redacteur ne tient ni le moteur de
recherche ni le service. Une injection dans un passage recupere qui
demanderait « cree un ticket » arrive chez un agent qui n'en a pas les moyens.

L'orchestrateur (`graph.py`) enchaine les trois et decide, sur le statut de
la reponse, si l'agent maintenance est appele.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from langgraph.graph import END, StateGraph
from langgraph.types import interrupt

from maintidoc.agent.budget import BudgetExceeded
from maintidoc.agent.state import AgentState
from maintidoc.contracts import TicketDraft
from maintidoc.generation.answering import Answerer
from maintidoc.generation.client import GenerationError
from maintidoc.mcp_server.approvals import ApprovalError
from maintidoc.mcp_server.service import MaintenanceService, ToolError
from maintidoc.retrieval.equipment import detect_model
from maintidoc.retrieval.retriever import AccessDenied, Retriever


def note(state: AgentState, message: str) -> None:
    state.setdefault("trace", []).append(message)


def warn(state: AgentState, message: str) -> None:
    state.setdefault("warnings", []).append(message)


def stop(state: AgentState, status: str, detail: str) -> AgentState:
    state["outcome"] = {"status": status, "detail": detail}
    note(state, f"arret: {status}")
    return state


def _stopped(state: AgentState) -> str:
    return "stop" if state.get("outcome") else "continue"


class ReadOnlyMaintenance:
    """La vue du service MCP donnee a l'agent documentaire.

    Deux outils de lecture, rien d'autre. Le serveur controle toujours les
    autorisations a chaque appel ; cette vue retire en plus l'outil d'ecriture
    a l'agent qui n'en a pas l'usage.
    """

    def __init__(self, service: MaintenanceService) -> None:
        self._service = service

    def get_equipment_history(self, *, user_id: str, equipment_id: str):
        return self._service.get_equipment_history(
            user_id=user_id, equipment_id=equipment_id
        )

    def get_open_tickets(self, *, user_id: str, equipment_id: str):
        return self._service.get_open_tickets(user_id=user_id, equipment_id=equipment_id)


class Agent:
    """Un agent : un nom, un role, ses outils, et son sous-graphe."""

    name: str
    role: str

    @property
    def tools(self) -> tuple[str, ...]:
        raise NotImplementedError

    def _enter(self, state: AgentState) -> AgentState:
        note(state, f"agent: {self.name}")
        return state

    def build(self):
        raise NotImplementedError


class DocumentaryAgent(Agent):
    """Agent 1 : rassemble les preuves. Lit, n'ecrit jamais."""

    name = "agent_documentaire"
    role = "Verifier les acces, rechercher les sources, consulter l'historique (MCP lecture)"

    def __init__(
        self,
        retriever: Retriever,
        history: ReadOnlyMaintenance | None = None,
        *,
        top_k: int = 6,
        release_encoders: bool = False,
        equipment_codes: Iterable[str] = (),
    ) -> None:
        self.retriever = retriever
        self.history = history
        self.top_k = top_k
        self.release_encoders = release_encoders
        self.equipment_codes = frozenset(equipment_codes)

    @property
    def tools(self) -> tuple[str, ...]:
        tools = ["recherche_hybride"]
        if self.history is not None:
            tools.append("get_equipment_history")
        return tuple(tools)

    def check_access(self, state: AgentState) -> AgentState:
        principal = state["principal"]
        note(state, "check_access")
        if not principal.can_read_anything:
            return stop(
                state, "access_denied",
                f"{principal.user_id} n'appartient a aucun groupe autorise",
            )
        return state

    def retrieve(self, state: AgentState) -> AgentState:
        budget = state["budget"]
        try:
            budget.spend_retrieval()
            budget.check_time()
        except BudgetExceeded as exc:
            return stop(state, "budget_exceeded", str(exc))

        note(state, f"retrieve (tour {budget.retrieval_rounds})")
        prefer = detect_model(state["question"], self.equipment_codes)
        if prefer:
            note(state, f"equipement reconnu: {prefer}")
        try:
            result = self.retriever.retrieve(
                state["question"],
                state["principal"],
                visual_query=state.get("visual_query"),
                prefer_documents=prefer,
                top_k=self.top_k,
            )
        except AccessDenied as exc:
            return stop(state, "access_denied", str(exc))

        state["bundle"] = result.bundle
        if not result.bundle.items:
            warn(state, "Aucune preuve recuperee")
        return state

    def consult_history(self, state: AgentState) -> AgentState:
        """Lecture MCP facultative, bornee par le budget MCP."""
        equipment_id = state.get("equipment_id")
        if self.history is None or not equipment_id:
            return state

        budget = state["budget"]
        try:
            budget.spend_mcp()
        except BudgetExceeded as exc:
            warn(state, str(exc))
            return state

        note(state, "consult_history (MCP)")
        try:
            interventions = self.history.get_equipment_history(
                user_id=state["principal"].user_id, equipment_id=equipment_id
            )
            state["history"] = [i.model_dump(mode="json") for i in interventions]
        except ToolError as exc:
            # Un refus d'outil est une information, pas un plantage.
            warn(state, f"Historique indisponible : {exc}")
        return state

    def handoff(self, state: AgentState) -> AgentState:
        """Passation a l'agent redacteur : la recherche est finie.

        Garder BGE-M3 en memoire pendant qu'Ollama charge six gigaoctets est la
        cause mesuree du SIGSEGV de la chaine complete sur le 7B. C'est l'agent
        qui tient les encodeurs qui les rend, au moment ou il passe la main.
        Desactive par defaut : une interface qui sert plusieurs questions
        paierait un rechargement a chaque fois.
        """
        if self.release_encoders:
            freed = self.retriever.release_encoders()
            if freed:
                note(state, f"encodeurs rendus : {', '.join(freed)}")
        return state

    @staticmethod
    def _after_retrieve(state: AgentState) -> str:
        if state.get("outcome"):
            return "stop"
        return "history" if state.get("equipment_id") else "handoff"

    def build(self):
        graph = StateGraph(AgentState)
        graph.add_node("enter", self._enter)
        graph.add_node("check_access", self.check_access)
        graph.add_node("retrieve", self.retrieve)
        graph.add_node("consult_history", self.consult_history)
        graph.add_node("handoff", self.handoff)
        graph.set_entry_point("enter")
        graph.add_edge("enter", "check_access")
        graph.add_conditional_edges(
            "check_access", _stopped, {"continue": "retrieve", "stop": END}
        )
        graph.add_conditional_edges(
            "retrieve", self._after_retrieve,
            {"history": "consult_history", "handoff": "handoff", "stop": END},
        )
        graph.add_edge("consult_history", "handoff")
        graph.add_edge("handoff", END)
        return graph.compile()


class WriterAgent(Agent):
    """Agent 2 : redige la reponse citee et la verifie. Aucun outil externe."""

    name = "agent_redacteur"
    role = "Construire la reponse citee (VLM) et verifier chaque citation"

    def __init__(self, answerer: Answerer) -> None:
        self.answerer = answerer

    @property
    def tools(self) -> tuple[str, ...]:
        return ("vlm", "verification_des_citations")

    def compose(self, state: AgentState) -> AgentState:
        bundle = state.get("bundle")
        if bundle is None:
            return stop(state, "failed", "Aucun dossier de preuves")

        budget = state["budget"]
        try:
            # Pas spend_model() : le client mesure le depense, une fois par
            # appel reel. Compter ici aussi facturerait deux fois le premier
            # appel et manquerait encore celui du verificateur.
            budget.check_time()
        except BudgetExceeded as exc:
            return stop(state, "budget_exceeded", str(exc))

        note(state, "compose")
        try:
            result = self.answerer.answer(bundle)
        except BudgetExceeded as exc:
            # Leve depuis l'appel : le client mesure l'horloge au retour, seul
            # moment ou l'on sait qu'une generation de 163 s n'a pas tenu en 60.
            return stop(state, "budget_exceeded", str(exc))
        except GenerationError as exc:
            return stop(state, "failed", f"Generation impossible : {exc}")

        state["answer"] = result.answer
        state["grounded"] = result.is_sourced
        for message in result.warnings:
            warn(state, message)
        return state

    def verify(self, state: AgentState) -> AgentState:
        """Constate ce que la redaction a produit. Les controles ont tourne dans `compose`."""
        answer = state.get("answer")
        if answer is None:
            return stop(state, "failed", "Aucune reponse produite")
        note(state, f"verify: {answer.status.value}")
        return state

    def build(self):
        graph = StateGraph(AgentState)
        graph.add_node("enter", self._enter)
        graph.add_node("compose", self.compose)
        graph.add_node("verify", self.verify)
        graph.set_entry_point("enter")
        graph.add_edge("enter", "compose")
        graph.add_conditional_edges(
            "compose", _stopped, {"continue": "verify", "stop": END}
        )
        graph.add_edge("verify", END)
        return graph.compile()


class MaintenanceAgent(Agent):
    """Agent 3 : le seul qui ecrit. Rien n'est cree sans approbation humaine."""

    name = "agent_maintenance"
    role = "Preparer le ticket, attendre l'approbation humaine, creer le ticket (MCP ecriture)"

    def __init__(self, service: MaintenanceService | None) -> None:
        self.service = service

    @property
    def tools(self) -> tuple[str, ...]:
        if self.service is None:
            return ()
        return ("prepare_approval", "create_ticket")

    def draft_ticket(self, state: AgentState) -> AgentState:
        answer = state["answer"]
        equipment_id = state.get("equipment_id")
        if self.service is None or not equipment_id:
            return stop(state, "answered", "Reponse fournie, aucun ticket demande")

        assert answer is not None
        state["draft"] = TicketDraft(
            equipment_id=equipment_id,
            title=f"Verification documentaire : {state['question'][:80]}",
            description=(
                f"{answer.answer}\n\n"
                f"Sources citees : {', '.join(answer.cited_refs) or 'aucune'}.\n"
                "Brouillon prepare par MaintiDoc, a valider par un technicien habilite."
            ),
        )
        note(state, "draft_ticket")
        return state

    def await_approval(self, state: AgentState) -> AgentState:
        """S'arrete et attend un humain. Rien n'est cree avant le retour.

        L'horloge est en pause : un technicien qui lit le brouillon ne
        consomme pas le budget de traitement.
        """
        draft = state.get("draft")
        if draft is None:
            return stop(state, "answered", "Aucun brouillon a approuver")

        budget = state["budget"]
        budget.pause()
        note(state, "await_approval (interruption humaine)")
        decision = interrupt(
            {
                "action": "create_ticket",
                "ticket": draft.model_dump(mode="json"),
                "content_hash": draft.content_hash(),
                "message": "Approuver la creation de ce ticket ?",
            }
        )
        budget.resume()

        approved = bool(decision.get("approved")) if isinstance(decision, dict) else bool(decision)
        if not approved:
            return stop(state, "rejected", "Creation refusee par l'operateur")

        # Un brouillon modifie est un autre brouillon : l'approbation est
        # reemise contre le nouveau contenu.
        if isinstance(decision, dict) and decision.get("ticket"):
            state["draft"] = TicketDraft.model_validate(decision["ticket"])
            note(state, "brouillon modifie par l'operateur")
        return state

    def create_ticket(self, state: AgentState) -> AgentState:
        draft = state.get("draft")
        if self.service is None or draft is None:
            return stop(state, "failed", "Service de maintenance indisponible")

        budget = state["budget"]
        try:
            budget.spend_mcp()
        except BudgetExceeded as exc:
            return stop(state, "budget_exceeded", str(exc))

        user_id = state["principal"].user_id
        try:
            approval = self.service.prepare_approval(user_id=user_id, draft=draft)
            created = self.service.create_ticket(
                user_id=user_id, draft=draft, approval=approval
            )
        except (ApprovalError, ToolError) as exc:
            return stop(state, "failed", f"Creation refusee : {exc}")

        state["approval"] = approval
        state["ticket_id"] = created.ticket.ticket_id
        note(state, "create_ticket")
        return stop(
            state,
            "ticket_created" if created.created else "ticket_existing",
            created.ticket.ticket_id,
        )

    def build(self):
        graph = StateGraph(AgentState)
        graph.add_node("enter", self._enter)
        graph.add_node("draft_ticket", self.draft_ticket)
        graph.add_node("await_approval", self.await_approval)
        graph.add_node("create_ticket", self.create_ticket)
        graph.set_entry_point("enter")
        graph.add_edge("enter", "draft_ticket")
        graph.add_edge("draft_ticket", "await_approval")
        graph.add_conditional_edges(
            "await_approval", _stopped, {"continue": "create_ticket", "stop": END}
        )
        graph.add_edge("create_ticket", END)
        return graph.compile()


def describe(agents: Iterable[Agent]) -> list[dict[str, Any]]:
    """Ce que chaque agent fait et peut faire, pour l'affichage et la soutenance."""
    return [
        {"agent": agent.name, "role": agent.role, "outils": list(agent.tools)}
        for agent in agents
    ]
