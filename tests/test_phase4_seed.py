"""Phase 4 — semer la base de maintenance doit converger, pas echouer.

Le `ticket_id` du jeu de donnees est fixe, et `insert_ticket` ne sait rendre un
ticket existant plutot que de lever que si une cle d'idempotence le designe.
Sans cette cle, tout second `--seed` sur la meme base remontait une
`UNIQUE constraint failed: tickets.ticket_id` jusqu'a l'operateur.

Le defaut a bloque la qualification de la phase 3 : la deuxieme execution du
scenario de ticket s'arretait avant d'avoir rien montre.
"""

from __future__ import annotations

from maintidoc.mcp_server import MaintenanceRepository, seed


def _tickets(repository: MaintenanceRepository) -> int:
    return repository.connection.execute("select count(*) from tickets").fetchone()[0]


def test_seeding_twice_does_not_raise(tmp_path):
    repository = MaintenanceRepository(tmp_path / "m.db")
    try:
        seed(repository)
        seed(repository)  # Levait `UNIQUE constraint failed`.
    finally:
        repository.close()


def test_seeding_is_convergent(tmp_path):
    """Trois executions laissent exactement l'etat d'une seule."""
    repository = MaintenanceRepository(tmp_path / "m.db")
    try:
        first = seed(repository)
        after_one = _tickets(repository)
        seed(repository)
        seed(repository)
        assert seed(repository) == first
        assert _tickets(repository) == after_one == 1
    finally:
        repository.close()


def test_the_seeded_ticket_keeps_its_identity(tmp_path):
    """Re-semer ne doit pas dupliquer ni remplacer le ticket par un autre."""
    repository = MaintenanceRepository(tmp_path / "m.db")
    try:
        seed(repository)
        before = repository.connection.execute(
            "select ticket_id, title from tickets"
        ).fetchall()
        seed(repository)
        assert repository.connection.execute(
            "select ticket_id, title from tickets"
        ).fetchall() == before
    finally:
        repository.close()


def test_seeding_converges_on_a_base_seeded_without_a_key(tmp_path):
    """Le cas que la cle d'idempotence seule ne couvrait pas.

    Une base semee par la version sans cle garde un ticket que la cle ne
    designe pas. La collision sur `ticket_id` remontait donc encore, et le
    correctif ne valait que pour les bases neuves — exactement la situation
    rencontree pendant la qualification.
    """
    repository = MaintenanceRepository(tmp_path / "m.db")
    try:
        seed(repository)
        # On efface la cle, pour reproduire l'etat ecrit par l'ancien code.
        repository.connection.execute("update tickets set idempotency_key = ''")
        repository.connection.commit()

        seed(repository)

        assert _tickets(repository) == 1
    finally:
        repository.close()
