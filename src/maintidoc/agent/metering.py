"""Every model call passes through the budget.

The brief fixes the budgets (§9), but the first implementation enforced them
in the graph nodes, and that is the wrong place: a node can only check the
clock *around* a call, and only for calls it makes itself. Two holes followed.

1. `compose` checked the clock, then spent 163 s in the model, then returned
   without checking again. A run could pass the 60 s test at t=5 s and report
   success at t=168 s. The limit was observed on entry and ignored on exit.

2. `LlmGroundingChecker` holds its own client and calls it once per citation.
   A four-citation answer made five model calls while the tracker recorded
   one. The limit of six was not so much exceeded as uncounted.

Both holes close at the same point: the client itself, which is where the cost
is actually incurred. Wrapping it means a call cannot be made without being
counted, wherever in the stack it originates — including from code written
later that never hears about the budget.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from maintidoc.agent.budget import BudgetExceeded, BudgetTracker
from maintidoc.generation.client import (
    GenerationError,
    GenerationRequest,
    GenerationResponse,
    VlmClient,
)

# Below this share of the budget a call cannot plausibly finish, so it is
# refused rather than started. Capped so a generous budget does not imply a
# generous floor.
_FLOOR_FRACTION = 0.05
_FLOOR_CEILING = 5.0


@contextmanager
def _deadline(client: object, seconds: float) -> Iterator[None]:
    """Narrow the client's own timeout to what the budget still allows.

    A fixed 240 s timeout cannot enforce a 60 s budget. The transport has to
    give up when the budget does, otherwise the overrun is only ever reported
    after the fact — once the time has already been spent.
    """
    original = getattr(client, "timeout", None)
    if not isinstance(original, (int, float)):
        yield  # A client with no timeout to narrow, such as the stub.
        return
    try:
        client.timeout = min(float(original), seconds)
        yield
    finally:
        client.timeout = original


class MeteredVlmClient:
    """A `VlmClient` that spends budget before it generates anything."""

    def __init__(
        self,
        inner: VlmClient,
        budget: BudgetTracker,
        *,
        min_seconds: float | None = None,
    ) -> None:
        self.inner = inner
        self.budget = budget
        # A deadline of nearly zero turns a tight budget into an unreadable
        # transport error. Below this floor the call is refused outright, as a
        # budget failure, which is what it is.
        #
        # The floor is a fraction of the budget rather than a constant: a
        # fixed 5 s is a twelfth of the 60 s the brief sets, but larger than
        # the whole budget in a test that sets a tenth of a second, where it
        # would refuse every call before it was made.
        self.min_seconds = (
            min(_FLOOR_CEILING, budget.max_seconds * _FLOOR_FRACTION)
            if min_seconds is None
            else min_seconds
        )
        self.name = inner.name

    def available(self) -> bool:
        return self.inner.available()

    def generate(self, request: GenerationRequest) -> GenerationResponse:
        self.budget.spend_model()
        self.budget.check_time()

        remaining = self.budget.remaining_seconds
        if remaining < self.min_seconds:
            raise BudgetExceeded("secondes de traitement", self.budget.max_seconds)

        try:
            with _deadline(self.inner, remaining):
                response = self.inner.generate(request)
        except GenerationError:
            # A transport failure that coincides with an exhausted budget is
            # the deadline doing its job, and must be reported as such — not
            # as an unreachable model, which would send someone to debug
            # Ollama over a limit the brief asked us to impose.
            if self.budget.remaining_seconds <= 0.0:
                raise BudgetExceeded(
                    "secondes de traitement", self.budget.max_seconds
                ) from None
            raise

        # The check the original code never made: the expensive call has now
        # happened, and whether it fit is only knowable here.
        self.budget.check_time()
        return response


def meter(client: VlmClient, budget: BudgetTracker | None) -> VlmClient:
    """Wrap a client, or hand it back unchanged when there is no budget."""
    if budget is None or isinstance(client, MeteredVlmClient):
        return client
    return MeteredVlmClient(client, budget)
