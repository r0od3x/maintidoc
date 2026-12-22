"""The structured answer contract — `AnswerV1`.

This replaces the hand-written JSON schema of the prototype notebook. One model
now serves three jobs at once, so they cannot drift apart:

  1. it constrains generation (exported as a JSON schema to Ollama `format=`);
  2. it validates what came back;
  3. it is the response body of the API (phase 8).

Field names follow the example in the project brief (§7) exactly, so a reader
of the brief can diff the two.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from maintidoc.contracts.common import ElementRef
from maintidoc.contracts.tickets import TicketDraft


class AnswerStatus(StrEnum):
    ANSWERED = "answered"
    NEEDS_CLARIFICATION = "needs_clarification"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"


class Citation(BaseModel):
    """Pointer to a retrieved element. Must resolve inside the evidence bundle."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    document_id: str = Field(min_length=1)
    page: int = Field(ge=1)
    element_id: str = Field(min_length=1)

    @model_validator(mode="before")
    @classmethod
    def _split_a_pasted_ref(cls, data: Any) -> Any:
        """Rattraper la reference complete recopiee dans `document_id`.

        Defaut 18, trouve en executant la chaine complete. Le modele 3B
        repondait `document_id = "SAN-2000-NOTE:p1:p01_text_01"` tout en
        remplissant aussi `page` et `element_id`. La propriete `ref`
        reconstruisait alors
        `SAN-2000-NOTE:p1:p01_text_01:p1:p01_text_01`, que la verification
        structurelle ne retrouvait evidemment pas dans le dossier de preuves :
        les SIX citations etaient rejetees comme « non recuperee ou
        inventee », et une reponse pourtant juste et correctement sourcee
        tombait en `needs_clarification`.

        Le prompt interdisait deja ce comportement, explicitement et avec un
        exemple (`answer_v1.yaml`). Le 3B l'a ignore quand meme : une regle
        garantie par le seul prompt n'est pas garantie. On la fait donc
        respecter par le code.

        Ce rattrapage ne cree aucun laxisme : il **normalise la forme**, il
        n'authentifie rien. La reference obtenue est ensuite confrontee comme
        avant au dossier de preuves, donc une citation reellement inventee
        reste rejetee. On fait confiance aux morceaux de la reference plutot
        qu'aux champs separes, parce que la reference est recopiee d'un bloc
        depuis « REFERENCES AUTORISEES » alors que les champs separes sont,
        eux, le lieu de l'erreur observee.
        """
        if not isinstance(data, dict):
            return data
        pasted = data.get("document_id")
        if not isinstance(pasted, str) or ":" not in pasted:
            return data
        try:
            parsed = ElementRef.parse(pasted)
        except ValueError:
            # Un `document_id` avec « : » mais non analysable n'est pas une
            # reference : on le laisse echouer a la validation normale plutot
            # que de deviner.
            return data
        return {
            **data,
            "document_id": parsed.document_id,
            "page": parsed.page,
            "element_id": parsed.element_id,
        }

    @property
    def ref(self) -> str:
        return ElementRef(
            document_id=self.document_id, page=self.page, element_id=self.element_id
        ).ref


class ProposedAction(BaseModel):
    """A sensitive action the assistant proposes but may never perform itself."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Literal["create_ticket"]
    ticket: TicketDraft


class AnswerV1(BaseModel):
    """Structured answer, version 1.

    Coherence rules are enforced here rather than in a prompt, because a prompt
    cannot guarantee them: an affirmative answer without a source, or a request
    for clarification without a question, is rejected as malformed and must be
    regenerated or downgraded.
    """

    model_config = ConfigDict(extra="forbid")

    status: AnswerStatus
    answer: str
    citations: list[Citation]
    uncertainties: list[str]
    clarification_question: str | None
    proposed_action: ProposedAction | None

    @model_validator(mode="after")
    def _coherent(self) -> Self:
        if self.status is AnswerStatus.ANSWERED and not self.citations:
            raise ValueError("Une réponse affirmative doit citer au moins une source")
        if self.status is AnswerStatus.NEEDS_CLARIFICATION and not (
            self.clarification_question and self.clarification_question.strip()
        ):
            raise ValueError("needs_clarification exige une clarification_question")
        if self.proposed_action is not None and self.status is not AnswerStatus.ANSWERED:
            raise ValueError(
                "Aucune action ne peut être proposée sur une réponse non étayée"
            )
        if not self.answer.strip():
            raise ValueError("Le champ answer ne peut pas être vide")
        return self

    @property
    def cited_refs(self) -> tuple[str, ...]:
        return tuple(c.ref for c in self.citations)


def answer_json_schema() -> dict[str, Any]:
    """JSON schema for constrained decoding (Ollama `format=`, vLLM guided JSON).

    `extra="forbid"` yields `additionalProperties: false`, and every field is
    declared without a default so all of them land in `required` — the two
    properties that made the prototype's hand-written schema work.
    """
    return AnswerV1.model_json_schema()
