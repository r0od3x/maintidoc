"""Phase 9 — preferer l'equipement nomme dans la question.

Mesure qui motive ces tests : la premiere chaine complete reussie (30,4 s,
dans le budget) a rendu une reponse factuellement juste mais marquee
`needs_clarification`. Le dossier de preuves citait six « Note technique »
appartenant a six equipements differents — SAN-2000, SAN-2200, SAN-3000,
SAN-R120, SAN-R240 et un onduleur UPS-500 — pour une question portant sur une
seule baie. Le generateur a refuse de certifier, et il avait raison.

Le defaut n'etait donc pas dans la generation mais dans la recherche. BM25
apparie « voyant orange fixe » dans toutes les notes, et seul le numero
distingue les modeles d'une meme famille.
"""

from __future__ import annotations

import pytest

from maintidoc.contracts import Element, Modality
from maintidoc.contracts.principal import Principal
from maintidoc.retrieval import Bm25Index, NoReranker, Retriever, VectorStore
from maintidoc.retrieval.equipment import detect_model, document_codes

SHA = "c" * 64

#: Le texte est **identique** d'un modele a l'autre, comme dans le corpus
#: reel : c'est precisement ce qui rend le lexical incapable de trancher.
NOTE = "Le voyant orange fixe signale un avertissement thermique du controleur A."

MODELS = ("SAN-2000", "SAN-2200", "SAN-3000", "SAN-R120", "SAN-R240", "UPS-500")


def _element(document_id: str) -> Element:
    return Element(
        document_id=f"{document_id}-NOTE",
        document_version="1.0",
        document_sha256=SHA,
        page=1,
        element_id="p01_text_01",
        modality=Modality.TEXT,
        equipment_family="onduleur" if document_id.startswith("UPS") else "san",
        acl_groups=("maintenance",),
        text=NOTE,
    )


@pytest.fixture
def elements() -> list[Element]:
    return [_element(model) for model in MODELS]


@pytest.fixture
def retriever(elements: list[Element]):
    """Lexical seul : pas de modele a charger, et c'est la branche fautive."""
    store = VectorStore.memory()
    yield Retriever(
        store,
        text_embedder=None,
        visual_encoder=None,
        lexical=Bm25Index.build(elements),
        reranker=NoReranker(),
    )
    store.close()


PRINCIPAL = Principal(user_id="tech", groups=frozenset({"maintenance"}))


# --- reconnaissance du modele ---------------------------------------------


def test_the_codes_come_from_the_corpus(elements: list[Element]):
    """Aucune liste ecrite a la main : ajouter un equipement suffit."""
    codes = document_codes(element.document_id for element in elements)
    assert codes == set(MODELS)


def test_a_named_model_is_recognised():
    question = "Que signifie le voyant orange fixe sur le SAN-LAB 2000 ?"
    assert detect_model(question, MODELS) == "SAN-2000"


def test_a_family_without_a_number_prefers_nothing():
    """« une baie SAN » ne designe pas un equipement.

    Ne rien preferer vaut mieux que preferer le mauvais : la question reste
    traitee comme avant, sans reordonnancement.
    """
    assert detect_model("Que faire si une baie SAN chauffe ?", MODELS) is None


def test_two_models_in_one_question_prefer_neither():
    """Une comparaison ne doit pas privilegier un equipement au hasard."""
    question = "Le voyant orange differe-t-il entre le SAN 2000 et le SAN 3000 ?"
    assert detect_model(question, MODELS) is None


# --- effet sur la recherche -----------------------------------------------


def test_preference_lifts_the_named_model_to_the_top(retriever):
    """Le test de non-regression du defaut 17.

    La premiere version du tri lisait `getattr(candidate, "document_id", "")`
    alors que le document est porte par `candidate.hit`. La cle valait donc
    "" pour tous les candidats, le tri etait constant, et il ne faisait
    **rien** — sans erreur, sans trace, avec l'air de fonctionner. Ce test
    echoue sur cette version-la.
    """
    result = retriever.retrieve(NOTE, PRINCIPAL, prefer_documents="SAN-3000", top_k=6)
    assert result.candidates, "le lexical doit apparier les six notes"
    assert result.candidates[0].hit.document_id == "SAN-3000-NOTE"
    assert result.trace.preferred_documents == "SAN-3000"


def test_preference_discards_nothing(retriever):
    """Le tri est stable et conservatif : la detection peut se tromper."""
    without = retriever.retrieve(NOTE, PRINCIPAL, top_k=6)
    with_preference = retriever.retrieve(
        NOTE, PRINCIPAL, prefer_documents="SAN-3000", top_k=6
    )
    assert {c.ref for c in with_preference.candidates} == {
        c.ref for c in without.candidates
    }
    assert without.trace.preferred_documents == ""


def test_an_unknown_prefix_leaves_the_order_untouched(retriever):
    """Si rien ne correspond, l'ordre de fusion est conserve tel quel."""
    without = retriever.retrieve(NOTE, PRINCIPAL, top_k=6)
    absent = retriever.retrieve(
        NOTE, PRINCIPAL, prefer_documents="SAN-9999", top_k=6
    )
    assert [c.ref for c in absent.candidates] == [c.ref for c in without.candidates]


# --- la campagne doit pouvoir mesurer les deux --------------------------


def test_the_campaign_can_measure_both_with_and_without_preference():
    """Sinon l'effet du correctif du defaut 17 n'est pas reproductible.

    Les chiffres publies (succes@5 0,8667 -> 0,9111 sur 150 scenarios) ne
    valent que si la commande qui les produit existe. Ce test garde le
    cablage : `equipment_codes` vide = comportement d'avant, non vide =
    preference appliquee.
    """
    from maintidoc.evaluation.harness import run_retrieval
    from maintidoc.evaluation.scenarios import Scenario

    seen: list[str | None] = []

    class _Spy:
        def retrieve(self, question, principal, *, prefer_documents=None, top_k=8, **kw):
            seen.append(prefer_documents)
            raise RuntimeError("arret volontaire : seul le cablage est teste")

    scenario = Scenario(
        scenario_id="s1",
        kind="led_meaning",
        question="Que signifie le voyant orange fixe sur le SAN-LAB 2000 ?",
        groups=("maintenance", "maintenance_san"),
        relevant=("SAN-2000-MANU:p2",),
    )

    run_retrieval(_Spy(), [scenario])
    assert seen == [None], "sans codes, aucune preference ne doit etre passee"

    seen.clear()
    run_retrieval(_Spy(), [scenario], equipment_codes=["SAN-2000", "UPS-500"])
    assert seen == ["SAN-2000"], "avec codes, le modele nomme doit etre prefere"
