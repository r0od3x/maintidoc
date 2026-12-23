"""Fictitious maintenance data, aligned with the synthetic corpus.

Equipment ids and access groups match `maintidoc.synth`, so the access control
tested in phase 4 (documents) and here (tools) is the same policy rather than
two unrelated ones that happen to agree.
"""

from __future__ import annotations

import random
from datetime import UTC, datetime, timedelta

from maintidoc.mcp_server.models import Equipment, Intervention, Ticket, TicketStatus
from maintidoc.mcp_server.repository import MaintenanceRepository
from maintidoc.synth.catalog import ALL_MODELS

USERS = {
    "tech-san": ("maintenance", "maintenance_san"),
    "tech-nrj": ("maintenance", "maintenance_energie"),
    "chef-maint": ("maintenance", "maintenance_san", "responsable_maintenance"),
    "visiteur": (),  # no group at all: every call must be refused
}

SUMMARIES = (
    "Controle periodique de facade",
    "Verification des journaux de supervision",
    "Analyse d'un avertissement signale par la ronde",
    "Controle apres coupure programmee",
)
OUTCOMES = (
    "Aucune anomalie retenue",
    "Avertissement confirme, dossier transmis au niveau 2",
    "Ecart documentaire corrige dans l'inventaire",
)


def equipment_id_for(label: str) -> str:
    return label.replace(" ", "-").upper()


#: Equipements dont la fiche de maintenance n'est ouverte qu'au responsable.
#: Enonce ici, explicitement, plutot que deduit de l'ordre des groupes.
MANAGER_ONLY = frozenset({"SAN-R240", "UPS-R1500"})


def _mcp_group(model) -> str:
    """Le groupe exige pour consulter la fiche de maintenance d'un equipement.

    Lisait `model.acl_groups[-1]`, ce qui marchait par coincidence : le dernier
    element etait le groupe de famille pour huit modeles sur dix. Retirer le
    parapluie du corpus (defaut 14) a change cet ordre, et **tous** les
    equipements se sont mis a exiger `responsable_maintenance` — vingt-deux
    tests rouges d'un coup, pour une politique d'acces que personne n'avait
    decidee.

    La selection est donc nommee, pas positionnelle : le groupe de famille,
    sauf pour les equipements que la demonstration reserve au responsable.
    """
    if model.code in MANAGER_ONLY:
        return "responsable_maintenance"
    famille = [g for g in model.acl_groups if g.startswith("maintenance_")]
    if not famille:
        raise ValueError(
            f"{model.code} n'accorde aucun groupe de famille : {model.acl_groups}"
        )
    return famille[0]


def seed(repository: MaintenanceRepository, *, seed_value: int = 20261120) -> int:
    """Populate equipment, users, interventions and a couple of open tickets."""
    rng = random.Random(seed_value)

    for user_id, groups in USERS.items():
        repository.grant(user_id, groups)

    now = datetime.now(UTC)
    count = 0
    for model in ALL_MODELS:
        equipment_id = equipment_id_for(model.label)
        repository.add_equipment(
            Equipment(
                equipment_id=equipment_id,
                label=model.label,
                family=model.family,
                acl_group=_mcp_group(model),
            )
        )
        count += 1
        for index in range(3):
            repository.add_intervention(
                Intervention(
                    intervention_id=f"{model.code}-INT-{index + 1:03d}",
                    equipment_id=equipment_id,
                    performed_at=now - timedelta(days=rng.randint(5, 300)),
                    summary=rng.choice(SUMMARIES),
                    outcome=rng.choice(OUTCOMES),
                )
            )

    first = equipment_id_for(ALL_MODELS[0].label)

    # Semer deux fois la meme base doit converger, pas echouer. La cle
    # d'idempotence ci-dessous suffit pour une base creee par ce code, mais pas
    # pour une base deja semee par la version qui n'en posait aucune : la cle
    # n'y designe rien, et la collision sur `ticket_id` remonterait encore.
    # L'existence est donc verifiee sur l'identifiant lui-meme, par
    # `ticket_by_id` : passer par la connexion ecrirait un `?` propre a SQLite
    # dans du code que les deux moteurs doivent traverser.
    if repository.ticket_by_id("TCK-SEED00001") is not None:
        return count

    repository.insert_ticket(
        Ticket(
            ticket_id="TCK-SEED00001",
            equipment_id=first,
            title="Avertissement thermique a confirmer",
            description=(
                "Voyant orange fixe signale lors de la ronde. Verification "
                "documentaire effectuee, confirmation sur site attendue."
            ),
            status=TicketStatus.OPEN,
            created_by="chef-maint",
            # Semer deux fois la meme base doit converger, pas echouer.
            # `insert_ticket` sait deja rendre un ticket existant plutot que de
            # lever, mais seulement si une cle d'idempotence le designe : sans
            # elle, le `ticket_id` fixe faisait echouer tout second `--seed`,
            # et la contrainte UNIQUE remontait jusqu'a l'operateur.
            idempotency_key="seed:TCK-SEED00001",
        )
    )
    return count
