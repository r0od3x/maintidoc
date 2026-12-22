"""Le meme depot de maintenance, sur PostgreSQL.

Le sujet (§3) impose PostgreSQL ; `MaintenanceRepository` ecrivait sur SQLite,
faute de serveur. L'interface etait la couture prevue pour cette bascule, et
c'est elle qu'on remplit ici : meme methodes, memes types de retour, donc le
service et la couche MCP ne changent pas d'une ligne.

Ce qui change vraiment d'un moteur a l'autre, et qui justifie une classe
plutot qu'un `if` :

  * les parametres s'ecrivent `%s` et non `?` ;
  * `INSERT OR REPLACE` et `INSERT OR IGNORE` deviennent `ON CONFLICT` ;
  * les dates sont des `timestamptz`, donc des `datetime` au retour, la ou
    SQLite rendait des chaines qu'il fallait reparser ;
  * `sqlite3.IntegrityError` devient `psycopg.errors.UniqueViolation`, et
    c'est **la** le point sensible : ces deux exceptions portent les
    proprietes de securite du depot, l'unicite de la cle d'idempotence et
    l'usage unique d'une approbation. Les manquer ne casserait aucun test de
    lecture, mais rendrait un rejeu possible.

L'index unique partiel sur `idempotency_key` se transpose tel quel : PostgreSQL
accepte `CREATE UNIQUE INDEX ... WHERE`, ce qui laisse coexister plusieurs
tickets sans cle tout en interdisant deux fois la meme.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime

from maintidoc.mcp_server.models import (
    Equipment,
    Intervention,
    Ticket,
    TicketStatus,
    ToolCallRecord,
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS equipment (
    equipment_id TEXT PRIMARY KEY,
    label        TEXT NOT NULL,
    family       TEXT NOT NULL,
    acl_group    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS users (
    user_id    TEXT NOT NULL,
    group_name TEXT NOT NULL,
    PRIMARY KEY (user_id, group_name)
);
CREATE TABLE IF NOT EXISTS interventions (
    intervention_id TEXT PRIMARY KEY,
    equipment_id    TEXT NOT NULL,
    performed_at    TIMESTAMPTZ NOT NULL,
    summary         TEXT NOT NULL,
    outcome         TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tickets (
    ticket_id       TEXT PRIMARY KEY,
    equipment_id    TEXT NOT NULL,
    title           TEXT NOT NULL,
    description     TEXT NOT NULL,
    status          TEXT NOT NULL,
    created_by      TEXT NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL,
    idempotency_key TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS tickets_idempotency
    ON tickets (idempotency_key) WHERE idempotency_key IS NOT NULL;
CREATE INDEX IF NOT EXISTS tickets_equipment_idx ON tickets (equipment_id);
CREATE TABLE IF NOT EXISTS consumed_approvals (
    token_signature TEXT PRIMARY KEY,
    user_id         TEXT NOT NULL,
    ticket_id       TEXT NOT NULL,
    consumed_at     TIMESTAMPTZ NOT NULL
);
CREATE TABLE IF NOT EXISTS audit (
    id           BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    tool         TEXT NOT NULL,
    user_id      TEXT NOT NULL,
    equipment_id TEXT,
    allowed      BOOLEAN NOT NULL,
    reason       TEXT NOT NULL,
    at           TIMESTAMPTZ NOT NULL
);
"""


class PostgresMaintenanceRepository:
    """`MaintenanceRepository` sur PostgreSQL, meme interface."""

    def __init__(self, dsn: str) -> None:
        import psycopg
        from psycopg.rows import dict_row

        self.dsn = dsn
        self.connection = psycopg.connect(dsn, row_factory=dict_row, autocommit=True)
        with self.connection.cursor() as cur:
            cur.execute(SCHEMA)

    def close(self) -> None:
        self.connection.close()

    # --- donnees de reference ---------------------------------------------

    def add_equipment(self, equipment: Equipment) -> None:
        with self.connection.cursor() as cur:
            cur.execute(
                "INSERT INTO equipment VALUES (%s, %s, %s, %s) "
                "ON CONFLICT (equipment_id) DO UPDATE SET "
                "label = EXCLUDED.label, family = EXCLUDED.family, "
                "acl_group = EXCLUDED.acl_group",
                (equipment.equipment_id, equipment.label,
                 equipment.family, equipment.acl_group),
            )

    def equipment(self, equipment_id: str) -> Equipment | None:
        with self.connection.cursor() as cur:
            cur.execute(
                "SELECT * FROM equipment WHERE equipment_id = %s", (equipment_id,)
            )
            row = cur.fetchone()
        return Equipment(**row) if row else None

    def grant(self, user_id: str, groups: Iterable[str]) -> None:
        rows = [(user_id, group) for group in groups]
        if not rows:
            return
        with self.connection.cursor() as cur:
            cur.executemany(
                "INSERT INTO users VALUES (%s, %s) ON CONFLICT DO NOTHING", rows
            )

    def groups_of(self, user_id: str) -> frozenset[str]:
        with self.connection.cursor() as cur:
            cur.execute(
                "SELECT group_name FROM users WHERE user_id = %s", (user_id,)
            )
            return frozenset(row["group_name"] for row in cur.fetchall())

    # --- interventions -----------------------------------------------------

    def add_intervention(self, intervention: Intervention) -> None:
        with self.connection.cursor() as cur:
            cur.execute(
                "INSERT INTO interventions VALUES (%s, %s, %s, %s, %s) "
                "ON CONFLICT (intervention_id) DO UPDATE SET "
                "performed_at = EXCLUDED.performed_at, "
                "summary = EXCLUDED.summary, outcome = EXCLUDED.outcome",
                (intervention.intervention_id, intervention.equipment_id,
                 intervention.performed_at, intervention.summary,
                 intervention.outcome),
            )

    def interventions(self, equipment_id: str, limit: int = 10) -> list[Intervention]:
        with self.connection.cursor() as cur:
            cur.execute(
                "SELECT * FROM interventions WHERE equipment_id = %s "
                "ORDER BY performed_at DESC LIMIT %s",
                (equipment_id, limit),
            )
            return [Intervention(**row) for row in cur.fetchall()]

    # --- tickets -----------------------------------------------------------

    @staticmethod
    def _ticket(row: dict) -> Ticket:
        return Ticket(
            ticket_id=row["ticket_id"],
            equipment_id=row["equipment_id"],
            title=row["title"],
            description=row["description"],
            status=TicketStatus(row["status"]),
            created_by=row["created_by"],
            created_at=row["created_at"],
            idempotency_key=row["idempotency_key"],
        )

    def open_tickets(self, equipment_id: str) -> list[Ticket]:
        with self.connection.cursor() as cur:
            cur.execute(
                "SELECT * FROM tickets WHERE equipment_id = %s AND status <> %s "
                "ORDER BY created_at DESC",
                (equipment_id, TicketStatus.CLOSED.value),
            )
            return [self._ticket(row) for row in cur.fetchall()]

    def ticket_by_id(self, ticket_id: str) -> Ticket | None:
        with self.connection.cursor() as cur:
            cur.execute("SELECT * FROM tickets WHERE ticket_id = %s", (ticket_id,))
            row = cur.fetchone()
        return self._ticket(row) if row else None

    def ticket_by_idempotency_key(self, key: str) -> Ticket | None:
        with self.connection.cursor() as cur:
            cur.execute("SELECT * FROM tickets WHERE idempotency_key = %s", (key,))
            row = cur.fetchone()
        return self._ticket(row) if row else None

    def insert_ticket(self, ticket: Ticket) -> Ticket:
        import psycopg

        try:
            with self.connection.cursor() as cur:
                cur.execute(
                    "INSERT INTO tickets VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                    (ticket.ticket_id, ticket.equipment_id, ticket.title,
                     ticket.description, ticket.status.value, ticket.created_by,
                     ticket.created_at, ticket.idempotency_key),
                )
        except psycopg.errors.UniqueViolation:
            # L'index unique a parle : un autre appel a deja cree ce ticket.
            if ticket.idempotency_key:
                existing = self.ticket_by_idempotency_key(ticket.idempotency_key)
                if existing:
                    return existing
            raise
        return ticket

    # --- approbations ------------------------------------------------------

    def consume_approval(self, signature: str, user_id: str, ticket_id: str) -> bool:
        """Marque une approbation comme utilisee. False si elle l'etait deja."""
        import psycopg

        try:
            with self.connection.cursor() as cur:
                cur.execute(
                    "INSERT INTO consumed_approvals VALUES (%s, %s, %s, %s)",
                    (signature, user_id, ticket_id, datetime.now(UTC)),
                )
        except psycopg.errors.UniqueViolation:
            return False
        return True

    def approval_was_consumed(self, signature: str) -> bool:
        with self.connection.cursor() as cur:
            cur.execute(
                "SELECT 1 FROM consumed_approvals WHERE token_signature = %s",
                (signature,),
            )
            return cur.fetchone() is not None

    # --- audit -------------------------------------------------------------

    def record(self, entry: ToolCallRecord) -> None:
        with self.connection.cursor() as cur:
            cur.execute(
                "INSERT INTO audit (tool, user_id, equipment_id, allowed, reason, at) "
                "VALUES (%s, %s, %s, %s, %s, %s)",
                (entry.tool, entry.user_id, entry.equipment_id,
                 entry.allowed, entry.reason, entry.at),
            )

    def audit_trail(self, limit: int = 50) -> list[ToolCallRecord]:
        with self.connection.cursor() as cur:
            cur.execute("SELECT * FROM audit ORDER BY id DESC LIMIT %s", (limit,))
            return [
                ToolCallRecord(
                    tool=row["tool"],
                    user_id=row["user_id"],
                    equipment_id=row["equipment_id"],
                    allowed=bool(row["allowed"]),
                    reason=row["reason"],
                    at=row["at"],
                )
                for row in cur.fetchall()
            ]


def build_maintenance_repository(settings, *, path=None):
    """PostgreSQL si un DSN est configure, SQLite sinon.

    Le choix se lit dans la configuration et nulle part ailleurs, pour qu'une
    execution ne puisse pas ecrire dans un moteur et lire dans l'autre — c'est
    exactement ce qui a fait disparaitre le travail d'OCR en phase 2.
    """
    dsn = getattr(settings, "postgres_dsn", "") or ""
    if dsn:
        return PostgresMaintenanceRepository(dsn)
    from maintidoc.mcp_server.repository import MaintenanceRepository

    return MaintenanceRepository(path or ":memory:")
