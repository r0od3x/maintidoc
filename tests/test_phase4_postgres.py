"""Phase 4 — le depot de maintenance sur PostgreSQL (§3).

Marques `infra` : ces tests exigent un serveur. Lancer avec

    MAINTIDOC_POSTGRES_DSN=postgresql://... uv run pytest -m infra

Ce qui est verrouille ici n'est pas la lecture — elle echouerait bruyamment —
mais la **traduction des exceptions**. `sqlite3.IntegrityError` devient
`psycopg.errors.UniqueViolation`, et ces deux exceptions portent les
proprietes de securite du depot : l'unicite de la cle d'idempotence et l'usage
unique d'une approbation. Les manquer ne casserait aucun test de lecture, et
rendrait pourtant un rejeu possible.
"""

from __future__ import annotations

import os
import uuid
from datetime import UTC, datetime

import pytest

from maintidoc.mcp_server.models import (
    Equipment,
    Intervention,
    Ticket,
    TicketStatus,
    ToolCallRecord,
)

pytestmark = pytest.mark.infra

DSN = os.environ.get(
    "MAINTIDOC_POSTGRES_DSN", "postgresql://maintidoc:maintidoc@127.0.0.1:5433/maintidoc"
)


@pytest.fixture
def repository():
    psycopg = pytest.importorskip("psycopg")
    from maintidoc.mcp_server.postgres import PostgresMaintenanceRepository

    try:
        repo = PostgresMaintenanceRepository(DSN)
    except psycopg.OperationalError as exc:  # pragma: no cover
        pytest.skip(f"PostgreSQL injoignable : {exc}")
    yield repo
    repo.close()


def _ticket(**overrides) -> Ticket:
    base = {
        "ticket_id": f"TCK-{uuid.uuid4().hex[:10].upper()}",
        "equipment_id": "SAN-LAB-2000",
        "title": "Avertissement thermique",
        "description": "Voyant orange fixe releve lors de la ronde.",
        "status": TicketStatus.OPEN,
        "created_by": "tech-san",
        "idempotency_key": uuid.uuid4().hex,
    }
    base.update(overrides)
    return Ticket(**base)


def test_a_ticket_survives_a_round_trip(repository):
    ticket = _ticket()
    repository.insert_ticket(ticket)
    read = repository.ticket_by_id(ticket.ticket_id)
    assert read is not None
    assert read.title == ticket.title
    assert read.status is TicketStatus.OPEN


def test_created_at_comes_back_as_a_datetime(repository):
    """`timestamptz`, donc pas de chaine a reparser comme sur SQLite."""
    ticket = _ticket()
    repository.insert_ticket(ticket)
    read = repository.ticket_by_id(ticket.ticket_id)
    assert isinstance(read.created_at, datetime)
    assert read.created_at.tzinfo is not None


def test_the_same_idempotency_key_returns_the_existing_ticket(repository):
    """Le point sensible : `UniqueViolation` doit etre traduite, pas levee."""
    first = _ticket()
    repository.insert_ticket(first)
    duplicate = _ticket(idempotency_key=first.idempotency_key)

    returned = repository.insert_ticket(duplicate)

    assert returned.ticket_id == first.ticket_id, "le ticket d'origine doit revenir"


def test_a_duplicate_identifier_without_a_key_still_raises(repository):
    """Sans cle d'idempotence, une collision reste une erreur."""
    import psycopg

    ticket = _ticket(idempotency_key=None)
    repository.insert_ticket(ticket)
    with pytest.raises(psycopg.errors.UniqueViolation):
        repository.insert_ticket(_ticket(ticket_id=ticket.ticket_id, idempotency_key=None))


def test_several_tickets_may_have_no_key(repository):
    """L'index unique est partiel : plusieurs NULL doivent coexister."""
    repository.insert_ticket(_ticket(idempotency_key=None))
    repository.insert_ticket(_ticket(idempotency_key=None))


def test_an_approval_is_single_use(repository):
    signature = uuid.uuid4().hex
    assert repository.consume_approval(signature, "tech-san", "TCK-1") is True
    assert repository.consume_approval(signature, "tech-san", "TCK-2") is False
    assert repository.approval_was_consumed(signature) is True


def test_an_unknown_approval_is_not_consumed(repository):
    assert repository.approval_was_consumed(uuid.uuid4().hex) is False


def test_closed_tickets_are_not_open(repository):
    equipment = f"EQ-{uuid.uuid4().hex[:8].upper()}"
    repository.insert_ticket(_ticket(equipment_id=equipment))
    repository.insert_ticket(_ticket(equipment_id=equipment, status=TicketStatus.CLOSED))
    assert len(repository.open_tickets(equipment)) == 1


def test_equipment_upsert_does_not_duplicate(repository):
    equipment = Equipment(
        equipment_id=f"EQ-{uuid.uuid4().hex[:8].upper()}",
        label="SAN-LAB 2000", family="san", acl_group="maintenance_san",
    )
    repository.add_equipment(equipment)
    repository.add_equipment(equipment.model_copy(update={"label": "SAN-LAB 2000 rev B"}))
    assert repository.equipment(equipment.equipment_id).label == "SAN-LAB 2000 rev B"


def test_groups_are_read_from_the_server(repository):
    user = f"u-{uuid.uuid4().hex[:8]}"
    repository.grant(user, ["maintenance", "maintenance_san"])
    repository.grant(user, ["maintenance"])  # ON CONFLICT DO NOTHING
    assert repository.groups_of(user) == frozenset({"maintenance", "maintenance_san"})


def test_interventions_come_back_newest_first(repository):
    equipment = f"EQ-{uuid.uuid4().hex[:8].upper()}"
    for day in (1, 15, 8):
        repository.add_intervention(Intervention(
            intervention_id=f"INT-{uuid.uuid4().hex[:8]}",
            equipment_id=equipment,
            performed_at=datetime(2026, 6, day, tzinfo=UTC),
            summary=f"Controle du {day}", outcome="conforme",
        ))
    dates = [i.performed_at.day for i in repository.interventions(equipment)]
    assert dates == sorted(dates, reverse=True)


def test_the_audit_records_refusals_as_well(repository):
    tool = f"outil-{uuid.uuid4().hex[:8]}"
    repository.record(ToolCallRecord(
        tool=tool, user_id="tech-san", equipment_id="SAN-LAB-2000",
        allowed=False, reason="Approbation expiree",
    ))
    entry = next(e for e in repository.audit_trail(limit=50) if e.tool == tool)
    assert entry.allowed is False
    assert entry.reason == "Approbation expiree"
