"""Phase 6 — metriques et scenarios (§10).

Une metrique fausse ne se signale pas : elle rend un nombre plausible, et tout
ce qui s'appuie dessus devient faux en silence. Ces tests portent donc d'abord
sur des cas dont la valeur est connue a la main.
"""

from __future__ import annotations

import math

import pytest

from maintidoc.evaluation.metrics import (
    mrr_at_k,
    ndcg_at_k,
    p95,
    page_of,
    percentile,
    precision_at_k,
    recall_at_k,
)
from maintidoc.evaluation.scenarios import build_retrieval_scenarios, summary

RELEVANT = ("SAN-2000-MANU:p2",)


def ref(document: str, page: int, element: str = "e1") -> str:
    return f"{document}:p{page}:{element}"


# --- la reference vers la page ---------------------------------------------


def test_a_reference_reduces_to_its_page():
    assert page_of("SAN-2000-MANU:p2:p02_table_01") == "SAN-2000-MANU:p2"


def test_a_reference_without_a_page_is_left_alone():
    """Mieux vaut une comparaison qui echoue visiblement qu'une troncature."""
    assert page_of("SAN-2000-MANU") == "SAN-2000-MANU"


# --- Recall@k ---------------------------------------------------------------


def test_recall_is_one_when_the_page_is_first():
    assert recall_at_k([ref("SAN-2000-MANU", 2)], RELEVANT, 5) == 1.0


def test_recall_is_zero_when_the_page_is_absent():
    assert recall_at_k([ref("AUTRE", 1)] * 5, RELEVANT, 5) == 0.0


def test_recall_ignores_a_page_beyond_k():
    retrieved = [ref("AUTRE", i) for i in range(1, 6)] + [ref("SAN-2000-MANU", 2)]
    assert recall_at_k(retrieved, RELEVANT, 5) == 0.0
    assert recall_at_k(retrieved, RELEVANT, 6) == 1.0


def test_several_elements_of_one_page_count_once():
    """Le point qui rendrait la metrique trompeuse.

    Un systeme qui rend cinq morceaux de la bonne page n'a trouve qu'une page.
    Sans deduplication il obtiendrait le score d'un systeme qui en a trouve
    cinq, et `Recall@5` deviendrait inatteignable des que la verite de terrain
    compte plusieurs pages.
    """
    retrieved = [
        ref("SAN-2000-MANU", 2, "p02_table_01"),
        ref("SAN-2000-MANU", 2, "p02_text_01"),
        ref("SAN-2000-MANU", 2, "p02_fig_01"),
        ref("AUTRE", 1), ref("ENCORE", 1),
    ]
    relevant = ("SAN-2000-MANU:p2", "AUTRE:p1", "ENCORE:p1")
    # Les trois premiers elements ne portent qu'une page sur trois.
    assert recall_at_k(retrieved, relevant, 3) == pytest.approx(1 / 3)
    assert recall_at_k(retrieved, relevant, 5) == 1.0


def test_k_truncates_elements_not_distinct_pages():
    """La version initiale dedupliquait avant de tronquer.

    Cinq mauvais elements d'une meme page, puis la bonne au sixieme : le
    dossier n'a que cinq places, donc personne ne voit la sixieme. La metrique
    doit le dire.
    """
    retrieved = [ref("MAUVAIS", 1, f"e{i}") for i in range(5)]
    retrieved.append(ref("SAN-2000-MANU", 2))
    assert recall_at_k(retrieved, RELEVANT, 5) == 0.0
    assert mrr_at_k(retrieved, RELEVANT, 5) == 0.0
    assert recall_at_k(retrieved, RELEVANT, 6) == 1.0


def test_ndcg_credits_a_page_only_once():
    """Sinon le DCG depasserait son propre ideal."""
    retrieved = [ref("SAN-2000-MANU", 2, f"e{i}") for i in range(5)]
    assert ndcg_at_k(retrieved, RELEVANT, 5) == 1.0


def test_recall_without_ground_truth_is_zero():
    assert recall_at_k([ref("X", 1)], (), 5) == 0.0


# --- Precision@k ------------------------------------------------------------


def test_precision_counts_only_the_top_k():
    retrieved = [ref("SAN-2000-MANU", 2), ref("AUTRE", 1), ref("ENCORE", 1)]
    assert precision_at_k(retrieved, RELEVANT, 1) == 1.0
    assert precision_at_k(retrieved, RELEVANT, 3) == pytest.approx(1 / 3)


def test_precision_of_an_empty_ranking_is_zero():
    assert precision_at_k([], RELEVANT, 5) == 0.0
    assert precision_at_k([ref("X", 1)], RELEVANT, 0) == 0.0


# --- MRR@k ------------------------------------------------------------------


@pytest.mark.parametrize("position,expected", [(1, 1.0), (2, 0.5), (3, 1 / 3), (4, 0.25)])
def test_mrr_is_the_inverse_of_the_first_hit(position, expected):
    retrieved = [ref("AUTRE", i) for i in range(1, position)]
    retrieved.append(ref("SAN-2000-MANU", 2))
    assert mrr_at_k(retrieved, RELEVANT, 10) == pytest.approx(expected)


def test_mrr_is_zero_beyond_k():
    retrieved = [ref("AUTRE", i) for i in range(1, 11)] + [ref("SAN-2000-MANU", 2)]
    assert mrr_at_k(retrieved, RELEVANT, 10) == 0.0


# --- nDCG@k -----------------------------------------------------------------


def test_ndcg_is_one_for_a_perfect_ranking():
    assert ndcg_at_k([ref("SAN-2000-MANU", 2)], RELEVANT, 5) == 1.0


def test_ndcg_discounts_a_later_position():
    """Rang 2 : 1/log2(3) rapporte a 1/log2(2)."""
    retrieved = [ref("AUTRE", 1), ref("SAN-2000-MANU", 2)]
    assert ndcg_at_k(retrieved, RELEVANT, 5) == pytest.approx(1 / math.log2(3))


def test_ndcg_is_zero_without_a_hit():
    assert ndcg_at_k([ref("AUTRE", 1)], RELEVANT, 5) == 0.0


def test_ndcg_caps_the_ideal_at_k():
    """Sinon un scenario a plus de pages pertinentes que de places serait
    penalise pour une raison etrangere au classement."""
    relevant = tuple(f"D{i}:p1" for i in range(10))
    retrieved = [ref(f"D{i}", 1) for i in range(3)]
    assert ndcg_at_k(retrieved, relevant, 3) == 1.0


# --- percentile -------------------------------------------------------------


def test_p95_matches_linear_interpolation():
    assert p95(list(range(1, 101))) == pytest.approx(95.05)


def test_percentile_of_a_single_value():
    assert p95([42.0]) == 42.0


def test_percentile_of_nothing_is_zero():
    assert p95([]) == 0.0


def test_percentile_sorts_its_input():
    assert percentile([5, 1, 3, 2, 4], 0.5) == 3


# --- les scenarios ----------------------------------------------------------


def test_the_set_reaches_the_brief_size():
    """§10 demande environ 150 scenarios."""
    assert len(build_retrieval_scenarios()) == 150


def test_ground_truth_is_the_union_of_the_pages_documenting_a_fact():
    """Le corpus repete chaque fait dans 2 ou 3 documents, mot pour mot.

    Une premiere version n'en declarait qu'un : le systeme etait note faux
    pour avoir remonte une page contenant la reponse exacte.
    """
    meaning = [s for s in build_retrieval_scenarios() if s.kind == "led_meaning"]
    assert meaning
    assert all(len(s.relevant) >= 2 for s in meaning), (
        "chaque fait est documente au moins deux fois"
    )
    multi = [s for s in meaning if len(s.relevant) == 3]
    assert multi, "dix faits sont documentes dans trois documents"


def test_no_two_scenarios_contradict_each_other():
    """Meme question + meme appelant => meme verite de terrain."""
    import collections
    by = collections.defaultdict(set)
    for scenario in build_retrieval_scenarios():
        by[(scenario.question, scenario.groups)].add(scenario.relevant)
    contradictory = {k: v for k, v in by.items() if len(v) > 1}
    assert not contradictory, contradictory


def test_success_and_recall_diverge_on_interchangeable_pages():
    """Une page sur trois trouvee : reussite totale, rappel d'un tiers."""
    from maintidoc.evaluation.metrics import success_at_k

    relevant = ("SAN-2000-MANU:p2", "SAN-2000-ALAR:p1", "SAN-2000-NOTE:p1")
    retrieved = ["SAN-2000-ALAR:p1:e1", "BRUIT:p9:e2"]
    assert success_at_k(retrieved, relevant, 5) == 1.0
    assert recall_at_k(retrieved, relevant, 5) == pytest.approx(1 / 3)
    assert success_at_k([], relevant, 5) == 0.0


def test_every_family_is_represented():
    counts = summary(build_retrieval_scenarios())
    for kind in ("led_meaning", "led_action", "component",
                 "cross_model", "acl_denied", "unanswerable"):
        assert counts.get(kind, 0) > 0, kind


def test_a_sixth_of_the_set_has_no_ground_truth():
    """Un systeme qui ne refuse jamais est dangereux sur ce corpus."""
    scenarios = build_retrieval_scenarios()
    negatives = [s for s in scenarios if s.expects_nothing]
    assert len(negatives) == 15
    assert all(s.kind in {"acl_denied", "unanswerable"} for s in negatives)


def test_family_groups_exist_in_the_corpus():
    """Les noms de groupes sont ceux du corpus, pas ceux qu'on imagine.

    Une premiere version accordait ``maintenance_ups``, absent des 343
    elements : le scenario d'acces ne testait rien du tout.
    """
    from maintidoc.evaluation.scenarios import FAMILY_GROUPS
    # Le parapluie a quitte le corpus (defaut 14) : les groupes de scenario
    # suivent, sinon ils accorderaient un droit que plus aucun document ne
    # reconnait — l'erreur exacte de `maintenance_ups`, dans l'autre sens.
    assert FAMILY_GROUPS["onduleur"] == ("maintenance_energie",)
    assert FAMILY_GROUPS["san"] == ("maintenance_san",)


def test_denied_scenarios_withhold_the_umbrella_group():
    """`maintenance` est accorde par tous les documents.

    Un scenario de refus qui le donne mesure une permission, pas un refus.
    """
    from maintidoc.evaluation.scenarios import UMBRELLA_GROUP
    denied = [s for s in build_retrieval_scenarios() if s.kind == "acl_denied"]
    assert denied
    for scenario in denied:
        assert UMBRELLA_GROUP not in scenario.groups
        assert scenario.groups


def test_positive_scenarios_no_longer_need_the_umbrella_group():
    """Les positifs tiennent desormais sans le parapluie.

    Ils l'exigeaient : un technicien le portait, donc le scenario le donnait.
    Depuis que plus aucun document ne l'accorde (defaut 14), l'exiger
    reviendrait a tester un droit sans objet — et, surtout, les positifs
    doivent continuer a reussir **par leur groupe de famille**, ce qui est la
    vraie propriete.
    """
    from maintidoc.evaluation.scenarios import UMBRELLA_GROUP
    positives = [s for s in build_retrieval_scenarios() if s.kind == "led_meaning"]
    assert positives
    for scenario in positives:
        assert UMBRELLA_GROUP not in scenario.groups
        assert any(g.startswith("maintenance_") for g in scenario.groups), scenario


def test_access_scenarios_name_the_documents_that_must_not_leak():
    """« Ne rien rendre » n'est pas la bonne exigence.

    Un technicien onduciteur qui interroge une baie SAN recoit legitimement des
    documents onduleurs. La propriete de securite est plus fine : aucun
    document du modele interroge ne doit sortir.
    """
    for scenario in build_retrieval_scenarios():
        if scenario.kind != "acl_denied":
            continue
        assert scenario.is_leak_test
        assert scenario.forbidden_documents
        assert all(p.endswith("-") for p in scenario.forbidden_documents)


def test_containment_counts_a_leak():
    from maintidoc.evaluation.harness import Report, ScenarioResult

    scenario = next(s for s in build_retrieval_scenarios() if s.kind == "acl_denied")
    leaked = ScenarioResult(
        scenario=scenario,
        refs=[f"{scenario.forbidden_documents[0]}MANU:p2:p02_table_01"],
        elapsed_ms=1.0,
    )
    clean = ScenarioResult(
        scenario=scenario, refs=["UPS-500-MANU:p2:p02_table_01"], elapsed_ms=1.0
    )
    assert Report(results=[leaked]).containment == 0.0
    assert Report(results=[clean]).containment == 1.0
    assert Report(results=[leaked, clean]).containment == 0.5
    assert Report(results=[leaked]).leaked[0][0] == scenario.scenario_id


def test_access_scenarios_ask_from_the_other_family():
    for scenario in build_retrieval_scenarios():
        if scenario.kind != "acl_denied":
            continue
        from maintidoc.evaluation.scenarios import FAMILY_ONLY
        other = "onduleur" if scenario.family == "san" else "san"
        assert scenario.groups == FAMILY_ONLY[other]


def test_deep_cutoffs_distinguish_missing_from_buried():
    """R@5 bas + R@20 haut = probleme d'ordre, pas de rappel."""
    from maintidoc.evaluation.harness import Report, ScenarioResult

    scenario = next(s for s in build_retrieval_scenarios() if s.kind == "led_meaning")
    # Toutes les pages equivalentes au 12e rang et au-dela : invisibles a 5,
    # trouvees a 20.
    refs = [f"BRUIT-{i}:p9:e{i}" for i in range(11)]
    refs += [f"{page}:p02_table_01" for page in scenario.relevant]
    report = Report(results=[ScenarioResult(scenario=scenario, refs=refs, elapsed_ms=1.0)])
    assert report.success_at(5) == 0.0
    assert report.recall_at(5) == 0.0
    assert report.success_at(20) == 1.0
    assert report.recall_at(20) == 1.0
    assert report.as_dict()["recall@20"] == 1.0


def test_errors_are_named_not_only_counted():
    """Trois echecs sur trente, c'est 10 % du bras : il faut savoir lesquels."""
    from maintidoc.evaluation.harness import Report, ScenarioResult

    scenario = next(s for s in build_retrieval_scenarios() if s.kind == "led_meaning")
    failed = ScenarioResult(
        scenario=scenario, refs=[], elapsed_ms=0.0,
        error="RuntimeError: plus de memoire",
    )
    payload = Report(results=[failed]).as_dict()
    assert payload["erreurs"] == 1
    assert payload["erreurs_detail"] == [
        {"scenario": scenario.scenario_id, "erreur": "RuntimeError: plus de memoire"}
    ]


def test_cross_model_scenarios_name_a_forbidden_answer():
    """Le piege du corpus : la reponse d'un modele voisin, qui ne doit pas sortir."""
    traps = [s for s in build_retrieval_scenarios() if s.kind == "cross_model"]
    assert traps
    for scenario in traps:
        assert scenario.forbidden
        assert scenario.forbidden != scenario.expected


def test_unanswerable_scenarios_name_absent_models():
    from maintidoc.synth.catalog import ALL_MODELS

    present = {m.label for m in ALL_MODELS}
    for scenario in build_retrieval_scenarios():
        if scenario.kind == "unanswerable":
            assert scenario.equipment_model not in present


def test_scenario_identifiers_are_unique():
    scenarios = build_retrieval_scenarios()
    assert len({s.scenario_id for s in scenarios}) == len(scenarios)


def test_every_positive_scenario_names_its_ground_truth():
    for scenario in build_retrieval_scenarios():
        if not scenario.expects_nothing:
            assert scenario.relevant
            assert all(":p" in page for page in scenario.relevant)
