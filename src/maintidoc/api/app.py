"""L'application FastAPI : le §3 demandait une API HTTP, la voici.

Elle n'invente aucune logique. Tout ce qu'elle expose existe deja et est
teste — `build_pipeline`, `search`, `MaintiDocGraph`, `resolve_principal` —
et l'API n'est qu'une surface par-dessus. Les regles qui comptent restent la
ou elles etaient :

- le filtre d'acces s'applique **dans la recherche**, pas ici ;
- l'approbation humaine reste une interruption du graphe, adossee au point de
  reprise SQLite, pas un drapeau porte par la requete ;
- les budgets du §9 sont comptes par le graphe.

Ce que l'API ajoute : l'identite verifiee a l'entree, et une file pour les
questions longues (voir `jobs.py`).
"""

# Pas de `from __future__ import annotations` ici, volontairement : il
# transforme les annotations en chaines, et FastAPI ne sait alors plus
# resoudre l'alias local `Who` — chaque route tombe en PydanticUserError
# « is not fully defined ». Les annotations doivent rester des objets.
from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated, Any

from fastapi import Depends, FastAPI, Header, HTTPException, status
from pydantic import BaseModel, Field

from maintidoc.api.jobs import JobQueue, JobState
from maintidoc.contracts.principal import Principal
from maintidoc.security.identity import IdentityError, resolve_principal


class QuestionIn(BaseModel):
    question: str = Field(min_length=3, max_length=2000)
    equipement: str | None = None
    #: Demander un ticket fait passer par l'approbation humaine.
    veut_ticket: bool = False


class SearchIn(BaseModel):
    question: str = Field(min_length=3, max_length=2000)
    top_k: int = Field(default=8, ge=1, le=50)


class DecisionIn(BaseModel):
    approuve: bool
    motif: str = ""


@dataclass
class Services:
    """Ce dont l'API a besoin, injecte plutot que construit.

    Les tests fournissent des substituts ; `create_app()` sans argument
    assemble la vraie chaine. Sans cette couture, tester l'API supposerait un
    modele charge et 110 secondes par appel.
    """

    issuer: Any
    directory: Any
    search: Callable[[str, Principal, int], Any]
    #: `None` quand aucun modele de generation n'est charge. La route rend
    #: alors 501, comme `/historique` sans MCP, au lieu d'accepter un travail
    #: qui echouera : la file renvoyait 202 puis
    #: « AttributeError: 'NoneType' object has no attribute 'answer' »,
    #: c'est-a-dire une promesse acceptee puis rompue en silence, dans la
    #: configuration **par defaut** (generation desactivee).
    run_chain: Callable[[str, Principal, str | None, bool, str], dict] | None
    resume_chain: Callable[[str, bool, str], dict] | None = None
    pending: Callable[[str], dict | None] | None = None
    history: Callable[[str, str], list] | None = None
    versions: dict[str, str] | None = None


def create_app(services: Services) -> FastAPI:
    app = FastAPI(
        title="MaintiDoc",
        version="1.0",
        description=(
            "Assistant documentaire multimodal pour la maintenance. "
            "Les questions longues passent par une file : POST /questions rend "
            "202 et une adresse a interroger."
        ),
    )
    queue = JobQueue()

    def principal_of(authorization: str | None = Header(default=None)) -> Principal:
        """Le jeton dit qui ; l'annuaire dit ce qu'il peut lire.

        Un utilisateur authentifie sans groupe obtient un `Principal` sans
        groupe : il passe l'authentification et ne lit rien. Refuser son
        identite confondrait « je ne sais pas qui tu es » et « je sais, et tu
        n'as aucun droit », qui appellent des reponses differentes.
        """
        if not authorization or not authorization.lower().startswith("bearer "):
            raise HTTPException(
                status.HTTP_401_UNAUTHORIZED,
                "Jeton porteur requis",
                headers={"WWW-Authenticate": "Bearer"},
            )
        try:
            return resolve_principal(
                authorization.split(None, 1)[1].strip(),
                issuer=services.issuer,
                directory=services.directory,
            )
        except IdentityError as exc:
            raise HTTPException(
                status.HTTP_401_UNAUTHORIZED,
                str(exc),
                headers={"WWW-Authenticate": "Bearer"},
            ) from exc

    #: Identite verifiee, injectee par FastAPI. `Annotated` plutot qu'une
    #: valeur par defaut : un appel de fonction en defaut d'argument est
    #: evalue une seule fois a l'import, et c'est la forme que FastAPI
    #: recommande desormais.
    Who = Annotated[Principal, Depends(principal_of)]

    # --- etat du service -------------------------------------------------

    @app.get("/sante", tags=["service"])
    def sante() -> dict:
        return {"etat": "ok"}

    @app.get("/version", tags=["service"])
    def version() -> dict:
        return services.versions or {}

    # --- recherche : rapide, donc synchrone ------------------------------

    @app.post("/recherche", tags=["recherche"])
    def recherche(body: SearchIn, who: Who) -> dict:
        """Recherche seule, sans generation : quelques millisecondes.

        Synchrone parce qu'elle est rapide — p95 mesure a 3,1 ms en lexical.
        C'est la generation qui est lente, pas la recherche.
        """
        result = services.search(body.question, who, body.top_k)
        return {
            "question": body.question,
            "preuves": [
                {
                    "reference": item.ref,
                    "document": item.document_id,
                    "page": item.page,
                    "modalite": item.modality.value,
                    # `excerpt`, pas `text` : une preuve visuelle peut n'avoir
                    # que sa legende, et le contrat l'autorise explicitement.
                    "extrait": (item.excerpt or "")[:400],
                    "image": item.image_uri,
                }
                for item in result.bundle.items
            ],
        }

    # --- questions : lentes, donc en file --------------------------------

    @app.post("/questions", status_code=status.HTTP_202_ACCEPTED, tags=["questions"])
    def poser(body: QuestionIn, who: Who) -> dict:
        """Accepte la question et rend tout de suite une adresse a interroger.

        202 et non 200 : le travail est accepte, pas termine. La chaine met
        33 a 110 s sur cette machine — bloquer la requete jusqu'au bout
        serait tenir une promesse qu'aucun mandataire ne laisse tenir.
        """
        if services.run_chain is None:
            raise HTTPException(
                status.HTTP_501_NOT_IMPLEMENTED,
                "Generation indisponible : la chaine complete demande un "
                "modele charge. Utiliser POST /recherche, qui rend les "
                "preuves sourcees sans resume.",
            )
        job = queue.submit(
            body.question,
            who.user_id,
            lambda: services.run_chain(
                body.question, who, body.equipement, body.veut_ticket, ""
            ),
        )
        return {
            "id": job.job_id,
            "etat": job.state.value,
            "suivre": f"/questions/{job.job_id}",
        }

    def _owned(job_id: str, who: Principal):
        job = queue.get(job_id)
        # Meme reponse pour « inexistant » et « pas a vous » : distinguer les
        # deux revelerait l'existence du travail d'un autre technicien.
        if job is None or job.user_id != who.user_id:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Travail inconnu")
        return job

    @app.get("/questions/{job_id}", tags=["questions"])
    def suivre(job_id: str, who: Who) -> dict:
        return _owned(job_id, who).as_dict()

    @app.get("/questions", tags=["questions"])
    def lister(who: Who) -> dict:
        return {"travaux": [j.as_dict() for j in queue.list_for(who.user_id)]}

    # --- approbation humaine ---------------------------------------------

    @app.get("/questions/{job_id}/approbation", tags=["approbation"])
    def consulter_approbation(
        job_id: str, who: Who
    ) -> dict:
        """Le contenu exact de ce qui sera cree, avant toute decision."""
        _owned(job_id, who)
        if services.pending is None:
            raise HTTPException(status.HTTP_501_NOT_IMPLEMENTED, "Reprise indisponible")
        waiting = services.pending(job_id)
        if waiting is None:
            raise HTTPException(
                status.HTTP_404_NOT_FOUND, "Aucune approbation en attente"
            )
        return {"en_attente": waiting}

    @app.post("/questions/{job_id}/approbation", tags=["approbation"])
    def decider(
        job_id: str, body: DecisionIn, who: Who
    ) -> dict:
        """Tranche une approbation en attente. Le refus est le defaut ailleurs
        dans le projet ; ici la decision est explicite et obligatoire."""
        job = _owned(job_id, who)
        if services.resume_chain is None:
            raise HTTPException(status.HTTP_501_NOT_IMPLEMENTED, "Reprise indisponible")
        if job.state is JobState.RUNNING:
            raise HTTPException(
                status.HTTP_409_CONFLICT, "La chaine n'a pas fini de preparer l'action"
            )
        outcome = services.resume_chain(job_id, body.approuve, body.motif)
        return {"id": job_id, "resultat": outcome}

    # --- historique MCP ---------------------------------------------------

    @app.get("/equipements/{equipment_id}/historique", tags=["mcp"])
    def historique(
        equipment_id: str, who: Who
    ) -> dict:
        if services.history is None:
            raise HTTPException(status.HTTP_501_NOT_IMPLEMENTED, "MCP indisponible")
        try:
            return {
                "equipement": equipment_id,
                "interventions": services.history(who.user_id, equipment_id),
            }
        except PermissionError as exc:
            raise HTTPException(status.HTTP_403_FORBIDDEN, str(exc)) from exc

    return app
