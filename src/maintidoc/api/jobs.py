"""File d'attente en memoire pour les questions longues.

**Pourquoi une file plutot qu'une reponse directe.** La chaine complete met
33 a 110 secondes sur cette machine : le modele est charge depuis un disque
mecanique et le GPU a 4 Go. Une requete HTTP qui bloque deux minutes est un
mauvais contrat — les mandataires coupent, les navigateurs abandonnent, et
l'appelant n'a aucun moyen de savoir si le travail avance ou s'il est mort.

`POST /questions` accepte donc le travail et rend `202 Accepted` avec une
adresse a interroger. C'est une contrainte materielle convertie en choix
d'architecture, pas un contournement.

En memoire, volontairement : la durabilite de ce qui compte — une approbation
en attente — est deja assuree par le point de reprise SQLite du graphe
(defaut 10). Dupliquer cette responsabilite ici donnerait deux sources de
verite qui divergeraient.
"""

from __future__ import annotations

import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any


class JobState(StrEnum):
    PENDING = "en_attente"
    RUNNING = "en_cours"
    DONE = "termine"
    FAILED = "echoue"


@dataclass
class Job:
    job_id: str
    question: str
    user_id: str
    state: JobState = JobState.PENDING
    result: dict[str, Any] | None = None
    error: str = ""
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    finished_at: datetime | None = None

    def as_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "id": self.job_id,
            "etat": self.state.value,
            "question": self.question,
            "cree_a": self.created_at.isoformat(),
        }
        if self.finished_at:
            payload["termine_a"] = self.finished_at.isoformat()
            payload["duree_s"] = round(
                (self.finished_at - self.created_at).total_seconds(), 1
            )
        if self.result is not None:
            payload["resultat"] = self.result
        if self.error:
            payload["erreur"] = self.error
        return payload


class JobQueue:
    """Execute les travaux sur des fils, un par question.

    Pas de pool : sur 4 Go de VRAM, deux generations simultanees se battent
    pour la memoire et c'est la cause mesuree du SIGSEGV de la phase 8. Un
    verrou serialise donc les executions, et la file reste honnete sur ce
    qu'elle fait — `en_attente` veut dire « en attente », pas « ignore ».
    """

    def __init__(self) -> None:
        self._jobs: dict[str, Job] = {}
        self._guard = threading.Lock()
        #: Serialise les generations : une seule a la fois sur cette machine.
        self._slot = threading.Lock()

    def submit(self, question: str, user_id: str, work: Callable[[], dict]) -> Job:
        job = Job(job_id=uuid.uuid4().hex[:12], question=question, user_id=user_id)
        with self._guard:
            self._jobs[job.job_id] = job
        threading.Thread(target=self._run, args=(job, work), daemon=True).start()
        return job

    def _run(self, job: Job, work: Callable[[], dict]) -> None:
        with self._slot:
            job.state = JobState.RUNNING
            try:
                job.result = work()
                job.state = JobState.DONE
            except Exception as exc:  # noqa: BLE001
                # Un echec de generation est une information rendue a
                # l'appelant, pas une trace perdue dans les journaux.
                job.error = f"{type(exc).__name__}: {exc}"
                job.state = JobState.FAILED
            finally:
                job.finished_at = datetime.now(UTC)

    def get(self, job_id: str) -> Job | None:
        with self._guard:
            return self._jobs.get(job_id)

    def list_for(self, user_id: str) -> list[Job]:
        """Un utilisateur ne voit que ses propres travaux.

        Sans ce filtre, l'identifiant d'un travail suffirait a lire la
        question d'un autre technicien — une fuite laterale qui contournerait
        tout le controle d'acces de la recherche.
        """
        with self._guard:
            return [j for j in self._jobs.values() if j.user_id == user_id]
