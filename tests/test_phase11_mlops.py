"""Phase 11 — le suivi d'experiences du §3.

La feuille de route cochait « suivi MLflow » depuis des mois alors que le mot
n'apparaissait dans aucun fichier Python. Ce module existe maintenant, et ces
tests fixent les trois defauts rencontres en le branchant pour de vrai —
aucun n'etait visible a la lecture.
"""

from __future__ import annotations

import json

from maintidoc.mlops import TrackingResult, flatten_metrics, log_campaign
from maintidoc.mlops.tracking import _safe_name

SAMPLE = {
    "jeu": "cahier_des_charges_§10",
    "scenarios": 150,
    "configuration": {"dense": False, "lexical": True},
    "recherche": {
        "succes@5": 0.9,
        "par_famille": {"visuel": {"n": 30, "ndcg@5": 0.742}},
        "fuites": [],
    },
    "citations": {"seuil_90_atteint": False},
}


def test_nested_reports_are_flattened_to_comparable_names():
    """Les rapports sont imbriques sur trois niveaux, MLflow ne prend que des
    scalaires. Sans aplatissement, seules les cles de surface seraient
    comparables d'une execution a l'autre."""
    metrics = dict(flatten_metrics(SAMPLE))
    assert metrics["recherche.par_famille.visuel.ndcg_at_5"] == 0.742
    assert metrics["scenarios"] == 150.0


def test_metric_names_drop_the_at_sign():
    """Defaut rencontre : MLflow rejette `@` dans un nom de metrique — et
    rejette **tout le lot**, pas seulement la fautive. `succes@5`, `ndcg@5`,
    `recall@20`, `mrr@10` : la campagne entiere repartait sans aucune mesure.
    """
    assert _safe_name("recherche.succes@5") == "recherche.succes_at_5"
    # `_at_` plutot qu'une suppression : sinon recall@5 et recall@20
    # deviendraient recall5 et recall20, detaches du vocabulaire des rapports.
    assert _safe_name("recall@5") != _safe_name("recall@20")
    for name, _ in flatten_metrics(SAMPLE):
        assert "@" not in name


def test_booleans_become_zero_or_one():
    """`seuil_90_atteint` est la courbe la plus parlante du §10."""
    assert dict(flatten_metrics(SAMPLE))["citations.seuil_90_atteint"] == 0.0


def test_configuration_keys_are_not_logged_as_metrics():
    """`configuration` decrit la campagne, il ne se trace pas dans le temps."""
    names = {name for name, _ in flatten_metrics(SAMPLE)}
    assert not any(n.startswith("configuration") for n in names)
    assert not any(n.startswith("jeu") for n in names)


def test_lists_are_skipped_rather_than_crashing():
    """`fuites: []` et `erreurs_detail: [...]` n'ont pas de valeur scalaire."""
    names = {name for name, _ in flatten_metrics(SAMPLE)}
    assert "recherche.fuites" not in names


def test_an_unreachable_server_does_not_break_the_campaign(monkeypatch):
    """La degradation est explicite : la campagne rend son rapport et le dit.

    C'est la regle du projet depuis la phase 2 — un composant absent se
    signale, il ne se devine pas et il n'interrompt pas la mesure.

    Les reessais sont coupes : par defaut MLflow insiste pendant plus de
    quatre minutes contre une adresse morte, ce qui rendait ce seul test plus
    long que toute la suite.
    """
    monkeypatch.setenv("MLFLOW_HTTP_REQUEST_MAX_RETRIES", "0")
    monkeypatch.setenv("MLFLOW_HTTP_REQUEST_TIMEOUT", "2")
    result = log_campaign(
        SAMPLE, run_name="injoignable", tracking_uri="http://127.0.0.1:1"
    )
    assert result.logged is False
    assert result.reason, "une non-journalisation doit porter sa raison"
    assert "non journalise" in result.describe()


def test_the_result_never_claims_more_than_it_did():
    assert TrackingResult(True, run_id="abc", tracking_uri="u").describe().endswith("u")
    assert "pourquoi pas" not in TrackingResult(False, reason="pourquoi pas").run_id


def test_the_payload_survives_a_round_trip_as_json():
    """La piece jointe est le rapport entier : les metriques aplaties perdent
    les listes, qui sont justement ce qu'on relit quand un chiffre surprend."""
    assert json.loads(json.dumps(SAMPLE, ensure_ascii=False)) == SAMPLE
