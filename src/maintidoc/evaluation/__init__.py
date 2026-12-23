"""Evaluation : scenarios, metriques, campagnes (§10)."""

from maintidoc.evaluation.harness import Report, ScenarioResult, run_retrieval
from maintidoc.evaluation.metrics import (
    mrr_at_k,
    ndcg_at_k,
    p95,
    percentile,
    precision_at_k,
    recall_at_k,
)
from maintidoc.evaluation.scenarios import Scenario, build_retrieval_scenarios, summary

__all__ = [
    "Report", "ScenarioResult", "run_retrieval",
    "mrr_at_k", "ndcg_at_k", "p95", "percentile", "precision_at_k", "recall_at_k",
    "Scenario", "build_retrieval_scenarios", "summary",
]
