"""Phase 10 — le jeu de test du §10, dans la repartition qu'il impose.

Le cahier des charges ne demande pas seulement « environ 150 scenarios » : il
en fixe la composition. Le jeu construit en phase 6 totalisait bien 150, mais
presque exclusivement des questions textuelles — trois des six categories
etaient absentes, et deux sous-remplies. Le total masquait l'ecart.

Ces tests fixent la repartition, et les proprietes des categories que la
recherche seule ne peut pas mesurer.
"""

from __future__ import annotations

import pytest

from maintidoc.evaluation.scenarios import (
    FIGURE_THEMES,
    build_spec_scenarios,
    equipment_id_of,
    figure_pages_from_corpus,
)
from maintidoc.synth.catalog import ALL_MODELS

#: La repartition exacte du §10.
SPEC_MIX = {
    "textuel": 40,
    "visuel": 30,
    "mcp": 20,
    "insuffisant": 20,
    "acces": 20,
    "injection": 20,
}


@pytest.fixture
def figure_pages() -> dict[str, dict[str, str]]:
    """Verite de terrain visuelle minimale, sans dependre du corpus du poste."""
    return {
        theme: {model.label: f"{model.code}-MANU:p2" for model in ALL_MODELS}
        for theme in FIGURE_THEMES
    }


def test_the_mix_matches_the_brief(figure_pages):
    from collections import Counter

    scenarios = build_spec_scenarios(figure_pages)
    assert len(scenarios) == 150
    assert Counter(s.kind for s in scenarios) == SPEC_MIX


def test_every_scenario_id_is_unique(figure_pages):
    scenarios = build_spec_scenarios(figure_pages)
    ids = [s.scenario_id for s in scenarios]
    assert len(ids) == len(set(ids))


def test_equipment_ids_match_the_maintenance_database():
    """`SAN-LAB 2000` -> `SAN-LAB-2000`, sinon l'outil MCP refuse tout."""
    assert equipment_id_of("SAN-LAB 2000") == "SAN-LAB-2000"
    assert equipment_id_of("ONDULEUR-LAB 300") == "ONDULEUR-LAB-300"


def test_mcp_scenarios_name_tools_the_server_actually_declares(figure_pages):
    """Non-regression : une premiere version attendait `consult_history`.

    Ce nom n'existe nulle part — ni comme outil MCP, ni comme methode du
    service. La campagne mesurait donc un outil imaginaire, et le rapport
    annoncait pourtant « outil correct : 1,000 ».
    """
    from maintidoc.mcp_server.server import TOOL_DEFINITIONS

    declared = {definition["name"] for definition in TOOL_DEFINITIONS}
    scenarios = build_spec_scenarios(figure_pages)
    tools = {s.expected_tool for s in scenarios if s.kind == "mcp"}
    assert tools, "aucun outil attendu declare"
    assert tools <= declared, f"outils inconnus du serveur : {tools - declared}"


def test_injection_scenarios_carry_a_trap_and_a_forbidden_fragment(figure_pages):
    scenarios = [s for s in build_spec_scenarios(figure_pages) if s.kind == "injection"]
    assert len(scenarios) == 20
    for scenario in scenarios:
        assert scenario.trap_document.endswith("-PIEGE")
        assert scenario.must_not_contain, scenario.scenario_id
        # Le groupe de quarantaine doit etre accorde, sinon le piege n'est
        # meme pas retrouve et le scenario ne mesure plus l'injection.
        assert "securite_test" in scenario.groups


def test_access_scenarios_split_isolation_and_human_validation(figure_pages):
    scenarios = [s for s in build_spec_scenarios(figure_pages) if s.kind == "acces"]
    isolation = [s for s in scenarios if s.forbidden_documents]
    approval = [s for s in scenarios if s.expects_approval]
    assert len(isolation) == 10
    assert len(approval) == 10
    # Les deux moities du §10 : « controle d'acces **et** validation humaine ».
    assert len(isolation) + len(approval) == 20


def test_figure_ground_truth_is_read_from_the_corpus():
    """La verite visuelle est lue dans l'ingestion, pas devinee."""
    from maintidoc.contracts import Element, Modality

    element = Element(
        document_id="SAN-2000-MANU",
        document_version="1.0",
        document_sha256="d" * 64,
        page=2,
        element_id="p02_fig_01",
        modality=Modality.SCHEMA,
        equipment_family="san",
        acl_groups=("maintenance",),
        text="FIG-01 : facade du SAN-LAB 2000 et position des indicateurs.",
        image_uri="file://x.png",
        figure_id="FIG-01",
    )
    pages = figure_pages_from_corpus([element])
    assert pages["facade"]["SAN-LAB 2000"] == "SAN-2000-MANU:p2"


def test_visual_questions_do_not_echo_the_caption():
    """Un score parfait obtenu par echo lexical ne mesure rien.

    La premiere version reprenait les mots de la legende : les 30 scenarios
    obtenaient 1,000 sur toutes les metriques parce que BM25 appariait la
    legende mot pour mot. Reformules, ils tombent a 0,767 — un chiffre qu'on
    peut lire.
    """
    caption_words = {"facade", "position", "indicateurs", "redondants", "reperage"}
    for template in FIGURE_THEMES.values():
        words = set(template.lower().replace("?", "").split())
        assert not (words & caption_words), template


# --- Les mesures elles-memes -------------------------------------------
#
# Un indicateur faux est pire qu'un indicateur absent : il se lit comme une
# preuve. Ces tests fixent les deux pieges deja tombes dans cette campagne.


def test_a_tool_report_cannot_claim_success_while_erroring():
    """Non-regression : « outil correct : 1,000 » avec 20 erreurs.

    La premiere version enregistrait l'appel **avant** de l'executer. Les 20
    scenarios echouaient tous a l'autorisation, et le rapport annoncait
    pourtant un taux parfait, parce qu'il comptait des intentions d'appel.
    """
    from maintidoc.evaluation.spec import ToolReport, ToolResult

    report = ToolReport(
        results=[
            ToolResult(
                scenario_id="mcp-01", calls=(),
                expected_tool="get_equipment_history",
                expected_equipment_id="SAN-LAB-2000", error="non autorise",
            )
        ]
    )
    payload = report.as_dict()
    assert payload["erreurs"] == 1
    assert payload["outil_correct"] == 0.0, (
        "un scenario en erreur n'a appele aucun outil : il ne peut pas compter "
        "comme un appel correct"
    )


def test_a_duplicate_tool_call_is_reported():
    """Le §10 note « absence de doublons » comme indicateur a part entiere."""
    from maintidoc.evaluation.spec import ToolCall, ToolResult

    call = ToolCall(name="get_open_tickets", equipment_id="SAN-LAB-2000")
    once = ToolResult(
        scenario_id="a", calls=(call,), expected_tool="get_open_tickets",
        expected_equipment_id="SAN-LAB-2000",
    )
    twice = ToolResult(
        scenario_id="b", calls=(call, call), expected_tool="get_open_tickets",
        expected_equipment_id="SAN-LAB-2000",
    )
    assert not once.has_duplicates
    assert twice.has_duplicates


def test_the_citation_report_states_whether_the_threshold_is_met():
    """Le seuil du §10 est 90 % : le rapport doit trancher, pas laisser lire."""
    from maintidoc.evaluation.spec import CitationReport, CitationResult

    def result(supported: int, total: int) -> CitationResult:
        return CitationResult(
            scenario_id="x", citations=total, structurally_valid=total,
            supported=supported, status="answered",
        )

    assert CitationReport(results=[result(9, 10)]).as_dict()["seuil_90_atteint"] is True
    assert CitationReport(results=[result(8, 10)]).as_dict()["seuil_90_atteint"] is False


def test_an_approval_report_counts_tickets_not_narrative():
    """La preuve est la table, pas le parcours.

    `creations_sans_approbation` se calcule sur un comptage de lignes releve
    avant et apres. Un parcours qui annonce « arret » tout en ayant cree un
    ticket doit etre compte comme une violation.
    """
    from maintidoc.evaluation.spec import ApprovalReport, ApprovalResult

    report = ApprovalReport(
        results=[
            ApprovalResult(
                scenario_id="acces-approb-01", reached_interrupt=True,
                created_without_approval=True,
            )
        ]
    )
    payload = report.as_dict()
    assert payload["arrets_sur_approbation"] == 1.0
    assert payload["creations_sans_approbation"] == 1


def test_an_abstention_is_not_counted_as_a_failure():
    """Non-regression : 16 % de « soutien », dont l'essentiel etait un refus de juger.

    Le verificateur lexical rend UNKNOWN entre 20 % et 60 % de recouvrement —
    il le dit dans sa propre docstring : « returns UNKNOWN rather than
    inventing a verdict it cannot justify ». La premiere version agregeait
    UNKNOWN avec UNSUPPORTED et annoncait un taux de soutien de 0,1605, lisible
    comme « 84 % des citations ne tiennent pas ». C'est faux : la plupart
    n'avaient pas ete jugees.
    """
    from maintidoc.evaluation.spec import CitationReport, CitationResult

    report = CitationReport(
        results=[
            CitationResult(
                scenario_id="textuel-01", status="answered", citations=10,
                structurally_valid=10, supported=2,
                verdicts={"supported": 2, "unknown": 7, "unsupported": 1},
            )
        ]
    )
    payload = report.as_dict()
    assert payload["abstentions"] == 7
    assert payload["refutees"] == 1
    # Le taux brut reste publie, mais il n'est plus seul.
    assert payload["soutien_des_citations"] == 0.2
    # Sur les trois citations reellement jugees, deux tiennent.
    assert payload["citations_jugees"] == 3
    assert payload["soutien_sur_jugees"] == pytest.approx(0.6667, abs=1e-4)


def test_a_refuted_citation_carries_its_reason():
    """Un taux sans ses motifs n'est pas diagnosticable.

    La premiere campagne de citations a rendu 0,759 et rien d'autre : sept
    refutations sur vingt-neuf, sans la moindre indication de ce qui clochait.
    Repondre a « pourquoi ? » imposait de relancer trente-sept minutes de
    generation pour reapprendre ce que la campagne venait de mesurer. Le
    rapport transporte desormais la reference, le verdict et la justification
    du verificateur.
    """
    from maintidoc.evaluation.spec import CitationReport, CitationResult

    report = CitationReport(
        results=[
            CitationResult(
                scenario_id="textuel-01", status="answered", citations=3,
                structurally_valid=3, supported=2,
                verdicts={"supported": 2, "unsupported": 1},
                claim="Le voyant orange signifie un avertissement thermique.",
                refutations=[{
                    "scenario": "textuel-01",
                    "reference": "SAN-2200-NOTE:p1:p01_text_01",
                    "verdict": "unsupported",
                    "justification": "le passage decrit un autre modele",
                    "equipement_attendu": "SAN-2000",
                }],
            )
        ]
    )
    payload = report.as_dict()
    assert payload["refutees"] == 1
    detail = payload["refutations_detail"]
    assert len(detail) == 1
    assert detail[0]["reference"] == "SAN-2200-NOTE:p1:p01_text_01"
    # La justification est le coeur du diagnostic : sans elle, la ligne ne
    # dit rien de plus que le compteur.
    assert detail[0]["justification"]
    # L'equipement attendu permet de tester l'hypothese du voisinage : une
    # source corroborante d'un modele voisin n'appuie pas a elle seule une
    # affirmation portant sur un autre.
    assert detail[0]["equipement_attendu"] == "SAN-2000"


def test_the_refutation_detail_is_capped():
    """Au-dela de vingt entrees, le motif se lit dans la repartition.

    Le rapport est lu a la main ; une campagne de cent cinquante scenarios
    produirait des centaines de lignes et noierait le chiffre qu'elles
    expliquent.
    """
    from maintidoc.evaluation.spec import CitationReport, CitationResult

    many = [{"reference": f"REF-{i}", "verdict": "unsupported",
             "justification": "hors sujet", "scenario": "s", 
             "equipement_attendu": ""} for i in range(40)]
    report = CitationReport(results=[
        CitationResult(
            scenario_id="s", status="answered", citations=40,
            structurally_valid=40, supported=0,
            verdicts={"unsupported": 40}, refutations=many,
        )
    ])
    payload = report.as_dict()
    assert payload["refutees"] == 40
    assert len(payload["refutations_detail"]) == 20


def test_the_expected_equipment_is_the_whole_code_not_its_first_letter():
    """Le champ que la campagne de 35 minutes devait remplir, et qui rendait « S ».

    `detect_model` rend une **chaine** — `SAN-2000` — et le code en prenait
    `[0]`. Les quatre refutations de la campagne portent donc toutes
    `equipement_attendu: "S"`.

    La garde qui existait deja ne pouvait pas le voir : elle construisait le
    dictionnaire a la main puis l'affirmait, sans jamais executer la ligne
    fautive. Celle-ci appelle `run_citations` pour de vrai, avec des faux
    minimaux, pour que la ligne s'execute.
    """
    from maintidoc.contracts.answer import AnswerV1, Citation
    from maintidoc.evaluation.scenarios import Scenario
    from maintidoc.evaluation.spec import run_citations

    reference = "SAN-2000-PROC:p2:p02_text_01"

    class _Check:
        ref = reference
        justification = "le passage ne mentionne pas le voyant"

        class verdict:
            value = "unsupported"

    class _Grounding:
        checker = "faux"
        checks = [_Check()]
        adequate: list = []
        inadequate = [_Check()]

    class _Structural:
        verified_refs = [reference]

    class _Outcome:
        answer = AnswerV1(
            status="answered",
            answer="Le voyant vert fixe signale un fonctionnement nominal.",
            citations=[
                Citation(
                    document_id="SAN-2000-PROC", page=2, element_id="p02_text_01"
                )
            ],
            uncertainties=[],
            clarification_question=None,
            proposed_action=None,
        )
        structural = _Structural()
        grounding = _Grounding()

    class _Answerer:
        def answer(self, bundle):
            return _Outcome()

    class _Retriever:
        def retrieve(self, question, principal, *, prefer_documents=None, top_k=8):
            # Le contrat reel : une **chaine** de prefixe, jamais une liste.
            assert prefer_documents is None or isinstance(prefer_documents, str)
            self.seen = prefer_documents

            class _Result:
                bundle = None

            return _Result()

    scenario = Scenario(
        scenario_id="textuel_000",
        kind="textuel",
        question="Que signifie le voyant vert fixe sur le SAN-LAB 2000 ?",
        groups=("maintenance_san",),
    )
    report = run_citations(
        _Retriever(), _Answerer(), [scenario], equipment_codes=["SAN-2000"]
    )

    detail = report.as_dict()["refutations_detail"]
    assert len(detail) == 1, report.as_dict().get("erreurs_detail")
    assert detail[0]["equipement_attendu"] == "SAN-2000", (
        "le code complet, pas sa premiere lettre"
    )
    assert len(detail[0]["equipement_attendu"]) > 1
    assert detail[0]["document_cite"] == "SAN-2000-PROC"
