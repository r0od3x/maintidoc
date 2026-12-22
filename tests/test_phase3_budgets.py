"""Phase 3 — the §9 budgets, enforced where the cost is incurred.

Two holes were found in the first implementation and are closed here. Each
test below fails against the previous code, which is the only reason to keep
them: they describe defects that were real, not properties that were obvious.
"""

from __future__ import annotations

import json
import time

import pytest

from maintidoc.agent.budget import BudgetExceeded, BudgetTracker
from maintidoc.agent.metering import MeteredVlmClient, meter
from maintidoc.generation.client import (
    GenerationError,
    GenerationRequest,
    GenerationResponse,
)


class RecordingClient:
    """A stub that reports the deadline it was handed and can be made slow."""

    def __init__(self, *, delay: float = 0.0, responses: list[str] | None = None,
                 timeout: float = 240.0, fail: bool = False) -> None:
        self.name = "stub"
        self.timeout = timeout
        self.delay = delay
        self.fail = fail
        self.responses = list(responses or [])
        self.deadlines: list[float] = []
        self.calls = 0

    def available(self) -> bool:
        return True

    def generate(self, request: GenerationRequest) -> GenerationResponse:
        self.deadlines.append(self.timeout)
        self.calls += 1
        if self.delay:
            time.sleep(self.delay)
        if self.fail:
            raise GenerationError("transport en echec")
        text = self.responses.pop(0) if self.responses else "{}"
        return GenerationResponse(text=text, model=self.name, elapsed_ms=0.0)


def _request() -> GenerationRequest:
    return GenerationRequest(system="s", user="u")


# --- hole 1: the clock was read on entry and ignored on exit ---------------


def test_time_is_checked_after_the_call_not_only_before():
    """The defect: check, then spend 163 s, then return success.

    A call that starts inside the budget and ends outside it has exceeded the
    budget. The original code only ever asked the first question.
    """
    budget = BudgetTracker(max_seconds=0.30)
    client = meter(RecordingClient(delay=0.45), budget)

    with pytest.raises(BudgetExceeded) as caught:
        client.generate(_request())

    assert "secondes" in str(caught.value)
    assert budget.elapsed > budget.max_seconds


def test_a_call_that_fits_is_not_penalised():
    """The check must not fire on a run that stayed inside the budget."""
    budget = BudgetTracker(max_seconds=30.0)
    client = meter(RecordingClient(delay=0.05), budget)
    assert client.generate(_request()).model == "stub"


def test_the_deadline_is_narrowed_to_what_the_budget_allows():
    """A 240 s transport timeout cannot enforce a 60 s budget."""
    inner = RecordingClient(timeout=240.0)
    budget = BudgetTracker(max_seconds=60.0)
    meter(inner, budget).generate(_request())

    assert inner.deadlines[0] <= 60.0, inner.deadlines
    assert inner.timeout == 240.0, "le timeout d'origine doit etre restaure"


def test_the_deadline_shrinks_as_the_budget_is_consumed():
    budget = BudgetTracker(max_seconds=60.0)
    inner = RecordingClient(delay=0.25)
    client = meter(inner, budget)
    client.generate(_request())
    client.generate(_request())

    assert inner.deadlines[1] < inner.deadlines[0]


def test_a_call_is_refused_when_too_little_time_remains():
    """Below the floor the call is refused as a budget failure, not attempted.

    A deadline of 0.1 s would surface as an unreadable transport error and
    send someone to debug Ollama over a limit we imposed ourselves.
    """
    budget = BudgetTracker(max_seconds=0.20)
    inner = RecordingClient()
    client = meter(inner, budget)
    time.sleep(0.25)

    with pytest.raises(BudgetExceeded):
        client.generate(_request())
    assert inner.calls == 0, "aucun appel ne doit partir"


def test_a_timeout_on_an_exhausted_budget_is_reported_as_a_budget_failure():
    budget = BudgetTracker(max_seconds=0.30)
    client = MeteredVlmClient(
        RecordingClient(delay=0.40, fail=True), budget, min_seconds=0.05
    )
    with pytest.raises(BudgetExceeded):
        client.generate(_request())


def test_a_transport_failure_with_budget_left_stays_a_transport_failure():
    """A real outage must not be mislabelled as a budget overrun."""
    budget = BudgetTracker(max_seconds=60.0)
    client = meter(RecordingClient(fail=True), budget)
    with pytest.raises(GenerationError):
        client.generate(_request())


def test_the_clock_excludes_time_spent_waiting_for_a_human():
    """§9 excludes human wait: a technician reading a draft spends no compute."""
    budget = BudgetTracker(max_seconds=0.40)
    client = meter(RecordingClient(delay=0.05), budget)
    client.generate(_request())

    budget.pause()
    time.sleep(0.60)
    budget.resume()

    assert client.generate(_request()).model == "stub"


# --- hole 2: the grounding checker was not counted at all ------------------


def test_every_call_is_counted_wherever_it_comes_from():
    budget = BudgetTracker()
    client = meter(RecordingClient(), budget)
    client.generate(_request())
    client.generate(_request())
    assert budget.model_calls == 2


def test_the_grounding_checker_spends_the_same_budget():
    """The defect: one `spend_model()` covered one answer plus N verifications.

    `LlmGroundingChecker` holds its own client reference and calls it once per
    citation. Counted in the node, a four-citation answer recorded one call
    out of five actually made.
    """
    from maintidoc.contracts import Evidence, EvidenceBundle, Modality, RetrievalBranch
    from maintidoc.generation.answering import Answerer
    from maintidoc.generation.grounding import LlmGroundingChecker

    passage = (
        "Sur le SAN-LAB 2000 le voyant orange fixe signale un avertissement "
        "thermique sur le controleur A."
    )
    bundle = EvidenceBundle(
        question="Que signifie le voyant orange fixe ?",
        items=(
            Evidence(
                document_id="SAN-2000-MANU", page=2, element_id="p02_text_01",
                modality=Modality.TEXT, excerpt=passage,
                branch=RetrievalBranch.TEXT, rank=1,
            ),
        ),
    )
    answer = json.dumps(
        {
            "status": "answered",
            "answer": passage,
            "citations": [
                {"document_id": "SAN-2000-MANU", "page": 2, "element_id": "p02_text_01"}
            ],
            "uncertainties": [],
            "clarification_question": None,
            "proposed_action": None,
        },
        ensure_ascii=False,
    )
    verdict = json.dumps({"verdict": "supported", "justification": "le passage l'enonce"})

    budget = BudgetTracker()
    client = meter(RecordingClient(responses=[answer, verdict]), budget)
    Answerer(client, checker=LlmGroundingChecker(client)).answer(bundle)

    assert budget.model_calls == 2, (
        "la composition et la verification sont deux appels reels au modele"
    )


def test_an_empty_bundle_spends_nothing():
    """No evidence means no call, so the budget must be untouched."""
    from maintidoc.contracts import EvidenceBundle
    from maintidoc.generation.answering import Answerer

    budget = BudgetTracker()
    client = meter(RecordingClient(), budget)
    Answerer(client).answer(EvidenceBundle(question="?", items=()))
    assert budget.model_calls == 0


# --- the wrapper itself ----------------------------------------------------


def test_meter_without_a_budget_changes_nothing():
    inner = RecordingClient()
    assert meter(inner, None) is inner


def test_meter_does_not_wrap_twice():
    """Double wrapping would charge twice for one call."""
    budget = BudgetTracker()
    once = meter(RecordingClient(), budget)
    assert meter(once, budget) is once


def test_the_metered_client_keeps_the_model_name():
    """Reports cite the model; the wrapper must not rename it."""
    budget = BudgetTracker()
    assert meter(RecordingClient(), budget).name == "stub"


def test_a_client_without_a_timeout_is_still_metered():
    class NoTimeout:
        name = "sans-timeout"

        def available(self) -> bool:
            return True

        def generate(self, request):
            return GenerationResponse(text="{}", model=self.name, elapsed_ms=0.0)

    budget = BudgetTracker()
    meter(NoTimeout(), budget).generate(_request())
    assert budget.model_calls == 1
