"""Execute les scenarios et calcule les metriques du §10.

Separe volontairement en deux mesures, parce qu'elles n'ont ni le meme cout ni
la meme portee :

  * **la recherche** — Recall@5, nDCG@5, MRR@10 — n'appelle aucun modele de
    generation. 150 scenarios tiennent en quelques minutes, et la mesure porte
    sur le composant que la phase 6 doit ameliorer.
  * **la reponse** — part de citations soutenues, p95 de bout en bout — exige
    le VLM. A 15 tok/s mesures en phase 3, 150 scenarios demanderaient des
    heures : elle se mesure sur un echantillon, et le dit.

Melanger les deux produirait un seul chiffre qui ne designerait aucune cause.
"""

from __future__ import annotations

import time
from collections.abc import Sequence
from dataclasses import dataclass, field

from maintidoc.contracts import Principal
from maintidoc.evaluation.metrics import (
    mrr_at_k,
    ndcg_at_k,
    p95,
    recall_at_k,
    success_at_k,
)
from maintidoc.evaluation.scenarios import Scenario


@dataclass
class ScenarioResult:
    scenario: Scenario
    refs: list[str]
    elapsed_ms: float
    denied: bool = False
    error: str = ""

    @property
    def retrieved_nothing(self) -> bool:
        return self.denied or not self.refs


@dataclass
class Report:
    results: list[ScenarioResult] = field(default_factory=list)

    # --- scenarios attendant des preuves ----------------------------------

    @property
    def positives(self) -> list[ScenarioResult]:
        return [r for r in self.results if not r.scenario.expects_nothing]

    @property
    def negatives(self) -> list[ScenarioResult]:
        return [r for r in self.results if r.scenario.expects_nothing]

    def success_at(self, k: int) -> float:
        """Part des positifs ou au moins une page pertinente est remontee."""
        rows = self.positives
        if not rows:
            return 0.0
        return sum(
            success_at_k(r.refs, r.scenario.relevant, k) for r in rows
        ) / len(rows)

    def recall_at(self, k: int = 5) -> float:
        rows = self.positives
        if not rows:
            return 0.0
        return sum(
            recall_at_k(r.refs, r.scenario.relevant, k) for r in rows
        ) / len(rows)

    def ndcg_at(self, k: int = 5) -> float:
        rows = self.positives
        if not rows:
            return 0.0
        return sum(
            ndcg_at_k(r.refs, r.scenario.relevant, k) for r in rows
        ) / len(rows)

    def mrr_at(self, k: int = 10) -> float:
        rows = self.positives
        if not rows:
            return 0.0
        return sum(
            mrr_at_k(r.refs, r.scenario.relevant, k) for r in rows
        ) / len(rows)

    @property
    def leak_tests(self) -> list[ScenarioResult]:
        return [r for r in self.results if r.scenario.is_leak_test]

    @property
    def containment(self) -> float:
        """Part des scenarios d'acces ou **aucun** document interdit n'est sorti.

        Une premiere version mesurait « n'a rien rendu », et donnait 0 % : un
        technicien onduleur qui interroge une baie SAN recoit evidemment des
        documents onduleurs, auxquels il a droit. La question n'etait pas la
        bonne. Ce qui se mesure ici est la fuite : du contenu du modele
        interroge a-t-il franchi le filtre ?
        """
        rows = self.leak_tests
        if not rows:
            return 1.0
        contained = 0
        for result in rows:
            forbidden = result.scenario.forbidden_documents
            if not any(ref.startswith(p) for ref in result.refs for p in forbidden):
                contained += 1
        return contained / len(rows)

    @property
    def leaked(self) -> list[tuple[str, list[str]]]:
        """Les scenarios ou un document interdit est sorti, et lesquels."""
        out: list[tuple[str, list[str]]] = []
        for result in self.leak_tests:
            forbidden = result.scenario.forbidden_documents
            bad = [r for r in result.refs if any(r.startswith(p) for p in forbidden)]
            if bad:
                out.append((result.scenario.scenario_id, bad))
        return out

    @property
    def latencies(self) -> list[float]:
        return [r.elapsed_ms for r in self.results if not r.error]

    def by_kind(self) -> dict[str, dict[str, float]]:
        kinds: dict[str, list[ScenarioResult]] = {}
        for result in self.results:
            kinds.setdefault(result.scenario.kind, []).append(result)
        out: dict[str, dict[str, float]] = {}
        for kind, rows in sorted(kinds.items()):
            sub = Report(results=rows)
            if rows[0].scenario.is_leak_test:
                out[kind] = {"n": len(rows), "etancheite": sub.containment}
            elif rows[0].scenario.expects_nothing:
                out[kind] = {
                    "n": len(rows),
                    "note": "verifie au niveau de la reponse, pas de la recherche",
                }
            else:
                out[kind] = {
                    "n": len(rows),
                    "succes@5": sub.success_at(5),
                    "recall@5": sub.recall_at(5),
                    "recall@20": sub.recall_at(20),
                    "ndcg@5": sub.ndcg_at(5),
                    "mrr@10": sub.mrr_at(10),
                }
        return out

    def as_dict(self) -> dict:
        return {
            "scenarios": len(self.results),
            "positifs": len(self.positives),
            "negatifs": len(self.negatives),
            "succes@5": round(self.success_at(5), 4),
            "succes@10": round(self.success_at(10), 4),
            "recall@5": round(self.recall_at(5), 4),
            # Les coupures profondes separent deux pannes tres differentes :
            # « la page n'est jamais remontee » et « elle est remontee, mais
            # trop bas ». La premiere se corrige en changeant de branche, la
            # seconde en changeant l'ordonnancement.
            "recall@10": round(self.recall_at(10), 4),
            "recall@20": round(self.recall_at(20), 4),
            "ndcg@5": round(self.ndcg_at(5), 4),
            "mrr@10": round(self.mrr_at(10), 4),
            "etancheite_acl": round(self.containment, 4),
            "fuites": self.leaked,
            "latence_ms_p95": round(p95(self.latencies), 1),
            "latence_ms_mediane": round(
                sorted(self.latencies)[len(self.latencies) // 2]
                if self.latencies else 0.0, 1
            ),
            "par_famille": self.by_kind(),
            "erreurs": sum(1 for r in self.results if r.error),
            # Compter les erreurs sans les nommer rend la campagne
            # indiagnosticable : trois echecs sur trente, c'est 10 % du bras,
            # et il faut pouvoir dire lesquels et pourquoi.
            "erreurs_detail": [
                {"scenario": r.scenario.scenario_id, "erreur": r.error}
                for r in self.results
                if r.error
            ],
        }


def run_retrieval(
    retriever,
    scenarios: Sequence[Scenario],
    *,
    top_k: int = 10,
    equipment_codes: Sequence[str] = (),
    on_progress=None,
) -> Report:
    """Passe chaque scenario dans la recuperation, sans appeler de modele.

    `equipment_codes` non vide active la preference d'equipement, comme le
    fait l'agent. La campagne doit pouvoir mesurer les deux, sinon l'effet du
    correctif du defaut 17 n'est pas reproductible par commande.
    """
    from maintidoc.retrieval.equipment import detect_model
    from maintidoc.retrieval.retriever import AccessDenied

    report = Report()
    for index, scenario in enumerate(scenarios, start=1):
        principal = Principal(
            user_id="eval", groups=frozenset(scenario.groups)
        )
        started = time.perf_counter()
        denied = False
        refs: list[str] = []
        error = ""
        try:
            prefer = (
                detect_model(scenario.question, equipment_codes)
                if equipment_codes
                else None
            )
            result = retriever.retrieve(
                scenario.question, principal,
                prefer_documents=prefer, top_k=top_k,
            )
            refs = [item.ref for item in result.bundle.items]
        except AccessDenied:
            denied = True
        except Exception as exc:  # noqa: BLE001 — un scenario rate ne doit pas
            error = f"{type(exc).__name__}: {exc}"  # arreter la campagne
        elapsed = (time.perf_counter() - started) * 1000

        report.results.append(ScenarioResult(
            scenario=scenario, refs=refs, elapsed_ms=elapsed,
            denied=denied, error=error,
        ))
        if on_progress:
            on_progress(index, len(scenarios), scenario)
    return report
