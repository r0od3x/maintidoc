"""Assemblage de l'API sur la vraie chaine.

Separe de `app.py` pour une raison precise : `app.py` ne doit dependre
d'aucun modele, sinon ses tests exigeraient 110 secondes et un GPU. Ici vit
tout ce qui charge quelque chose de lourd ; la, uniquement la surface HTTP.
"""

from __future__ import annotations

from pathlib import Path

from maintidoc.agent.budget import BudgetTracker
from maintidoc.agent.checkpointing import build_checkpointer
from maintidoc.agent.graph import MaintiDocGraph
from maintidoc.agent.state import initial_state
from maintidoc.api.app import Services, create_app
from maintidoc.config import get_settings
from maintidoc.mcp_server.repository import MaintenanceRepository
from maintidoc.mcp_server.service import ApprovalSigner, MaintenanceService
from maintidoc.security.identity import TokenIssuer
from maintidoc.ui.pipeline import build_pipeline, search


def build_api(
    *,
    derived: Path | None = None,
    database: Path | None = None,
    dense: bool = False,
    generation: bool = True,
):
    """Monte l'API sur la chaine reelle.

    `dense=False` par defaut, comme ailleurs dans le projet : sur 4 Go de
    VRAM, garder BGE-M3 charge pendant qu'Ollama tient le modele de
    generation est la cause mesuree du SIGSEGV de la phase 8.
    """
    settings = get_settings()
    derived = derived or Path("corpus/derived")
    database = database or derived / "maintenance.sqlite3"

    pipeline = build_pipeline(settings, derived, dense=dense, generation=generation)
    repository = MaintenanceRepository(database)
    secret = settings.jwt_secret.get_secret_value() or "secret-de-developpement"
    service = MaintenanceService(
        repository, ApprovalSigner(secret, ttl_seconds=settings.approval_token_ttl_seconds)
    )
    checkpointing = build_checkpointer(derived / "checkpoints.sqlite3")
    graph = MaintiDocGraph(
        pipeline.retriever,
        pipeline.answerer,
        service=service,
        checkpointer=checkpointing.saver,
        equipment_codes=pipeline.equipment_codes,
    )

    # Le depot expose deja `groups_of` : il satisfait le protocole
    # `GroupDirectory` tel quel. En recopier le contenu dans un annuaire
    # statique figerait les droits au demarrage, et une revocation ne
    # prendrait effet qu'au redemarrage de l'API.
    directory = repository

    def run_chain(question, principal, equipment, wants_ticket, thread):
        state = initial_state(
            question, principal, BudgetTracker(),
            equipment_id=equipment, wants_ticket=wants_ticket,
        )
        outcome = graph.run(state, thread_id=thread or "api")
        answer = outcome.get("answer")
        return {
            "statut": outcome.get("outcome", {}).get("status", ""),
            "detail": outcome.get("outcome", {}).get("detail", ""),
            "reponse": answer.answer if answer else "",
            "citations": [c.ref for c in answer.citations] if answer else [],
            "parcours": outcome.get("trail", []),
        }

    def resume_chain(thread, approved, motif):
        outcome = graph.resume(
            {"approved": approved, "reason": motif}, thread_id=thread
        )
        return {
            "statut": outcome.get("outcome", {}).get("status", ""),
            "ticket": outcome.get("ticket_id"),
        }

    services = Services(
        issuer=TokenIssuer(secret),
        directory=directory,
        search=lambda q, who, k: search(pipeline, q, who, top_k=k),
        run_chain=run_chain if pipeline.answerer is not None else None,
        resume_chain=resume_chain,
        pending=lambda thread: graph.pending_approval(thread_id=thread),
        history=lambda user_id, equipment_id: [
            i.model_dump(mode="json")
            for i in service.get_equipment_history(
                user_id=user_id, equipment_id=equipment_id
            )
        ],
        versions={
            "app": "1.0",
            "vlm": settings.vlm_model,
            "point_de_reprise": "durable" if checkpointing.durable else "volatil",
            "generation": "disponible" if pipeline.answerer else "indisponible",
        },
    )
    return create_app(services)
